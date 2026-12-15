"""Which country a study area lies in, for data cards that cover one country or a US jurisdiction only.

The rectangles in geo.REGION_BBOX are generous (the US box holds Toronto), so a country card is also checked
against the study area's country. Country shapes are Natural Earth 1:110m admin 0 countries (public domain),
bundled in yfinder/data/countries_110m.json with coordinates rounded to 0.01 degree; no network at run time.
Borders at this scale are off by several km, so places on or near a border are never called "outside".
"""
from __future__ import annotations

import functools
import json
import math
import re
import threading
from collections import Counter

from .config import DATA_DIR
from .geo import fold

PATH = DATA_DIR / "countries_110m.json"
NEAR_KM = 20.0   # closer than this to an allowed country counts as on the border (110m shapes are off by up to ~10 km)
_lock = threading.Lock()
_data: dict | None = None

US_STATES = {
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida",
    "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine",
    "maryland", "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska",
    "nevada", "new hampshire", "new jersey", "new mexico", "new york", "new york state", "north carolina",
    "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island", "south carolina", "south dakota",
    "tennessee", "texas", "utah", "vermont", "virginia", "washington", "washington state", "west virginia",
    "wisconsin", "wyoming", "district of columbia", "new england",
}
# Region names that mean the United States (with Puerto Rico where the card says all of the US).
US_NAMES = {"us": ("the United States", ("USA", "PRI")), "usa": ("the United States", ("USA", "PRI")),
            "united states": ("the United States", ("USA", "PRI")),
            "united states of america": ("the United States", ("USA", "PRI")),
            "us coasts": ("US coasts", ("USA", "PRI")), "conus": ("the contiguous United States", ("USA",)),
            "contiguous us": ("the contiguous United States", ("USA",)),
            "contiguous united states": ("the contiguous United States", ("USA",)),
            "lower 48": ("the contiguous United States", ("USA",)),
            "puerto rico": ("Puerto Rico", ("PRI",))}
ALIASES = {  # common names that Natural Earth's short names do not match
    "uk": "GBR", "united kingdom": "GBR", "great britain": "GBR", "britain": "GBR", "england": "GBR",
    "scotland": "GBR", "wales": "GBR", "northern ireland": "GBR",
    "democratic republic of the congo": "COD", "dr congo": "COD", "drc": "COD", "congo kinshasa": "COD",
    "republic of the congo": "COG", "congo brazzaville": "COG", "central african republic": "CAF",
    "bosnia and herzegovina": "BIH", "dominican republic": "DOM", "south korea": "KOR", "republic of korea": "KOR",
    "north korea": "PRK", "ivory coast": "CIV", "cote d ivoire": "CIV", "czech republic": "CZE", "czechia": "CZE",
    "eswatini": "SWZ", "swaziland": "SWZ", "burma": "MMR", "south sudan": "SSD", "equatorial guinea": "GNQ",
    "solomon islands": "SLB", "falkland islands": "FLK", "north macedonia": "MKD", "macedonia": "MKD",
    "western sahara": "ESH", "east timor": "TLS", "timor leste": "TLS", "the bahamas": "BHS", "the gambia": "GMB",
    "russian federation": "RUS", "viet nam": "VNM", "lao pdr": "LAO", "turkiye": "TUR", "holland": "NLD",
}


def _norm(text: str) -> str:
    t = re.sub(r"[^a-z0-9]+", " ", fold(text).replace("u.s.a.", "usa").replace("u.s.", "us"))
    return " ".join(t.split())


def load() -> dict:
    global _data
    with _lock:
        if _data is None:
            fc = json.loads(PATH.read_text(encoding="utf-8"))
            feats, names = [], {}
            for f in fc["features"]:
                p = f["properties"]
                rings = [ring for poly in f["geometry"]["coordinates"] for ring in poly]
                xs = [x for r in rings for x, _ in r]
                ys = [y for r in rings for _, y in r]
                feats.append({"iso": p["iso_a3"], "name": p["name"], "rings": rings,
                              "box": (min(xs), min(ys), max(xs), max(ys))})
                names[_norm(p["name"])] = p["iso_a3"]
            names.update({k: v for k, v in ALIASES.items()})
            _data = {"features": feats, "names": names, "by_iso": {f["iso"]: f for f in feats}}
        return _data


def _in_ring(x: float, y: float, ring) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def country_at(lon: float, lat: float) -> str | None:
    """ISO alpha-3 code of the country holding the point (holes count, even-odd), or None at sea or in a tiny state."""
    for f in load()["features"]:
        w, s, e, n = f["box"]
        if w <= lon <= e and s <= lat <= n and sum(_in_ring(lon, lat, r) for r in f["rings"]) % 2 == 1:
            return f["iso"]
    return None


def km_to(lon: float, lat: float, codes) -> float:
    """Distance in km from the point to the nearest edge of the given countries (0 inside them)."""
    best = math.inf
    kx, ky = 111.32 * math.cos(math.radians(lat)), 110.57
    for code in codes:
        f = load()["by_iso"].get(code)
        if not f:
            continue
        for ring in f["rings"]:
            for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
                ax, ay = (x1 - lon) * kx, (y1 - lat) * ky
                bx, by = (x2 - lon) * kx, (y2 - lat) * ky
                dx, dy = bx - ax, by - ay
                t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
                best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def region_countries(region: str | None) -> tuple[str, tuple[str, ...]] | None:
    """(name, ISO codes) when a card's region is one country or a US jurisdiction; None for wider or other regions."""
    if not region or not isinstance(region, str):
        return None
    r = _norm(region)
    if r in US_NAMES:
        return US_NAMES[r]
    if r in US_STATES:  # a US state's card: data for that part of the US only
        return region.strip(), ("USA",)
    names = load()["names"]
    if r in names:
        return region.strip(), (names[r],)
    if re.fullmatch(r"[A-Z]{3}", region.strip()) and region.strip() in load()["by_iso"]:
        return region.strip(), (region.strip(),)
    return None


def name_of(code: str) -> str:
    f = load()["by_iso"].get(code)
    return {"USA": "the United States"}.get(code) or (f["name"] if f else code)


@functools.lru_cache(maxsize=512)
def _verdict(box: tuple, codes: tuple) -> tuple[str, str] | None:
    w, s, e, n = box
    pts = [(w + (e - w) * i / 8, s + (n - s) * j / 8) for j in range(9) for i in range(9)]  # 81 samples
    got = [country_at(x, y) for x, y in pts]
    known = [c for c in got if c]
    others = Counter(c for c in known if c not in codes)
    if not others:
        return None
    other = name_of(others.most_common(1)[0][0])
    inside = len(known) - sum(others.values())
    cx, cy = pts[40]
    if inside == 0 and got[40] not in codes:
        # Natural Earth 1:110m borders are off by several km: a study area this close may be on either side
        return ("partial", other) if km_to(cx, cy, codes) < NEAR_KM else ("poor", other)
    # A city-sized box with a fifth or more across the border straddles it. A large box (a state, a country)
    # is a rectangle around a shape that is not one, so only its center or a majority outside counts.
    small = max((e - w) * 111.32 * math.cos(math.radians((s + n) / 2)), (n - s) * 110.57) < 400
    if got[40] not in codes or inside * 2 < len(known) or (small and sum(others.values()) * 5 >= len(known)):
        return "partial", other
    return None


def study_verdict(bbox, codes) -> tuple[str, str] | None:
    """('poor', country) when the study area lies in another country, ('partial', country) when it straddles a border
    or lies close to one, None when it is in the allowed countries or its country is not known (open sea)."""
    try:
        box = tuple(round(float(x), 4) for x in bbox)
    except (TypeError, ValueError):
        return None
    if len(box) != 4:
        return None
    return _verdict(box, tuple(sorted(codes)))


# --------------------------------------------------------------------------- languages of official data
# The languages a country's own agencies publish data in, where that is not mainly English: name and web code, the most
# used first. Countries left out publish mainly in English (Kenya, India, Pakistan) or are too mixed for a useful hint.
LANGUAGES = {
    "Spanish": ("es", "ARG BOL CHL COL CRI CUB DOM ECU ESP GNQ GTM HND MEX NIC PAN PER PRI PRY SLV URY VEN"),
    "Portuguese": ("pt", "AGO BRA GNB MOZ PRT TLS"),
    "French": ("fr", "BEN BFA BDI CAF CIV COD COG DJI FRA GAB GIN HTI LUX MDG MLI NCL NER SEN TCD TGO BEL CHE CMR DZA "
                     "MAR MRT TUN"),
    "Arabic": ("ar", "ARE DZA EGY IRQ JOR KWT LBN LBY MAR MRT OMN PSE QAT SAU SDN SYR TUN YEM"),
    "German": ("de", "AUT CHE DEU"), "Italian": ("it", "ITA"), "Dutch": ("nl", "BEL NLD SUR"), "Danish": ("da", "DNK GRL"),
    "Norwegian": ("no", "NOR"), "Swedish": ("sv", "SWE"), "Finnish": ("fi", "FIN"), "Icelandic": ("is", "ISL"),
    "Polish": ("pl", "POL"), "Czech": ("cs", "CZE"), "Slovak": ("sk", "SVK"), "Hungarian": ("hu", "HUN"),
    "Romanian": ("ro", "ROU MDA"), "Bulgarian": ("bg", "BGR"), "Greek": ("el", "GRC CYP"), "Croatian": ("hr", "HRV"),
    "Serbian": ("sr", "SRB MNE"), "Slovenian": ("sl", "SVN"), "Bosnian": ("bs", "BIH"), "Macedonian": ("mk", "MKD"),
    "Albanian": ("sq", "ALB KOS"), "Estonian": ("et", "EST"), "Latvian": ("lv", "LVA"), "Lithuanian": ("lt", "LTU"),
    "Ukrainian": ("uk", "UKR"), "Russian": ("ru", "RUS BLR KAZ KGZ"), "Turkish": ("tr", "TUR CYN"),
    "Chinese": ("zh", "CHN TWN"), "Japanese": ("ja", "JPN"), "Korean": ("ko", "KOR PRK"), "Vietnamese": ("vi", "VNM"),
    "Thai": ("th", "THA"), "Indonesian": ("id", "IDN"), "Khmer": ("km", "KHM"), "Lao": ("lo", "LAO"),
    "Persian": ("fa", "IRN"), "Hebrew": ("he", "ISR"), "Mongolian": ("mn", "MNG"), "Georgian": ("ka", "GEO"),
    "Armenian": ("hy", "ARM"), "Azerbaijani": ("az", "AZE"), "Uzbek": ("uz", "UZB"),
}


def languages_of(code: str | None) -> list[tuple[str, str]]:
    """[(language, web code)] of a country's official data, at most two; empty where that is mainly English."""
    return [(name, web) for name, (web, isos) in LANGUAGES.items() if code in isos.split()][:2]


def study_country(bbox, name: str | None = None) -> str | None:
    """The one country a study is in, or None (several countries, the sea, the world). The place name decides when the
    box touches the country it names ("Dakar, Senegal"); otherwise most of the box's land must be in one country."""
    if not bbox or len(bbox) != 4:
        return None
    w, s, e, n = bbox
    found = Counter(filter(None, (country_at(w + (e - w) * (i + .5) / 7, s + (n - s) * (j + .5) / 7)
                                  for i in range(7) for j in range(7))))
    for part in reversed([p.strip() for p in re.split(r"[,;()]", name or "") if p.strip()]):
        _, codes = region_countries(part) or (None, ())
        if len(codes) == 1 and (codes[0] in found or km_to((w + e) / 2, (s + n) / 2, codes) <= NEAR_KM):
            return codes[0]
    if found:
        code, k = found.most_common(1)[0]
        return code if k >= 0.6 * sum(found.values()) else None
    if e - w > 2 or n - s > 2:
        return None
    # a small coastal box: the coarse shapes leave many harbours and islands just offshore
    near = min((km_to((w + e) / 2, (s + n) / 2, (f["iso"],)), f["iso"]) for f in load()["features"])
    return near[1] if near[0] <= NEAR_KM else None
