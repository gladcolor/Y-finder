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

from . import clues, countries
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
    """Say so when the values behind a label came from the title, the description, the dataset's map service, the AI
    model or a web page, not catalog metadata. A title can name a release or an edition and a description another
    layer, and a date column may hold something else, so on their own they never make a dataset a poor fit."""
    said = {(meta.get("said") or {}).get(k) for k in keys} - {None}
    if said and out["label"] != "unknown":
        where = next((o for o in clues.ORIGINS if o in said), "description")
        label = "partial" if out["label"] == "poor" and where != "map service" else out["label"]
        return {"label": label, "reason": f"{out['reason']} ({what} from its {where})"}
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


def _by_country(meta: dict, sb) -> dict:
    """A card with a country but no extent (most HDX cards): the country is compared with the study area's."""
    region = meta.get("region") or meta.get("coverage")
    land = countries.region_countries(region)
    if not land:
        return {"label": "unknown", "reason": "Coverage not listed"}
    verdict = countries.study_verdict(sb, land[1])
    if verdict and verdict[0] == "poor":
        return _from_model(meta, ("region",), "area", {"label": "poor", "reason": f"Covers {land[0]} only; your study area is in {verdict[1]}"})
    title = clues.words(meta.get("title"))
    rest = re.sub(re.escape(land[0]), " ", title, flags=re.I)
    # "Kenya - Subnational Population Statistics" is national; "camps in Cox's Bazar" is one place in the country
    if not verdict and rest != title and not re.search(r"\b(?:in|of|for|near|around) (?:the )?[A-Z]", rest):
        return _from_model(meta, ("region",), "area", {"label": "good", "reason": f"A dataset for {land[0]}, where your study area is"})
    return {"label": "unknown", "reason": f"Data from {land[0]}; its exact area is not listed",
            "check": f"Check the area: the data are from {land[0]}, but the metadata do not say which part."}


def check_extent(meta: dict, scope: dict) -> dict:
    sb = scope.get("bbox")
    if not sb or not valid_bbox(sb):
        return {"label": "unknown", "reason": "No study area set yet"}
    db = dataset_bbox(meta)
    if not db:
        return _by_country(meta, sb)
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


_CURRENT = re.compile(r"(?:current|daily|monthly|ongoing|updated (?:yearly|daily|weekly|monthly|periodically|irregularly))\b", re.I)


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
    today = dt.date.today().toordinal()
    if p0 is None and p1 is None:
        # Our own cards say "Current" or "Daily" for maps that are kept up to date and show one state: the latest.
        if str(meta.get("id") or meta.get("ref") or "").startswith("cur:") and _CURRENT.match(str(meta.get("time") or "")):
            if s1 >= today - 3 * 366:
                return {"label": "good", "reason": "A current version, kept up to date"}
            return {"label": "unknown", "reason": f"The current version only; your window is {_fmt_period(s0, s1)}",
                    "check": f"Check the dates: this is the current version; confirm it still describes {_fmt_period(s0, s1)}, or ask for an older one."}
        return {"label": "unknown", "reason": f"Dates not listed ({meta.get('time') or 'check the source'})"}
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
            return _from_model(meta, ("unit",), "unit", {"label": "good", "reason": f"Reported by {UNIT_NAMES[d_unit]}{finer}"})
        if clues.BOUNDARY.search(clues.words(meta.get("title"))) and (meta.get("said") or {}).get("unit"):
            pass  # a boundary map lies over the finer units; it does not report by its own
        elif diff == 1:
            return _from_model(meta, ("unit",), "unit", {"label": "partial", "reason": f"Reported by {UNIT_NAMES[d_unit]}, one level coarser than {UNIT_NAMES[s_unit]}"})
        else:
            return _from_model(meta, ("unit",), "unit", {"label": "poor", "reason": f"Only by {UNIT_NAMES[d_unit]}; too coarse for {UNIT_NAMES[s_unit]} analysis"})
    if not need and not have and (s_unit is None or d_unit is None) and (same := clues.same_unit(meta.get("unit"), scope.get("unit_of_analysis"))):
        return {"label": "good", "reason": f"One record per {same}, as in your study"}
    if not need and not have and (named := clues.names_unit(meta.get("title"), scope.get("unit_of_analysis"))):
        return {"label": "good", "reason": f"Maps your unit, {named} (from its title)"}
    if need and d_unit is not None and d_unit == 0:
        return {"label": "unknown", "reason": "Point or site records: their spacing, not a cell size, sets the detail"}
    if have and not need:
        size = clues.width(scope.get("unit_of_analysis"))
        if size and float(have) <= size[1]:
            return _from_model(meta, ("res_m",), "cell size", {"label": "good", "reason": f"{_fmt_res(float(have))} cells, finer than {size[0]}"})
        if size and size[2] and float(have) >= size[2]:
            return _from_model(meta, ("res_m",), "cell size", {"label": "partial", "reason": f"{_fmt_res(float(have))} cells are larger than most study units of your kind ({size[0]})"})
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


# ---------------------------------------------------------------- "Fits, needs a check": what to check, and how
# What a card is made of, from its type or format ("Feature Service", "GeoTIFF", "Polygon data", "Table (...)").
_VECTOR = re.compile(r"vector|feature|shapefile|\bshp\b|geojson|geopackage|\bgpkg\b|\bkm[lz]\b|\bwfs\b|\bpoints?\b|polygons?|"
                     r"polylines?|\blines?\b|parcels?|stations?|inventor(?:y|ies)|footprints?|specimens?|occurrences?|gazetteer")
_RASTER = re.compile(r"raster|imagery|\bimages?\b|geotiff|\btiff?\b|\bjpe?g\b|scanned|aerial|photograph|orthophoto|netcdf|"
                     r"\bhdf\d?\b|zarr|\bcog\b|\bgrid(?:ded)?\b|pixels?|remote-sensing")
_TABLE = re.compile(r"\btables?\b|statistics|time series|spreadsheet|\bcsv\b")
# A title decides only when it is plain about it.
_VECTOR_TITLE = re.compile(r"\b(?:shapefile|geojson|parcels?|stations?|inventory|footprints?|polygons?|point locations|boundar(?:y|ies)|"
                           r"feature (?:service|layer)s?)\b")
_RASTER_TITLE = re.compile(r"\b(?:raster|imagery|geotiff|gridded|\d+\s?m (?:resolution|grid|pixels?|cells?))\b")


def geometry(meta: dict) -> str:
    """'vector' (points, lines or polygons), 'raster' or 'table' when the card's type or format says so (the title
    only when it is plain about it), else '' (not clear, or both)."""
    kind = " ".join(str(meta.get(k) or "") for k in ("type", "format")).lower()
    v, r = bool(_VECTOR.search(kind)), bool(_RASTER.search(kind))
    if v != r:
        return "vector" if v else "raster"
    if v:
        return ""
    unit = str(meta.get("unit") or "").lower()  # "Polygon, line", "Monitor point", "Plot", "30 m pixels"
    v, r = bool(_VECTOR.search(unit)) or unit_rank(unit) == 0, bool(_RASTER.search(unit))
    if v != r:
        return "vector" if v else "raster"
    if _TABLE.search(kind) or meta.get("data_type") == "table":
        return "table"
    title = str(meta.get("title") or "").lower()
    v, r = bool(_VECTOR_TITLE.search(title)), bool(_RASTER_TITLE.search(title))
    return ("vector" if v else "raster") if v != r else ""


def _by_unit(scope: dict) -> str:
    """'by census tract' (the study's unit of analysis), 'to 30 m cells' (its needed resolution), or 'to your units
    of analysis' when the unit is long."""
    u = re.sub(r"\s+", " ", str(scope.get("unit_of_analysis") or "")).strip().rstrip(".")
    if u and len(u.split()) <= 6 and not re.search(r"[;()]", u):
        return f"by {u}"
    if scope.get("spatial_resolution_m") and not u:
        return f"to {_fmt_res(float(scope['spatial_resolution_m']))} cells"
    return "to your units of analysis"


CHECK_DATES = "Check the dates: the metadata do not say which years it covers; the source page or a sample file usually does."
CHECK_AREA = "Check the area: the metadata give no extent; confirm it covers your study area."


def check_detail(meta: dict, scope: dict) -> str:
    """What to check about the detail when the metadata do not settle it, and how."""
    need = scope.get("spatial_resolution_m")
    have, unit = meta.get("res_m"), str(meta.get("unit") or "").strip()
    by = _by_unit(scope)
    if have and not need:  # a cell size, but the study gives a unit of analysis
        return f"Check the detail: the data come in {_fmt_res(float(have))} cells; confirm they are fine enough to sum {by}."
    shape = geometry(meta)
    if shape == "vector":
        return (f"Check the detail: these are mapped features with no stated precision; they can be summed {by}, "
                "but confirm how precisely they are placed.")
    if unit:  # a reporting unit the rules cannot rank ("Map sheet", "4 km", "Stream reach")
        want = (f"your {_fmt_res(float(need))} need" if need else f"analysis {by}" if by.startswith("by ")
                else "your units of analysis")
        unit = unit[:60]
        if unit[:1].isupper() and unit[1:2].islower():
            unit = unit[0].lower() + unit[1:]
        return f"Check the detail: the metadata give its detail as {unit}; confirm that suits {want}."
    if shape == "raster":
        return "Check the detail: the metadata do not give a cell size."
    if shape == "table":
        return f"Check the detail: the metadata do not say which places this table reports by; confirm it can be joined {by}."
    return "Check the detail: the metadata do not say how detailed it is; the source page or a sample file usually does."


def likely_reason(open_dims: list[str], meta: dict | None = None, scope: dict | None = None) -> str:
    """What to check, one short sentence per dimension the study asks for that the metadata leave out:
    'Check the dates: the metadata do not say which years it covers; ...'."""
    meta, scope = meta or {}, scope or {}
    text = {"extent": lambda: CHECK_AREA, "time": lambda: CHECK_DATES, "resolution": lambda: check_detail(meta, scope)}
    return " ".join(text[k]() for k in DIMS if k in open_dims)


def overall(parts: dict, scope: dict | None, meta: dict | None = None) -> tuple[str, str]:
    """The overall label and, for 'likely' (shown as "Fits, needs a check"), what to check. The worst known dimension
    decides; a dimension the study asks for that the metadata leave unknown keeps a fit from being called confirmed."""
    known = [parts[k]["label"] for k in DIMS if parts.get(k, {}).get("label") in ORDER]
    label = min(known, key=ORDER.get) if known else "unknown"
    if label != "good":
        return label, ""
    open_dims = [k for k in asked(scope) if (parts.get(k) or {}).get("label") == "unknown"]
    if not open_dims:
        return "good", ""
    return "likely", " ".join(parts[k].get("check") or likely_reason([k], meta, scope) for k in DIMS if k in open_dims)


# ---------------------------------------------------------------- observation frequency: a hint, never a label
# How often a dataset has a value, when its title, time note or type says so plainly (descriptions count only in an
# explicit phrase such as "monthly composites" or "temporal resolution: daily"). "Updated daily" is about the
# publisher, not the data, and is ignored.
_EVERY = (r"hourly|daily|weekly|bi-?weekly|fortnightly|monthly|quarterly|annual(?:ly)?|yearly|decadal|decennial|"
          r"pentad(?:al)?|dekad(?:al)?|\d{1,2}[- ]?day|\d{1,2}[- ]?hour(?:ly)?|half[- ]hourly|sub[- ]hourly|"
          r"\d{1,2}[- ]?min(?:ute)?s?|per (?:hour|day|week|month|year)|country-year")
_UPDATES = re.compile(r"\b(?:updated?|updates|updating|refreshed|refreshes|revised|released|published|maintained)"
                      r"(?:\s+\w+){0,2}?\s+(?:hourly|daily|weekly|monthly|quarterly|annually|yearly|every \w+ \w+)\b"
                      r"|\b(?:hourly|daily|weekly|monthly|quarterly|annual|yearly)\s+(?:updates?|refresh(?:es)?|releases?|extracts?|"
                      r"builds?|versions?|vintages?)\b")
_PLAIN = re.compile(rf"\b(?:{_EVERY})\b")
_LIST = rf"(?:{_EVERY}|seasonal)(?:(?:,\s*|,?\s+(?:and|or|to)\s+)(?:{_EVERY}|seasonal))*"  # "daily and monthly"
_SAID = re.compile(rf"\b(?:temporal (?:resolution|frequency|interval|step)|time ?step|cadence|revisit(?: time| interval)?)"
                   rf"\s*(?:[:=]|of|is)?\s*(?:about |approximately |every )?{_LIST}\b"
                   rf"|\b{_LIST} (?:data|values|observations|measurements|records|composites?|means?|"
                   rf"averages?|totals?|sums?|time[- ]series|mosaics?|maps|images|imagery|estimates|counts|"
                   rf"precipitation|rainfall|temperatures?|products?)\b")
_AVERAGED = re.compile(r"\b\d{1,2}[- ]?hours? (?:averages?|means?)\b")  # "24-hour average population": a span, not a step
_SPAN = re.compile(r"\b\d{1,2}[- ]?(?:day|hour|min(?:ute)?)s?\b")
_SEASONAL = re.compile(r"\bseasonal (?:composites?|means?|averages?|totals?|mosaics?)\b")
_ONCE = re.compile(r"\b(?:one-time|single date|snapshot|as of)\b")
ONCE = float("inf")


def _cadence_word(w: str) -> tuple[str, float] | None:
    w = w.lower().replace(" ", "-")
    if m := re.fullmatch(r"(\d{1,2})-?min(?:ute)?s?|half-hourly|sub-hourly", w):
        return "sub-hourly", 1 / 48
    if m := re.fullmatch(r"(\d{1,2})-?hour(?:ly)?", w):
        n = int(m.group(1))
        return ("hourly", 1 / 24) if n <= 1 else ("daily", 1.0) if n >= 24 else (f"{n}-hourly", n / 24)
    if m := re.fullmatch(r"(\d{1,2})-?day", w):
        n = int(m.group(1))
        return ("daily", 1.0) if n <= 1 else (f"{n}-day", float(n))
    words = {"hourly": ("hourly", 1 / 24), "per-hour": ("hourly", 1 / 24), "daily": ("daily", 1.0),
             "per-day": ("daily", 1.0), "weekly": ("weekly", 7.0), "per-week": ("weekly", 7.0),
             "biweekly": ("14-day", 14.0), "bi-weekly": ("14-day", 14.0), "fortnightly": ("14-day", 14.0),
             "pentad": ("5-day", 5.0), "pentadal": ("5-day", 5.0), "dekad": ("10-day", 10.0), "dekadal": ("10-day", 10.0),
             "monthly": ("monthly", 30.4), "per-month": ("monthly", 30.4), "quarterly": ("quarterly", 91.0),
             "seasonal": ("seasonal", 91.0), "annual": ("annual", 365.0), "annually": ("annual", 365.0),
             "yearly": ("annual", 365.0), "per-year": ("annual", 365.0), "country-year": ("annual", 365.0),
             "decadal": ("decadal", 3652.0), "decennial": ("decadal", 3652.0)}
    return words.get(w)


def cadence(meta: dict) -> tuple[str, float] | None:
    """('monthly', 30.4): how often the dataset has a value, in days ('one-time', inf for a single snapshot), when its
    metadata say so plainly; the finest one when they name several; None when they do not say."""
    # A map layer of features whose time note is only a word ("Daily" for OpenStreetMap extracts, "Annual" for TIGER
    # boundaries) names how often it is released, not how often it observes; a number of days, hours or minutes in
    # its title is a span ("Houston 30-Day Crime", "10 min walk"), not a step.
    vector = geometry(meta) == "vector"
    time = str(meta.get("time") or "")
    if not re.search(r"\d{4}", time) and vector:
        time = ""
    plain = _UPDATES.sub(" ", " | ".join((str(meta.get("title") or ""), time, str(meta.get("type") or ""))).lower())
    if vector:
        plain = _SPAN.sub(" ", plain)
    desc = _AVERAGED.sub(" ", _UPDATES.sub(" ", str(meta.get("description") or "")[:600].lower()))
    found = [_cadence_word(m.group(0)) for m in _PLAIN.finditer(plain)]
    for m in _SAID.finditer(desc):  # every frequency a phrase names: "daily and monthly temperature" has both
        found += [_cadence_word(w.group(0)) for w in _PLAIN.finditer(m.group(0))]
        if re.search(r"\bseasonal\b", m.group(0)):
            found.append(("seasonal", 91.0))
    if _SEASONAL.search(plain):
        found.append(("seasonal", 91.0))
    found = [f for f in found if f]
    if found:
        return min(found, key=lambda f: f[1])
    one_day = _period(meta.get("date_start")), _period(meta.get("date_end"))
    if _ONCE.search(_UPDATES.sub(" ", " | ".join(str(meta.get(k) or "") for k in ("title", "time")).lower())) or (
            one_day[0] and one_day[0][2] == "day" and one_day[0][:2] == (one_day[1] or one_day[0])[:2]):
        return "one-time", ONCE
    return None


_ASKS = re.compile(r"\b(hourly|daily|weekly|monthly)\b(?! li(?:fe|ves)\b)|\b(hour|day|week|month)[- ]by[- ]\2\b|"
                   r"\b(hour|day|week|month)[- ]to[- ]\3\b")
_FREQ_DAYS = {"hourly": 1 / 24, "daily": 1.0, "weekly": 7.0, "monthly": 30.4, "seasonal": 91.0, "annual": 365.0}
_CHANGE = re.compile(r"\bchang|\btrends?\b|\bsince\b|\bover time\b|\bbefore and after\b|\bgr[eo]w|\bdeclin|\bincreas|"
                     r"\bdecreas|\bloss|\blost\b|\bshift|\bexpan|\bspread|\brecover|\bregr[eo]w|"
                     r"\bfrom (?:1[6-9]|20)\d\d (?:to|through|until) |\bbetween (?:1[6-9]|20)\d\d and ")


def asked_cadence(scope: dict, question: str | None = None) -> tuple[str, float] | None:
    """The finest frequency the question names ("daily smoke", "month by month") or the scope sets on purpose (a
    frequency Y-finder only assumed does not count)."""
    found = []
    for m in _ASKS.finditer((question or "").lower()):
        w = m.group(1) or {"hour": "hourly", "day": "daily", "week": "weekly", "month": "monthly"}[m.group(2) or m.group(3)]
        found.append((w, _FREQ_DAYS[w]))
    f = str(scope.get("temporal_frequency") or "").lower()
    if f in _FREQ_DAYS and "frequency" not in (scope.get("assumed") or []):
        found.append((f, _FREQ_DAYS[f]))
    return min(found, key=lambda x: x[1]) if found else None


def frequency_hint(meta: dict, scope: dict | None, question: str | None = None) -> str:
    """A short hint when the dataset's stated frequency clearly does not suit the study: one value spans the whole
    window, the study asks for finer values, or a one-time snapshot meets a study of change over years. '' when the
    metadata do not say how often it has a value, or when it suits."""
    scope = scope or {}
    a, b = _period(scope.get("time_start")), _period(scope.get("time_end"))
    c = cadence(meta) if (a or b) else None
    if not c:
        return ""
    s0, s1 = (a or b)[0], (b or a)[1]
    if s1 < s0:
        s0, s1 = min((a or b)[0], (b or a)[0]), max((a or b)[1], (b or a)[1])
    days = s1 - s0 + 1
    win = "one-day" if days == 1 else f"{days}-day" if days <= 31 else _fmt_period(s0, s1)
    name, every = c
    want = asked_cadence(scope, question)
    if every == ONCE:
        if want:
            return f"One-time snapshot: your study asks for {want[0]} values."
        about_change = _CHANGE.search((question or "").lower()) if question else (
            str(scope.get("temporal_frequency") or "") not in ("", "once") and "frequency" not in (scope.get("assumed") or []))
        if days >= 730 and about_change:
            return f"One-time snapshot: it shows one moment, not change over your {win} window."
        return ""
    if every >= 2 * days:
        return f"{name[0].upper() + name[1:]} values: one value spans your {win} window."
    if want and every >= 2 * want[1]:
        return f"{name[0].upper() + name[1:]} values: your study asks for {want[0]} values."
    return ""


def assess(meta: dict, scope: dict | None, question: str | None = None) -> dict:
    """Fit labels for one dataset; question (the research question, when known) only feeds the frequency hint."""
    scope, meta = scope or {}, clues.fill(meta)
    parts = {
        "extent": check_extent(meta, scope),
        "time": check_time(meta, scope),
        "resolution": check_resolution(meta, scope),
    }
    label, reason = overall(parts, scope, meta)
    if parts["time"]["label"] != "poor" and (hint := frequency_hint(meta, scope, question)):
        parts["time"] = dict(parts["time"], hint=hint)
    parts["access"] = check_access(meta)
    parts["overall"] = label
    if reason:
        parts["overall_reason"] = reason
    return parts


def short(fit: dict) -> str:
    """One-line summary for model context, e.g. 'partial (extent good; time partial: ...)'; a fit that needs a check
    carries what to check, and a time hint is passed on."""
    bits = []
    if fit.get("overall") == "likely" and fit.get("overall_reason"):
        bits.append("fits, needs a check: " + fit["overall_reason"])
    for k in ("extent", "time", "resolution"):
        p = fit[k]
        if p["label"] != "good":
            bits.append(f"{k} {p['label']}: {p['reason']}")
    if (fit.get("time") or {}).get("hint"):
        bits.append("time hint: " + fit["time"]["hint"])
    return fit["overall"] + (" (" + "; ".join(bits) + ")" if bits else "")
