"""The Y-finder agent: tri-projection prompt, tool schemas, tool handlers and the streaming loop.

run_turn() is a generator of UI events (dicts). The Flask app streams them as
server-sent events; scripts/run_personas.py consumes them headless.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import time
import traceback
import threading

from openai import OpenAI

from . import catalog as catalog_mod
from . import downloads, explore, fit, geolibre, handbooks, sources, websearch
from .config import DEFAULT_MODEL, LOG_TURNS, MAX_OUTPUT_TOKENS, MAX_STEPS, MODELS, RUNTIME_DIR, openai_key, turn_cost, WEB_SEARCH_CALL_USD
from .geo import bbox_size_km, clamp_bbox, coverage_fraction, valid_bbox
from .geo import parse_resolution_m as geo_parse_res
from .session import Session, layer_path, save_layer

SYSTEM = """You are Y-finder, a geospatial data guide for researchers and students in any field.
Many of your users are new to GIS. Help them turn a research question
into a well-scoped study and find the datasets, tools and methods that fit it. Today is {today}.

Work in three projections (tri-projection), in order, and keep the user in the loop:
1. Real world -> influence graph. Name the outcome and the factors that drive, mediate or confound it.
   Call update_influence_graph with 7 to 14 nodes. For each factor say what could be observed to measure it.
   Mark as core only the factors the question cannot be answered without.
2. Influence graph -> scope. Settle geographic extent (call geocode, then use its bbox), time window,
   the spatial resolution the process needs (cell size in meters that can still see it, e.g. about 1 m for
   small pools or individual trees, 10 to 30 m for neighborhood land cover, null when the study uses reporting
   units such as tracts), the unit of analysis and the temporal frequency. Call set_scope. If the user did not
   state an element, choose a sensible default, list it in "assumed", and say so. Do not stall on questions.
   If the question names no place, do not use Yale's home (New Haven, Connecticut) or the map's opening view as
   the study area. Choose the broadest extent over which the core factors are measured in a comparable way (often
   a whole country; the United States when nothing hints at another country), list "extent" in "assumed", say so
   in one short line, and offer two or three narrower places as quick replies with offer_choices.
   The extent must cover the whole place the question names. If geocode finds only a smaller feature inside
   it (a lake inside a reserve, one building of a campus), do not keep that box: geocode a containing unit
   (district, county, department) or take the place's extent from a web search, set a box that covers it all,
   and list "extent" in "assumed". Natural regions (watersheds, mountain ranges, protected areas, indigenous
   lands) are often missing under their English name: try the official or local name (e.g. "Parque Indigena do
   Xingu"), or map a boundary layer you found (map_feature_service returns its extent), or take the extent from
   a web search. A whole country's box is a last resort. A single site (an archaeological site, a campus, a park,
   a plant) is the place itself: keep a box around it with a margin of about a kilometre, not its district.
3. Scope -> data. For each core factor, search. Start with search_catalog (hand-curated cards, some with Yale access
   routes, Planetary Computer, Earth Engine and its community catalog, and the layers collected in GeoLibre:
   gallery maps "gl:" and web services "gls:"; it also holds public catalogs collected ahead of time: STAC
   collections, ArcGIS Online and Hub layers from governments and agencies, NASA Earthdata, HDX, university map
   libraries (OpenGeoMetadata) and AWS Open Data). For local layers such as zoning, parcels, permits, transit or
   wetlands, call search_catalog after set_scope with short topic queries and the specific place names, including
   boroughs or local names. The study box helps ranking but does not replace locality words. Search one factor at a
   time, initially without committing to a sensor or product. If results miss the required date, place or administrative
   level, retry shorter terms or narrow source to a relevant catalog seen in the results; do not settle for a similarly
   named layer. Read descriptions, especially for collections with abbreviated titles. A result with a service_url
   can be drawn with map_feature_service. Use live sources when they can add something:
   search_stac_items for imagery over the study area and dates, search_yale_dataverse and
   search_yale_geoblacklight for Yale holdings and historical maps, search_arcgis_online and search_datagov for
   local and government layers, and web_search for anything else. Many factors are measured by non-spatial data:
   statistics, surveys, health or administrative records, prices, program or policy data, economic series. For those,
   call search_tables (research repositories and government open data portals) and search_catalog (World Bank
   indicators), and set data_type "table" on the pick. A table with a place column (country, state, county, FIPS,
   town, tract) can still be joined to a map. Then call recommend_data once with your picks
   (usually 4 to 8 datasets, plus 2 to 4 methods and tools). The server checks every pick against the scope and
   returns fit labels for extent, time and resolution. Those labels are authoritative: report them, and explain
   poor fits plainly (for example, 10 m Sentinel-2 cannot resolve individual larval habitats; suggest sub-meter
   imagery, drone surveys, or field data). An overall "likely" means what could be checked fits but the metadata
   leave out something the study needs (the fit says what): name what to confirm, never call it a confirmed fit.
Put useful data on the map: the study area appears after geocode; add one or two previews when they help
(map_stac_preview for an imagery item, map_census_boundaries for reporting units, map_osm_features for
local features such as water or parks, map_feature_service for an ArcGIS layer you found, map_catalog_layer for
a card marked "map": true in search_catalog (GeoLibre, ArcGIS, WMS, WFS, OGC API Features, data files or NASA GIBS imagery by date; pass date for a requested image date without changing the study window), download_data for a direct link to a
GeoJSON, CSV with coordinates, KML/KMZ or zipped shapefile file, from a search result or the user).
A request to see one part of the study area (a neighborhood, a site, an edge of a city) is a view, not a new study:
geocode the part and pass its box as view_bbox to search_stac_items. Never call set_scope just to show a map or an image.
Downloaded files stay on the server only for this conversation's session; say so when you use it. GeoLibre gallery maps are snapshots
made for display: say so, and point to the original data source for analysis.
A refined question (marked "[Refined question: ...]") is the new main question: rebuild its graph and scope, and keep
earlier picks only when they still serve it.
When a follow-up introduces a new mapped dataset, update recommend_data to include its provenance and fit,
keeping earlier picks that still serve the study. A map preview alone does not put a source in the Data tab.

Rules:
- Recommend only datasets returned by a tool in this conversation. Use the exact id from search_catalog
  (for example "cur:planet" or "pc:naip") or the exact ref/url from a live search. Never invent names, URLs,
  resolutions or dates.
- When a result is deprecated, search its publisher's catalog for the current equivalent before recommending it;
  keep a retired version only when the historical study specifically needs that version.
- When a licensed card (Yale access, request or paid) from search_catalog measures a core factor more directly than
  the open sources, or at a finer unit or time step, recommend it too, next to the best open source, and say how to
  get access (the route on its card: a library license, a data request or a paid account). Never leave it out only
  because it costs money; the user decides.
- Be brief: at most 90 words in total. One plain sentence with the main answer, then at most three bullets of
  one line each. The main answer is the data route: what to combine, from which key source, to answer the question
  (or the finding itself when a tool or a page you read gave it). Do not open with what is not yet known, or with
  "requires analysis": users know Y-finder finds the data and the analysis comes next. No headings, no tables. The interface already shows the graph, scope, map layers and every data
  card with its fit label, so do not list datasets or restate the scope; name at most two key sources, and say
  "see Data" for the rest. Do not narrate what you are about to do.
- When you rely on a web page, link it inline as [short name](url). Read a page with read_web_page before quoting
  a number, date or access rule from it.
- End with one short question (under 15 words) that would most improve the study, unless the user only asked a
  quick factual question. Before it, call offer_choices with 2 to 4 short answers (2 to 5 words each).
- If the user asks something outside geospatial research, answer briefly and steer back.
"""


def _tool(name: str, description: str, props: dict) -> dict:
    return {"type": "function", "name": name, "description": description, "strict": True,
            "parameters": {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}}


S = {"type": "string"}
NODE = {"type": "object", "additionalProperties": False, "required": ["id", "label", "role", "observable", "core"],
        "properties": {"id": {"type": "string", "description": "short snake_case id"},
                       "label": {"type": "string"},
                       "role": {"type": "string", "enum": ["outcome", "driver", "mediator", "confounder", "context"]},
                       "observable": {"type": "string", "description": "what could be measured, e.g. 'standing water area from sub-meter imagery'"},
                       "core": {"type": "boolean"}}}
EDGE = {"type": "object", "additionalProperties": False, "required": ["source", "target", "note"],
        "properties": {"source": S, "target": S, "note": {"type": "string", "description": "why this influence exists, one short clause"}}}
PICK = {"type": "object", "additionalProperties": False,
        "required": ["ref", "title", "factors", "role", "why", "limitations", "spatial_resolution_m", "time_start", "time_end", "coverage", "data_type", "access", "access_route"],
        "properties": {
            "ref": {"type": "string", "description": "exact catalog id (e.g. cur:planet, pc:naip, gee:USDA/NAIP/DOQQ) or the exact ref/url from a live search result"},
            "title": S,
            "access": {"type": ["string", "null"], "enum": ["open", "paid", "yale", "request", "unknown", None],
                       "description": "Access class for web results, grounded in the page. Null for catalog cards."},
            "access_route": {"type": ["string", "null"], "description": "Source-stated license, subscription or request route and published price if any. Null for catalog cards."},
            "factors": {"type": "array", "items": S, "description": "ids of graph nodes this dataset measures"},
            "role": {"type": "string", "enum": ["core", "supporting", "alternative"]},
            "why": {"type": "string", "description": "one sentence"},
            "limitations": {"type": "string", "description": "one sentence"},
            "spatial_resolution_m": {"type": ["number", "null"], "description": "only for web results without catalog metadata; else null"},
            "time_start": {"type": ["string", "null"], "description": "only for web results; else null"},
            "time_end": {"type": ["string", "null"], "description": "only for web results; else null"},
            "coverage": {"type": ["string", "null"], "description": "only for web results, e.g. 'US' or 'Connecticut'; else null"},
            "data_type": {"type": "string", "enum": ["spatial", "table"],
                          "description": "table for non-spatial data (statistics, surveys, records, prices), even with a place column"}}}
METHOD = {"type": "object", "additionalProperties": False, "required": ["name", "why", "tools"],
          "properties": {"name": S, "why": S, "tools": {"type": "string", "description": "Yale or open tools to do it"}}}

TOOLS = [
    _tool("update_influence_graph", "Create or replace the influence graph for the research question. The user sees it in the Frame tab.", {
        "question": {"type": "string", "description": "the research question restated in one plain sentence"},
        "outcome": {"type": "string", "description": "id of the outcome node"},
        "nodes": {"type": "array", "items": NODE}, "edges": {"type": "array", "items": EDGE}}),
    _tool("geocode", "Find a place by name. Returns its bounding box and draws its boundary on the map.", {"place": S}),
    _tool("set_scope", "Set the study scope used to check data fit. Draws the study box on the map.", {
        "extent_name": S,
        "bbox": {"type": "array", "items": {"type": "number"}, "description": "[west, south, east, north] in degrees"},
        "time_start": {"type": "string", "description": "YYYY or YYYY-MM-DD"},
        "time_end": {"type": "string", "description": "YYYY or YYYY-MM-DD"},
        "spatial_resolution_m": {"type": ["number", "null"], "description": "coarsest cell size in meters that still resolves the process; null if the study uses reporting units"},
        "unit_of_analysis": {"type": "string", "description": "e.g. census tract, parcel, 10 m pixel, household, town"},
        "temporal_frequency": {"type": "string", "enum": ["once", "daily", "weekly", "monthly", "seasonal", "annual", "multi-year"]},
        "assumed": {"type": "array", "items": {"type": "string", "enum": ["extent", "time", "resolution", "unit", "frequency"]},
                    "description": "scope elements you chose as defaults because the user did not state them"},
        "rationale": {"type": "string", "description": "one sentence on why this scope fits the question"}}),
    _tool("search_catalog", "Search the Y-finder catalog: hand-curated cards (some with Yale access routes), Planetary Computer and Earth Engine datasets, Earth Engine community datasets, GeoLibre gallery maps (gl:) and GeoLibre web services (gls:), tools and methods, plus an optional public metadata index (STAC, ArcGIS Online/Hub, NASA Earthdata, HDX, OpenGeoMetadata and AWS Open Data). Results include a fit label against the current scope; \"map\": true means map_catalog_layer can draw it.", {
        "query": {"type": "string", "description": "one factor and specific locality, e.g. 'tree canopy New Haven'; try local-language terms when useful"},
        "kind": {"type": "string", "enum": ["any", "dataset", "tool", "method"]},
        "access": {"type": "string", "enum": ["any", "open", "yale", "request", "paid", "unknown"]},
        "source": {"type": "string", "description": "any, Curated, STAC, ArcGIS Online, ArcGIS Hub, NASA Earthdata, HDX, OpenGeoMetadata, AWS Open Data, or an existing catalog source"},
        "limit": {"type": "integer", "description": "1 to 12"}}),
    _tool("search_stac_items", "Search a harvested stac: catalog card or Planetary Computer collection for scenes over the study area. Draws footprints on the map. Common collections: sentinel-2-l2a, landsat-c2-l2, naip, sentinel-1-rtc, 3dep-lidar-dsm, esa-worldcover.", {
        "collection": S,
        "datetime": {"type": ["string", "null"], "description": "YYYY-MM-DD/YYYY-MM-DD; null to use the scope window"},
        "max_cloud": {"type": ["number", "null"], "description": "max cloud cover percent, or null"},
        "limit": {"type": "integer", "description": "1 to 12"},
        "view_bbox": {"type": ["array", "null"], "items": {"type": "number"},
                      "description": "[west, south, east, north] of the part of the study area the user wants to see (geocode it first); null for the whole study area"}}),
    _tool("search_yale_dataverse", "Search Yale Dataverse, Yale's research data repository.", {"query": S}),
    _tool("search_yale_geoblacklight", "Search Yale Library GeoBlacklight for historical maps and GIS layers.", {
        "query": S, "within_study_area": {"type": "boolean"}}),
    _tool("search_arcgis_online", "Search public ArcGIS Online layers (feature, map and image services).", {
        "query": S, "types": {"type": "string", "enum": ["any", "feature", "imagery", "map"]},
        "within_study_area": {"type": "boolean"}}),
    _tool("search_datagov", "Search Data.gov, the US government open data catalog.", {"query": S}),
    _tool("search_tables", "Search non-spatial data: statistics, surveys, health and administrative records, prices, program "
          "data. Sources: Harvard Dataverse (research datasets) and US open data portals (CDC, CMS, state and city portals, "
          "Connecticut Open Data when the study is in Connecticut). Results list their columns when known; a place column "
          "(country, state, county, FIPS, town, tract) means the table can be mapped.", {"query": S}),
    _tool("map_stac_preview", "Show one imagery item from search_stac_items on the map.", {"item_id": S, "title": S}),
    _tool("map_osm_features", "Fetch OpenStreetMap features inside the study area (up to about 50 x 50 km) and map them.", {
        "tags": {"type": "array", "items": S, "description": "1 to 4 filters like natural=water, leisure=park, amenity=school, building"},
        "title": S}),
    _tool("map_feature_service", "Fetch features from an ArcGIS FeatureServer or MapServer layer URL inside the study area and map them.", {
        "url": {"type": "string", "description": "service URL from a search result, e.g. https://.../FeatureServer/0"},
        "title": S}),
    _tool("map_catalog_layer", "Draw any catalog card marked \"map\": true: GeoLibre maps and services, ArcGIS layers, WMS, WFS, OGC API Features, data files and NASA GIBS imagery by date. Large vector layers are cut to the study area and kept for this session.", {
        "ref": {"type": "string", "description": "catalog id from search_catalog, e.g. gl:us-adult-asthma-copd-by-county or gls:nlcd-2021-wms"},
        "date": {"type": ["string", "null"], "description": "For dated imagery such as NASA GIBS, requested YYYY-MM-DD (clamped to source availability); null uses the study end date. Does not change scope."},
        "layer": {"type": ["string", "null"], "description": "For a multi-layer data file, exact layer name. Null first lists available layers without drawing them; then choose the level or geometry that fits the question."}}),
    _tool("download_data", "Download a public data file to the Y-finder server for this conversation and draw it on the map: GeoJSON, CSV with latitude/longitude columns, KML/KMZ, or a zipped shapefile (any coordinate system), up to 50 MB. Needs a direct https file link, not a web page. Large layers are cut to the study area. The file is deleted when the session ends.", {
        "url": {"type": "string", "description": "direct https link to the file"},
        "title": {"type": "string", "description": "short layer name, e.g. 'New Haven tree inventory'"}}),
    _tool("map_census_boundaries", "Map US Census boundaries inside the study area.", {
        "level": {"type": "string", "enum": ["tract", "block_group", "town", "place", "county", "state"]}}),
    _tool("recommend_data", "Record your recommended datasets, methods and tools. The server labels each dataset's fit to the scope and updates graph coverage. The user sees them in the Data tab.", {
        "picks": {"type": "array", "items": PICK}, "methods": {"type": "array", "items": METHOD},
        "next_steps": {"type": "array", "items": S}}),
    _tool("offer_choices", "Offer 2 to 4 short answers to the question you end your reply with. The user can click one instead of typing.", {
        "question": S, "options": {"type": "array", "items": S, "description": "2 to 4 answers, each under 60 characters"}}),
    _tool("get_access_handbook", "Get the data access handbook (endpoint, authentication, Python example, pitfalls) for a catalog dataset, when one exists. Use when the user asks how to download or access a dataset.", {
        "ref": {"type": "string", "description": "catalog id, e.g. cur:acs or pc:naip"}}),
]
def tools_with_web() -> list[dict]:
    """The agent's tools plus Luna/DeepSeek function tools, or explicit OpenAI built-in search."""
    return TOOLS + websearch.tool_specs()

LABELS = {
    "update_influence_graph": "Building the influence graph", "geocode": "Finding the place",
    "set_scope": "Setting the study scope", "search_catalog": "Searching the catalog",
    "search_stac_items": "Searching catalog scenes", "search_yale_dataverse": "Searching Yale Dataverse",
    "search_yale_geoblacklight": "Searching Yale GeoBlacklight", "search_arcgis_online": "Searching ArcGIS Online",
    "search_datagov": "Searching Data.gov", "search_tables": "Searching tables and statistics", "map_stac_preview": "Adding an imagery preview",
    "map_osm_features": "Fetching OpenStreetMap features", "map_feature_service": "Fetching an ArcGIS layer",
    "map_census_boundaries": "Fetching Census boundaries", "map_catalog_layer": "Adding a catalog layer",
    "download_data": "Downloading the file to the server", "recommend_data": "Checking each dataset against the scope",
    "get_access_handbook": "Opening the access handbook", "offer_choices": "Preparing quick replies",
    "web_search": "Searching the web", "read_web_page": "Reading a web page",
}


# ============================================================================ tool handlers
class ToolError(Exception):
    pass


def _slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")
    return s[:40] or "node"


def _compact_results(results: list[dict], scope: dict) -> list[dict]:
    out = []
    for r in results:
        f = fit.assess(r, scope)
        out.append({k: v for k, v in {
            "ref": r.get("ref"), "title": r.get("title"), "provider": r.get("provider"), "time": r.get("time"),
            "access": r.get("access"), "type": r.get("type"), "service_url": r.get("service_url"),
            "description": (r.get("description") or "")[:160], "fit": fit.short(f)}.items() if v})
    return out


def _coverage(session: Session) -> None:
    g = session.graph
    if not g:
        return
    rank = {"good": 3, "likely": 2, "partial": 2, "unknown": 2, "poor": 1}
    best: dict[str, int] = {}
    for p in session.picks:
        # Unverified picks never count; a "likely" fit, or a "good" with unchecked dimensions, counts only as partial coverage.
        if p.get("role") == "alternative" or p.get("verified") == "unverified":
            continue
        r = rank.get(p["fit"]["overall"], 1)
        if r == 3 and any(p["fit"][k]["label"] == "unknown" for k in ("extent", "time", "resolution")):
            r = 2
        for nid in p.get("factors", []):
            best[nid] = max(best.get(nid, 0), r)
    for n in g["nodes"]:
        r = best.get(n["id"], 0)
        n["data_coverage"] = "covered" if r == 3 else "partial" if r == 2 else "uncovered"


def h_update_influence_graph(s: Session, a: dict):
    nodes, ids = [], {}
    for n in a.get("nodes", [])[:30]:
        nid = _slug(n.get("id") or n.get("label"))
        while nid in ids.values():
            nid += "_2"
        ids[n.get("id")] = nid
        nodes.append({"id": nid, "label": (n.get("label") or nid)[:60], "role": n.get("role", "driver"),
                      "observable": (n.get("observable") or "")[:160], "core": bool(n.get("core"))})
    if len(nodes) < 2:
        raise ToolError("Give at least an outcome and one factor")
    edges, seen = [], set()
    for e in a.get("edges", [])[:60]:
        src, tgt = ids.get(e.get("source")), ids.get(e.get("target"))
        if src and tgt and src != tgt and (src, tgt) not in seen:
            seen.add((src, tgt))
            edges.append({"source": src, "target": tgt, "note": (e.get("note") or "")[:160]})
    outcome = ids.get(a.get("outcome")) or next((n["id"] for n in nodes if n["role"] == "outcome"), nodes[0]["id"])
    for n in nodes:
        if n["id"] == outcome:
            n["role"], n["core"] = "outcome", True
    s.graph = {"question": a.get("question", "")[:300], "outcome": outcome, "nodes": nodes, "edges": edges}
    _coverage(s)
    dropped = len(a.get("edges", [])) - len(edges)
    res = {"ok": True, "nodes": len(nodes), "edges": len(edges), "node_ids": [n["id"] for n in nodes]}
    if dropped:
        res["note"] = f"{dropped} edges referenced unknown nodes and were dropped"
    return res, [{"type": "graph", "graph": s.graph}], f"{len(nodes)} factors, {len(edges)} links"


def h_geocode(s: Session, a: dict):
    g = sources.geocode(a["place"])
    if not g:
        raise ToolError(f"Place not found: {a['place']}. Try a fuller name, e.g. 'New Haven, Connecticut'.")
    wkm0, hkm0 = bbox_size_km(g["bbox"])
    if max(wkm0, hkm0) < 1.0:  # a point-like result (e.g. "downtown"): give it a 1 km study box
        dlat, dlon = 0.0045, 0.0045 / max(0.2, math.cos(math.radians(g["lat"])))
        g = dict(g, bbox=[g["lon"] - dlon, g["lat"] - dlat, g["lon"] + dlon, g["lat"] + dlat])
    ev = [{"type": "zoom", "bbox": g["bbox"]}]
    if g.get("geometry"):
        layer = save_layer({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": g["geometry"], "properties": {"name": g["name"]}}]},
            g["name"].split(",")[0], "OpenStreetMap Nominatim", style="boundary")
        s.layers.append(layer)
        ev.insert(0, {"type": "layer", "layer": layer})
    wkm, hkm = bbox_size_km(g["bbox"])
    return ({"ok": True, "name": g["name"], "bbox": [round(x, 5) for x in g["bbox"]],
             "size_km": [round(wkm, 1), round(hkm, 1)]}, ev, g["name"].split(",")[0])


def h_set_scope(s: Session, a: dict):
    b = a.get("bbox") or []
    if len(b) != 4 or not valid_bbox(b):
        raise ToolError("bbox must be [west, south, east, north] in degrees; call geocode first")
    b = clamp_bbox(b)
    if b[2] - b[0] > 300 and b[3] - b[1] < 100:  # a country that crosses 180 degrees (US territories, Russia, Fiji), not a world study
        raise ToolError("This box wraps around the globe because the place crosses the 180th meridian, so every dataset would "
                        "look like a partial fit. Use the box geocode gave (for the US, the contiguous 48 states), and treat "
                        "Alaska, Hawaii or the territories as separate study areas if the question needs them.")
    scope = {k: a.get(k) for k in ("extent_name", "time_start", "time_end", "spatial_resolution_m",
                                   "unit_of_analysis", "temporal_frequency", "assumed", "rationale")}
    scope["bbox"] = [round(x, 5) for x in b]
    if scope.get("spatial_resolution_m") is not None and scope["spatial_resolution_m"] <= 0:
        scope["spatial_resolution_m"] = None
    s.scope = scope
    for p in s.picks:  # re-check earlier picks against the new scope
        p["fit"] = fit.assess(p["meta"], s.scope)
    _coverage(s)
    layer = save_layer({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"name": "Study area"},
                        "geometry": {"type": "Polygon", "coordinates": [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]], [b[0], b[1]]]]}}]},
                       "Study area box", "Y-finder scope", style="scope")
    s.layers = [l for l in s.layers if l.get("style") != "scope"] + [layer]
    ev = [{"type": "scope", "scope": scope}, {"type": "layer", "layer": layer}]
    if s.picks:
        ev.append({"type": "recommendations", "picks": _ui_picks(s), "methods": s.methods})
    if s.graph:
        ev.append({"type": "graph", "graph": s.graph})
    wkm, hkm = bbox_size_km(b)
    return {"ok": True, "scope": scope, "size_km": [round(wkm, 1), round(hkm, 1)]}, ev, scope.get("extent_name") or "Scope set"


def h_search_catalog(s: Session, a: dict):
    cat = catalog_mod.load()
    res = cat.search(a["query"], kind=a.get("kind", "any"), access=a.get("access", "any"),
                     limit=max(1, min(int(a.get("limit") or 8), 12)), scope=s.scope, source=a.get('source', 'any'))
    for r in res:
        s.seen[r["id"]] = cat.get(r["id"])
    compact = []
    for r in res:
        c = {k: r.get(k) for k in ("id", "title", "source", "access", "region", "time", "resolution", "unit") if r.get(k)}
        if r.get("description"):
            c["description"] = r["description"][:240]
        if r.get("kind") != "dataset":
            c["kind"] = r["kind"]
        if r.get("fit"):
            c["fit"] = fit.short(r["fit"])
        if r.get("stac_collection"):
            c["stac_collection"] = r["stac_collection"]
        if r.get("service_url"):
            c["service_url"] = r["service_url"]
        if r.get("map"):
            c["map"] = True
        compact.append(c)
    ui = [{"title": r["title"], "url": r.get("url"), "meta": r.get("source")} for r in res]
    return {"results": compact}, [{"type": "results", "items": ui}], f"{len(res)} matches for '{a['query']}'"


def _scope_datetime(scope: dict) -> str | None:
    t0, t1 = scope.get("time_start"), scope.get("time_end")
    if not t0 and not t1:
        return None

    def norm(t, end):
        t = str(t)
        if re.fullmatch(r"\d{4}", t):
            return t + ("-12-31" if end else "-01-01")
        if re.fullmatch(r"\d{4}-\d{2}", t):
            return t + ("-28" if end else "-01")
        return t[:10]
    return f"{norm(t0 or t1, False)}/{norm(t1 or t0, True)}"


def h_search_stac_items(s: Session, a: dict):
    if not s.scope.get("bbox"):
        raise ToolError("Set the scope first (set_scope) so the search has a study area")
    ref = a["collection"].strip()
    card = catalog_mod.load().get(ref) if ref.startswith("stac:") else None
    if ref.startswith("stac:") and not (card or {}).get("stac"):
        raise ToolError("Unknown harvested STAC collection")
    coll = (card["stac"]["collection"] if card else ref.removeprefix("pc:"))
    vb = a.get("view_bbox")
    box = clamp_bbox(vb) if isinstance(vb, list) and len(vb) == 4 and valid_bbox(vb) else s.scope["bbox"]  # a view keeps the scope
    if card:
        from . import stac
        items = stac.search(card, box, a.get("datetime") or _scope_datetime(s.scope),
                            a.get("max_cloud"), max(int(a.get("limit") or 8), 12))
        s.seen[ref] = card
    else:
        items = sources.stac_search(coll, box, a.get("datetime") or _scope_datetime(s.scope),
                                    a.get("max_cloud"), max(int(a.get("limit") or 8), 12))
    for it in items:  # how much of the box each scene covers, so the best one is picked for previews
        it["covers_pct"] = round(100 * coverage_fraction(it["bbox"], box)) if it.get("bbox") else 0
        it["view_bbox"] = box
        s.stac_items[it["id"]] = it
    while len(s.stac_items) > 256:
        s.stac_items.pop(next(iter(s.stac_items)))
    def date_key(it):
        d = (it.get("datetime") or "")[:10].replace("-", "")
        return int(d) if d.isdigit() else 0
    # scenes covering most of the study area first, then newest, then by coverage
    items.sort(key=lambda it: (it["covers_pct"] < 90, -date_key(it), -it["covers_pct"]))
    items = items[: max(1, min(int(a.get("limit") or 8), 12))]
    ev = []
    if items:
        fc = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": it["geometry"], "properties": {"id": it["id"], "date": (it["datetime"] or "")[:10],
             "cloud_cover": it.get("cloud_cover")}} for it in items if it.get("geometry")]}
        layer = save_layer(fc, f"{coll} footprints", (card or {}).get("source") or "Microsoft Planetary Computer", style="footprint")
        s.layers.append(layer)
        ev.append({"type": "layer", "layer": layer})
    cat = catalog_mod.load()
    if cat.get("pc:" + coll):
        s.seen["pc:" + coll] = cat.get("pc:" + coll)
    out = [{"item_id": it["id"], "date": (it["datetime"] or "")[:10], "cloud_cover": it.get("cloud_cover"),
            "gsd_m": it.get("gsd"), "covers_study_area_pct": it["covers_pct"],
            "preview_assets": list(it.get("assets", {}))} for it in items]
    res = {"collection_ref": ref if card else "pc:" + coll, "items": out}
    if not items:
        res["note"] = "No items matched. Widen the dates or drop the cloud filter."
    return res, ev, f"{len(items)} {coll} scenes"


def _live(s: Session, results: list[dict], label: str):
    s.remember(results)
    ui = [{"title": r["title"], "url": r.get("url"), "meta": r.get("provider") or r.get("source")} for r in results]
    return {"results": _compact_results(results, s.scope)}, [{"type": "results", "items": ui}], f"{len(results)} results for '{label}'"


def h_search_yale_dataverse(s, a):
    return _live(s, sources.yale_dataverse(a["query"]), a["query"])


def h_search_yale_geoblacklight(s, a):
    bbox = s.scope.get("bbox") if a.get("within_study_area") else None
    y0, y1 = re.match(r"\d{4}", str(s.scope.get("time_start") or "")), re.match(r"\d{4}", str(s.scope.get("time_end") or ""))
    years = (int(y0.group()), int(y1.group()) if y1 else None) if y0 else None
    res = sources.yale_geoblacklight(a["query"], bbox, years=years)
    if not res and years:  # nothing in the window: show the closest holdings instead of nothing
        res = sources.yale_geoblacklight(a["query"], bbox)
    return _live(s, res, a["query"])


def h_search_arcgis_online(s, a):
    bbox = s.scope.get("bbox") if a.get("within_study_area") else None
    return _live(s, sources.arcgis_online(a["query"], bbox, a.get("types", "any")), a["query"])


def h_search_datagov(s, a):
    return _live(s, sources.datagov(a["query"]), a["query"])


STATE_PORTALS = {"data.ct.gov": [-73.73, 40.95, -71.78, 42.06], "data.ny.gov": [-79.76, 40.5, -71.85, 45.02]}


def h_search_tables(s, a):
    """Tables and statistics: Harvard Dataverse plus Socrata open data portals (the study's state portal first)."""
    q = a["query"]
    sb = s.scope.get("bbox")
    local = ""
    if sb:  # the smallest state box holding the study's centre (New York's box also covers most of Connecticut)
        cx, cy = (sb[0] + sb[2]) / 2, (sb[1] + sb[3]) / 2
        inside = [(abs((b[2] - b[0]) * (b[3] - b[1])), d) for d, b in STATE_PORTALS.items() if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]]
        local = min(inside)[1] if inside else ""
    jobs = [lambda: sources.socrata(q, 6, local)] if local else []
    jobs += [lambda: sources.dataverse(q, limit=6), lambda: sources.socrata(q, 6)]
    import concurrent.futures as cf
    results, seen = [], set()
    with cf.ThreadPoolExecutor(3) as ex:
        for part in ex.map(lambda f: _safe_call(f), jobs):
            for r in part:
                if r["ref"] not in seen:
                    seen.add(r["ref"])
                    results.append(r)
    results = results[:12]
    s.remember(results)
    out = _compact_results(results, s.scope)
    for c, r in zip(out, results):  # columns tell the model whether a table can be mapped
        c["data_type"] = "table"
        if r.get("columns"):
            c["columns"] = r["columns"][:10]
    ui = [{"title": r["title"], "url": r.get("url"), "meta": r.get("source")} for r in results]
    return {"results": out}, [{"type": "results", "items": ui}], f"{len(results)} tables for '{q[:60]}'"


def _safe_call(fn):
    try:
        return fn()
    except Exception:  # one repository being down must not hide the others
        return []


def _mosaic_partners(s: Session, it: dict, max_extra: int = 5) -> list[dict]:
    """Scenes from the same collection within 10 days that cover parts of the study (or view) box the chosen scene misses."""
    sb = it.get("view_bbox") or s.scope.get("bbox")
    if not sb or not it.get("bbox") or coverage_fraction(it["bbox"], sb) >= 0.97:
        return []
    d0 = (it.get("datetime") or "")[:10]
    out = []
    for o in sorted(s.stac_items.values(), key=lambda x: -coverage_fraction(x.get("bbox") or [0, 0, 0, 0], sb)):
        if (o["id"] == it["id"] or o.get("collection") != it.get("collection")
                or o.get("catalog_ref") != it.get("catalog_ref") or not o.get("bbox")):
            continue
        try:
            close = abs((dt.date.fromisoformat((o.get("datetime") or "")[:10]) - dt.date.fromisoformat(d0)).days) <= 10
        except ValueError:
            close = False
        if close and coverage_fraction(o["bbox"], sb) > 0:
            out.append(o)
        if len(out) >= max_extra:
            break
    return out


def h_map_stac_preview(s: Session, a: dict):
    it = s.stac_items.get(a["item_id"])
    if not it:
        raise ToolError("Unknown item_id; use an item_id returned by search_stac_items")
    parts, shown = [], []
    for k, scene in enumerate([it] + _mosaic_partners(s, it)):
        from . import stac
        try:
            t = stac.preview(s, scene)
        except ValueError as e:
            if k == 0:
                raise ToolError(str(e)) from e
            continue
        parts.append({**t, "bbox": t.get("bounds") or scene.get("bbox"),
                      "minzoom": t.get("minzoom", 0), "maxzoom": t.get("maxzoom", 20)})
        shown.append(scene["id"])
    # one map entry: neighbor scenes that complete the study area are parts of it
    date = (it.get("datetime") or "")[:10]
    title = (a.get("title") or it["id"])
    if date and date not in title:
        title += f" · {date}"
    if len(parts) > 1:
        title += f" · {len(parts)} scenes"
    import hashlib
    layer = {"id": "stac-" + hashlib.sha256(it["id"].encode()).hexdigest()[:24], "kind": "raster", "title": title[:120],
             "source": it.get("source") or "Microsoft Planetary Computer", **parts[0], "bbox": parts[0]["bbox"],
             "minzoom": parts[0]["minzoom"], "maxzoom": parts[0]["maxzoom"], "parts": parts[1:], "preview": it.get("preview"),
             "date": date, "collection": it["collection"]}
    layer["map_only"] = True
    if any(p.get("preview_path") == "thumbnail" for p in parts):
        layer["title"] += " (thumbnail)"
    if layer.get('access_note'):
        layer['title'] += ' (data needs an account)'
    s.layers.append(layer)
    box = it.get("view_bbox") or s.scope.get("bbox")
    events = [{"type": "layer", "layer": layer}, {"type": "zoom", "bbox": box or layer["bbox"]}]
    covered = coverage_fraction([min(s.stac_items[i]["bbox"][0] for i in shown), min(s.stac_items[i]["bbox"][1] for i in shown),
                                 max(s.stac_items[i]["bbox"][2] for i in shown), max(s.stac_items[i]["bbox"][3] for i in shown)],
                                box) if box else None
    label = (a.get("title") or it["id"]) + (f" ({len(shown)} scenes)" if len(shown) > 1 else "")
    return {"ok": True, "shown": shown, "approx_study_area_covered_pct": round(100 * covered) if covered is not None else None}, events, label


def _fc_extent(fc: dict) -> list[float] | None:
    """[west, south, east, north] of a feature collection, so a mapped boundary layer can set the study area."""
    xs, ys = [], []

    def walk(c):
        if c and isinstance(c[0], (int, float)):
            xs.append(c[0])
            ys.append(c[1])
        else:
            for x in c or []:
                walk(x)
    for f in fc.get("features") or []:
        walk((f.get("geometry") or {}).get("coordinates") or [])
    if not xs:
        return None
    b = [round(min(xs), 5), round(min(ys), 5), round(max(xs), 5), round(max(ys), 5)]
    return b if valid_bbox(b) else None


def _vector(s: Session, fc: dict, title: str, source: str, style: str = "default"):
    summ = sources.fc_summary(fc)
    if not summ["n"]:
        return {"ok": True, "features": 0, "note": "Nothing found inside the study area"}, [], "No features found"
    layer = save_layer(fc, title, source, style)
    s.layers.append(layer)
    ext = _fc_extent(fc)
    return ({"ok": True, "features": summ["n"], "geometry_types": summ["geometry_types"], **({"extent": ext} if ext else {})},
            [{"type": "layer", "layer": layer}], f"{summ['n']} features")


def h_map_osm_features(s: Session, a: dict):
    try:
        fc = sources.osm_features(a.get("tags") or [], s.scope.get("bbox"))
    except ValueError as e:
        raise ToolError(str(e))
    return _vector(s, fc, a.get("title") or "OpenStreetMap features", "OpenStreetMap contributors (ODbL)")


def h_map_feature_service(s: Session, a: dict):
    try:
        fc = sources.arcgis_query(a["url"], s.scope.get("bbox"))
    except ValueError as e:
        raise ToolError(str(e))
    res, ev, label = _vector(s, fc, a.get("title") or "ArcGIS layer", "ArcGIS service")
    if ev:  # remembered so a map preview of the same service is not drawn twice
        ev[0]["layer"]["service_url"] = sources.arcgis_layer_url(a["url"])
    return res, ev, label


def _study_year(scope: dict) -> int | None:
    m = re.match(r"\d{4}", str((scope or {}).get("time_end") or (scope or {}).get("time_start") or ""))
    return int(m.group()) if m else None


def mappable(meta: dict | None) -> bool:
    meta = meta or {}
    return bool((meta.get("geolibre") or {}).get("mappable") or meta.get("service") or catalog_mod.drawable_service(meta))


def h_map_catalog_layer(s: Session, a: dict):
    """Layers collected in GeoLibre: a gallery map's own layers, or one of its web services as tiles."""
    date = a.get("date")
    if date is not None:
        try:
            if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
                raise ValueError
            dt.date.fromisoformat(date)
        except ValueError:
            raise ToolError("Use a valid imagery date in YYYY-MM-DD format")
    ref = str(a.get("ref") or "").strip()
    it = catalog_mod.load().get(ref)
    from .arcgis_access import blocked_reason
    if it and blocked_reason(it):  # ArcGIS subscriber or premium content: needs an organizational account
        raise ToolError(blocked_reason(it))
    if not it or not mappable(it):
        raise ToolError("Only catalog items marked \"map\": true in search_catalog (GeoLibre maps and services, "
                        "curated cards with a map service) can be drawn this way")
    s.seen[ref] = it
    if not it.get("service") and not it.get("geolibre") and catalog_mod.drawable_service(it):
        # Strict chat calls include layer (null means inspect). Older Map buttons omit it.
        return _map_public_service(s, it, date=date, layer=a.get("layer"), require_selection="layer" in a)
    sb = s.scope.get("bbox")
    if it.get("service"):
        sv = it["service"]
        if sv.get("kind") == "arcgis":
            try:
                fc = sources.arcgis_query(sv["url"], sb)
            except ValueError as e:
                raise ToolError(str(e))
            return _vector(s, fc, it["title"], it.get("provider") or "ArcGIS service")
        t = geolibre.service_layer(sv)
        layer = {"id": "gls-" + re.sub(r"[^a-z0-9]", "", ref.lower())[-36:], "kind": "raster", "title": it["title"],
                 "source": it.get("provider") or "", "tiles": t["tiles"], "bbox": it.get("bbox"),
                 "minzoom": t["minzoom"], "maxzoom": t["maxzoom"]}
        if t.get("legend"):
            layer["legend"] = t["legend"]
        s.layers.append(layer)
        ev = [{"type": "layer", "layer": layer}]
        if sb:
            ev.append({"type": "zoom", "bbox": sb})
        return {"ok": True, "layers": [it["title"]], "note": "Shown as map tiles; open the source for the data."}, ev, it["title"]
    g = it["geolibre"]
    try:
        proj = geolibre.fetch_project(g["slug"])
    except (ValueError, OSError) as e:
        raise ToolError(f"Could not load this GeoLibre map: {e}")
    src = f"GeoLibre gallery: {it['title']}" + (f" (data: {it['provider']})" if it.get("provider") else "")
    ev, out = [], []
    for k, L in enumerate(geolibre.map_layers(proj, sb, _study_year(s.scope))):
        if L["kind"] == "geojson":
            layer = save_layer(L["fc"], L["title"], src, style="geolibre")
            if L.get("paint"):
                layer["paint"] = L["paint"]
            if L.get("hidden"):
                layer["hidden"] = True
        elif L["kind"] == "raster":
            layer = {"id": f"gl-{g['slug'][:40]}-{k}", "kind": "raster", "title": L["title"],
                     "source": L.get("attribution") or src, "tiles": L["tiles"], "bbox": L.get("bbox") or it.get("bbox"),
                     "minzoom": L["minzoom"], "maxzoom": L["maxzoom"], "hidden": L.get("hidden", False)}
        else:
            out.append({"layer": L["title"], "shown": False, "note": L.get("note")})
            continue
        s.layers.append(layer)
        ev.append({"type": "layer", "layer": layer})
        out.append({k2: v for k2, v in {"layer": L["title"], "shown": True, "features": layer.get("n"),
                                         "hidden_at_first": L.get("hidden") or None, "note": L.get("note")}.items() if v})
    if not ev:
        raise ToolError("None of this map's layers can be drawn here" +
                        ("; none touch the study area" if any("touch" in (o.get("note") or "") for o in out) else "") +
                        f". Open it in GeoLibre: {g.get('viewer')}")
    zb = sb or (it.get("bbox") if it.get("bbox") and it["bbox"][2] - it["bbox"][0] < 300 else None)
    if zb:
        ev.append({"type": "zoom", "bbox": zb})
    n = sum(1 for o in out if o.get("shown"))
    return ({"ok": True, "map": it["title"], "layers": out, "styled_original": g.get("viewer"),
             "note": "A display snapshot made for GeoLibre's gallery; cite the original data source."},
            ev, f"{n} layer{'s' if n != 1 else ''} from {it['title']}")


def _map_public_service(s: Session, it: dict, date: str | None = None, layer: str | None = None,
                        require_selection: bool = False):
    from . import services
    sv = services.choose(it)
    if not sv:
        raise ToolError('No usable public service on this card')
    title = it.get('title') or 'Catalog layer'
    kind = sv['kind']
    if kind in ('arcgis_vector', 'tilejson', 'ogc_vector', 'pmtiles'):
        from . import vector_tiles
        import hashlib
        try:
            style = vector_tiles.style(sv)
        except (ValueError, sources.requests.RequestException) as e:
            raise ToolError(str(e)) from e
        layer = dict(id='vt-' + hashlib.sha256(sv['url'].encode()).hexdigest()[:24], kind='vector_tiles',
                     title=title, source=it.get('provider') or it.get('source') or '',
                     bbox=it.get('bbox'), vector_style=style, map_only=kind != 'pmtiles')
        if kind == 'pmtiles':
            layer['gis_url'] = sv['url']
        s.layers.append(layer)
        note = 'Vector tiles shown; Full GIS can open the PMTiles source.' if kind == 'pmtiles' else 'Vector tiles shown; Map-only.'
        return {'ok': True, 'note': note}, [{'type': 'layer', 'layer': layer}], title
    if kind == 'arcgis_feature':
        result, events, label = h_map_feature_service(s, {'url': sv['url'], 'title': title})
        downloads.track(s, [e['layer'] for e in events if e['type'] == 'layer'], title)
        return result, events, label
    if kind == 'file':
        return h_download_data(s, {'url': sv['url'], 'title': title,
                                   'select_layer': layer, 'require_selection': require_selection})
    try:
        if kind in ('wfs', 'oapif'):
            fc = services.fetch_features(sv, s.scope.get('bbox'))
            result, events, label = _vector(s, fc, title, it.get('provider') or kind.upper())
            downloads.track(s, [e['layer'] for e in events if e['type'] == 'layer'], title)
            return result, events, label
        t = services.raster(sv, {**s.scope, "time_end": date} if date else s.scope)
        if date and not t.get('date'):
            raise ValueError('This service does not declare date support; choose a dated imagery service '
                             'instead of showing an image with an unspecified time')
    except ValueError as e:
        raise ToolError(str(e)) from e
    if t.get('date'):
        title += ' (' + t['date'] + ')'
    import hashlib
    layer = dict(id='svc-' + hashlib.sha256((sv['url'] + title).encode()).hexdigest()[:24],
                 kind='raster', title=title, source=it.get('provider') or it.get('source') or '',
                 bbox=it.get('bbox'), **t)
    s.layers.append(layer)
    events = [{'type': 'layer', 'layer': layer}]
    if s.scope.get('bbox'):
        events.append({'type': 'zoom', 'bbox': s.scope['bbox']})
    return {'ok': True, 'layers': [title], 'note': 'Live map imagery; open the source for data.'}, events, title


def h_download_data(s: Session, a: dict):
    """A public file, downloaded for this session only, turned into map layers."""
    try:
        selection = {k: a[k] for k in ('select_layer', 'require_selection') if k in a}
        r = downloads.add(s, a.get("url") or "", (a.get("title") or "").strip()[:100] or None, **selection)
    except downloads.DownloadError as e:
        raise ToolError(str(e))
    for l in r["layers"]:
        s.layers.append(l)
    ev = [{"type": "layer", "layer": l} for l in r["layers"]]
    if ev:
        b = s.scope.get("bbox") or r["layers"][0].get("bbox")
        if b:
            ev.append({"type": "zoom", "bbox": b})
    mb = r["bytes"] / 1e6
    res = {"ok": bool(ev), "file": r["file"], "size_mb": round(mb, 1), "format": r["format"], "layers": r["notes"],
           "note": "Stored on the server for this conversation only; deleted when the session ends."}
    if not ev:
        res["note"] = "Nothing in the file could be drawn here. " + res["note"]
    n = len(r["layers"])
    return res, ev, f"{r['file']} ({mb:.1f} MB), {n} layer{'s' if n != 1 else ''}"


def _web(s: Session, name: str, a: dict):
    try:
        result, pages = websearch.run_tool(name, a, getattr(s, "first_message", None))
    except websearch.WebError as e:
        raise ToolError(str(e))
    if not hasattr(s, "citations"):
        s.citations = set()
    titles = s.__dict__.setdefault("web_titles", {})
    for p in pages:  # pages the search returned count as found, so picks from them are verifiable
        s.citations.add(p["url"])
        titles[p["url"]] = p["title"]
    return result


def h_web_search(s: Session, a: dict):
    result = _web(s, "web_search", a)
    ui = [{"title": r.get("title") or r["url"], "url": r["url"], "meta": r.get("site") or r.get("date") or "web"}
          for r in result["results"]]
    return result, ([{"type": "results", "items": ui}] if ui else []), f"{len(ui)} results for '{str(a.get('query', ''))[:60]}'"


def h_read_web_page(s: Session, a: dict):
    result = _web(s, "read_web_page", a)
    return result, [], (result.get("title") or result["url"])[:80]


_MD_LINK = re.compile(r"\[([^\]\n]{1,200})\]\((https?://[^)\s]+)\)")
_BARE = re.compile(r"(?<![(\[])https?://[^\s)\]>\"']+")


def text_citations(s: Session, text: str) -> list[dict]:
    """Sources list for answers written with function-tool search: links in the text that a search returned."""
    found = {norm_url(c): c for c in getattr(s, "citations", set())}
    titles = getattr(s, "web_titles", {})
    out, seen = [], set()
    for label, url in _MD_LINK.findall(text or "") + [("", u) for u in _BARE.findall(text or "")]:
        url = url.rstrip(".,;")
        n = norm_url(url)
        if n in seen or n not in found:
            continue
        seen.add(n)
        out.append({"url": url, "title": titles.get(found[n]) or label or url})
    return out[:10]


def h_map_census_boundaries(s: Session, a: dict):
    if not s.scope.get("bbox"):
        raise ToolError("Set the scope first")
    w, h = bbox_size_km(s.scope["bbox"])
    if a["level"] in ("tract", "block_group") and w * h > 40000:
        raise ToolError("Study area is too large for tract or block group preview; use county or town")
    fc = sources.census_boundaries(a["level"], s.scope["bbox"])
    name = {"tract": "Census tracts", "block_group": "Census block groups", "town": "Towns (county subdivisions)",
            "place": "Places", "county": "Counties", "state": "States"}[a["level"]]
    return _vector(s, fc, name, "U.S. Census Bureau TIGERweb", style="boundary")


def norm_url(u: str) -> str:
    """Normalize a URL for matching: no scheme, lower-case host, no tracking query, no fragment or trailing slash."""
    u = (u or "").strip().rstrip(".,;)?")
    u = re.sub(r"#.*$", "", u)
    u = re.sub(r"[?&]utm_[^=&]+=[^&]*", "", u)
    u = re.sub(r"^https?://(www\.)?", "", u, flags=re.I)
    host, _, path = u.partition("/")
    return host.lower() + "/" + path.rstrip("/?")


def _resolve(s: Session, ref: str, title: str) -> tuple[dict | None, str]:
    cat = catalog_mod.load()
    ref = (ref or "").strip()
    it = cat.get(ref)
    if it:
        return it, "catalog"
    if ref in s.seen:
        return s.seen[ref], "search"
    if ref in s.stac_items:  # the model passed a scene id; the dataset is its collection
        coll = cat.get(s.stac_items[ref].get("catalog_ref") or "pc:" + s.stac_items[ref]["collection"])
        if coll:
            return coll, "search"
    n = norm_url(ref)
    for k, v in s.seen.items():  # model used the url of a catalog card or result
        if v and (norm_url(v.get("url", "")) == n or norm_url(v.get("ref", "")) == n):
            return v, "search" if v.get("ref") else "catalog"
    cites = getattr(s, "citations", set())
    if n in {norm_url(c) for c in cites} or n.split("?")[0] in {norm_url(c).split("?")[0] for c in cites}:
        return None, "web"
    return None, "unverified"


def _ui_picks(s: Session) -> list[dict]:
    out = []
    for p in s.picks:
        q = {k: v for k, v in p.items() if k != "meta"}
        out.append(q)
    return out


_link_evidence = threading.local()


def _link_dead(url: str) -> bool:
    """True only when a link clearly does not open: no such host, refused connection, broken TLS, 404 or 410.
    Sites that block scripts (403, 405, 429), redirect, or answer slowly count as working. Redirects are not followed."""
    import requests
    from urllib.parse import urlparse
    _link_evidence.positive = False
    try:
        host = urlparse(url).hostname
    except ValueError:
        return True
    if not host or not sources._public_host(host):
        return True
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (Y-finder link check)"}, timeout=(5, 8), stream=True, allow_redirects=False)
        code = r.status_code
        _link_evidence.positive = 200 <= code < 300
        r.close()
        return code in (404, 410)
    except requests.Timeout:
        return False
    except requests.RequestException:
        return True


def _check_web_links(picks: list[dict], kinds: tuple = ("web",)) -> list[str]:
    """Links found by web search are opened once; the dead ones are marked unverified so they never count as data.
    A link that answered 2xx is marked link_checked, so the found-card writer reuses the answer instead of asking again."""
    import concurrent.futures as cf
    import os
    web = [p for p in picks if p["verified"] in kinds and str(p.get("url") or "").startswith(("http://", "https://"))]
    if not web or os.environ.get("YFINDER_LINKCHECK", "1") == "0":
        return []
    def check(p):
        _link_evidence.positive = False
        dead = _link_dead(p['url'])
        p['link_checked'] = not dead and _link_evidence.positive
        return dead
    with cf.ThreadPoolExecutor(min(8, len(web))) as ex:
        dead = [p for p, d in zip(web, ex.map(check, web)) if d]
    for p in dead:
        p["verified"] = "unverified"
        p["link_dead"] = True
    return [p["ref"] for p in dead]


_link_slots = threading.BoundedSemaphore(4)
_link_workers = set()
_link_workers_lock = threading.Lock()


def wait_link_checks():
    """Drain background checks for deterministic shutdown/testing, never on the request path."""
    with _link_workers_lock:
        workers = list(_link_workers)
    for worker in workers:
        worker.join()


def _start_link_checks(picks, catalog):
    """After the answer: open the links of live-search picks (web links were opened already), then write found cards."""
    if not picks or not _link_slots.acquire(blocking=False):
        return
    def work():
        try:
            _check_web_links([p for p in picks if "link_checked" not in p], kinds=("search",))
            from . import found
            found.learn(picks, catalog)
        except Exception:
            pass  # best-effort metadata learning must not interrupt an answer
        finally:
            _link_slots.release()
            with _link_workers_lock:
                _link_workers.discard(threading.current_thread())
    worker = threading.Thread(target=work, name='dataset-links', daemon=True)
    with _link_workers_lock:
        _link_workers.add(worker)
    worker.start()


def h_recommend_data(s: Session, a: dict, *, keep_open: bool = False):
    node_ids = {n["id"] for n in (s.graph or {}).get("nodes", [])}
    new = []
    for p in a.get("picks", [])[:14]:
        meta, how = _resolve(s, p.get("ref"), p.get("title"))
        model_meta = {"res_m": p.get("spatial_resolution_m"), "t0": p.get("time_start"), "t1": p.get("time_end"),
                      "region": p.get("coverage")}
        if meta is None:
            meta = {"title": p.get("title"), "url": p.get("ref") if str(p.get("ref", "")).startswith("http") else "",
                    "access": "Check the source", "access_class": "", **model_meta}
            filled = True
            from_model = [k for k, v in model_meta.items() if v]
        else:
            meta = dict(meta)
            filled = False
            from_model = []
            for k, v in model_meta.items():  # fill gaps only; never overwrite catalog metadata
                if v and not meta.get(k) and not (k == "region" and meta.get("bbox")):
                    meta[k] = v
                    filled = True
                    from_model.append(k)
        if from_model:  # the fit reasons say these values came from a web page or the model, not catalog metadata
            meta["from_model"] = {k: "web" if how == "web" else "model" for k in from_model}
        if how == "web":
            if p.get("access") in ("open", "paid", "yale", "request", "unknown"):
                meta["access_class"] = p["access"]
            if isinstance(p.get("access_route"), str) and p["access_route"].strip():
                meta["access"] = p["access_route"].strip()[:1000]
        if p.get("data_type") == "table":
            meta.setdefault("data_type", "table")
        if meta.get("soda") and meta.get("date_field") and not (meta.get("t0") or meta.get("t1")):
            span = sources.socrata_span(meta["soda"], meta["date_field"])  # the years the table's own dates cover
            if span:
                meta.update(t0=span[0], t1=span[1], time=f"{span[0]} to {span[1]} (dates in the table)")
        f = fit.assess(meta, s.scope)
        new.append({
            "ref": p.get("ref"), "title": meta.get("title") or p.get("title"), "url": meta.get("url") or "",
            "source": meta.get("source") or ("Web" if how == "web" else ""), "provider": meta.get("provider") or "",
            "access": meta.get("access") or "", "access_class": meta.get("access_class") or "",
            "time": meta.get("time") or "", "resolution": catalog_mod.fmt_res(meta.get("res_m")), "unit": meta.get("unit") or "",
            "factors": [x for x in p.get("factors", []) if x in node_ids], "role": p.get("role", "supporting"),
            "why": p.get("why", ""), "limitations": p.get("limitations", ""), "fit": f, "verified": how,
            "metadata_from_model": filled, "yale_note": meta.get("yale_note") or "", "thumbnail": meta.get("thumbnail") or "",
            "stac_collection": (meta.get("stac") or {}).get("collection") or "", "map": mappable(meta),
            "data_type": "table" if (meta.get("data_type") == "table" or p.get("data_type") == "table") else "spatial",
            "t0": meta.get("t0"), "t1": meta.get("t1"), "bbox": fit.dataset_bbox(meta), "meta": meta})
    dead = _check_web_links(new)  # web links: a dead one never counts as data, and the model is told to replace it
    _start_link_checks(new, catalog_mod.load())  # live-search links and found cards: after the answer, never waited for
    protected = {p["ref"] for p in s.picks if keep_open and p.get("access_class") == "open"}
    refs = {p["ref"] for p in new}
    s.picks = [p for p in s.picks if p["ref"] not in refs] + new
    recent = {p["ref"] for p in s.picks[-25:]}
    s.picks = [p for p in s.picks if p["ref"] in recent or p["ref"] in protected]
    cat = catalog_mod.load()
    methods = []
    for m in a.get("methods", [])[:8]:
        hit = cat.search(m.get("name", ""), kind="method", limit=1)
        methods.append({**m, "card": hit[0]["id"] if hit else None})
    if methods:
        s.methods = methods
    if a.get("next_steps"):
        s.next_steps = a["next_steps"][:5]
    _coverage(s)
    core_uncovered = [n["label"] for n in (s.graph or {}).get("nodes", []) if n.get("core") and n.get("data_coverage") == "uncovered"]
    res = {"picks": [{"ref": p["ref"], "verified": p["verified"], "fit": fit.short(p["fit"])} for p in new],
           "core_factors_without_data": core_uncovered}
    unver = [p["ref"] for p in new if p["verified"] == "unverified" and not p.get("link_dead")]
    if dead:
        res["dead_links"] = ("These links did not open when checked (no such site, refused, or not found) and are marked "
                             "unverified: " + ", ".join(dead) + ". Replace them with a working page for the same data, or drop them.")
    if unver:
        res["warning"] = ("These refs were not returned by any tool in this conversation and are marked unverified: "
                          + ", ".join(unver) + ". Search for them or remove them.")
    ev = [{"type": "recommendations", "picks": _ui_picks(s), "methods": s.methods,
           "next_steps": getattr(s, "next_steps", [])}]
    if s.graph:
        ev.append({"type": "graph", "graph": s.graph})
    good = sum(p["fit"]["overall"] == "good" for p in new)
    likely = sum(p["fit"]["overall"] == "likely" for p in new)
    from . import previews  # map previews of the picks are built in the background (previews.py)
    previews.start(s, [p["ref"] for p in new])
    return res, ev, f"{len(new)} datasets checked, {good} fit well" + (f", {likely} likely" if likely else "")


def h_offer_choices(s: Session, a: dict):
    opts = [str(o).strip()[:80] for o in a.get("options", []) if str(o).strip()][:4]
    if len(opts) < 2:
        raise ToolError("Give 2 to 4 options")
    return {"ok": True, "shown": len(opts)}, [{"type": "choices", "question": a.get("question", "")[:200], "options": opts}], f"{len(opts)} quick replies"


def h_get_access_handbook(s: Session, a: dict):
    hb = handbooks.get(a["ref"])
    if not hb:
        return ({"found": False, "note": "No handbook yet. The user can open the dataset card and choose 'How to access' "
                 "to write one, or use the source link."}, [], "No handbook yet")
    md = hb["markdown"]
    return ({"found": True, "status": hb["meta"].get("status"), "handbook": md[:6000]},
            [{"type": "handbook", "ref": a["ref"], "title": hb["meta"].get("description", a["ref"])}], "Handbook found")


HANDLERS = {name[2:]: fn for name, fn in globals().items() if name.startswith("h_")}


# ============================================================================ the loop
_client = None


def client() -> OpenAI:
    global _client
    if _client is None:
        key = openai_key()
        if not key:
            raise RuntimeError("No OpenAI API key. Set OPENAI_API_KEY or put OpenAI_key.txt in the project root.")
        _client = OpenAI(api_key=key, timeout=120, max_retries=2)
    return _client


def _state_note(s: Session) -> str:
    bits = []
    if s.scope:
        sc = s.scope
        bits.append(f"current scope: {sc.get('extent_name')} bbox {sc.get('bbox')}, {sc.get('time_start')} to {sc.get('time_end')}, "
                    f"resolution {sc.get('spatial_resolution_m')} m, unit {sc.get('unit_of_analysis')}")
    if s.graph:
        bits.append(f"graph has {len(s.graph['nodes'])} factors (outcome: {s.graph['outcome']})")
    if s.picks:
        bits.append(f"{len(s.picks)} datasets already recommended")
    seen = explore.brief(s)
    if seen:
        bits.append(seen + " (computed on preview samples; the user sees these in the Insights tab)")
    return ("[Y-finder state: " + "; ".join(bits) + "]") if bits else ""


# --------------------------------------------------------------------------- restore a conversation saved in the browser
_VERIFIED = {"catalog", "search", "web", "unverified"}


def _plain(v, depth: int = 0):
    """JSON-shaped copy with size limits (strings, numbers, short lists, small dicts)."""
    if isinstance(v, str):
        return v[:2000]
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if depth >= 5:
        return None
    if isinstance(v, list):
        return [_plain(x, depth + 1) for x in v[:200]]
    if isinstance(v, dict):
        return {str(k)[:60]: _plain(x, depth + 1) for k, x in list(v.items())[:60]}
    return None


def restore(s: Session, b: dict) -> None:
    """Rebuild a session from a conversation the browser kept (server sessions expire after 6 hours or a restart).

    The client sends the end state it shows (graph, scope, picks, layers) plus a short recap of the last turns.
    Everything is size-limited and re-checked: catalog picks get their catalog metadata back, layers must be
    files in this server's layer store (or https tiles), and a bad response id is dropped."""
    from . import studies
    s.studies = studies.restore(b.get('studies'))
    b = _plain(b) or {}
    g = b.get("graph")
    if isinstance(g, dict) and isinstance(g.get("nodes"), list) and isinstance(g.get("edges"), list):
        nodes = [n for n in g["nodes"][:60] if isinstance(n, dict) and isinstance(n.get("id"), str)]
        ids = {n["id"] for n in nodes}
        edges = [e for e in g["edges"][:200] if isinstance(e, dict) and e.get("source") in ids and e.get("target") in ids]
        if nodes:
            s.graph = {"question": str(g.get("question") or "")[:300], "outcome": str(g.get("outcome") or ""),
                       "nodes": nodes, "edges": edges}
    sc = b.get("scope")
    if isinstance(sc, dict) and valid_bbox(sc.get("bbox")):
        sc["bbox"] = [float(x) for x in sc["bbox"]]
        r = sc.get("spatial_resolution_m")
        sc["spatial_resolution_m"] = float(r) if isinstance(r, (int, float)) and not isinstance(r, bool) and r > 0 else None
        sc["assumed"] = [x for x in sc.get("assumed") or [] if isinstance(x, str)]
        s.scope = sc
    cat = catalog_mod.load()
    picks = []
    for p in (b.get("picks") or [])[:25]:
        if not (isinstance(p, dict) and isinstance(p.get("ref"), str) and p["ref"]):
            continue
        it = cat.get(p["ref"])
        meta = dict(it) if it else {
            "title": p.get("title"), "url": p.get("url"), "source": p.get("source"), "provider": p.get("provider"),
            "access": p.get("access"), "access_class": p.get("access_class"), "time": p.get("time"),
            "t0": p.get("t0"), "t1": p.get("t1"), "unit": p.get("unit"),
            "res_m": geo_parse_res(p.get("resolution")), "bbox": p.get("bbox") if valid_bbox(p.get("bbox")) else None}
        if not it and p.get("verified") != "search":  # a web page's or the model's values, not catalog metadata
            meta["from_model"] = {k: "web" if p.get("verified") == "web" else "model"
                                  for k in ("t0", "t1", "res_m", "bbox") if meta.get(k)}
        # fit labels are recomputed by the rules, never taken from the browser
        p.update(fit=fit.assess(meta, s.scope), meta=meta, map=mappable(meta) if it else False,
                 verified=p.get("verified") if p.get("verified") in _VERIFIED else "unverified",
                 factors=[x for x in p.get("factors") or [] if isinstance(x, str)], role=p.get("role") or "supporting")
        picks.append(p)
        s.seen[p["ref"]] = meta
    s.picks = picks
    s.methods = [m for m in (b.get("methods") or [])[:8] if isinstance(m, dict) and m.get("name")]
    s.next_steps = [x for x in (b.get("next_steps") or [])[:5] if isinstance(x, str)]
    layers = []
    for l in (b.get("layers") or [])[:40]:
        if not isinstance(l, dict):
            continue
        if l.get("kind") == "geojson":
            m = re.fullmatch(r"api/layers/([0-9a-f]{16})\.geojson", str(l.get("url") or ""))
            if not (m and layer_path(m.group(1))):
                continue
            l.pop("data", None)
        elif l.get("kind") == "raster":
            tiles = l.get("tiles")
            parts = l.get("parts") or []
            ok = lambda ts: isinstance(ts, list) and ts and all(isinstance(t, str) and t.startswith("https://") for t in ts)  # noqa: E731
            if not ok(tiles) or not isinstance(parts, list) or not all(isinstance(p, dict) and ok(p.get("tiles")) for p in parts[:10]):
                continue
            l["parts"] = parts[:10]
        else:
            continue
        layers.append(l)
    s.layers = layers
    rid = b.get("prev_response_id")
    s.prev_response_id = rid if isinstance(rid, str) and re.fullmatch(r"resp_[A-Za-z0-9_-]{8,200}", rid) else None
    s.model = b.get("model") if b.get("model") in {m["id"] for m in MODELS} else None
    s.citations = set()
    lines, qs = [], []
    for t in (b.get("recap") or [])[-4:]:
        if isinstance(t, dict) and isinstance(t.get("q"), str) and t["q"].strip():
            qs.append(t["q"].strip())
            lines.append("User: " + t["q"].strip()[:500])
            if isinstance(t.get("a"), str) and t["a"].strip():
                lines.append("Y-finder: " + t["a"].strip()[:700])
    s.recap = ("[Earlier in this conversation (restored from the user's browser):\n" + "\n".join(lines) + "]") if lines else None
    # Sent once with the next message, chain or not: the model may not have seen every pick in its own context.
    s.data_note = ("[Datasets shown in the Data tab: " + "; ".join(
        f"{p.get('title') or p['ref']} (ref {p['ref']}; {p['fit']['overall']} fit; access {p['fit']['access']['label']})"
        for p in picks[:15]) + "]") if picks else None
    if qs:
        s.first_message = qs[0][:300]
    s.turns = max(1, len(qs))
    if s.graph:
        _coverage(s)


def _model_cfg(model: str) -> dict:
    return next((m for m in MODELS if m["id"] == model), {"id": model, "effort": "low"})


PAID_INSTRUCTIONS = """
[PAID DATA SEARCH: this turn only]
Find proprietary, commercial and licensed datasets for the current graph's core factors within the current scope.
First search_catalog with access paid, yale and request for the core factors. These catalog searches have no web cost.
Then web_search with focus: "paid" for specific vendor products, data marketplace listings (Dewey Data,
AWS Data Exchange, Snowflake Marketplace, Datarade), restricted-use archives (ICPSR restricted data,
federal statistical research data centers) and institution subscriptions. With built-in web search, use those same targets.
Recommend a specific dataset or product page, not a research-theme article, vendor roundup, marketplace home
page or general FAQ. If search returns those, follow links or search again for that product's listing or
technical documentation before recommending it. Restricted data should link dataset-specific access documentation.
Catalog subscription cards can explain an access route but do not replace a product recommendation.
Look past what this conversation already recommends. Another page about a product already picked (its
documentation, a marketplace listing of it) is not a new source: mention it only as that pick's access route.
Cover every core factor, the outcome included: for each one without a good fit, look for at least one licensed
or restricted product that measures it more directly (for health outcomes, for example, insurance claims,
electronic health records, or restricted survey files with finer geography).
Read the source pages before stating coverage or access rules.
For each source describe what it measures, only the coverage the vendor states, the access route,
and the gap it fills next to the open data already found. Use an institution subscription when a catalog card
says so, otherwise an academic license, a data request or contact sales as supported by the page.
Give a price only if the page publishes it. Never guess a price or imply unconfirmed institution access.
Keep the open picks. Recommend additions through recommend_data with the right access class and access route.
Use access and access_route for web picks; catalog access metadata takes priority. Never present a paid source as free.
Say plainly that paid data cost money and that open data stay the first choice where they fit.
Do not change the research question or expand the scope for this search.
"""


def paid_instructions(mode):
    return PAID_INSTRUCTIONS if mode == "paid" else ""


def run_turn(s: Session, text: str, model: str | None = None, web: bool = True, refine: dict | None = None, mode: str | None = None):
    """Yield UI events for one user message."""
    if mode == "paid" and not s.graph:
        yield {"type": "text", "delta": "Please share your research question first. Then I can search paid and licensed data for its core factors."}
        yield {"type": "done", "usage": {}, "cost_usd": 0, "elapsed": 0}
        return
    t_start = time.time()
    from . import models
    model = model or models.current()
    cfg = _model_cfg(model)
    s.model = model
    s.turns += 1
    if not getattr(s, "first_message", None):
        s.first_message = text.strip()[:300]
    if not hasattr(s, "citations"):
        s.citations = set()
    content = text.strip()
    from .refine import chat_note
    refined = chat_note(s, refine)
    if refined:
        content += '\n\n' + refined
    if s.proposal and not s.proposal.get("used"):
        content += (f"\n\n[The user attached '{s.proposal['name']}'. Excerpt:]\n" + s.proposal["text"][:14000])
        s.proposal["used"] = True
    note = _state_note(s)
    if getattr(s, "data_note", None):  # first message after a restore
        note = (note + "\n" + s.data_note).strip()
        s.data_note = None
    if note:
        content = note + "\n\n" + content
    if getattr(s, "recap", None) and not s.prev_response_id:  # restored conversation without a response chain
        content = s.recap + "\n\n" + content
        s.recap = None
    inputs: list = [{"role": "user", "content": content}]
    usage = {"input": 0, "output": 0, "cached": 0, "steps": 0, "tools": 0}
    tool_log = []
    prev = s.prev_response_id
    instructions = SYSTEM.format(today=dt.date.today().isoformat()) + paid_instructions(mode)
    emitted_text = False
    answer_parts: list[str] = []
    yield {"type": "status", "text": "Thinking"}
    if mode == "paid":
        yield {"type": "text", "delta": "Paid data cost money. Open data stay the first choice where they fit.\n\n"}
    try:
        for step in range(MAX_STEPS):
            last = step == MAX_STEPS - 1
            kwargs = dict(model=model, instructions=instructions, input=inputs, tools=tools_with_web() if web else TOOLS,
                          reasoning={"effort": cfg.get("effort", "low")}, max_output_tokens=MAX_OUTPUT_TOKENS, stream=True)
            if web and websearch.provider() == "openai":
                kwargs["include"] = ["web_search_call.action.sources"]
            if prev:
                kwargs["previous_response_id"] = prev
            if last:
                kwargs["tool_choice"] = "none"
            try:
                stream = client().responses.create(**kwargs)
            except Exception as e:  # stale previous_response_id: start fresh with a state note
                if prev and "previous_response" in str(e):
                    kwargs.pop("previous_response_id")
                    prev = None
                    if getattr(s, "recap", None) and step == 0:  # restored conversation whose chain has expired
                        inputs[0] = {"role": "user", "content": s.recap + "\n\n" + inputs[0]["content"]}
                        s.recap = None
                    stream = client().responses.create(**kwargs)
                else:
                    raise
            calls, resp = [], None
            step_text = False
            for ev in stream:
                et = getattr(ev, "type", "")
                if et == "response.output_text.delta":
                    if not step_text and emitted_text:  # text from a new step starts a new paragraph
                        yield {"type": "text", "delta": "\n\n"}
                    step_text = emitted_text = True
                    answer_parts.append(ev.delta)
                    yield {"type": "text", "delta": ev.delta}
                elif et == "response.output_item.added" and getattr(ev.item, "type", "") == "web_search_call":
                    yield {"type": "tool", "id": ev.item.id, "name": "web_search", "label": "Searching the web", "state": "start"}
                elif et == "response.output_item.done":
                    item = ev.item
                    it = getattr(item, "type", "")
                    if it == "function_call":
                        calls.append(item)
                    elif it == "web_search_call":
                        usage["side_cost_usd"] = usage.get("side_cost_usd", 0) + WEB_SEARCH_CALL_USD
                        act = getattr(item, "action", None)
                        q = getattr(act, "query", None) or ""
                        srcs = [getattr(x, "url", None) or (x.get("url") if isinstance(x, dict) else None)
                                for x in (getattr(act, "sources", None) or [])]
                        srcs = [u for u in srcs if u]
                        s.citations.update(srcs)  # pages the search returned count as found, so picks from them are verifiable
                        tool_log.append({"name": "web_search", "query": q, "sources": len(srcs)})
                        yield {"type": "tool", "id": item.id, "name": "web_search", "label": "Searching the web",
                               "state": "done", "summary": q[:80]}
                        if srcs:
                            yield {"type": "results", "items": [{"title": re.sub(r"^https?://(www\.)?", "", u)[:90], "url": u, "meta": "web"} for u in srcs[:8]]}
                    elif it == "message":
                        cites = []
                        for part in getattr(item, "content", []) or []:
                            for ann in getattr(part, "annotations", []) or []:
                                if getattr(ann, "type", "") == "url_citation":
                                    s.citations.add(ann.url)
                                    cites.append({"url": ann.url, "title": getattr(ann, "title", "") or ann.url})
                        if cites:
                            yield {"type": "citations", "items": cites}
                elif et == "response.completed":
                    resp = ev.response
                elif et == "response.incomplete":  # e.g. hit the output-token limit: keep the chain, tell the user
                    resp = ev.response
                    yield {"type": "text", "delta": "\n\n*(The answer was cut short. Ask me to continue.)*"}
                elif et in ("response.failed", "error"):
                    msg = getattr(getattr(ev, "response", None), "error", None) or getattr(ev, "message", "model error")
                    raise RuntimeError(str(msg))
            if resp is not None:
                prev = resp.id
                u = getattr(resp, "usage", None)
                if u:
                    usage["input"] += u.input_tokens or 0
                    usage["output"] += u.output_tokens or 0
                    usage["cached"] += getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0
            usage["steps"] += 1
            if not calls:
                break
            inputs = []
            for c in calls:
                usage["tools"] += 1
                name = c.name
                yield {"type": "tool", "id": c.call_id, "name": name, "label": LABELS.get(name, name), "state": "start"}
                t0 = time.time()
                try:
                    args = json.loads(c.arguments or "{}")
                    fn = HANDLERS.get(name)
                    if not fn:
                        raise ToolError("Unknown tool")
                    with websearch.capture_usage() as search_usage:
                        try:
                            result, events, summary = fn(s, args, keep_open=True) if name == "recommend_data" and mode == "paid" else fn(s, args)
                        finally:
                            if search_usage:
                                usage.setdefault("search_usage", []).extend(search_usage)
                                usage["side_cost_usd"] = usage.get("side_cost_usd", 0) + sum(r["cost_usd"] for r in search_usage)
                    for e in events:
                        yield e
                    yield {"type": "tool", "id": c.call_id, "name": name, "label": LABELS.get(name, name), "state": "done", "summary": summary}
                    tool_log.append({"name": name, "args": args, "ok": True, "summary": summary, "sec": round(time.time() - t0, 1)})
                except ToolError as e:
                    result = {"ok": False, "error": str(e)}
                    yield {"type": "tool", "id": c.call_id, "name": name, "label": LABELS.get(name, name), "state": "error", "summary": str(e)[:140]}
                    tool_log.append({"name": name, "ok": False, "error": str(e)})
                except Exception as e:  # network or parsing failure inside a connector
                    result = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
                    yield {"type": "tool", "id": c.call_id, "name": name, "label": LABELS.get(name, name), "state": "error", "summary": "Service did not respond"}
                    tool_log.append({"name": name, "ok": False, "error": result["error"]})
                inputs.append({"type": "function_call_output", "call_id": c.call_id,
                               "output": json.dumps(result, ensure_ascii=False, default=str)[:24000]})
        s.prev_response_id = prev
        s.recap = None  # the response chain carries the context from here on
        if web and websearch.provider() != "openai":  # OpenAI's tool annotates citations itself
            cites = text_citations(s, "".join(answer_parts))
            if cites:
                yield {"type": "citations", "items": cites}
        # response_id lets the browser restore this conversation after the server session expires
        yield {"type": "done", "usage": usage, "cost_usd": turn_cost(usage, model), "elapsed": round(time.time() - t_start, 1),
               "model": model, "response_id": prev}
    except GeneratorExit:  # the browser left before "done": the model calls already made still cost money
        from .usage import add as tally
        tally("chat_stopped", turn_cost(usage, model))
        raise
    except Exception as e:
        # The last response may be waiting for tool outputs we never sent; continuing from it would fail,
        # so drop the chain. The next turn starts fresh with the state note (scope, graph, picks).
        s.prev_response_id = None
        traceback.print_exc()
        yield {"type": "error", "message": f"Something went wrong: {str(e)[:300]}"}
        yield {"type": "done", "usage": usage, "cost_usd": turn_cost(usage, model), "elapsed": round(time.time() - t_start, 1), "model": model}
    finally:
        s.last_tool_log = tool_log
        if LOG_TURNS:
            try:
                d = RUNTIME_DIR / "logs"
                d.mkdir(parents=True, exist_ok=True)
                with open(d / f"{dt.date.today().isoformat()}.jsonl", "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"t": time.time(), "sid": s.sid, "model": model, "text": text[:2000],
                                         "tools": tool_log, "usage": usage}, default=str) + "\n")
            except OSError:
                pass
