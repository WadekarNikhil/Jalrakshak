"""
Data sources for JALRAKSHAK.

* live   - Open-Meteo Forecast API: hourly rainfall for every area of EVERY city in ONE
           request (comma-separated coordinates), yesterday + next 3 days. No API key.
           Kept for 30 minutes to stay well inside the free limits. If a refresh fails,
           the last good forecast is served and flagged "stale" for as long as it still
           covers the current hour. Live mode never falls back to simulated data.
           Open-Meteo Marine API: sea_level_height_msl (includes tides) off Mumbai.
* demo   - a synthetic monsoon cloudburst peaking ~2 hours from now, with high tide
           at the same time. Use it for presentations in the dry season.
* replay - Open-Meteo Historical Weather API (ERA5 reanalysis, from 1940) for a past
           date, e.g. 2005-07-26. ERA5 is coarse (~25 km) and smooths out short,
           intense bursts, so replayed intensities are lower than rain gauges recorded.

Every dataset has the same shape:
    {
      "mode": "live" | "demo" | "replay",
      "status": "live" | "stale" | "demo" | "replay",   # the flag shown on the website
      "source": human-readable source,
      "times": ["2026-07-01T00:00", ...],      # hourly, Indian Standard Time
      "now_index": int,                         # which hour is "now"
      "rain": {ward_id: [mm/hr, ...]},          # aligned with times
      "tide_level": [0..1, ...],                # 0 = low tide, 1 = peak high tide (always 0 inland)
      "tide_source": str,
      "fetched_at": iso string,
      "warning": str | None
    }
"""

from __future__ import annotations

import hashlib
import math
import threading
import time
from datetime import date, datetime, timedelta, timezone

from . import usage

IST = timezone(timedelta(hours=5, minutes=30))   # India has no daylight saving
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
M2_PERIOD_H = 12.42                               # main lunar tide period (hours)
LIVE_TTL_S = 30 * 60                              # refresh live data every 30 minutes
RETRY_AFTER_S = 2 * 60                            # after a failed refresh, wait before asking again
FORECAST_DAYS = 3                                 # a longer forecast keeps stale data useful for longer
HTTP_TIMEOUT_S = 8
HTTP_ATTEMPTS = 2

INLAND_TIDE_SOURCE = "Not applicable (inland city)"

CACHE_MAX = 200                                   # demo/replay datasets kept in memory
_cache: dict[tuple, dict] = {}
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
_live: dict = {"cities": None, "fetched": 0.0, "failed": 0.0, "error": ""}
_live_lock = threading.Lock()
_place_live: dict[str, dict] = {}                  # same, for searched places


class LiveDataUnavailable(Exception):
    """No live data, and no saved forecast that still covers the current hour."""


# ---------------------------------------------------------------- helpers ----
def now_ist() -> datetime:
    return datetime.now(IST)


def hour_str(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:00")


def _get_json(url: str, params: dict):
    import httpx  # imported here so the model can be unit-tested without httpx

    for attempt in range(1, HTTP_ATTEMPTS + 1):
        try:
            r = httpx.get(url, params=params, timeout=HTTP_TIMEOUT_S)
            usage.record(r, params)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as exc:
            # 4xx (bad request, rate limit) will not improve by asking again at once
            rejected = isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500
            if rejected or attempt == HTTP_ATTEMPTS:
                raise
            time.sleep(0.5)


def _as_list(payload):
    """Open-Meteo returns a list for multiple coordinates, a dict for one."""
    return payload if isinstance(payload, list) else [payload]


def _clean(values) -> list[float]:
    return [float(v) if v is not None else 0.0 for v in values]


def normalise_tide(heights: list[float | None]) -> list[float] | None:
    vals = [h for h in heights if h is not None]
    if len(vals) < len(heights) * 0.8 or not vals:
        return None
    lo, hi = min(vals), max(vals)
    if hi - lo < 0.05:
        return None
    filled, last = [], vals[0]
    for h in heights:
        last = h if h is not None else last
        filled.append((last - lo) / (hi - lo))
    return [round(x, 3) for x in filled]


def estimated_tide(n: int, high_at_index: float) -> list[float]:
    """Idealised semi-diurnal tide (two highs a day). Pattern only, not real tide times."""
    return [round(0.5 + 0.5 * math.cos(2 * math.pi * (i - high_at_index) / M2_PERIOD_H), 3) for i in range(n)]


def _ward_seed(ward_id: str) -> float:
    """Stable pseudo-random number 0..1 per ward (same every run)."""
    return int(hashlib.md5(ward_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


# ------------------------------------------------------------------- live ----
def _fetch_tide(point: dict, times: list[str]) -> tuple[list[float], str]:
    try:
        marine = _get_json(MARINE_URL, {
            "latitude": point["lat"], "longitude": point["lon"],
            "hourly": "sea_level_height_msl", "past_days": 1, "forecast_days": FORECAST_DAYS,
            "timezone": "Asia/Kolkata",
        })
        if marine["hourly"]["time"] == times:
            tide = normalise_tide(marine["hourly"]["sea_level_height_msl"])
            if tide is not None:
                return tide, "Open-Meteo Marine API (sea level incl. tides)"
    except Exception:  # noqa: BLE001 - tide is optional, fall back below
        pass
    return estimated_tide(len(times), 24), "Estimated tide pattern (marine data unavailable)"


def fetch_live(cities: list[dict]) -> dict[str, dict]:
    """Live datasets for all cities, keyed by city id."""
    points = [(c["id"], w) for c in cities for w in c["wards"]]
    locations = _as_list(_get_json(FORECAST_URL, {
        "latitude": ",".join(str(w["lat"]) for _, w in points),
        "longitude": ",".join(str(w["lon"]) for _, w in points),
        "hourly": "precipitation",
        "past_days": 1,
        "forecast_days": FORECAST_DAYS,
        "timezone": "Asia/Kolkata",
    }))
    if len(locations) != len(points):
        raise ValueError("Open-Meteo returned an unexpected number of locations")
    times = locations[0]["hourly"]["time"]
    if hour_str(now_ist()) not in times:
        raise ValueError("Open-Meteo data does not cover the current hour")

    rain: dict[str, dict] = {c["id"]: {} for c in cities}
    for (city_id, w), loc in zip(points, locations):
        rain[city_id][w["id"]] = _clean(loc["hourly"]["precipitation"])

    tides: dict[tuple, tuple[list[float], str]] = {}     # cities on the same coast share one request
    fetched_at = now_ist().isoformat(timespec="minutes")
    out = {}
    for c in cities:
        point = c.get("tide_point")
        if point is None:
            tide, tide_source = [0.0] * len(times), INLAND_TIDE_SOURCE
        else:
            key = (point["lat"], point["lon"])
            if key not in tides:
                tides[key] = _fetch_tide(point, times)
            tide, tide_source = tides[key]
        out[c["id"]] = {
            "mode": "live",
            "status": "live",
            "source": "Open-Meteo Forecast API (hourly precipitation)",
            "times": times,
            "now_index": times.index(hour_str(now_ist())),
            "rain": rain[c["id"]],
            "tide_level": tide,
            "tide_source": tide_source,
            "fetched_at": fetched_at,
            "warning": None,
        }
    return out


def get_live(city_id: str, cities: list[dict]) -> dict:
    """Live data for a built-in city; all of them are fetched together."""
    return _serve_live(city_id, cities, _live, _live_lock)


def get_live_place(city: dict) -> dict:
    """Live data for one searched place."""
    with _locks_guard:
        entry = _place_live.pop(city["id"], None) or {"cities": None, "fetched": 0.0, "failed": 0.0, "error": "", "lock": threading.Lock()}
        _place_live[city["id"]] = entry                  # most recently used last
        while len(_place_live) > CACHE_MAX:
            _place_live.pop(next(iter(_place_live)))
    return _serve_live(city["id"], [city], entry, entry["lock"])


def _serve_live(city_id: str, cities: list[dict], store: dict, lock: threading.Lock) -> dict:
    """Fresh data if possible, else the last good forecast marked stale, else LiveDataUnavailable."""
    with lock:                                           # parallel requests fetch only once
        now = time.time()
        if now - store["fetched"] >= LIVE_TTL_S and now - store["failed"] >= RETRY_AFTER_S:
            try:
                store.update(cities=fetch_live(cities), fetched=time.time(), failed=0.0, error="")
            except Exception as exc:  # noqa: BLE001 - any failure means: use what we have
                store.update(failed=time.time(), error=type(exc).__name__)
        saved, failed = store["cities"], bool(store["failed"])

    current = hour_str(now_ist())
    if not saved or current not in saved[city_id]["times"]:
        raise LiveDataUnavailable("Live weather data is not available right now.")
    data = dict(saved[city_id], now_index=saved[city_id]["times"].index(current))
    if failed:
        data["status"] = "stale"
    return data


# ------------------------------------------------------------------- demo ----
def make_demo(wards: list[dict], tidal: bool = True) -> dict:
    start = now_ist().replace(minute=0, second=0, microsecond=0) - timedelta(hours=24)
    times = [hour_str(start + timedelta(hours=h)) for h in range(48)]
    now_index = 24
    peak = now_index + 2
    rain = {}
    for w in wards:
        s = _ward_seed(w["id"])
        peak_mmhr = 8 + 42 * s                     # 8..50 mm/hr cloudburst
        shift = (s - 0.5) * 2                      # peak arrives +-1 h per ward
        series = []
        for i in range(48):
            burst = peak_mmhr * math.exp(-((i - peak - shift) ** 2) / (2 * 2.2 ** 2))
            drizzle = 3 * math.exp(-((i - peak) ** 2) / (2 * 8 ** 2))
            series.append(round(burst + drizzle, 1))
        rain[w["id"]] = series
    return {
        "mode": "demo",
        "status": "demo",
        "source": "Simulated monsoon cloudburst (demo data, not real)",
        "times": times,
        "now_index": now_index,
        "rain": rain,
        "tide_level": estimated_tide(48, peak + 1) if tidal else [0.0] * 48,
        "tide_source": "Estimated tide pattern (high tide timed with the storm)" if tidal else INLAND_TIDE_SOURCE,
        "fetched_at": now_ist().isoformat(timespec="minutes"),
        "warning": None,
    }


# ----------------------------------------------------------------- replay ----
def fetch_replay(wards: list[dict], day: date, tidal: bool = True) -> dict:
    latest = now_ist().date() - timedelta(days=6)
    if day > latest:
        raise ValueError(f"Replay needs a date on or before {latest.isoformat()} (archive has a few days' delay).")
    params = {
        "latitude": ",".join(str(w["lat"]) for w in wards),
        "longitude": ",".join(str(w["lon"]) for w in wards),
        "hourly": "precipitation",
        "start_date": day.isoformat(),
        "end_date": (day + timedelta(days=1)).isoformat(),
        "timezone": "Asia/Kolkata",
    }
    locations = _as_list(_get_json(ARCHIVE_URL, params))
    times = locations[0]["hourly"]["time"]
    rain = {w["id"]: _clean(loc["hourly"]["precipitation"]) for w, loc in zip(wards, locations)}
    return {
        "mode": "replay",
        "status": "replay",
        "source": f"Open-Meteo Historical Weather API (ERA5) for {day.isoformat()}",
        "times": times,
        "now_index": 0,
        "rain": rain,
        "tide_level": estimated_tide(len(times), 6) if tidal else [0.0] * len(times),
        "tide_source": "Estimated tide pattern (historical tide not fetched)" if tidal else INLAND_TIDE_SOURCE,
        "fetched_at": now_ist().isoformat(timespec="minutes"),
        "warning": "ERA5 is coarse (~25 km) and smooths short bursts: real gauge intensities were higher.",
    }


# -------------------------------------------------------------- dispatcher ---
def get_dataset(mode: str, city: dict, replay_date: str | None = None, cities: list[dict] | None = None) -> dict:
    """Rain and tide for one city. `cities` is the full list, fetched together in live mode."""
    if mode == "live" and city.get("place"):
        return get_live_place(city)
    if mode == "live":
        return get_live(city["id"], cities or [city])
    with _locks_guard:
        lock = _locks.setdefault("place" if city.get("place") else city["id"], threading.Lock())
    with lock:
        return _get_dataset(mode, city, replay_date)


def _remember(key: tuple, data: dict) -> None:
    """Keep demo/replay data, dropping the oldest so a long-running server never fills up."""
    with _locks_guard:
        _cache[key] = data
        while len(_cache) > CACHE_MAX:
            _cache.pop(next(iter(_cache)))


def _get_dataset(mode: str, city: dict, replay_date: str | None) -> dict:
    wards, tide_point = city["wards"], city.get("tide_point")
    tidal = tide_point is not None

    if mode == "demo":
        key = ("demo", city["id"], hour_str(now_ist()))
        if key not in _cache:
            _remember(key, make_demo(wards, tidal))
        return _cache[key]

    day = date.fromisoformat(replay_date or "2005-07-26")
    key = ("replay", city["id"], day.isoformat())
    if key not in _cache:
        _remember(key, fetch_replay(wards, day, tidal))
    return _cache[key]
