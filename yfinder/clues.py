"""Facts a card states in plain words but not in its metadata fields: years, a cell size or a reporting unit in the
title ("2010 Census Blocks", "Aerosol Optical Depth (3km)", "Deaths by Census Tract"). fit.assess reads them only where
the fields are empty, says "from its title" in the reason, and never calls a dataset a poor fit on a title alone.
Offline: no requests and no model.
"""
from __future__ import annotations

import datetime as dt
import re

_Y = r"(?:1[6-9]\d\d|20\d\d|2100)"
_YEAR = re.compile(rf"(?<![\d.:]){_Y}(?!\d|s\b|[.,]\d|\s?(?:m|km|ft|feet|k|ha|acres?|points?|sites?)\b)", re.I)
_DAY = re.compile(r"(?<!\d)((?:19|20)\d\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)")
_RANGE = re.compile(rf"(?<!\d)({_Y})\s*(?:-|\u2013|\u2014|/|to|through|until)\s*(?:({_Y})(?!\d)|(\d\d)(?!\d|-)|(present|now|today|current))", re.I)
_SINCE = re.compile(rf"\bsince\s+({_Y})(?!\d)", re.I)
# A year that names something else: a datum, a law, a plan, or when the file was published.
_OTHER = re.compile(rf"\b(?:nad|wgs|grs|etrs|gda|epsg|datum|act|law|bill|resolution|ordinance|agenda|vision|horizon|convention|"
                    rf"plan|version|ver|v|updated?|revised|revision|published|released?|modified|edition|copyright)"
                    rf"[\s:.(]*(?:in |on |of )?{_Y}", re.I)

_SIZE = re.compile(r"(?<![\d.:/])(\d+(?:\.\d+)?)\s?-?(km|kilomet(?:er|re)s?|m|met(?:er|re)s?)\b(?!\s*(?:buffer|radius|depth|deep|above|"
                   r"below|contours?|isobath|tall|height|walk|temperature|air|dew|wind|specific|[uv]\b|sprint|zone|levels?|"
                   r"interval|catchment|distance|elevation(?! (?:model|data|grid|raster))))", re.I)
_NOT_SIZE = re.compile(r"\b(?:within|buffer(?:s| of)?|radius(?: of)?|above|below|depth(?: of)?|every|under|over)\s*$", re.I)
_GRIDDED = re.compile(r"\b(?:dem|dtm|dsm|elevation|lidar|raster|grid(?:s|ded)?|resolution|pixels?|cells?|imagery|orthophotos?|mosaic|"
                      r"land[ -]?(?:cover|use)|aerosol|ndvi|evi|vegetation|precipitation|rainfall|temperature|impervious|"
                      r"modis|landsat|sentinel|viirs|smap|wetland|population)\b", re.I)

# Reporting units a title names plainly. "Maricopa County" and "United States" are places, so a bare "county" or
# "states" does not count; "by county", "counties" and "county boundaries" do.
_UNITS = [
    ("block group", r"\bblock[ -]?groups?\b"),
    ("block", r"\b(?:census|tabulation) blocks?\b|\bby block\b"),
    ("tract", r"\bcensus tracts?\b|\btracts\b|\b(?:by|per) tract\b|\btract[ -]level\b|\bzctas?\b|\bzip[ -]codes?\b"),
    ("town", r"\b(?:by|per) (?:town|city|municipality|neighbou?rhood|place)\b|\bmunicipalities\b|\btowns\b|"
             r"\b(?:municipal|neighbou?rhood|town|city)[ -](?:level|boundar\w+)"),
    ("county", r"\b(?:by|per) (?:county|upazila)\b|\bcounties\b|\bupazilas?\b|\b(?:county|district)[ -](?:level|boundar\w+)|"
               r"\badm(?:in)?(?:istrative)?[ -]?(?:level)?[ -]?[2-4]\b|\badmin \d to [2-4]\b|\bsubnational\b"),
    ("state", r"\b(?:by|per) (?:state|province)\b|\bprovinces\b|\b(?:state|province)[ -](?:level|boundar\w+)"),
    ("country", r"\b(?:by|per) country\b|\bcountry[ -]level\b"),
]
_UNITS = [(u, re.compile(p, re.I)) for u, p in _UNITS]
BOUNDARY = re.compile(r"\bboundar(?:y|ies)\b|\badmin \d to \d\b|\boutlines?\b", re.I)

# Typical widths of study units in meters, for a gridded dataset and a study that names a unit instead of a cell size:
# (name, pattern, cells up to this size are plainly finer, cells from this size up are plainly larger). Both ends leave
# room on purpose; what falls between them stays a check for the reader.
WIDTHS = [
    ("a block", r"\b(?:street|city|census) blocks?\b(?! ?group)|\bblocks\b", 50, 500),
    ("a block group", r"\bblock[ -]?groups?\b", 200, 5_000),
    ("a neighborhood", r"\bneighbou?rhoods?\b", 250, 5_000),
    ("a census tract", r"\bcensus tracts?\b|^(?:20\d\d )?tracts?\b", 400, 10_000),  # not a forest tract
    ("a ZIP code area", r"\bzctas?\b|\bzip\b", 1_000, 20_000),
    ("a protected area or territory", r"\bterritor(?:y|ies)\b|\breserves?\b|\bprotected areas?\b", 1_000, None),
    ("a town or city", r"\btowns?\b|\bcit(?:y|ies)\b|\bmunicipalit(?:y|ies)\b", 1_500, 30_000),
    ("a district", r"\bupazilas?\b|\bdistricts?\b", 3_000, 60_000),
    ("a county", r"\bcount(?:y|ies)\b", 8_000, 100_000),
    ("a state or province", r"\bstates?\b|\bprovinces?\b", 30_000, None),
    ("a country", r"\bcountr(?:y|ies)\b|\bnational\b", 60_000, None),
]
WIDTHS = [(n, re.compile(p, re.I), a, b) for n, p, a, b in WIDTHS]


# where a filled value can come from; only the map service itself is as good as a card's own field
ORIGINS = ("map service", "date column", "title", "description")
_NO_TIME = re.compile(r"\s*(?:$|updated \d|published \d|see the product page|check the source|not listed|unknown)", re.I)


def words(title) -> str:
    return re.sub(r"[_\s]+", " ", str(title or "")).strip()


def years(title) -> tuple[str, str | None] | None:
    """(first, last) named by a title, as "YYYY" or "YYYY-MM-DD"; last is None for a record that goes on."""
    t = words(title)
    t = _OTHER.sub(" ", t)
    top = dt.date.today().year + 1
    m = _DAY.search(t)
    if m and int(m[1]) < top:
        day = f"{m[1]}-{m[2]}-{m[3]}"
        return day, day
    m = _RANGE.search(t)
    if m:
        a = int(m[1])
        if m[4]:
            return str(a), None
        b = int(m[2]) if m[2] else a // 100 * 100 + int(m[3])
        if a < b <= 2100 and a < top and (m[2] or b - a <= 20):  # "2020-21", not "2019-07"
            return str(a), str(b)
    m = _SINCE.search(t)
    if m and int(m[1]) < top:
        return m[1], None
    ys = sorted({int(y) for y in _YEAR.findall(t)})
    if not ys or ys[-1] > top:
        return None
    return str(ys[0]), str(ys[-1])


def cell_m(title, gridded: bool = False) -> float | None:
    """The cell size in meters a title gives for gridded data ("30m", "3km", "1M DEM")."""
    t = words(title)
    if not (gridded or _GRIDDED.search(t)):
        return None
    best = None
    for m in _SIZE.finditer(t):
        if _NOT_SIZE.search(t[:m.start()]):
            continue
        v = float(m[1]) * (1000 if m[2].lower().startswith("k") else 1)
        if 0.01 <= v <= 200_000:
            best = v if best is None else min(best, v)
    return best


def unit(title) -> str | None:
    """The finest reporting unit a title names."""
    t = words(title)
    return next((u for u, p in _UNITS if p.search(t)), None)


def names_unit(title, study_unit) -> str | None:
    """The study's own unit when the title names it ("Indigenous territories of Brazil", unit "Indigenous territory")."""
    u = re.sub(r"\s+", " ", str(study_unit or "")).strip().lower()
    if not u or len(u.split()) > 3 or re.search(r"[;,()\d]", u) or len(u) < 5:
        return None
    stem = re.sub(r"(?:ies|y|s)$", "", u)
    return u if len(stem) >= 4 and re.search(rf"\b{re.escape(stem)}(?:ies|y|s|es)?\b", words(title).lower()) else None


_PLAIN = {"polygon", "point", "line", "image", "imagery", "level", "census", "grid", "cell", "meter", "pixel", "feature", "unit",
          "survey", "available", "individual", "address", "state", "data", "area", "site", "plot", "monitor", "sensor", "station"}


def same_unit(card_unit, study_unit) -> str | None:
    """A word for what each record is that the card and the study share: "Plant" and "large steel plant"."""
    def kinds(t):
        return [re.sub(r"(?<=[a-rt-z])s$", "", w) for w in re.findall(r"[a-z]{5,}", str(t or "").lower())]
    study = {w for w in kinds(study_unit) if w not in _PLAIN}
    return next((w for w in kinds(card_unit) if w in study), None)


def width(study_unit) -> tuple[str, float, float | None] | None:
    """The finest study unit with a typical width: (name, plainly finer, plainly larger)."""
    t = str(study_unit or "")
    return next(((n, a, b) for n, p, a, b in WIDTHS if p.search(t)), None)


# Descriptions talk about many things, so only plain statements count: "at 100m and 1km resolution", "30 m pixels",
# "resolution of 3 km", "for each census tract".
_N = r"(\d+(?:\.\d+)?)\s?-?(km|kilomet(?:er|re)s?|m|met(?:er|re)s?)"
_SAID_SIZE = [re.compile(rf"\b{_N}(?:\s*(?:,|and|or|to|x|by)\s*{_N})?[ -](?:spatial |horizontal |ground |pixel |native )?(?:resolution|grid(?:s|ded)?\b|pixels?|cells?|raster)", re.I),
              re.compile(rf"\bresolution\s*(?:of|is|:|=|at)?\s*(?:about |approximately |approx\.? |~ ?)?{_N}\b", re.I)]
_SAID_UNIT = [(u, re.compile(rf"\b(?:for|by|each|every|per|all) (?:(?:all|each|the|every|u\.?s\.?|census|2010|2020) ){{0,3}}(?:{p})\b(?! (?:health|government|of)\b)", re.I))
              for u, p in (("block group", "block[ -]?groups?"), ("tract", "tracts?|zctas?"), ("county", "counties|county"),
                           ("town", "municipalit(?:y|ies)"), ("country", "countr(?:y|ies)"))]
_AS_OF = re.compile(rf"\b[Aa]s of (?:(?:[A-Z][a-z]+ )?(?:\d{{1,2}}(?:st|nd|rd|th)?,? )?)({_Y})(?!\d)")


def described(text) -> dict:
    """What a description states outright: res_m (the finest), unit, t0 and t1 (an "as of" date)."""
    t, out = words(re.sub(r"<[^>]*>?", " ", str(text or "")))[:1500], {}
    sizes = []
    for p in _SAID_SIZE:
        for m in p.finditer(t):
            g = [x for x in m.groups() if x]
            sizes += [float(v) * (1000 if u.lower().startswith("k") else 1) for v, u in zip(g[::2], g[1::2])]
    sizes = [v for v in sizes if 0.01 <= v <= 200_000]
    if sizes:
        out["res_m"] = min(sizes)
    u = next((u for u, p in _SAID_UNIT if p.search(t)), None)
    if u:
        out["unit"] = u
    m = _AS_OF.search(t)
    if m and int(m[1]) <= dt.date.today().year:
        out.update(t0=m[1], t1=m[1])
    return out


def fill(meta: dict) -> dict:
    """The card with empty year, cell-size and unit fields filled from its title, then its description. "said" names
    where each filled value comes from; values that are already there stay."""
    title, got, said = meta.get("title"), {}, dict(meta.get("said") or {})
    # a card that already says something about its time ("2026 release (data mostly to 2024)") knows better than its title
    undated = not any(meta.get(k) for k in ("t0", "t1", "date_start", "date_end")) and bool(_NO_TIME.match(str(meta.get("time") or "")))
    bare = not meta.get("unit") and not meta.get("res_m")
    if title and undated and (span := years(title)):
        got.update(t0=span[0], t1=span[1])
        said.update(t0="title", t1="title")
    if title and not meta.get("res_m") and (size := cell_m(title, _raster(meta))):
        got["res_m"], said["res_m"] = size, "title"
    elif title and bare and (u := unit(title)):
        got["unit"], said["unit"] = u, "title"
    if meta.get("description") and (undated or bare):
        d = described(meta["description"])
        if undated and "t0" in d and "t0" not in got:
            got.update(t0=d["t0"], t1=d["t1"])
            said.update(t0="description", t1="description")
        if bare and not {"res_m", "unit"} & set(got):
            k = "res_m" if "res_m" in d else "unit" if "unit" in d else None
            if k:
                got[k], said[k] = d[k], "description"
    return {**meta, **got, "said": said} if got else meta


def period(meta: dict) -> str:
    """The filled years in words, for the card's line: "2019", "2015 to 2030", "1985 to present"."""
    if "t0" not in (meta.get("said") or {}):
        return ""
    a, b = str(meta.get("t0") or "")[:4], str(meta.get("t1") or "")[:4]
    return a if a == b else f"{a} to {b or 'present'}"


def _raster(meta: dict) -> bool:
    return bool(re.search(r"raster|imagery|image ?service|imageserver|geotiff|gridded",
                          " ".join(str(meta.get(k) or "") for k in ("type", "format", "service_url")), re.I))
