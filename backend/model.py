"""
JALRAKSHAK flood model (pure Python, no third-party libraries).

Pipeline for each ward and each hour:

    rain intensity i (mm/hr)
        -> Runoff Model:      Q_runoff  = C_eff * i * A_ha / 360          (m3/s, Rational Method)
        -> Drainage Capacity: Q_drain   = C_base * I_design * A_ha / 360  (m3/s)
                              Q_eff     = Q_drain * (1 - blockage) * tide_factor
        -> Risk Indicator:    ratio     = Q_runoff * low_lying_factor / Q_eff
                              LOW < 0.7 <= MEDIUM < 1.0 <= HIGH
        -> Action Solutions:  rule-based suggestions from the numbers above

Units: i in mm/hr, A in hectares (1 km2 = 100 ha), Q in cubic metres per second.
"""

from __future__ import annotations

from dataclasses import dataclass

# ---- Tunable constants (explain these in your report) -----------------------
GREEN_RUNOFF_C = 0.20          # runoff coefficient of parks / soil / rain gardens
LOW_LYING_FACTOR = 1.20        # low-lying wards collect extra water from surroundings
TIDE_IMPACT_COASTAL = 0.35     # at peak high tide, coastal drains lose up to 35% capacity
TIDE_IMPACT_INLAND = 0.15      # inland drains are affected less (backwater effect)
MEDIUM_AT = 0.70               # overload ratio where risk becomes MEDIUM
HIGH_AT = 1.00                 # overload ratio where risk becomes HIGH (drains overflow)


@dataclass
class Scenario:
    """User-controlled 'what-if' settings."""
    blockage: float = 0.20      # 0..0.9 share of drain capacity lost to silt/garbage
    green: float = 0.0          # 0..1 share of concrete converted to green/permeable surface
    tide_mode: str = "auto"     # "auto" (use tide data), "high", "low"


def effective_c(base_c: float, green: float) -> float:
    """Runoff coefficient after converting a share `green` of hard surface to green."""
    green = min(max(green, 0.0), 1.0)
    if base_c <= GREEN_RUNOFF_C:
        return base_c
    return base_c - green * (base_c - GREEN_RUNOFF_C)


def runoff_m3s(c: float, intensity_mmhr: float, area_km2: float) -> float:
    """Rational Method: Q = C * i * A / 360 with A in hectares."""
    return c * max(intensity_mmhr, 0.0) * area_km2 * 100.0 / 360.0


def drain_capacity_m3s(base_c: float, design_mmhr: float, area_km2: float) -> float:
    """Flow the ward's drains were designed for (design storm on today's surface)."""
    return base_c * design_mmhr * area_km2 * 100.0 / 360.0


def tide_factor(tide_level: float, coastal: bool) -> float:
    """tide_level is 0 (low tide) .. 1 (peak high tide). Returns capacity multiplier."""
    tide_level = min(max(tide_level, 0.0), 1.0)
    impact = TIDE_IMPACT_COASTAL if coastal else TIDE_IMPACT_INLAND
    return 1.0 - impact * tide_level


def resolve_tide_level(scenario: Scenario, data_level: float) -> float:
    if scenario.tide_mode == "high":
        return 1.0
    if scenario.tide_mode == "low":
        return 0.0
    return data_level


def risk_level(ratio: float) -> str:
    if ratio >= HIGH_AT:
        return "high"
    if ratio >= MEDIUM_AT:
        return "medium"
    return "low"


def limit_mmhr(ward: dict, scenario: Scenario, tide_level: float) -> float:
    """Rain intensity at which this ward's drains start to overflow (ratio = 1)."""
    c_eff = effective_c(ward["runoff_c"], scenario.green)
    lf = LOW_LYING_FACTOR if ward.get("low_lying") else 1.0
    cap = ward["runoff_c"] * ward["design_mmhr"] * (1 - scenario.blockage) * tide_factor(tide_level, ward.get("coastal", False))
    return cap / (c_eff * lf)


def assess(ward: dict, intensity_mmhr: float, scenario: Scenario, tide_level: float) -> dict:
    """Run the full model for one ward at one rain intensity."""
    area = ward["area_km2"]
    c_eff = effective_c(ward["runoff_c"], scenario.green)
    q_run = runoff_m3s(c_eff, intensity_mmhr, area)
    q_design = drain_capacity_m3s(ward["runoff_c"], ward["design_mmhr"], area)
    tf = tide_factor(tide_level, ward.get("coastal", False))
    q_eff = q_design * (1 - scenario.blockage) * tf
    lf = LOW_LYING_FACTOR if ward.get("low_lying") else 1.0
    ratio = (q_run * lf) / q_eff if q_eff > 0 else float("inf")
    excess_m3_per_hr = max(q_run * lf - q_eff, 0.0) * 3600.0
    return {
        "intensity_mmhr": round(intensity_mmhr, 1),
        "runoff_c": round(c_eff, 2),
        "runoff_m3s": round(q_run, 2),
        "design_capacity_m3s": round(q_design, 2),
        "effective_capacity_m3s": round(q_eff, 2),
        "tide_factor": round(tf, 2),
        "ratio": round(ratio, 2),
        "level": risk_level(ratio),
        "limit_mmhr": round(limit_mmhr(ward, scenario, tide_level), 1),
        "excess_m3_per_hr": round(excess_m3_per_hr),
    }


def suggest(ward: dict, result: dict, scenario: Scenario, tide_level: float) -> list[dict]:
    """
    Rule-based Action Solutions. Each item is {"code": ..., "params": {...}} so the
    frontend can show it in English or Marathi.
    """
    out: list[dict] = []
    ratio = result["ratio"]
    level = result["level"]
    spots = ", ".join(ward.get("hotspots", [])[:3])

    if level == "low":
        out.append({"code": "ok", "params": {}})

    if scenario.blockage >= 0.15 and ratio >= MEDIUM_AT:
        # capacity restored if blockage were cleared to 5%
        gain = (1 - 0.05) / (1 - scenario.blockage) - 1
        out.append({"code": "desilt", "params": {"blockage": round(scenario.blockage * 100), "gain": round(gain * 100)}})

    if ward.get("coastal") and tide_level >= 0.6 and ratio >= MEDIUM_AT:
        out.append({"code": "tide", "params": {}})

    if ward.get("low_lying") and ratio >= MEDIUM_AT:
        out.append({"code": "pumps", "params": {"spots": spots or ward.get("name", "")}})

    if ward["runoff_c"] >= 0.75 and scenario.green < 0.2:
        c20 = effective_c(ward["runoff_c"], 0.2)
        cut = (ward["runoff_c"] - c20) / ward["runoff_c"]
        out.append({"code": "green", "params": {"pct": round(cut * 100)}})

    if result["excess_m3_per_hr"] > 0 and ratio >= 1.2:
        out.append({"code": "storage_km2" if ward.get("per_km2") else "storage", "params": {"volume": f"{result['excess_m3_per_hr']:,}"}})

    if level == "high":
        out.append({"code": "advisory", "params": {"spots": spots}} if spots else {"code": "advisory_general", "params": {}})

    return out


def city_summary(results: list[dict]) -> dict:
    counts = {"low": 0, "medium": 0, "high": 0}
    for r in results:
        counts[r["level"]] += 1
    worst = max(results, key=lambda r: r["ratio"]) if results else None
    return {
        "counts": counts,
        "max_intensity_mmhr": max((r["intensity_mmhr"] for r in results), default=0),
        "worst_ward": worst["id"] if worst else None,
    }
