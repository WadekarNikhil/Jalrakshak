"""
City search: any town in Maharashtra that is not one of the built-in cities.

Two sources: data/places.json (major towns, with Marathi and old names; always works) and the
free Open-Meteo Geocoding API (smaller towns and villages, no API key).

A searched place is identified only by its coordinates, "at:17.69,74.00", so any server can
answer for it without having seen the search. We have no ward data for these places, so each is
ONE city-wide area of 1 km2 with typical urban values: flows are "per km2", and the load ratio
does not depend on area at all.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from . import data_sources

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
STATE = "Maharashtra"
BOUNDS = (15.6, 22.1, 72.6, 80.9)        # lat min/max, lon min/max of Maharashtra
MAX_RESULTS = 8
ASSUMED = {"runoff_c": 0.75, "design_mmhr": 25}

with open(Path(__file__).parent / "data" / "places.json", encoding="utf-8") as _f:
    PLACES = json.load(_f)


class SearchUnavailable(Exception):
    """The online search failed and the built-in list had no match."""


def plain(text: str) -> str:
    """Lower case without Latin accents (Sātāra -> satara). Marathi vowel signs are kept."""
    out = "".join(ch for ch in unicodedata.normalize("NFD", text) if not "̀" <= ch <= "ͯ")
    return unicodedata.normalize("NFC", out).lower().strip()


def place_id(lat: float, lon: float) -> str:
    return f"at:{lat:.2f},{lon:.2f}"


def place_city(city_id: str) -> dict:
    """A city dict, like the ones in data/*.json, for an id such as 'at:17.69,74.00'."""
    m = re.fullmatch(r"at:(\d{2}\.\d{2}),(\d{2}\.\d{2})", city_id)
    if not m:
        raise ValueError(f"Unknown city '{city_id}'.")
    lat, lon = float(m[1]), float(m[2])
    if not (BOUNDS[0] <= lat <= BOUNDS[1] and BOUNDS[2] <= lon <= BOUNDS[3]):
        raise ValueError("Only places in Maharashtra are supported.")
    ward = {"id": "CITY", "name": "City-wide", "zone": "", "lat": lat, "lon": lon, "area_km2": 1,
            "low_lying": False, "coastal": False, "hotspots": [], "per_km2": True, **ASSUMED}
    return {"id": city_id, "city": "", "city_mr": "", "place": True, "assumed": True,
            "tidal": False, "tide_point": None, "wards": [ward]}


def _geocode(query: str) -> list[dict]:
    found = data_sources._get_json(GEOCODE_URL, {
        "name": query, "count": 100, "countryCode": "IN", "language": "en", "format": "json"})
    return [r for r in found.get("results") or []
            if r.get("admin1") == STATE and str(r.get("feature_code", "")).startswith("PPL")]


def search(query: str, cities: list[dict]) -> list[dict]:
    """Best matches first: built-in cities, then major towns, then the online search."""
    q = plain(query)
    if len(q) < 2:
        return []

    def rank(names: list[str]) -> int | None:
        """0 = a name starts with the query, 1 = a later word does, None = no match."""
        best = None
        for n in map(plain, names):
            if n.startswith(q):
                return 0
            if any(w.startswith(q) for w in re.split(r"[\s()-]+", n)):
                best = 1
        return best

    hits = []
    for c in cities:
        r = rank([c["city"], c["city_mr"]])
        if r is not None:
            hits.append((r, {"id": c["id"], "name": c["city"], "name_mr": c["city_mr"], "district": "", "detailed": True}))
    for p in PLACES:
        r = rank([p["name"], p["name_mr"], *p["aliases"]])
        if r is not None:
            hits.append((r, {"id": place_id(p["lat"], p["lon"]), "name": p["name"], "name_mr": p["name_mr"],
                             "district": p["district"], "detailed": False}))
    hits.sort(key=lambda h: h[0])            # stable: built-in cities stay ahead of towns
    out = [h[1] for h in hits]

    # The online search only understands Latin letters and needs at least 3 of them
    if len(q) >= 3 and q.isascii() and len(out) < MAX_RESULTS:
        try:
            online = _geocode(query.strip())
        except Exception as exc:  # noqa: BLE001 - the built-in list still works
            if not out:
                raise SearchUnavailable("City search is not available right now. Please try again.") from exc
            online = []
        known = [(p["lat"], p["lon"]) for p in PLACES]
        known += [(sum(w["lat"] for w in c["wards"]) / len(c["wards"]), sum(w["lon"] for w in c["wards"]) / len(c["wards"])) for c in cities]
        shown = {r["id"] for r in out}
        for r in sorted(online, key=lambda r: -(r.get("population") or 0)):
            lat, lon = r["latitude"], r["longitude"]
            pid = place_id(lat, lon)
            name = "".join(ch for ch in unicodedata.normalize("NFD", r["name"]) if not unicodedata.combining(ch))
            # skip towns already listed above under their usual name
            duplicate = out and any(abs(lat - a) < 0.06 and abs(lon - b) < 0.06 for a, b in known)
            if pid in shown or duplicate:
                continue
            try:
                place_city(pid)
            except ValueError:
                continue
            shown.add(pid)
            district = "".join(ch for ch in unicodedata.normalize("NFD", r.get("admin2") or "") if not unicodedata.combining(ch))
            out.append({"id": pid, "name": name, "name_mr": name, "detailed": False,
                        "district": re.sub(r"\s+district$", "", district, flags=re.I)})
    return out[:MAX_RESULTS]
