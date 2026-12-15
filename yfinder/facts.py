"""Facts read from a recommended dataset's own ArcGIS service when its card leaves them out: the cell size of an image
service, the first and last date, and the census unit of its records. Two to four small metadata requests per dataset
(no features, no files, no model), only for picks whose dates or detail the study asks for and the card does not give,
cached for a day, and given up after DEADLINE seconds so the answer never waits long. What cannot be read stays a check
for the reader. YFINDER_SERVICE_FACTS=0 turns it off (tests and the browser check do).
"""
from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import time

import requests

from . import fit, services, sources
from .config import USER_AGENT

DEADLINE = 6.0
MAX_BYTES = 1_500_000
ITEM = re.compile(r"^https://(?:www\.|hub\.)?arcgis\.com/home/item\.html\?id=([0-9a-f]{32})", re.I)
SERVICE = re.compile(r"^https://[^?#]+/(?:FeatureServer|MapServer|ImageServer)(?:/\d+)?$", re.I)
# census code columns, finest first: the column names the unit of each record
CODES = [("block", r"^(?:tabblock|blockce)\d*$"), ("block group", r"^(?:blkgrpce|blkgrp|block_?group)\d*$"), ("tract", r"^(?:tractce|tract_?fips|censustract)\d*$")]
GEOID = {5: "county", 11: "tract", 12: "block group", 15: "block"}
# date columns about the record's upkeep, not about what it describes
UPKEEP = re.compile(r"creat|edit|updat|modif|load|publish|valid|expir|import|export|review|entered|last_?|sync|retriev|process", re.I)


def enabled() -> bool:
    return os.environ.get("YFINDER_SERVICE_FACTS", "1") != "0"


def _json(url: str, params: dict | None = None) -> dict:
    """A small JSON answer from a public https host; {} for anything else. Redirects are not followed."""
    if not services.public_url(url):
        return {}
    try:
        with requests.get(url, params={"f": "json", **(params or {})}, headers={"User-Agent": USER_AGENT}, timeout=(3, 4),
                          stream=True, allow_redirects=False) as r:
            if r.status_code != 200:
                return {}
            raw, end = b"", time.monotonic() + DEADLINE
            for part in r.iter_content(65536):
                raw += part
                if len(raw) > MAX_BYTES or time.monotonic() > end:
                    return {}
        d = json.loads(raw)
        return d if isinstance(d, dict) and "error" not in d else {}
    except (requests.RequestException, ValueError):
        return {}


def service_url(meta: dict) -> str | None:
    """The card's ArcGIS service, from its fields or, for an ArcGIS item page, from the item."""
    own = meta.get("service") if isinstance(meta.get("service"), dict) else {}
    for u in (meta.get("service_url"), own.get("url"), meta.get("url")):
        u = re.sub(r"^http://", "https://", str(u or "").split("?")[0].rstrip("/"))
        if SERVICE.match(u):
            return u
    m = ITEM.match(str(meta.get("url") or ""))
    if not m:
        return None
    u = _json(f"https://www.arcgis.com/sharing/rest/content/items/{m[1]}").get("url")
    u = re.sub(r"^http://", "https://", str(u or "").split("?")[0].rstrip("/"))
    return u if SERVICE.match(u) else None


def _day(ms) -> str | None:
    try:
        d = (dt.datetime(1970, 1, 1) + dt.timedelta(milliseconds=float(ms))).date()
    except (TypeError, ValueError, OverflowError):
        return None
    return d.isoformat() if 1600 <= d.year and d <= dt.date.today() + dt.timedelta(days=366) else None


def _span(a, b) -> dict:
    a, b = _day(a), _day(b)
    return {"t0": a, "t1": b} if a and b and a <= b else {}


def _cell(d: dict) -> float | None:
    """Cell size in meters. pixelSizeX is in map units (degrees, feet), so it counts only for degrees."""
    v = d.get("meanPixelSize")
    sr = d.get("spatialReference") or (d.get("extent") or {}).get("spatialReference") or {}
    if not isinstance(v, (int, float)) and sr.get("wkid") == 4326 and isinstance(d.get("pixelSizeX"), (int, float)):
        v = d["pixelSizeX"] * 111_320
    return round(float(v), 2) if isinstance(v, (int, float)) and 0.01 <= v <= 200_000 else None


def read(url: str) -> dict:
    """{"res_m", "t0", "t1", "unit"} as far as the service states them; "dates_from" when the dates
    are the first and last value of a date column rather than the service's own time extent."""
    d, out = _json(url), {}
    if not d:
        return out
    if re.search(r"/ImageServer$", url, re.I):
        if _cell(d):
            out["res_m"] = _cell(d)
    elif not re.search(r"/\d+$", url):
        layers = [x for x in d.get("layers") or [] if isinstance(x, dict) and not x.get("subLayerIds")]
        if len(layers) != 1:  # several layers: which one the card means is not known
            return out
        url = f"{url}/{int(layers[0].get('id') or 0)}"
        d = _json(url)
    out.update(_span(*((d.get("timeInfo") or {}).get("timeExtent") or [None, None])[:2]))
    fields = [f for f in d.get("fields") or [] if isinstance(f, dict) and re.fullmatch(r"\w{1,64}", str(f.get("name") or ""))]
    names = [f["name"] for f in fields]
    if d.get("geometryType") == "esriGeometryPolygon":
        unit = next((u for u, p in CODES if any(re.match(p, n, re.I) for n in names)), None)
        geoid = next((n for n in names if re.fullmatch(r"geoid\d*", n, re.I)), None)
        if not unit and geoid:
            q = _json(url + "/query", {"where": "1=1", "outFields": geoid, "resultRecordCount": 1, "returnGeometry": "false"})
            row = next((x.get("attributes") or {} for x in q.get("features") or [] if isinstance(x, dict)), {})
            code = str(row.get(geoid) or "")
            unit = GEOID.get(len(code)) if code.isdigit() else None
        if unit:
            out["unit"] = unit
    if "t0" not in out:
        days = [f["name"] for f in fields if f.get("type") == "esriFieldTypeDate" and not UPKEEP.search(f["name"])]
        if len(days) == 1:
            stats = [{"statisticType": k, "onStatisticField": days[0], "outStatisticFieldName": n} for k, n in (("min", "d_a"), ("max", "d_b"))]
            q = _json(url + "/query", {"where": "1=1", "outStatistics": json.dumps(stats), "returnGeometry": "false"})
            row = next((x.get("attributes") or {} for x in q.get("features") or [] if isinstance(x, dict)), {})
            low = {str(k).lower(): v for k, v in row.items()}
            span = _span(low.get("d_a"), low.get("d_b"))
            if span:
                out.update(span, dates_from="date column")  # often the years covered, but not declared as such
    return out


def _one(meta: dict) -> dict:
    url = service_url(meta)
    return sources._cached("facts:" + url, 86400, lambda: read(url)) if url else {}


def fill(metas: list[dict], scope: dict | None) -> None:
    """Adds what the services state to the cards that leave it out (in place); "said" names the source."""
    if not enabled():
        return
    asked = fit.asked(scope)
    todo = []
    for m in metas:
        f = fit.assess(m, scope)
        if f["overall"] != "poor" and any(f[k]["label"] == "unknown" for k in ("time", "resolution") if k in asked):
            todo.append((m, f))
    if not todo:
        return
    pool = cf.ThreadPoolExecutor(min(8, len(todo)), thread_name_prefix="facts")
    jobs, end = [(m, f, pool.submit(_one, m)) for m, f in todo], time.monotonic() + DEADLINE
    for m, f, job in jobs:
        try:
            got = job.result(max(0.0, end - time.monotonic()))
        except Exception:  # late or unreadable: the card stays as it is
            continue
        said = dict(m.get("said") or {})
        if f["time"]["label"] == "unknown" and got.get("t0"):
            m.update(t0=got["t0"], t1=got["t1"])
            said.update(dict.fromkeys(("t0", "t1"), got.get("dates_from") or "map service"))
        if f["resolution"]["label"] == "unknown":
            for k in ("res_m", "unit"):
                if got.get(k) and not m.get(k):
                    m[k], said[k] = got[k], "map service"
        if said:
            m["said"] = said
    pool.shutdown(wait=False, cancel_futures=True)
