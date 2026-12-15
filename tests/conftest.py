"""When YF_MUTANT is set, break one safeguard on purpose (used by scripts/mutation_check.py).

A good test suite must fail for every mutant. If a mutant survives, the tests are too weak.
"""
import os
import re

os.environ.setdefault("YFINDER_JANITOR", "0")  # tests call janitor.sweep() themselves
os.environ.setdefault("YFINDER_USAGE_DIR", __import__("tempfile").mkdtemp(prefix="yf_usage_"))  # daily tallies never touch runtime/
os.environ.setdefault("YFINDER_WARM", "0")  # no index warm-up thread; tests call catalog_index.warm() themselves
os.environ.setdefault("YFINDER_PREVIEWS", "0")  # no background network calls; tests run previews.build directly
os.environ.setdefault("YFINDER_BROWSER", "0")  # no headless browser in tests; they fake browser.find
os.environ.setdefault("YFINDER_LINKCHECK", "0")  # recommend_data does not open web links in tests
os.environ.setdefault("YFINDER_SERVICE_FACTS", "0")  # nor reads a dataset's map service for its dates and detail
os.environ.setdefault("YFINDER_TABLE_SPANS", "0")  # nor asks open data portals for a table's years
os.environ.setdefault("YFINDER_EXPLORE_MODEL", "0")  # exploration never calls the model in tests
os.environ.setdefault("YFINDER_EXPLORE_NAMES", "0")  # nor the reverse geocoder
os.environ.setdefault("YFINDER_MODEL_CHECK", "0")  # nor asks OpenAI for its newest model
os.environ.setdefault("YFINDER_STUDIES_TERMS", "0")  # similar studies use the graph's words unless a test fakes the call
# Keep unit tests isolated even when the shell points at a live catalog for demo recording.
# Tests that need an index or vectors build their own and override these paths with monkeypatch.
os.environ["YFINDER_CATALOG_INDEX"] = os.path.join(os.path.dirname(__file__), "no-catalog-index.sqlite")
os.environ["YFINDER_VECTOR_DIR"] = os.path.join(os.path.dirname(__file__), "no-vectors")
os.environ.setdefault("YFINDER_REFINE_WEB", "0")
MUTANT = os.environ.get("YF_MUTANT")

if MUTANT:
    from yfinder import agent, catalog, fit, sources

    def _good(*_a, **_k):
        return {"label": "good", "reason": "mutant"}

    def _patch_moved(name, value):
        """A name that moved out of agent.py: patch it in the module whose code reads it (agent_tools.py or
        verify.py) and in the old agent.<name> alias that tests and scripts still use."""
        from yfinder import agent_tools, verify
        for module in (agent, agent_tools, verify):
            if hasattr(module, name):
                setattr(module, name, value)

    if MUTANT == 'agol_public_means_open':
        from yfinder import harvest
        _normalize_arcgis = harvest.normalize
        def ignore_arcgis_keywords(source, record, **context):
            if source in ('agol', 'hub'):
                record = dict(record, typeKeywords=[])
                if isinstance(record.get('properties'), dict):
                    record['properties'] = dict(record['properties'], typeKeywords=[])
            return _normalize_arcgis(source, record, **context)
        harvest.normalize = ignore_arcgis_keywords
    elif MUTANT == 'studies_model_links_trusted':
        from yfinder import studies
        studies.model_fields = lambda item: dict(item)
    elif MUTANT == 'studies_run_without_click':
        from yfinder.config import STATIC_DIR
        import pytest
        @pytest.fixture(autouse=True)
        def studies_auto_mutant(monkeypatch):
            from pathlib import Path
            original = Path.read_text
            def read(path, *a, **kw):
                value = original(path, *a, **kw)
                if path == STATIC_DIR / 'app.js':
                    value += '\nsetTimeout(startStudies, 0);\n'
                return value
            monkeypatch.setattr(Path, 'read_text', read)
    elif MUTANT == "paid_mode_always_on":
        agent.paid_instructions = lambda mode: agent.PAID_INSTRUCTIONS
    elif MUTANT == "paid_focus_keeps_unsourced_urls":
        from yfinder import websearch
        original_luna = websearch._luna_search
        def paid_luna(*a, **kw):
            original_guard = websearch._sourced_url
            if kw.get("focus") == "paid":
                websearch._sourced_url = lambda url, allowed: True
            try:
                return original_luna(*a, **kw)
            finally:
                websearch._sourced_url = original_guard
        websearch._luna_search = paid_luna
    elif MUTANT == "luna_keeps_unsourced_urls":
        from yfinder import websearch
        websearch._sourced_url = lambda url, allowed: True
    elif MUTANT == "read_page_follows_private_redirect":
        from yfinder import websearch
        original_public_page_url = websearch.public_page_url
        websearch.public_page_url = lambda url: True if "127.0.0.1" in url else original_public_page_url(url)
    elif MUTANT == "found_keeps_question":
        from yfinder import found
        _candidate = found.candidate

        def candidate(meta):
            result = _candidate(meta)
            if result is not None:
                result['question'] = meta.get('question')
            return result
        found.candidate = candidate
    elif MUTANT == "cog_follows_redirects":
        from yfinder import cog
        cog.FOLLOW_REDIRECTS = True
    elif MUTANT == "cog_accepts_browser_url":
        from yfinder import cog
        cog.request_args_allowed = lambda args: True
    elif MUTANT == 'refine_web_dead_links_kept':
        from unittest.mock import patch
        from yfinder import refine
        _validate_web = refine.validate_web

        def keep_dead(leads, versions):
            with patch.dict(os.environ, {'YFINDER_LINKCHECK': '0'}):
                return _validate_web(leads, versions)
        refine.validate_web = keep_dead
    elif MUTANT == 'refine_web_makes_ready':
        from yfinder import refine
        _readiness = refine.readiness
        refine.readiness = lambda needs, scope=None: ('ready' if any(n.get('via') == 'web' for n in needs)
            and all(n.get('found') for n in needs) else _readiness(needs, scope))
    elif MUTANT == 'refine_missing_is_found':
        from yfinder import refine
        refine.readiness = lambda needs, scope=None: 'ready'
    elif MUTANT == 'refine_browser_hint_trusted':
        from yfinder import refine
        _refine_note = refine.chat_note
        refine.chat_note = lambda s, hint: str(hint) if isinstance(hint, dict) and hint.get('version') else _refine_note(s, hint)
    elif MUTANT == "search_ignores_meaning":  # the semantic score never reaches the ranking
        from yfinder import catalog as catalog_module
        catalog_module.hybrid = lambda lex, cos: lex
    elif MUTANT == "series_key_merges_products":  # the first three title words name a series again (NO2 = SO2)
        from yfinder import catalog as catalog_module
        catalog_module.series_key = lambda it: (it.get("provider") or "").lower().strip() + "|" + " ".join(
            re.findall(r"[a-z0-9]+", (it.get("title") or "").lower())[:3])
    elif MUTANT == "versions_dropped":  # grouped versions are hidden instead of listed under their result
        from yfinder import catalog as catalog_module
        catalog_module.MAX_VERSIONS = 0
    elif MUTANT == "oldest_version_stands":  # the best-scoring version stands for its product even when outdated
        from yfinder import catalog as catalog_module
        catalog_module.NEWER_NEAR = 2.0
    elif MUTANT == "place_cards_capped":  # the study place's own layers wait behind three worldwide ones again
        from yfinder import catalog as catalog_module
        catalog_module.MAX_PLACE_EXTRA = 0
    elif MUTANT == "any_card_passes_the_cap":  # every strong harvested card counts as one of the study place
        from yfinder import catalog as catalog_module
        catalog_module.of_the_place = lambda it, scope: True
    elif MUTANT == "non_latin_finds_nothing":  # a question written in Chinese finds nothing again
        from yfinder import catalog as catalog_module
        catalog_module.meaning_only = lambda query: False
    elif MUTANT == "start_outranks_version":  # GSMaP V7 (from 2014) counts as newer than V8 (from 1998)
        from yfinder import catalog as catalog_module
        _recency = catalog_module.recency
        catalog_module.recency = lambda it: (lambda r: (r[0], r[1], r[3], r[2]))(_recency(it))
    elif MUTANT == "waiting_copy_keeps_the_place":  # an original is folded under a mirror that waits behind the cap
        import inspect
        import textwrap
        from yfinder import catalog as catalog_module
        _src = textwrap.dedent(inspect.getsource(catalog_module.Catalog.search))
        _old = 'if g is not None and (g["wait"] is None or len(result) >= limit):'
        assert _src.count(_old) == 1, "the takeover test in Catalog.search has changed: update this mutant"
        _ns = {}
        exec(compile(_src.replace(_old, "if g is not None:"), catalog_module.__file__, "exec"), catalog_module.__dict__, _ns)
        catalog_module.Catalog.search = _ns["search"]
    elif MUTANT == "deepseek_no_credit_no_fallback":  # every search keeps failing when DeepSeek is out of credit
        from yfinder import websearch
        websearch.OUT_OF_CREDIT_PAUSE = 0
    elif MUTANT == "model_switch_untested":  # a newer model is adopted without the test call
        from yfinder import models
        models._works = lambda model, key: True
    elif MUTANT == "services_accept_http":
        from yfinder import services
        services.public_url = lambda url: isinstance(url, str) and url.startswith(('http://', 'https://'))
    elif MUTANT == "harvest_unsafe_urls":
        from yfinder import harvest
        harvest.url = lambda value: value
    elif MUTANT == "resolution_always_good":
        fit.check_resolution = _good
    elif MUTANT == "extent_ignored":
        fit.check_extent = _good
    elif MUTANT == "time_ignored":
        fit.check_time = _good
    elif MUTANT == "overall_best_not_worst":
        _orig = fit.assess

        def assess(meta, scope):
            f = _orig(meta, scope)
            known = [f[k]["label"] for k in ("extent", "time", "resolution") if f[k]["label"] in fit.ORDER]
            f["overall"] = max(known, key=fit.ORDER.get) if known else "unknown"
            return f
        fit.assess = assess
    elif MUTANT == "everything_verified":
        _patch_moved("_resolve", lambda s, ref, title: ({"title": title}, "catalog"))
    elif MUTANT == "no_url_safety":
        sources.safe_url = lambda url: True
        sources._public_host = lambda host: True
    elif MUTANT == "tokenizer_drops_sensor_names":
        catalog._SENSOR = re.compile(r"(?!x)x")
        catalog._COMPOUND = re.compile(r"(?!x)x")
    elif MUTANT == "no_synonyms":
        catalog.SYNONYMS.clear()
    elif MUTANT == "graph_keeps_bad_edges":
        _orig_graph = agent.h_update_influence_graph

        def graph(s, a):
            res, ev, label = _orig_graph(s, a)
            res.pop("note", None)
            s.graph["edges"] += [{"source": "ghost", "target": s.graph["outcome"], "note": ""}]
            res["edges"] = len(s.graph["edges"])
            return res, ev, label
        _patch_moved("h_update_influence_graph", graph)
        agent.HANDLERS["update_influence_graph"] = graph   # the loop dispatches through this table
    elif MUTANT == "downloads_kept_after_session":
        from yfinder import downloads, session
        session.END_HOOKS.clear()
    elif MUTANT == "download_follows_redirects":
        from yfinder import downloads
        downloads._http_get = lambda url: downloads.requests.get(url, headers=downloads.UA, stream=True, allow_redirects=True)
    elif MUTANT == "geolibre_any_url":
        from yfinder import geolibre
        geolibre.SLUG_RE = re.compile(r".+")
    elif MUTANT == "previews_not_session_only":
        from yfinder import downloads
        downloads.track = lambda s, layers, label: None
    elif MUTANT == "browser_cookies_to_any_site":
        from yfinder import downloads
        downloads._cookie_for = lambda url, cookies: {"Cookie": "; ".join(cookies.values())} if cookies else None
    elif MUTANT == "browser_opens_licensed_pages":
        from yfinder import browser, previews
        previews._browser_ok = lambda s, pick: browser.available() and s.browser_tries < previews.MAX_BROWSER
    elif MUTANT == "dead_links_trusted":
        _patch_moved("_check_web_links", lambda picks: [])
    elif MUTANT == "explore_ignores_pause":
        from yfinder import explore
        _orig_control = explore.control
        explore.control = lambda s, action: _orig_control(s, "resume" if action == "pause" else action)
    elif MUTANT == "explore_hides_uneven_sample":
        from yfinder import explore
        _orig_time = explore._time_part
        explore._time_part = lambda g, mask, sampled: _orig_time(g, mask, False)
    elif MUTANT == "explore_no_stand_in_note":
        from yfinder import explore
        explore._proxy = lambda v, factor: ""
    elif MUTANT == "acs_always_income":
        from yfinder import previews
        previews.ESRI_ACS_RACE = previews.ESRI_ACS_INCOME
    elif MUTANT == "socrata_first_rows":
        from yfinder import previews
        previews._socrata = lambda s, pick, meta: (previews._download_table(s, pick, meta, meta["soda"] + "?$limit=50000", "x.csv", "portal")
                                                   if meta.get("soda") else None)
    elif MUTANT == "dataverse_no_join":
        from yfinder import previews
        previews._join_dataset_table = lambda *a, **k: None
    elif MUTANT == "geocode_takes_first_answer":  # no boundary preference, no retry without "District"
        from yfinder import sources
        sources._boundary = lambda data: None
        sources.ADMIN_WORDS = __import__("re").compile(r"(?!x)x")
    elif MUTANT == "us_box_spans_globe":
        from yfinder import sources
        sources._is_united_states = lambda d: False
    elif MUTANT == "already_card_without_layer":  # "Already on the map" without naming or sending the layer
        from yfinder import previews
        previews._already = lambda layer: dict(previews.ALREADY, layers=[])
    elif MUTANT == "acs_ignores_age":  # a "Child population" factor previews median income again
        from yfinder import previews
        previews._acs_measure = lambda factors, why="": "race" if previews.RACE_WORDS.search((factors + " " + why).lower()) else "income"
    elif MUTANT == "feedback_keeps_everything":  # the whole request body and the raw address go into the file
        from yfinder import app as app_module
        app_module._feedback_row = lambda body, ip: dict(body, who=ip)
    elif MUTANT == "rate_limit_trusts_any_header":  # CF-Connecting-IP believed from anyone
        from yfinder import app as app_module
        app_module._from_cloudflare = lambda addr: True
    elif MUTANT == "gl_style_any_color":  # any text the browser sends goes into GeoLibre's style file as a colour
        from yfinder import gl_style
        gl_style.HEX = re.compile(r".+")
    elif MUTANT == "tables_without_years":
        from yfinder import sources
        sources.socrata_span = lambda soda, field: None
    elif MUTANT == 'share_ignores_delete_token':
        from yfinder import shares
        shares._authorized = lambda record, token: True
    elif MUTANT == 'time_limit_fails_nightly':  # a source stopping at its time limit fails the night (false alarms)
        from yfinder import health
        original_outcome = health.harvest_outcome
        def outcome(incomplete, errors, cards, previous):
            names = [r if isinstance(r, str) else r.get('source') for r in incomplete
                     if isinstance(r, str) or r.get('status') not in ('done', 'limit')]
            return original_outcome([], list(errors) + names, cards, previous)
        health.harvest_outcome = outcome
    elif MUTANT == 'refresh_restarts_from_scratch':  # a stopped refresh starts again at the beginning every run
        from yfinder import harvest_sources
        harvest_sources.unfinished = lambda source, state: False
    elif MUTANT == 'sweep_drops_recent_updates':  # a finished refresh drops cards an update since a date added
        from yfinder import harvest_sources
        harvest_sources.Harvester._kept_ids = lambda self: set(self.seen)
    elif MUTANT == 'sweep_drops_failed_parts':  # a finished refresh drops the cards of a repository it could not read
        from yfinder import harvest_sources
        harvest_sources.Harvester.protect = lambda self, prefix: None
    elif MUTANT == 'adopted_refresh_drops_cards':  # a refresh taken over from the older state drops its earlier cards
        from yfinder import harvest_sources
        harvest_sources.Harvester._may_drop = lambda self: True
    elif MUTANT == 'stop_reasons_merged':  # a metadata cap and failed portals are reported as the time limit
        from yfinder import harvest_sources
        harvest_sources.stop_status = lambda e: ('time', '')
    elif MUTANT == 'stall_never_warns':  # a refresh that never moves stays OK on the health line
        from yfinder import health
        health.stalled = lambda run: []
    elif MUTANT == 'failed_embeddings_ok':  # batches the embedding service refused go unreported
        from yfinder import vectors
        _update_vectors = vectors.update

        def update_vectors(*a, **k):
            r = _update_vectors(*a, **k)
            r.update(failed_batches=0, failed_cards=0, without_vectors=0)
            return r
        vectors.update = update_vectors
    elif MUTANT == 'vectors_mixed_sets_served':  # a reader takes a matrix and ids that do not belong together
        from yfinder import vectors
        vectors.whole_set = lambda M, ids, boxes: True
    elif MUTANT == 'spend_skips_background':  # only answered questions reach the daily spending
        from yfinder import usage
        _add_usage = usage.add
        usage.add = lambda kind, cost_usd=0.0, n=1: _add_usage(kind, cost_usd, n) if kind in ('chat', 'paid', 'refine', 'studies') else None
    elif MUTANT == 'method_search_scans_vectors':  # every search scans the harvested vectors, twice
        from yfinder import catalog_index
        catalog_index.Index.may_hold = lambda self, *a, **k: True
    elif MUTANT == 'dates_cut_to_years':  # harvested cards keep only years
        from yfinder import harvest
        harvest.put_dates = lambda c, first, last: None
    elif MUTANT == 'health_always_ok':  # the health check never reports a problem
        from yfinder import health
        original_summary = health.summary
        health.summary = lambda f, now=None: ('OK', original_summary(f, now)[1])
    elif MUTANT == 'import_trusts_layer_urls':
        import pytest
        from pathlib import Path
        from yfinder.config import STATIC_DIR

        @pytest.fixture(autouse=True)
        def import_layer_mutant(monkeypatch):
            original = Path.read_text
            def read(path, *args, **kw):
                value = original(path, *args, **kw)
                if path == STATIC_DIR / 'projects.js':
                    value = value.replace("if (obj(v)) out[k] = Object.fromEntries", "if (obj(v)) out[k] = v; else out[k] = Object.fromEntries")
                return value
            monkeypatch.setattr(Path, 'read_text', read)
    # ---- answer correctness: confirmed versus likely fit, countries, dates, readiness, versions, joins, studies
    elif MUTANT == 'likely_counts_as_good':  # an unknown dimension the study asks for no longer holds back "good"
        _overall = fit.overall
        fit.overall = lambda parts, scope, meta=None: (("good", "") if _overall(parts, scope, meta)[0] == "likely"
                                                       else _overall(parts, scope, meta))
    elif MUTANT == 'country_check_ignored':  # only the rectangle decides: the US box holds Toronto
        from yfinder import countries
        countries.study_verdict = lambda bbox, codes: None
    elif MUTANT == 'dates_rounded_to_month':  # day dates count as their whole month
        _period = fit._period

        def month_period(s):
            p = _period(s)
            if not p or p[2] != "day":
                return p
            import datetime as _dt
            d = _dt.date.fromordinal(p[0])
            return _period(f"{d.year}-{d.month:02d}")
        fit._period = month_period
    elif MUTANT == 'model_values_unlabelled':  # values from the model or a web page read like catalog metadata
        fit._from_model = lambda meta, keys, what, out: out
    elif MUTANT == 'refine_trusts_unverified_picks':
        from yfinder import refine
        refine.checked_pick = lambda p: True
    elif MUTANT == 'refine_unit_not_required':  # a named reporting unit no longer needs confirming
        from yfinder import refine
        _solid = refine.solid
        refine.solid = lambda f, scope=None: _solid(f, {k: v for k, v in (scope or {}).items() if k != 'unit_of_analysis'})
    elif MUTANT == 'preview_sig_ignores_measure':  # a new measure for the same dataset keeps the old preview
        from yfinder import previews
        previews._sig = lambda s, pick: previews.scope_sig(s.scope or {})
    elif MUTANT == 'preview_late_job_overwrites':  # an earlier background job replaces a newer preview
        from yfinder import previews
        previews._current = lambda s, ref, sig: True
    elif MUTANT == 'stale_findings_fed_to_chat':  # findings from an earlier scope or graph still reach the chat
        from yfinder import explore
        explore.outdated = lambda run, s: False
    elif MUTANT == 'stale_findings_exported':
        import pytest
        from pathlib import Path
        from yfinder.config import STATIC_DIR

        @pytest.fixture(autouse=True)
        def stale_export_mutant(monkeypatch):
            original = Path.read_text
            def read(path, *args, **kw):
                value = original(path, *args, **kw)
                if path == STATIC_DIR / 'projects.js':
                    value = value.replace("function exploreStale(x, scope, graph) {", "function exploreStale(x, scope, graph) { return false;")
                return value
            monkeypatch.setattr(Path, 'read_text', read)
    elif MUTANT == 'grid_drops_rows':  # the old grid: as many rows as columns, so a tall study area loses its top
        from yfinder import explore
        _shape = explore._grid_shape
        explore._grid_shape = lambda box: (*_shape(box)[:4], _shape(box)[3])
    elif MUTANT == 'join_ignores_duplicate_ids':
        from yfinder import explore
        explore._repeats = lambda g, key: False
    elif MUTANT == 'join_trusts_any_shared_id':  # a shared ID column is believed even when it names other places
        from yfinder import explore
        explore._same_places = lambda gf, gc, fi, ci: 1.0
    elif MUTANT == 'join_ignores_study_area':
        from yfinder import explore
        explore._in_box = lambda g, box: __import__("numpy").ones(g.n, bool)
    elif MUTANT == 'studies_authors_truncated':
        from yfinder import studies
        studies.MAX_AUTHORS = 3
    elif MUTANT == 'studies_keep_weak_matches':  # a broad topic or an unnamed factor is listed as a similar study
        from yfinder import studies
        studies.shared_node = lambda match, shared, graph: ''
    elif MUTANT == 'studies_instruments_as_datasets':
        from yfinder import studies
        studies.data_kind = lambda name, proposed='': 'dataset'
    elif MUTANT == 'openalex_no_cooldown':  # every search goes out again right after a 429
        from yfinder import studies
        studies.cool_down = lambda seconds: None
    # ---- what to check, the frequency hint, and accent folding
    elif MUTANT == 'frequency_hint_ignored':  # monthly values for a six-day window pass without a word
        fit.frequency_hint = lambda meta, scope, question=None: ""
    elif MUTANT == 'vector_check_text_missing':  # mapped features get the generic "how detailed" text
        fit.geometry = lambda meta: ""
    elif MUTANT == 'accents_not_folded':  # "Indígenas" and "Indigenas" are different words again
        catalog.fold = lambda text: str(text or "").lower()
    elif MUTANT in ('share_updates_without_asking', 'typing_runs_vector_search', 'delete_keeps_shares'):
        # Front-end mutants: the tests read static/app.js, static/js/*.js and static/projects.js through Path.read_text.
        import pytest
        from pathlib import Path
        from yfinder.config import STATIC_DIR
        edits = {
            # Copy link updates a changed shared copy without asking (review bug 7).
            'share_updates_without_asking': ('js/share.js', "const choice = await shareAsk();", "const choice = 'update';"),
            # Typing runs the search by meaning (paid query embeddings) on every pause of 250 ms.
            'typing_runs_vector_search': ('app.js', "quick = setTimeout(() => search(false), ms[0]);", "quick = setTimeout(() => search(true), ms[0]);"),
            # Deleting a conversation leaves its shared copies on the server (review bug 8).
            'delete_keeps_shares': ('projects.js', "function linksFor(links, owners) {", "function linksFor(links, owners) { return [];"),
        }
        target, old, new = edits[MUTANT]

        @pytest.fixture(autouse=True)
        def front_end_mutant(monkeypatch):
            original = Path.read_text
            def read(path, *args, **kw):
                value = original(path, *args, **kw)
                if path == STATIC_DIR / target:
                    assert old in value, f'mutant {MUTANT} no longer matches {target}'
                    value = value.replace(old, new)
                return value
            monkeypatch.setattr(Path, 'read_text', read)
    elif MUTANT == 'events_accept_any_name':
        from yfinder import app as _app
        _app.EVENT_NAMES = type('AnyName', (), {'__contains__': lambda self, name: True})()
    elif MUTANT == 'events_store_ip':  # the in-memory rate limit keys on the visitor's address itself
        from yfinder import app as _app
        _app._event_key = lambda: _app._client_ip()
    elif MUTANT == 'events_count_robots':
        from yfinder import app as _app
        _app._not_counted = lambda: False
    elif MUTANT == 'licensed_cap_ignored':
        from yfinder import licensed as _lic
        _lic.MAX_ANY = 10 ** 6
    elif MUTANT == 'local_language_hint_lost':
        from yfinder import agent_tools as _at
        _at.local_search_hint = lambda scope: None
    elif MUTANT == 'title_year_makes_poor':
        from yfinder import fit as _fit
        _said = _fit._from_model
        _fit._from_model = lambda meta, keys, what, out: dict(_said(meta, keys, what, out), label=out["label"])
    elif MUTANT == 'service_facts_private_host':
        import types
        from yfinder import facts as _facts
        _facts.services = types.SimpleNamespace(public_url=lambda *a, **k: True)
    elif MUTANT == 'licensed_floor_ignored':
        from yfinder import licensed as _lic
        _lic.MIN_ANY = 0.0
    elif MUTANT == 'blocked_domain_fetched':
        from yfinder import licensed as _lic
        _lic.blocked = lambda url: False
    elif MUTANT == 'price_figure_passes':
        from yfinder import licensed as _lic
        _lic.PRICE = re.compile(r"(?!x)x")
    else:
        raise SystemExit(f"unknown mutant {MUTANT}")
