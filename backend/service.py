"""
Glue between data sources and the flood model. Kept free of FastAPI so it can be tested
with plain `python -m unittest`.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import model, places
from .data_sources import get_dataset

DATA_DIR = Path(__file__).parent / "data"
DEFAULT_CITY = "mumbai"
HORIZONS = {"now": 1, "3h": 3, "24h": 24}


def _load(name: str) -> dict:
    with open(DATA_DIR / name, encoding="utf-8") as f:
        return json.load(f)


def load_cities() -> dict[str, dict]:
    """All cities by id, Mumbai first."""
    cities = [_load("mumbai_wards.json"), *_load("maharashtra_cities.json")["cities"]]
    return {c["id"]: c for c in cities}


CITIES = load_cities()


def get_city(city_id: str) -> dict:
    """A built-in city, or a searched place such as 'at:17.69,74.00'."""
    return CITIES.get(city_id) or places.place_city(city_id)


def search_cities(query: str) -> list[dict]:
    return places.search(query, list(CITIES.values()))


def list_cities() -> list[dict]:
    return [{"id": c["id"], "name": c["city"], "name_mr": c["city_mr"], "areas": len(c["wards"])} for c in CITIES.values()]


def make_scenario(blockage_pct: float, green_pct: float, tide: str) -> model.Scenario:
    return model.Scenario(
        blockage=min(max(blockage_pct, 0), 90) / 100.0,
        green=min(max(green_pct, 0), 100) / 100.0,
        tide_mode=tide if tide in ("auto", "high", "low") else "auto",
    )


def _start_index(dataset: dict, offset: int) -> int:
    """Index of the hour being viewed: 'now' shifted by `offset` hours (time slider)."""
    return min(max(dataset["now_index"] + int(offset), 0), len(dataset["times"]) - 1)


def _window(dataset: dict, horizon: str, start: int) -> range:
    n = len(dataset["times"])
    return range(start, min(start + HORIZONS.get(horizon, 1), n))


def _peak(dataset: dict, ward: dict, window: range, scenario: model.Scenario) -> tuple[int, float, float]:
    """Hour in the window with the WORST overload ratio (rain and tide combined)."""
    rain = dataset["rain"][ward["id"]]
    best = (window.start, rain[window.start], -1.0)
    for i in window:
        tide = model.resolve_tide_level(scenario, dataset["tide_level"][i])
        lim = model.limit_mmhr(ward, scenario, tide)
        ratio = rain[i] / lim if lim > 0 else 0
        if ratio > best[2]:
            best = (i, rain[i], ratio)
    return best[0], best[1], best[2]


def compute_risk(mode: str, replay_date: str | None, horizon: str, blockage_pct: float,
                 green_pct: float, tide: str, rain_override: float, offset: int = 0,
                 dataset: dict | None = None, city_id: str = DEFAULT_CITY) -> dict:
    city = get_city(city_id)
    ds = dataset or get_dataset(mode, city, replay_date, list(CITIES.values()))
    scenario = make_scenario(blockage_pct, green_pct, tide if city["tidal"] else "low")
    start = _start_index(ds, offset)
    window = _window(ds, horizon, start)

    wards_out = []
    for w in city["wards"]:
        if rain_override and rain_override > 0:
            idx, intensity = start, float(rain_override)
        else:
            idx, intensity, _ = _peak(ds, w, window, scenario)
        tide_level = model.resolve_tide_level(scenario, ds["tide_level"][idx])
        result = model.assess(w, intensity, scenario, tide_level)
        wards_out.append({
            "id": w["id"], "name": w["name"], "zone": w["zone"],
            "lat": w["lat"], "lon": w["lon"], "area_km2": w["area_km2"],
            "design_mmhr": w["design_mmhr"], "low_lying": w["low_lying"], "coastal": w["coastal"],
            "hotspots": w["hotspots"],
            "peak_time": ds["times"][idx],
            "tide_level": round(tide_level, 2),
            **result,
            "solutions": model.suggest(w, result, scenario, tide_level),
        })

    now_i = ds["now_index"]
    return {
        "meta": {
            "city_id": city["id"],
            "city": city["city"],
            "tidal": city["tidal"],
            "assumed": city["assumed"],
            "place": city.get("place", False),
            "mode": ds["mode"],
            "status": ds["status"],
            "source": ds["source"],
            "fetched_at": ds["fetched_at"],
            "now_time": ds["times"][now_i],
            "view_time": ds["times"][start],
            "offset": start - now_i,
            "min_offset": -now_i,
            "max_offset": len(ds["times"]) - 1 - now_i,
            "horizon": horizon,
            "rain_override": rain_override or 0,
            "tide_now": round(model.resolve_tide_level(scenario, ds["tide_level"][start]), 2),
            "tide_source": ds["tide_source"] if scenario.tide_mode == "auto" or not city["tidal"] else f"Manual: {scenario.tide_mode} tide",
            "warning": ds.get("warning"),
        },
        "summary": model.city_summary(wards_out),
        "wards": sorted(wards_out, key=lambda r: r["ratio"], reverse=True),
    }


def compute_timeseries(ward_id: str, mode: str, replay_date: str | None, blockage_pct: float,
                       green_pct: float, tide: str, dataset: dict | None = None,
                       city_id: str = DEFAULT_CITY) -> dict:
    city = get_city(city_id)
    ward = {w["id"]: w for w in city["wards"]}[ward_id]
    ds = dataset or get_dataset(mode, city, replay_date, list(CITIES.values()))
    scenario = make_scenario(blockage_pct, green_pct, tide if city["tidal"] else "low")
    rain = ds["rain"][ward_id]
    limits, levels, tides = [], [], []
    for i, r in enumerate(rain):
        t = model.resolve_tide_level(scenario, ds["tide_level"][i])
        lim = model.limit_mmhr(ward, scenario, t)
        limits.append(round(lim, 1))
        levels.append(model.risk_level(r / lim if lim > 0 else 0))
        tides.append(round(t, 2))
    return {
        "id": ward_id,
        "name": ward["name"],
        "times": ds["times"],
        "now_index": ds["now_index"],
        "rain": rain,
        "limit_mmhr": limits,
        "levels": levels,
        "tide_level": tides,
    }


def compute_overview(mode: str, replay_date: str | None, horizon: str, blockage_pct: float,
                     green_pct: float, tide: str, rain_override: float, offset: int = 0) -> dict:
    """One line per city (worst area, counts, max rain) for the city comparison list."""
    def one(city_id: str) -> dict:
        out = compute_risk(mode, replay_date, horizon, blockage_pct, green_pct, tide,
                           rain_override, offset, city_id=city_id)
        return {"id": city_id, "status": out["meta"]["status"], "level": out["wards"][0]["level"], **out["summary"]}

    with ThreadPoolExecutor(max_workers=len(CITIES)) as pool:
        return {"cities": list(pool.map(one, CITIES))}
