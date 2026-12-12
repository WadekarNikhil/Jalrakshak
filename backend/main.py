"""
JALRAKSHAK web server.

Run from the project folder:
    uvicorn backend.main:app --reload
Then open http://127.0.0.1:8000
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.staticfiles import StaticFiles

from . import service, usage
from .data_sources import LiveDataUnavailable
from .places import SearchUnavailable

app = FastAPI(title="JALRAKSHAK API", description="Urban flood & drainage risk for cities in Maharashtra", version="1.1")

PUBLIC_DIR = Path(__file__).resolve().parent.parent / "public"
CITY_PARAM = Query(service.DEFAULT_CITY, max_length=40,
                   description="City id from /api/cities or /api/search, e.g. pune or at:17.69,74.00")


def _cdn(response: Response, mode: str) -> None:
    """
    Let Vercel's CDN share answers between visitors, and keep serving the last good answer
    for up to 6 hours if this backend fails (stale-if-error). Browsers always re-check, and
    the page marks anything older than an hour as stale. Ignored when running locally.
    """
    fresh = 24 * 3600 if mode == "replay" else 300
    response.headers["Cache-Control"] = "public, max-age=0, must-revalidate"
    response.headers["Vercel-CDN-Cache-Control"] = (
        f"max-age={fresh}, stale-while-revalidate=600, stale-if-error=21600")


def _run(fn, *args):
    try:
        return fn(*args)
    except (LiveDataUnavailable, SearchUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "60"}) from exc
    except ValueError as exc:          # bad date, unknown option
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:            # unknown ward id
        raise HTTPException(status_code=404, detail=f"Unknown ward {exc}") from exc
    except Exception as exc:           # noqa: BLE001 - network problems for replay
        raise HTTPException(status_code=502, detail=f"Data source error: {type(exc).__name__}: {exc}") from exc


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/usage")
def api_usage(response: Response):
    """Open-Meteo calls used and left today, as counted by this server."""
    response.headers["Cache-Control"] = "no-store"
    return usage.today()


@app.get("/api/wards")
def wards(city: str = CITY_PARAM):
    """Static ward information (location, area, runoff coefficient, drain design)."""
    c = _run(service.get_city, city)
    return {"city": c["city"], "wards": c["wards"]}


@app.get("/api/cities")
def cities():
    """Cities that can be passed as `city` to the other endpoints."""
    return {"cities": service.list_cities()}


@app.get("/api/search")
def search(response: Response, q: str = Query(..., min_length=2, max_length=60, description="Town name, English or Marathi")):
    """Find any town in Maharashtra. Use the returned id as `city`."""
    results = _run(service.search_cities, q)
    response.headers["Cache-Control"] = "public, max-age=3600"
    response.headers["Vercel-CDN-Cache-Control"] = "max-age=86400, stale-if-error=604800"
    return {"results": results}


@app.get("/api/overview")
def overview(
    response: Response,
    mode: str = Query("live", pattern="^(live|demo|replay)$"),
    date: str | None = None,
    horizon: str = Query("3h", pattern="^(now|3h|24h)$"),
    blockage: float = Query(20, ge=0, le=90),
    green: float = Query(0, ge=0, le=100),
    tide: str = Query("auto", pattern="^(auto|high|low)$"),
    rain: float = Query(0, ge=0, le=300),
    offset: int = Query(0, ge=-72, le=72),
):
    """Worst risk level, counts and max rain for every city."""
    _cdn(response, mode)
    return _run(service.compute_overview, mode, date, horizon, blockage, green, tide, rain, offset)


@app.get("/api/risk")
def risk(
    response: Response,
    city: str = CITY_PARAM,
    mode: str = Query("live", pattern="^(live|demo|replay)$"),
    date: str | None = Query(None, description="YYYY-MM-DD, only for mode=replay"),
    horizon: str = Query("3h", pattern="^(now|3h|24h)$"),
    blockage: float = Query(20, ge=0, le=90, description="% of drain capacity lost to silt/garbage"),
    green: float = Query(0, ge=0, le=100, description="% of concrete converted to green surface"),
    tide: str = Query("auto", pattern="^(auto|high|low)$"),
    rain: float = Query(0, ge=0, le=300, description="Override rain intensity in mm/hr (0 = use data)"),
    offset: int = Query(0, ge=-72, le=72, description="Hours from now to look at (time slider)"),
):
    """Flood risk for every ward: runoff vs drain capacity, risk level and suggested actions."""
    _cdn(response, mode)
    return _run(service.compute_risk, mode, date, horizon, blockage, green, tide, rain, offset, None, city)


@app.get("/api/timeseries")
def timeseries(
    response: Response,
    city: str = CITY_PARAM,
    id: str = Query(..., description="Ward id, e.g. F/S"),
    mode: str = Query("live", pattern="^(live|demo|replay)$"),
    date: str | None = None,
    blockage: float = Query(20, ge=0, le=90),
    green: float = Query(0, ge=0, le=100),
    tide: str = Query("auto", pattern="^(auto|high|low)$"),
):
    """Hourly rain vs the ward's drain limit (which drops at high tide)."""
    _cdn(response, mode)
    return _run(service.compute_timeseries, id, mode, date, blockage, green, tide, None, city)


# Serve the website locally. On Vercel the CDN serves public/ by itself, so the page opens
# even if this backend is down, and the folder may not exist here. Must be mounted last.
if PUBLIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=PUBLIC_DIR, html=True), name="website")
