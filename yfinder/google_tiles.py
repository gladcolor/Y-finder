"""Google Maps basemaps through Google's Map Tiles API (2D tiles).

Google's tiles may be shown in another map library only through this API
(https://developers.google.com/maps/documentation/tile/2d-tiles-overview). It needs `GOOGLE_MAPS_KEY` in the server's
environment: a key from a Google Cloud project with billing, restricted to the Map Tiles API and to this site's
address, with a daily quota so the monthly free tiles are not exceeded. Without a key the Google buttons stay hidden.

The server opens one session per map type and caches it until shortly before it expires. The browser gets a tile
template and a viewport address; it asks the viewport address for the copyright text of the area in view and shows
it with Google's logo, as the API's policies require
(https://developers.google.com/maps/documentation/tile/policies).
"""
from __future__ import annotations

import os
import threading
import time

import requests

API = "https://tile.googleapis.com"
# roadmap: Google's street map; satellite: imagery with Google's roads and labels on top (what people call satellite view)
KINDS = {"roadmap": {"mapType": "roadmap"}, "satellite": {"mapType": "satellite", "layerTypes": ["layerRoadmap"]}}

_sessions: dict[str, dict] = {}
_lock = threading.Lock()


def key() -> str:
    return os.environ.get("GOOGLE_MAPS_KEY", "").strip()


def enabled() -> bool:
    return bool(key())


def session(kind: str) -> dict:
    """A session token for this map type, opened once and renewed an hour before it expires."""
    if kind not in KINDS:
        raise ValueError("Unknown Google map type")
    if not enabled():
        raise ValueError("Google basemaps are not set up on this server")
    with _lock:
        s = _sessions.get(kind)
        if s and s["expiry"] - time.time() > 3600:
            return s
        r = requests.post(f"{API}/v1/createSession", params={"key": key()}, timeout=15,
                          json=dict(KINDS[kind], language="en-US", region="US"))
        if r.status_code != 200:
            raise ValueError(f"Google refused the map session ({r.status_code})")
        d = r.json()
        try:
            expiry = int(d.get("expiry") or 0)
        except (TypeError, ValueError):
            expiry = 0
        s = {"session": str(d["session"]), "expiry": expiry or int(time.time()) + 86400,
             "tileSize": int(d.get("tileWidth") or 256)}
        _sessions[kind] = s
        return s


def tiles(kind: str) -> dict:
    """What the browser needs: the tile template and the viewport address for the copyright text."""
    s = session(kind)
    q = f"session={s['session']}&key={key()}"
    return {"kind": kind, "tiles": [f"{API}/v1/2dtiles/{{z}}/{{x}}/{{y}}?{q}"], "tileSize": s["tileSize"],
            "viewport": f"{API}/tile/v1/viewport?{q}", "expiry": s["expiry"]}
