"""Catalog search: BM25 over dataset, tool and method cards, with synonyms and scope-aware ranking."""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import threading
from collections import Counter

from . import fit
from .config import DATA_DIR
from .catalog_index import Index, dedup_keys
from . import vectors

# Harvested cards (yfinder/catalog_index.py: STAC, ArcGIS, NASA, HDX, university and AWS catalogs) are scored with the
# catalog's own BM25 and weighted down, so curated and long-standing cards stay first when they match well. Harvested
# cards then compete for a few places in each list: at most MAX_HARVESTED, one per series (a provider publishes
# "Wetlands" or "Land Surface Temperature v1, v2, v3" many times over), and only near the study area when the card
# says where it is.
HARVEST_WEIGHT = 0.5
# Semantic search (yfinder/vectors.py) and keywords work together. A card close in meaning to the query gets a bonus
# (up to SEM_SCALE, about a strong keyword match), so "urban heat islands" also finds "land surface temperature"; a
# keyword match whose meaning is far from the query keeps only LEX_MIN of its keyword score, so "where do mosquitoes
# breed" stops bringing up dog breeds. Closeness runs from COS_FLOOR (nothing) to COS_FULL (all), calibrated on
# text-embedding-3-small at 256 dimensions, where loosely related cards sit near 0.45 and good ones at 0.55 to 0.75.
# Cards without a vector keep their keyword score. YFINDER_SEMANTIC=0 turns it off.
SEMANTIC = os.environ.get("YFINDER_SEMANTIC", "1") != "0"
COS_FLOOR, COS_FULL, SEM_SCALE, LEX_MIN = 0.42, 0.72, 8.0, 0.6


def hybrid(lex: float, cos: float | None) -> float:
    if cos is None:
        return lex
    close = min(1.0, max(0.0, (cos - COS_FLOOR) / (COS_FULL - COS_FLOOR)))
    return lex * (LEX_MIN + (1 - LEX_MIN) * close) + SEM_SCALE * close


def _passes(it: dict, kind: str, access: str, source: str) -> bool:
    return ((kind == "any" or it.get("kind", "dataset") == kind) and (access == "any" or it.get("access_class") == access)
            and (source == "any" or source.lower() in (it.get("source") or "").lower()))
MAX_HARVESTED = 3
WEAK = 0.3
FILE_TITLE = re.compile(r"[\w.-]*_[\w.-]*")  # no spaces and at least one underscore
# Half of the university map-library cards are maps drawn before 1950 (fire-insurance atlases, old topographic
# sheets): first-rate for history, noise for today's data. They count half unless the study is about the past.
HISTORY = re.compile(r"histor|archiv|sanborn|fire insurance|centur|colonial|\b1[5-8]\d\ds?\b|\b19[0-4]\ds?\b|\b(old|early|past)\b")


def about_the_past(phrase: str, scope: dict | None) -> bool:
    m = re.match(r"\s*(\d{4})", str((scope or {}).get("time_start") or ""))
    return bool(HISTORY.search(phrase)) or bool(m and int(m.group(1)) < 1950)


def old_map(it: dict) -> bool:
    t = it.get("t1") or it.get("t0")
    return isinstance(t, (int, float)) and t < 1950


NOWHERE = {"", "global", "world", "worldwide", "international", "multiple", "various", "unknown"}


SERVICE_LAYER = re.compile(r"^https://[^?#]+/(FeatureServer|MapServer)(/\d+)?/?$", re.I)


def drawable_service(it: dict) -> bool:
    """Whether a public catalog service can be drawn by map_catalog_layer."""
    from . import services
    return bool(services.available(it))


def series_key(it: dict) -> str:
    """Provider plus the first three title words: versions and siblings of one product share it."""
    words = re.findall(r"[a-z0-9]+", (it.get("title") or "").lower())[:3]
    return (it.get("provider") or "").lower().strip() + "|" + " ".join(words)


def place_weight(it: dict, scope: dict | None) -> float:
    """Harvested cards with no extent: keep one whose region names the study place, weight down one that names
    another place, and weight down the rest a little (the fit check cannot see where they are)."""
    if not scope or not scope.get("bbox") or it.get("bbox"):
        return 1.0
    region = (it.get("region") or "").lower().strip()
    if region in NOWHERE:
        return 0.75
    place = (scope.get("extent_name") or "").lower()
    names = [w for w in re.split(r"[,;/]+", region) if w.strip()]
    return 1.0 if any(n.strip() in place for n in names) else 0.35

STOP = set("""a an and are as at be by for from has have how i in into is it its me my of on or our over
that the their them these this those to was we what when where which who why will with would can could do does
data dataset datasets using use used study studies research want need about between across per vs than more most
find get show map maps some any all each like""".split())

# Query expansion. Keys and values are phrases; expansion terms get a lower weight.
SYNONYMS = {
    "pm2.5": "pm25 particulate air pollution aerosol", "pm25": "particulate air pollution aerosol",
    "air quality": "pollution pm25 ozone no2 aerosol", "pollution": "air quality pm25 emissions",
    "smoke": "wildfire aerosol aod fire", "wildfire": "fire burn smoke burned area",
    "heat": "temperature land surface temperature lst thermal", "temperature": "heat climate weather lst",
    "tree": "canopy forest vegetation", "trees": "canopy forest vegetation", "canopy": "tree forest vegetation lidar",
    "green": "vegetation ndvi park canopy", "greenness": "ndvi vegetation", "vegetation": "ndvi evi greenness land cover",
    "mosquito": "vector larval standing water wetland breeding", "larval": "mosquito standing water breeding habitat",
    "standing water": "surface water ponds wetlands depressions", "water": "surface water hydrology lakes rivers",
    "flood": "flooding inundation floodplain sea level storm surge", "flooding": "flood inundation floodplain",
    "sea level": "coastal inundation slr tide", "coastal": "coast shoreline sea level",
    "income": "socioeconomic poverty acs demographics", "poverty": "income socioeconomic acs",
    "race": "ethnicity demographics census acs", "demographics": "population census acs age race",
    "population": "demographics census people gridded", "housing": "homes rent units zoning parcels permits",
    "zoning": "land use regulation housing districts parcels", "parcel": "parcels property assessor cadastral",
    "mobility": "foot traffic movement visits travel smartphone", "foot traffic": "mobility visits poi",
    "commute": "commuting travel work lodes", "transit": "bus rail transportation gtfs",
    "street view": "street level imagery mapillary panorama", "imagery": "satellite aerial image photo",
    "satellite": "imagery remote sensing sentinel landsat", "aerial": "imagery orthophoto naip",
    "drone": "uav aerial very high resolution", "elevation": "dem terrain lidar topography",
    "lidar": "elevation point cloud dem canopy height", "terrain": "elevation slope dem",
    "land cover": "landcover land use classification", "land use": "land cover zoning",
    "crops": "agriculture cropland farming", "agriculture": "crops cropland farming",
    "health": "disease public health chronic outcomes", "asthma": "respiratory health places",
    "malaria": "mosquito vector disease", "disease": "health epidemiology",
    "species": "biodiversity occurrences wildlife", "biodiversity": "species ecology habitat",
    "roads": "streets network transportation osm", "buildings": "footprints structures",
    "schools": "education facilities", "hospitals": "health care facilities",
    "historical": "historic old maps archive", "maps": "cartographic map sheets",
    "bonds": "municipal finance debt", "climate": "weather temperature precipitation projections",
    "rain": "precipitation rainfall", "rainfall": "precipitation rain", "precipitation": "rainfall rain",
    "nighttime lights": "night lights viirs radiance", "night lights": "nighttime lights viirs",
    "voters": "elections voting turnout", "elections": "voters voting",
    "solar": "rooftop irradiance energy", "energy": "electricity power solar",
}

FIELD_WEIGHTS = (("title", 3), ("keywords", 2), ("description", 1), ("provider", 1), ("source", 1))


_SENSOR = re.compile(r"\b(sentinel|landsat|goes|noaa|terra|aqua|naip|hls|s|l)[\s_-]?(\d{1,2})\b")
_COMPOUND = re.compile(r"\b([a-z]{2,})-(\d{1,2}[a-z]?)\b")


OES_PLURALS = {"mosquitoes", "potatoes", "tomatoes", "volcanoes", "tornadoes", "heroes", "echoes", "mangoes",
               "buffaloes", "torpedoes", "cargoes", "dominoes"}


def tokens(text: str) -> list[str]:
    t = (text or "").lower().replace("pm2.5", "pm25").replace("pm 2.5", "pm25")
    # Keep sensor and product names whole ("Sentinel-2" -> sentinel2) so they do not match Sentinel-3.
    t = _SENSOR.sub(lambda m: f" {m.group(1)}{m.group(2)} ", t)
    t = _COMPOUND.sub(lambda m: f" {m.group(1)}{m.group(2)} {m.group(1)} ", t)
    out = []
    for w in re.findall(r"[a-z0-9]+", t):
        if w in STOP or len(w) < 2:
            continue
        if len(w) > 4 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif w in OES_PLURALS:  # mosquitoes -> mosquito (shoes and canoes only lose the s)
            w = w[:-2]
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


class Catalog:
    def __init__(self, items: list[dict], meta: dict | None = None):
        self.items = items
        self.meta = meta or {}
        self.by_id = {i["id"]: i for i in items}
        self.docs: list[Counter] = []
        df: Counter = Counter()
        for it in items:
            c: Counter = Counter()
            for field, w in FIELD_WEIGHTS:
                for tok in tokens(str(it.get(field, ""))):
                    c[tok] += w
            self.docs.append(c)
            df.update(c.keys())
        self.N = len(items)
        self.avgdl = sum(sum(d.values()) for d in self.docs) / max(1, self.N)
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()}

    def _expand(self, query: str) -> dict[str, float]:
        q = query.lower()
        weights: dict[str, float] = {}
        for t in tokens(q):
            weights[t] = max(weights.get(t, 0), 1.0)
        for phrase, extra in SYNONYMS.items():
            if re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", q):
                for t in tokens(extra):
                    weights[t] = max(weights.get(t, 0), 0.45)
        return weights

    def search(self, query: str, kind: str = "any", access: str = "any", limit: int = 10,
               scope: dict | None = None, source: str = "any", semantic: bool = True) -> list[dict]:
        q = self._expand(query)
        if not q:
            return []
        phrase = re.sub(r"\s+", " ", query.lower()).strip()
        k1, b = 1.2, 0.75
        vec = vectors.shared() if SEMANTIC and semantic else None
        qv = vectors.query_vector(query) if vec is not None and len(vec) else None
        sem = vec.similarity(qv, [it["id"] for it in self.items]) if qv is not None else {}
        idx = Index()
        # Harvested cards close in meaning: worldwide, and inside the study area when there is one. Each is a scan of
        # every vector, so neither runs when the filters rule out every harvested card (a method search, say).
        near = []
        if qv is not None and idx.may_hold(kind, access, source):
            near = vec.nearest(qv, k=150)
            if (scope or {}).get("bbox"):
                near += vec.nearest(qv, k=80, bbox=scope["bbox"])
            sem.update({cid: c for cid, c in near if c > sem.get(cid, -1)})
        scored = []
        for i, d in enumerate(self.docs):
            it = self.items[i]
            if kind != "any" and it.get("kind", "dataset") != kind:
                continue
            if access != "any" and it.get("access_class") != access:
                continue
            if source != "any" and source.lower() not in (it.get("source") or "").lower():
                continue
            dl = sum(d.values())
            s = 0.0
            for t, w in q.items():
                f = d.get(t)
                if f:
                    s += w * self.idf.get(t, 0) * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / self.avgdl))
            s = hybrid(s, sem.get(it["id"]))
            if s <= 0:
                continue
            title = (it.get("title") or "").lower()
            if len(phrase) > 4 and phrase in title:  # the query as a phrase in the title: "GDP per capita (current US$)"
                s *= 1.5 if title.startswith(phrase) else 1.2
            if it.get("source") == "Curated":
                s *= 1.35
            elif it.get("source") == "GEE community catalog":  # short cards, community-made: rank below official ones
                s *= 0.85
            elif it.get("source") == "World Bank WDI":  # national statistics: context for most geospatial questions
                s *= 0.9
            scored.append((s, i))
        scored.sort(reverse=True)
        out = []
        for s, i in scored[: max(limit * 4, 40)]:
            it = self.items[i]
            f = fit.assess(it, scope) if scope and it.get("kind", "dataset") == "dataset" else None
            if f:
                s *= {"good": 1.15, "likely": 1.08, "partial": 1.0, "poor": 0.55}.get(f["overall"], 0.95)
            out.append((s, it, f))
        # Re-score a bounded set of FTS candidates using the same query terms. Existing
        # catalog IDF keeps scores comparable and preserves established curated ranking.
        unseen_idf = math.log(1 + (self.N + 0.5) / 0.5)
        past = about_the_past(phrase, scope)
        cands = idx.search(q, kind=kind, access=access, source=source, limit=max(limit * 8, 100), bbox=(scope or {}).get("bbox"))
        if qv is not None:
            have = {it["id"] for it in cands}
            extra = [cid for cid, c in near if cid not in have and cid not in self.by_id and c > COS_FLOOR]
            cands += [it for it in idx.get_many(extra) if _passes(it, kind, access, source)]
            sem.update(vec.similarity(qv, [it["id"] for it in cands if it["id"] not in sem]))
        for it in cands:
            d = Counter()
            for field, weight in FIELD_WEIGHTS:
                for tok in tokens(str(it.get(field, ""))):
                    d[tok] += weight
            dl = sum(d.values())
            score = hybrid(sum(w * self.idf.get(t, unseen_idf) * d[t] * (k1 + 1) /
                               (d[t] + k1 * (1 - b + b * dl / max(self.avgdl, 1))) for t, w in q.items() if d[t]),
                           sem.get(it["id"])) * HARVEST_WEIGHT
            if FILE_TITLE.fullmatch(it.get("title") or ""):  # "M_proposal_gdb": often a working file, sometimes a real
                score *= 0.75                              # town layer ("waterbury_parcels"), so only a light penalty
            score *= place_weight(it, scope)
            if not past and old_map(it):
                score *= 0.5
            title = (it.get("title") or "").lower()
            if len(phrase) > 4 and phrase in title:
                score *= 1.5 if title.startswith(phrase) else 1.2
            f = fit.assess(it, scope) if scope else None
            if f:
                score *= {"good": 1.15, "likely": 1.08, "partial": 1.0, "poor": 0.55}.get(f["overall"], 0.95)
            out.append((score, it, f))
        out.sort(key=lambda x: -x[0])
        result, seen_urls, seen_titles = [], set(), set()
        # Prefer an existing card's metadata when two catalogs describe the same dataset.
        base_urls, base_titles = set(), set()
        for _, it, _ in out:
            if it["id"] in self.by_id:
                u, t = dedup_keys(it)
                if u:
                    base_urls.add(u)
                base_titles.add(t)
        # A search limited to one harvested source browses that source: no cap there. Elsewhere harvested cards take
        # at most MAX_HARVESTED places while good long-standing matches remain; weak ones (under WEAK of the best
        # score, such as a World Bank table that shares one word) give their places to further harvested cards.
        cap = limit if source != "any" else MAX_HARVESTED
        top = out[0][0] if out else 0
        n_harvested, series, extra, weak = 0, set(), [], []
        for score, it, f in out:
            u, t = dedup_keys(it)
            harvested = it["id"] not in self.by_id
            if harvested and ((u and u in base_urls) or t in base_titles):
                continue
            if (u and u in seen_urls) or t in seen_titles:
                continue
            if it.get("source") != "Curated" and source == "any":  # one card per series ("YCEO Surface Urban
                k = series_key(it)                                   # Heat Islands" comes in six versions)
                if k in series:
                    continue
                series.add(k)
            if harvested:
                if n_harvested >= cap:
                    extra.append((score, it, f))
                    continue
                n_harvested += 1
            elif score < WEAK * top:
                weak.append((score, it, f))
                continue
            if u:
                seen_urls.add(u)
            seen_titles.add(t)
            result.append(dict(card(it, f), score=round(score, 2)))
            if len(result) >= limit:
                return result
        for score, it, f in extra + weak:
            result.append(dict(card(it, f), score=round(score, 2)))
            if len(result) >= limit:
                break
        return result

    def get(self, cid: str) -> dict | None:
        return self.by_id.get(cid) or Index().get(cid)

    def metadata(self):
        counts = Index().counts()
        meta = dict(self.meta)
        meta['counts'] = dict(meta.get('counts', {}))
        meta['counts']['total'] = len(self.items) + sum(counts.values())
        meta['harvest_sources'] = counts
        try:  # the public catalogs are rebuilt every night; the curated build date alone looks stale
            ix = Index().path
            if ix.exists():
                meta['index_updated'] = dt.date.fromtimestamp(ix.stat().st_mtime).isoformat()
        except OSError:
            pass
        return meta

    def browse(self, source, kind='any', access='any', limit=150, offset=0):
        """The cards of one source or filter in a fixed order, so pages follow on: core cards first (small groups
        before big ones, e.g. GeoLibre's 6 services before its 105 maps, then by title), then harvested ones."""
        items = [it for it in self.items if (source == 'any' or source.lower() in (it.get('source') or '').lower())
                 and (kind == 'any' or it.get('kind', 'dataset') == kind)
                 and (access == 'any' or it.get('access_class') == access)]
        size = {}
        for it in items:
            size[it.get('source')] = size.get(it.get('source'), 0) + 1
        items.sort(key=lambda it: (size[it.get('source')], it.get('source') or '', it.get('title') or ''))
        page = items[offset:offset + limit]
        if len(page) < limit:
            page += Index().search([], source=source, kind=kind, access=access, limit=limit - len(page),
                                   offset=max(0, offset - len(items)))
        return page


def fmt_res(m) -> str:
    if not m:
        return ""
    return fit._fmt_res(float(m))


def card(it: dict, f: dict | None = None) -> dict:
    """Compact, model- and UI-friendly view of a catalog item."""
    from .arcgis_access import blocked_reason
    c = {
        "id": it["id"], "kind": it.get("kind", "dataset"), "title": it.get("title"), "source": it.get("source"),
        "provider": it.get("provider"), "description": (it.get("description") or "")[:240],
        "access": it.get("access"), "access_class": it.get("access_class"), "url": it.get("url"),
    }
    for key in ('access_evidence', 'access_checked_at'):
        if it.get(key):
            c[key] = it[key]
    if c["kind"] == "dataset":
        if it.get('service_url'):
            c['service_url'] = it['service_url']
        c.update({"region": it.get("region"), "time": it.get("time"), "resolution": fmt_res(it.get("res_m")),
                  "unit": it.get("unit"), "type": it.get("type")})
        if it.get("thumbnail"):
            c["thumbnail"] = it["thumbnail"]
        if it.get("stac"):
            c["stac_collection"] = it["stac"]["collection"]
        if blocked_reason(it):
            c['map_note'] = blocked_reason(it)
        elif it.get("geolibre"):  # a GeoLibre gallery map: drawable here, styled original in GeoLibre
            c["map"] = bool(it["geolibre"].get("mappable"))
            c["viewer"] = it["geolibre"].get("viewer")
        elif it.get("service") or drawable_service(it):
            c["map"] = True
        if it.get("gee_parts"):
            c["parts"] = it["gee_parts"]
        if it.get("data_type") == "table":
            c["data_type"] = "table"
    if it.get("yale_note"):
        c["yale_note"] = it["yale_note"]
    if it.get("kind") == "method":
        c.update({"inputs": it.get("inputs"), "pitfalls": it.get("pitfalls"), "tools": it.get("tools")})
    if f:
        c["fit"] = f
    return c


_lock = threading.Lock()
_catalog: Catalog | None = None


def load() -> Catalog:
    global _catalog
    with _lock:
        if _catalog is None:
            path = DATA_DIR / "catalog.json"
            if path.exists():
                raw = json.loads(path.read_text(encoding="utf-8"))
                _catalog = Catalog(raw["items"], raw.get("meta"))
            else:  # fall back to the curated cards so the app still runs before a build
                cur = json.loads((DATA_DIR / "curated.json").read_text(encoding="utf-8"))
                items = []
                for k in ("datasets", "tools", "methods"):
                    for c in cur[k]:
                        items.append(dict(c, source="Curated"))
                _catalog = Catalog(items, {"built": "curated only"})
        return _catalog
