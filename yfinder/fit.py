"""Deterministic scope-fit labels: does a dataset fit the study's extent, time and resolution?

This is the "scope -> data" check of tri-projection. The language model proposes
datasets; this module, not the model, decides the labels shown to users, using
catalog metadata. Dimension labels: good, partial, poor, unknown. The overall label adds
"likely": every dimension checked fits, but one the study asks for is not stated in the metadata.
"""
from __future__ import annotations

import calendar
import datetime as dt
import math
import re

from . import countries
from .geo import coverage_fraction, region_bbox, valid_bbox

ORDER = {"poor": 0, "partial": 1, "likely": 2, "good": 3}
DIMS = ("extent", "time", "resolution")

# Finest-to-coarsest reporting units. Checked longest phrase first.
_UNIT_PATTERNS = [
    (2, r"block[ -]?groups?|\bbg\b"),
    (1, r"\bblocks?\b"),
    (3, r"tracts?|zcta|zip"),
    (4, r"towns?|places?|city|cities|municipal|county subdivisions?|school districts?|neighborhoods?"),
    (5, r"county|counties"),
    (6, r"\bstates?\b"),
    (7, r"countr(y|ies)|nation"),
    (0, r"address|parcel|property|properties|building|point|sensor|monitor|photo|panorama|feature|household|individual|person|poi|station|plot|site"),
]
UNIT_NAMES = {0: "address or point", 1: "block", 2: "block group", 3: "tract", 4: "town or place",
              5: "county", 6: "state", 7: "country"}
MONTHS = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


def unit_rank(text: str | None) -> int | None:
    """Finest reporting unit named in the text, as a rank (0 = point/parcel, 7 = country)."""
    if not text:
        return None
    t = text.lower()
    found = []
    for rank, pat in _UNIT_PATTERNS:
        if re.search(pat, t):
            found.append(rank)
            t = re.sub(pat, " ", t)
    return min(found) if found else None


def _period(s) -> tuple[int, int, str] | None:
    """(first day, last day, precision) of a stated date, as ordinal days. A year-only value covers the whole year,
    a month the whole month, a date that day."""
    if s is None or s == "" or isinstance(s, bool):
        return None
    if isinstance(s, (int, float)):
        if not math.isfinite(s) or not 1 <= int(s) <= 9999:
            return None
        y = int(s)
        return dt.date(y, 1, 1).toordinal(), dt.date(y, 12, 31).toordinal(), "year"
    m = re.match(r"^\s*(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", str(s))
    if not m or int(m.group(1)) < 1:
        return None
    y = int(m.group(1))
    mo = int(m.group(2)) if m.group(2) else 0
    if not 1 <= mo <= 12:
        return dt.date(y, 1, 1).toordinal(), dt.date(y, 12, 31).toordinal(), "year"
    last = calendar.monthrange(y, mo)[1]
    if not m.group(3):
        return dt.date(y, mo, 1).toordinal(), dt.date(y, mo, last).toordinal(), "month"
    day = dt.date(y, mo, min(max(int(m.group(3)), 1), last)).toordinal()
    return day, day, "day"


def _fmt_period(a: int, b: int) -> str:
    """Plain words for the days a..b: whole years as years, whole months as months, else dates."""
    da, db = dt.date.fromordinal(a), dt.date.fromordinal(b)
    if (da.month, da.day) == (1, 1) and (db.month, db.day) == (12, 31):
        return f"{da.year}" if da.year == db.year else f"{da.year} to {db.year}"
    if da.day == 1 and db.day == calendar.monthrange(db.year, db.month)[1]:
        if (da.year, da.month) == (db.year, db.month):
            return f"{MONTHS[da.month]} {da.year}"
        if da.year == db.year:
            return f"{MONTHS[da.month]} to {MONTHS[db.month]} {db.year}"
        return f"{MONTHS[da.month]} {da.year} to {MONTHS[db.month]} {db.year}"
    if a == b:
        return f"{da.day} {MONTHS[da.month]} {da.year}"
    if (da.year, da.month) == (db.year, db.month):
        return f"{da.day} to {db.day} {MONTHS[db.month]} {db.year}"
    if da.year == db.year:
        return f"{da.day} {MONTHS[da.month]} to {db.day} {MONTHS[db.month]} {db.year}"
    return f"{da.day} {MONTHS[da.month]} {da.year} to {db.day} {MONTHS[db.month]} {db.year}"


def _fmt_point(p: tuple[int, int, str], end: bool) -> str:
    """'in 2015', 'in January 2023' or 'on 31 January 2023': a stated start or end at its own precision."""
    d = dt.date.fromordinal(p[1] if end else p[0])
    if p[2] == "year":
        return f"in {d.year}"
    if p[2] == "month":
        return f"in {MONTHS[d.month]} {d.year}"
    return f"on {d.day} {MONTHS[d.month]} {d.year}"


def _fmt_res(m: float) -> str:
    if m >= 1000:
        km = m / 1000
        return f"{km:.0f} km" if km >= 10 else f"{km:.1f} km".replace(".0 km", " km")
    if m >= 1:
        return f"{m:.0f} m"
    return f"{m * 100:.0f} cm"


def _from_model(meta: dict, keys: tuple[str, ...], what: str, out: dict) -> dict:
    """Say so when the values behind a label came from the AI model or a web page, not catalog metadata."""
    src = meta.get("from_model")
    if out["label"] == "unknown" or not isinstance(src, dict):
        return out
    hit = {src.get(k) for k in keys} & {"web", "model"}
    if not hit:
        return out
    where = "a web page" if "web" in hit else "the AI model"
    return dict(out, reason=f"{out['reason']} ({what} from {where}, not catalog metadata)")


def dataset_bbox(meta: dict) -> list[float] | None:
    b = meta.get("bbox")
    if b and valid_bbox(b):
        return [float(x) for x in b]
    return region_bbox(meta.get("region") or meta.get("coverage"))


def check_extent(meta: dict, scope: dict) -> dict:
    sb = scope.get("bbox")
    if not sb or not valid_bbox(sb):
        return {"label": "unknown", "reason": "No study area set yet"}
    db = dataset_bbox(meta)
    if not db:
        return {"label": "unknown", "reason": "Coverage not listed"}
    f = coverage_fraction(db, sb)
    where = meta.get("region") or "its area"
    if f >= 0.97:
        out = {"label": "good", "reason": "Covers your study area"}
    elif f > 0.02:
        out = {"label": "partial", "reason": f"Covers about {f * 100:.0f}% of your study area"}
    else:
        return _from_model(meta, ("bbox", "region"), "area", {"label": "poor", "reason": f"Does not cover your study area (data: {where})"})
    # A country or US card is checked against the study area's country too: the US rectangle holds Toronto.
    land = countries.region_countries(meta.get("region") or meta.get("coverage"))
    verdict = countries.study_verdict(sb, land[1]) if land else None
    if verdict and verdict[0] == "poor":
        out = {"label": "poor", "reason": f"Covers {land[0]} only; your study area is in {verdict[1]}"}
    elif verdict:
        out = {"label": "partial", "reason": f"Covers {land[0]} only; part of your study area is in or near {verdict[1]}"}
    return _from_model(meta, ("bbox", "region"), "area", out)


def check_time(meta: dict, scope: dict) -> dict:
    a, b = _period(scope.get("time_start")), _period(scope.get("time_end"))
    if a is None and b is None:
        return {"label": "unknown", "reason": "No time window set yet"}
    s0, s1 = (a or b)[0], (b or a)[1]
    if s1 < s0:
        s0, s1 = min((a or b)[0], (b or a)[0]), max((a or b)[1], (b or a)[1])
    # Harvested cards may carry exact dates (date_start/date_end) next to their years (t0/t1); prefer them.
    p0 = _period(meta.get("date_start")) or _period(meta.get("t0"))
    p1 = _period(meta.get("date_end")) or _period(meta.get("t1"))
    if p0 is None and p1 is None:
        return {"label": "unknown", "reason": f"Dates not listed ({meta.get('time') or 'check the source'})"}
    today = dt.date.today().toordinal()
    ongoing = p1 is None
    d0 = p0[0] if p0 else 0
    # An ongoing record (no end date) keeps adding data, so it can serve a window in the near future.
    d1 = p1[1] if not ongoing else max(today, s1 if s1 <= today + 3 * 366 else today)
    span = s1 - s0 + 1
    ov = max(0, min(s1, d1) - max(s0, d0) + 1)  # whole days both cover
    win = _fmt_period(s0, s1)
    if ov / span >= 0.95:
        if ongoing and s1 > today:
            out = {"label": "good", "reason": f"Ongoing record; {win} data arrive as they are collected"}
        else:
            out = {"label": "good", "reason": f"Covers {win}"}
    elif ov > 0:
        out = {"label": "partial", "reason": f"Covers {_fmt_period(max(s0, d0), min(s1, d1))} of your {win} window"}
    elif d1 < s0 and ongoing:
        out = {"label": "poor", "reason": f"Ongoing record, but your {win} window is more than three years ahead"}
    elif d1 < s0:
        out = {"label": "poor", "reason": f"Ends {_fmt_point(p1, True)}, before your {win} window"}
    else:
        out = {"label": "poor", "reason": f"Starts {_fmt_point(p0, False)}, after your {win} window"}
    return _from_model(meta, ("t0", "t1"), "dates", out)


def check_resolution(meta: dict, scope: dict) -> dict:
    need = scope.get("spatial_resolution_m")
    have = meta.get("res_m")
    s_unit = unit_rank(scope.get("unit_of_analysis"))
    d_unit = unit_rank(meta.get("unit"))
    if need and have:
        need, have = float(need), float(have)
        r = have / need
        if r <= 1.0:
            out = {"label": "good", "reason": f"{_fmt_res(have)} detail meets your {_fmt_res(need)} need"}
        elif r <= 4.0:
            out = {"label": "partial", "reason": f"{_fmt_res(have)} cells are coarser than the {_fmt_res(need)} you need"}
        else:
            out = {"label": "poor", "reason": f"{_fmt_res(have)} cells are too coarse for {_fmt_res(need)} features"}
        return _from_model(meta, ("res_m",), "detail", out)
    if s_unit is not None and d_unit is not None:
        diff = d_unit - s_unit
        if diff <= 0:
            finer = "" if diff == 0 else f", finer than your {UNIT_NAMES[s_unit]} unit"
            return {"label": "good", "reason": f"Reported by {UNIT_NAMES[d_unit]}{finer}"}
        if diff == 1:
            return {"label": "partial", "reason": f"Reported by {UNIT_NAMES[d_unit]}, one level coarser than {UNIT_NAMES[s_unit]}"}
        return {"label": "poor", "reason": f"Only by {UNIT_NAMES[d_unit]}; too coarse for {UNIT_NAMES[s_unit]} analysis"}
    if need and d_unit is not None and d_unit == 0:
        return {"label": "unknown", "reason": "Point or site records: their spacing, not a cell size, sets the detail"}
    if have and not need:
        return {"label": "unknown", "reason": f"{_fmt_res(have)} data; set a needed resolution to compare"}
    if meta.get("data_type") == "table":
        return {"label": "unknown", "reason": "A table without spatial detail; join it by its place column if it has one"}
    return {"label": "unknown", "reason": "Resolution not listed"}


def check_access(meta: dict) -> dict:
    c = (meta.get("access_class") or "").lower()
    text = meta.get("access") or ""
    if c == "open":
        return {"label": "open", "reason": text or "Open"}
    if c == "yale":
        return {"label": "yale", "reason": text or "Yale access"}
    if c == "paid":
        return {"label": "paid", "reason": text or "Paid license"}
    if c == "request":
        return {"label": "request", "reason": text or "Registration or request needed"}
    return {"label": "unknown", "reason": text or "Check access terms"}


def asked(scope: dict | None) -> list[str]:
    """The dimensions the study asks for: a study area, a time window, a unit of analysis or a needed resolution."""
    scope = scope or {}
    out = []
    if scope.get("bbox") and valid_bbox(scope["bbox"]):
        out.append("extent")
    if _period(scope.get("time_start")) or _period(scope.get("time_end")):
        out.append("time")
    if scope.get("spatial_resolution_m") or str(scope.get("unit_of_analysis") or "").strip():
        out.append("resolution")
    return out


def likely_reason(open_dims: list[str], meta: dict | None = None, scope: dict | None = None) -> str:
    """'Likely fit: time period not stated in the metadata' for the asked-for dimensions left unknown."""
    meta, scope = meta or {}, scope or {}
    stated, compare = [], []
    for k in open_dims:
        if k == "resolution" and (meta.get("res_m") or meta.get("unit")):
            compare.append("detail not comparable with your " + ("needed resolution" if scope.get("spatial_resolution_m") else "unit of analysis"))
        else:
            stated.append({"extent": "area covered", "time": "time period", "resolution": "spatial detail"}[k])
    bits = []
    if stated:
        bits.append((" and ".join(stated) if len(stated) <= 2 else ", ".join(stated[:-1]) + " and " + stated[-1])
                    + " not stated in the metadata")
    return "Likely fit: " + "; ".join(bits + compare)


def overall(parts: dict, scope: dict | None, meta: dict | None = None) -> tuple[str, str]:
    """The overall label and, for 'likely', its reason. The worst known dimension decides; a dimension the study
    asks for that the metadata leave unknown keeps a fit from being called confirmed."""
    known = [parts[k]["label"] for k in DIMS if parts.get(k, {}).get("label") in ORDER]
    label = min(known, key=ORDER.get) if known else "unknown"
    if label != "good":
        return label, ""
    open_dims = [k for k in asked(scope) if (parts.get(k) or {}).get("label") == "unknown"]
    return ("likely", likely_reason(open_dims, meta, scope)) if open_dims else ("good", "")


def assess(meta: dict, scope: dict | None) -> dict:
    scope = scope or {}
    parts = {
        "extent": check_extent(meta, scope),
        "time": check_time(meta, scope),
        "resolution": check_resolution(meta, scope),
    }
    label, reason = overall(parts, scope, meta)
    parts["access"] = check_access(meta)
    parts["overall"] = label
    if reason:
        parts["overall_reason"] = reason
    return parts


def short(fit: dict) -> str:
    """One-line summary for model context, e.g. 'partial (extent good; time partial: ...)'."""
    bits = []
    for k in ("extent", "time", "resolution"):
        p = fit[k]
        if p["label"] != "good":
            bits.append(f"{k} {p['label']}: {p['reason']}")
    return fit["overall"] + (" (" + "; ".join(bits) + ")" if bits else "")
