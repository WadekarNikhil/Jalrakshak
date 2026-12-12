"""
Counts Open-Meteo calls made today, for the "API calls left" flag.

Open-Meteo reports what each request cost (X-RateLimit-Cost: one call per location) but not how
much of the DAILY limit is left, so we add the costs up ourselves. The count therefore covers
this server only: not other servers, or other apps, that share its internet address.

It is kept in a small temp file so that restarting the server doesn't reset it. Days are counted
in UTC (they change at 05:30 IST); Open-Meteo doesn't document its own reset time.
"""

from __future__ import annotations

import json
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

DAILY_LIMIT = 10_000                     # free plan, https://open-meteo.com/en/pricing
FILE = Path(tempfile.gettempdir()) / "jalrakshak_api_usage.json"

_lock = threading.Lock()
_state: dict | None = None               # {"day": "2026-12-12", "used": 88.0, "blocked": False}


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _current() -> dict:
    """Today's counter. Call with the lock held."""
    global _state
    if _state is None:
        try:
            saved = json.loads(FILE.read_text())
            _state = {"day": str(saved["day"]), "used": float(saved["used"]), "blocked": bool(saved["blocked"])}
        except Exception:  # noqa: BLE001 - missing or damaged file: start from zero
            _state = {"day": "", "used": 0.0, "blocked": False}
    if _state["day"] != _today():
        _state = {"day": _today(), "used": 0.0, "blocked": False}
    return _state


def record(response, params: dict) -> None:
    """Add one Open-Meteo response to today's count. Must never break the request itself."""
    try:
        cost = float(response.headers["X-RateLimit-Cost"])
    except (KeyError, ValueError):
        cost = float(len(str(params.get("latitude", "")).split(",")))
    # Open-Meteo says so in words when the daily limit is really used up
    blocked = response.status_code == 429 and "daily" in response.text.lower()
    with _lock:
        state = _current()
        if response.status_code != 429:
            state["used"] += cost
            state["blocked"] = False
        elif blocked:
            state["blocked"] = True
        try:
            FILE.write_text(json.dumps(state))
        except OSError:
            pass                         # read-only disk: keep counting in memory


def today() -> dict:
    with _lock:
        state = dict(_current())
    used = round(state["used"])
    left = 0 if state["blocked"] else max(DAILY_LIMIT - used, 0)
    return {"limit": DAILY_LIMIT, "used": used, "left": left, "blocked": state["blocked"], "day": state["day"]}
