"""The Y-finder agent: the tri-projection prompt, restoring a conversation, and the streaming loop.

run_turn() is a generator of UI events (dicts). The Flask app streams them as
server-sent events; scripts/run_personas.py consumes them headless.
The tool schemas and handlers are in agent_tools.py, and the checks of recommended datasets (verified or not, dead
links) in verify.py; their names stay importable from here.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import traceback

from openai import OpenAI

from . import catalog as catalog_mod
from . import clues, explore, fit, sources, websearch  # noqa: F401  (sources: tests and scripts patch agent.sources)
from .config import LOG_TURNS, MAX_OUTPUT_TOKENS, MAX_STEPS, MODELS, RUNTIME_DIR, openai_key, turn_cost, WEB_SEARCH_CALL_USD
from .geo import valid_bbox
from .geo import parse_resolution_m as geo_parse_res
from .session import Session, layer_path
from .agent_tools import (  # noqa: F401  (the old names, for the app, scripts and tests)
    EDGE, HANDLERS, LABELS, METHOD, NODE, PICK, S, STATE_PORTALS, TOOLS, ToolError, _compact_results, _coverage,
    _fc_extent, _live, _map_public_service, _mosaic_partners, _safe_call, _scope_datetime, _slug, _study_year, _tool,
    _ui_picks, _vector, _web, h_download_data, h_geocode, h_get_access_handbook, h_map_catalog_layer,
    h_map_census_boundaries, h_map_feature_service, h_map_osm_features, h_map_stac_preview, h_offer_choices,
    h_read_web_page, h_recommend_data, h_search_arcgis_online, h_search_catalog, h_search_datagov,
    h_search_stac_items, h_search_tables, h_search_yale_dataverse, h_search_yale_geoblacklight, h_set_scope,
    h_update_influence_graph, h_web_search, mappable, tools_with_web)
from .verify import (  # noqa: F401
    _BARE, _MD_LINK, _check_web_links, _link_dead, _link_evidence, _link_slots, _link_workers, _link_workers_lock,
    _resolve, _start_link_checks, norm_url, text_citations, wait_link_checks)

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
   named layer. When set_scope returns "local_search", the place's own agencies publish in another language: follow
   its note, searching the main factors in that language too (Brazil land use: "uso do solo"), and prefer the
   responsible local agency's data over a global product when it fits the scope. Answer in the user's language, keep
   the dataset's original title with a short translation, and say which language its files and documentation are in.
   Read descriptions, especially for collections with abbreviated titles. A result with a service_url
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
   imagery, drone surveys, or field data). An overall "likely" (shown to users as "Fits, needs a check") means what
   could be checked fits but the metadata leave out something the study needs: say what to check, in the fit's own
   words, never call it a confirmed fit. A "time hint" flags data whose stated frequency does not suit the study
   (monthly values for a six-day window); mention it when it matters.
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


# A local model behind an OpenAI-compatible server (e.g. llama.cpp, vLLM, Seppia) can run the conversation:
# YFINDER_LOCAL_MODEL names it, YFINDER_LOCAL_BASE_URL is the server (http://127.0.0.1:8003/v1). Such servers keep no
# response chain (no previous_response_id), so the agent keeps the conversation in the session and sends it in full.
# Web search, embeddings and the other model calls stay on OpenAI.
LOCAL_MODEL = os.environ.get("YFINDER_LOCAL_MODEL", "").strip()
LOCAL_BASE_URL = os.environ.get("YFINDER_LOCAL_BASE_URL", "").strip()
_local_client = None


def is_local(model: str | None) -> bool:
    return bool(LOCAL_MODEL and LOCAL_BASE_URL and model == LOCAL_MODEL)


def client_for(model: str | None) -> OpenAI:
    """The client that serves this conversation model."""
    global _local_client
    if not is_local(model):
        return client()
    if _local_client is None:
        _local_client = OpenAI(base_url=LOCAL_BASE_URL, api_key=os.environ.get("YFINDER_LOCAL_API_KEY", "local"),
                               timeout=600, max_retries=1)
    return _local_client


def _step_as_input(text: str, calls: list) -> list[dict]:
    """One model step as input items for the next request: its text and its function calls (reasoning is dropped)."""
    items = [{"role": "assistant", "content": text}] if text else []
    return items + [{"type": "function_call", "call_id": c.call_id, "name": c.name, "arguments": c.arguments or "{}"}
                    for c in calls]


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
        said = p.get("said") if isinstance(p.get("said"), dict) else {}
        for k in ("t0", "t1", "res_m", "unit"):  # what the dataset's service, title or description added to the card
            v = geo_parse_res(p.get("resolution")) if k == "res_m" else p.get(k)
            if said.get(k) in clues.ORIGINS and v and not (it or {}).get(k):
                meta[k] = v
                meta["said"] = {**(meta.get("said") or {}), k: said[k]}
        # fit labels are recomputed by the rules, never taken from the browser
        p.update(fit=fit.assess(meta, s.scope, (s.graph or {}).get("question")), meta=meta, map=mappable(meta) if it else False,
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
    local = is_local(model)
    prev = None if local else s.prev_response_id
    history = list(getattr(s, "local_history", None) or []) if local else None  # the conversation so far (local model)
    instructions = SYSTEM.format(today=dt.date.today().isoformat()) + paid_instructions(mode)
    emitted_text = False
    answer_parts: list[str] = []
    yield {"type": "status", "text": "Thinking"}
    if mode == "paid":
        yield {"type": "text", "delta": "Paid data cost money. Open data stay the first choice where they fit.\n\n"}
    try:
        for step in range(MAX_STEPS):
            last = step == MAX_STEPS - 1
            tools = tools_with_web() if web else TOOLS
            if local:  # built-in tools (OpenAI web search) exist only on OpenAI
                tools = [t for t in tools if t.get("type") == "function"]
            kwargs = dict(model=model, instructions=instructions, input=history + inputs if local else inputs, tools=tools,
                          reasoning={"effort": cfg.get("effort", "low")}, max_output_tokens=MAX_OUTPUT_TOKENS, stream=True)
            if web and websearch.provider() == "openai" and not local:
                kwargs["include"] = ["web_search_call.action.sources"]
            if prev:
                kwargs["previous_response_id"] = prev
            if last:
                kwargs["tool_choice"] = "none"
            try:
                stream = client_for(model).responses.create(**kwargs)
            except Exception as e:  # stale previous_response_id: start fresh with a state note
                if prev and "previous_response" in str(e):
                    kwargs.pop("previous_response_id")
                    prev = None
                    if getattr(s, "recap", None) and step == 0:  # restored conversation whose chain has expired
                        inputs[0] = {"role": "user", "content": s.recap + "\n\n" + inputs[0]["content"]}
                        s.recap = None
                    stream = client_for(model).responses.create(**kwargs)
                else:
                    raise
            calls, resp = [], None
            step_text = False
            first_part = len(answer_parts)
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
            if local:
                history = history + inputs + _step_as_input("".join(answer_parts[first_part:]), calls)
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
        s.prev_response_id = None if local else prev
        if local:
            s.local_history = history  # kept only after a complete turn, so it never ends on unanswered tool calls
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
