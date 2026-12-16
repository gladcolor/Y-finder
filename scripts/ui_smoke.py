"""Browser smoke test of the page itself, without model calls:  python scripts/ui_smoke.py [--url URL] [--shots DIR]

Starts the app on a free local port (unless --url is given), opens it in headless Chromium (Playwright) and does what
a visitor does: the welcome screen, a recorded demo, the cost line, a Yes and a No with a comment, the data guide, a
reload, a layer's style (and the style Full GIS gets), the design notes and a phone-sized screen. Exits 1 when a check fails or the page throws a script error.

With --url the votes are skipped (they would land in the live feedback file). --shots DIR saves two pictures of the
finished demo (chat with the map, and the Data tab) for the README.
"""
import argparse
import json
import os
import re
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOISE = re.compile(r"Failed to load resource|net::ERR|WebGL|GPU stall|tile|favicon", re.I)  # network and graphics chatter
failures: list[str] = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        failures.append(what)


def serve():
    """The app on a free local port, with a throwaway runtime folder and nothing that calls out (previews, browser, model)."""
    tmp = tempfile.mkdtemp(prefix="yf_smoke_")
    os.environ.update(YFINDER_RUNTIME_DIR=tmp, YFINDER_PREVIEWS="0", YFINDER_BROWSER="0", YFINDER_EXPLORE="0",
                      YFINDER_JANITOR="0", YFINDER_LINKCHECK="0", YFINDER_MODEL_CHECK='0', YFINDER_WARM='0',
                      YFINDER_STUDIES_TERMS='0', YFINDER_EXPLORE_MODEL='0', YFINDER_REFINE_WEB='0', YFINDER_TABLE_SPANS='0',
                      YFINDER_SERVICE_FACTS='0')
    sys.path.insert(0, str(ROOT))
    import logging

    from werkzeug.serving import make_server
    logging.getLogger("werkzeug").setLevel(logging.ERROR)   # no request log between the checks

    from yfinder.app import create_app
    srv = make_server("127.0.0.1", 0, create_app(), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}/", Path(tmp)


def rows(tmp):
    p = tmp / "feedback" / "feedback.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


VECTOR_ROW = """() => [...document.querySelectorAll('#layerList .lrow')].findIndex((r) =>
    /Areas|Lines|Points/.test((r.querySelector('svg.gl') || {}).getAttribute?.('aria-label') || ''))"""


def basemap_checks(page):
    """Catch wrong visibility, overlay ordering, missing credits and a preference lost on reload."""
    page.wait_for_function("window.YF?.state.mapReady", timeout=60_000)
    shots = ROOT / "runtime" / "basemaps"
    shots.mkdir(parents=True, exist_ok=True)
    page.set_viewport_size({"width": 1500, "height": 900})
    if page.locator("body").evaluate("b => b.classList.contains('wide')"):
        page.click("#btnWide")
    editor = page.locator("#layerList .lsty[aria-expanded=true]")
    if editor.count():
        editor.click()
    # A data imagery overlay intentionally covers the basemap; hide it so the pictures show the chosen base.
    raster_ids = page.evaluate("[...YF.state.layers.values()].filter(e => e.d.kind === 'raster' && e.visible).map(e => e.d.id)")
    for lid in raster_ids:
        page.locator(f"#layerList .lrow[data-id='{lid}'] [data-act=vis]").click()
    # Exercise the application's coverage handler as another overlay that must survive every switch.
    page.locator('[data-act=cov]').first.evaluate("b => b.click()")
    page.locator("#baseStreets").focus()
    page.keyboard.press("Tab")
    check(page.locator("#baseSat").evaluate("b => b === document.activeElement"), "basemap buttons follow keyboard tab order")
    page.keyboard.press("Enter")
    check(page.locator("#baseSat").get_attribute("aria-pressed") == "true", "Enter selects a basemap")
    expected = {
        "baseStreets": [], "baseSat": ["esri-imagery"],
        "baseHybrid": ["hybrid-imagery", "esri-roads", "esri-places"],
        "baseColour": ["esri-streets"], "baseTopo": ["esri-topo"], "baseDark": ["esri-dark", "esri-dark-labels"],
    }
    all_base = ["esri-imagery", "hybrid-imagery", "esri-roads", "esri-places", "esri-streets", "esri-topo", "esri-dark",
                "esri-dark-labels"]
    # Include a late overlay as well as the study area / demo data added by the app before switching.
    page.evaluate("""() => {
        const m = YF.map;
        m.addSource('smoke-late', {type:'geojson', data:{type:'FeatureCollection', features:[]}});
        m.addLayer({id:'smoke-late', type:'line', source:'smoke-late'});
    }""")
    for ident, want in expected.items():
        page.click(f"#{ident}")
        got = page.evaluate("""(base) => {
            const m = YF.map, layers = m.getStyle().layers;
            const visible = (id) => m.getLayoutProperty(id, 'visibility') !== 'none';
            const original = YF.state.streetLayers;
            const overlays = layers.filter(l => !base.includes(l.id) && !original.some(o => o.id === l.id));
            const topBase = Math.max(...base.filter(visible).map(id => layers.findIndex(l => l.id === id)));
            return {shown:base.filter(visible), original:original.map(l => visible(l.id)),
                restored:original.every(l => m.getLayoutProperty(l.id, 'visibility') === l.visibility),
                overlaysAbove:overlays.length > 1 && overlays.every(l => layers.indexOf(l) > topBase),
                pressed:[...document.querySelectorAll('.basemap-grid [aria-pressed=true]')].map(b=>b.id),
                sat:document.querySelector('#btnLayers').classList.contains('sat')};
        }""", all_base)
        check(sorted(got["shown"]) == sorted(want), f"{ident}: only its basemap raster layers are visible")
        check(got["restored"] if ident in ("baseStreets", "baseSat") else not any(got["original"]),
              f"{ident}: original street style visibility is correct")
        check(got["overlaysAbove"], f"{ident}: study area, data and late overlays stay above basemap")
        check(got["pressed"] == [ident] and got["sat"] == (ident in ("baseSat", "baseHybrid")),
              f"{ident}: accessible selection and imagery Layers button agree")
        page.wait_for_timeout(450)
        if want:
            credit = page.locator(".maplibregl-ctrl-attrib-inner").text_content()
            check("Esri" in credit,
                  f"{ident}: active source credits reach map attribution")
        if ident in ("baseHybrid", "baseDark"):
            page.wait_for_timeout(1800)
            page.click("#btnLayers")
            if ident == "baseDark":
                # Use MapLibre's map-wide feature query through the real popup handler. SwiftShader's
                # point picking can miss rendered polygons; this check concerns popup content and contrast.
                page.evaluate("YF.map.fire('click', {lngLat:YF.map.getCenter()})")
                page.wait_for_selector(".yf-pop .maplibregl-popup-content")
                contrast = page.evaluate("""() => ['#mapLegend', '.yf-pop .maplibregl-popup-content', '.maplibregl-ctrl-attrib']
                    .map(s => {const c=getComputedStyle(document.querySelector(s)); return [c.color,c.backgroundColor];})""")
                check(all(bg.startswith(('rgb(255, 255, 255)', 'rgba(255, 255, 255,')) and fg != 'rgb(255, 255, 255)'
                          for fg, bg in contrast), "Dark keeps light legend, popup and attribution surfaces with dark text")
                page.wait_for_timeout(300)
            page.screenshot(path=str(shots / ("hybrid.png" if ident == "baseHybrid" else "dark.png")))
            if page.locator(".maplibregl-popup-close-button").count():
                page.locator(".maplibregl-popup-close-button").click()
            page.click("#btnLayers")
    page.screenshot(path=str(shots / "panel-desktop.png"))
    # Restore Streets after a replacement too, preserving any originally hidden style layers.
    page.click("#baseStreets")
    check(page.evaluate("YF.state.streetLayers.every(l => YF.map.getLayoutProperty(l.id, 'visibility') === l.visibility)"),
          "returning from Dark restores original street visibility exactly")
    page.click("#baseDark")
    page.reload()
    page.wait_for_function("window.YF?.state.mapReady && YF.state.basemap === 'dark'", timeout=60_000)
    check(page.evaluate("YF.map.getLayoutProperty('esri-dark', 'visibility') === 'visible'")
          and page.locator("#baseDark").get_attribute("aria-pressed") == "true", "basemap choice survives reload")
    page.wait_for_selector(".msg.bot .fb")
    page.click("#btnLayers")
    check(page.locator("#layerPanel").is_visible(), "Layers panel still opens after restoring Dark")
    page.click("#baseStreets")
    page.click("#btnLayers")



def earth_at(href):
    """lat, lon from a Google Earth web link, or None."""
    m = re.match(r"https://earth\.google\.com/web/@(-?[\d.]+),(-?[\d.]+),", href or "")
    return (float(m.group(1)), float(m.group(2))) if m else None


def catalog_checks(page):
    """Catalog tab: a chip with no words lists its cards after a loading line, pages follow on, and no card carries a
    link built from a missing address (a missing viewer once became a GeoLibre button to the page 'undefined')."""
    page.click(".tabs button[data-tab=catalog]")
    page.locator("#catQ").fill("")
    page.evaluate("""() => { const f = window.fetch; window._yfSlow = f;
        window.fetch = (u, o) => String(u).includes('api/catalog/search') ? new Promise((r) => setTimeout(() => r(f(u, o)), 600)) : f(u, o); }""")
    page.locator("#catChips button", has_text="Methods").first.click()
    check("loading" in (page.locator("#catMeta").get_attribute("class") or "") and "Loading" in page.locator("#catMeta").inner_text(),
          "a Catalog chip shows a loading line while its cards come")
    page.wait_for_selector("#catRes .ccard"); page.evaluate("() => { window.fetch = window._yfSlow; }")
    n = page.locator("#catRes .ccard").count()
    check(n > 0 and "cards" in page.locator("#catMeta").inner_text(), f"the Methods chip lists its cards with nothing typed ({n})")
    bad = page.evaluate("() => [...document.querySelectorAll('#catRes a')].map((a) => a.getAttribute('href') || '').filter((h) => /undefined|null/.test(h))")
    check(not bad, f"no catalog card links to a missing address ({bad[:2]})")
    page.locator("#catChips button", has_text="All").first.click()
    # Typing runs the quick keyword search; the search by meaning waits for a pause or Enter.
    urls = []
    def listen(r):
        if "api/catalog/search" in r.url:
            urls.append(r.url)
    page.locator("#catQ").fill("")
    page.wait_for_timeout(1000)
    page.on("request", listen)
    page.locator("#catQ").press_sequentially("land cover", delay=40)
    page.wait_for_timeout(450)
    typing = list(urls)
    page.wait_for_timeout(900)
    paused = urls[len(typing):]
    page.locator("#catQ").press("Enter")
    page.wait_for_timeout(400)
    entered = urls[len(typing) + len(paused):]
    page.remove_listener("request", listen)
    check(len(typing) == 1 and "keywords_only=1" in typing[0], f"typing in Catalog runs the keyword search only ({len(typing)} requests)")
    check(len(paused) == 1 and "keywords_only" not in paused[0], "a pause in typing runs one search by meaning")
    check(len(entered) == 1 and "keywords_only" not in entered[0], "Enter runs the search by meaning at once")
    page.wait_for_selector("#catRes .ccard")
    page.locator("#catQ").fill("")
    page.wait_for_timeout(1000)


def earth_checks(page):
    """Past images in Google Earth: the Scope card opens the study area, the Layers panel the current map view."""
    page.click(".tabs button[data-tab=frame]")
    a = page.locator("#scopeEarth")
    href = a.get_attribute("href") if a.count() else None
    bbox = page.evaluate("() => (window.YF && window.YF.state.scope && window.YF.state.scope.bbox) || null")
    at = earth_at(href)
    check(at is not None and a.get_attribute("target") == "_blank" and "noopener" in (a.get_attribute("rel") or ""),
          f"the Scope card links to past images in Google Earth ({href})")
    if at and bbox:
        check(bbox[1] <= at[0] <= bbox[3] and bbox[0] <= at[1] <= bbox[2], "the Google Earth link opens inside the study area")
    if not page.locator("#layerPanel").is_visible():
        page.click("#btnLayers")
    v = page.locator("#earthView")
    check(v.is_visible() and earth_at(v.get_attribute("href")) is not None, "the Layers panel links the map view to Google Earth")
    check(page.locator(".msg.bot .earth-note").count() == 0, "no Google Earth note under a question that is not about change")


def earth_note_checks(browser, base, errors):
    """A question about change over years (Beijing and the 2008 Olympics) gets one Google Earth note under the answer."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
    ctx.add_init_script("window.YF_TEST = true")
    ctx.add_init_script("try { sessionStorage.setItem('yf_demo_speed', '100');  } catch (e) {}")
    page = ctx.new_page(); page.on("pageerror", lambda e: errors.append("earth: " + str(e)))
    page.goto(base); page.wait_for_selector("#demos .demo-card")
    card = page.locator("#demos .demo-card[data-id='beijing_olympics']").first
    if not card.count():
        print("skip  earth note: no beijing_olympics demo"); ctx.close(); return
    if not card.is_visible():
        page.locator("details.more-demos summary").first.click(); page.wait_for_timeout(300)
    card.click()
    page.wait_for_selector(".demo-end", timeout=180_000)
    notes = page.locator(".msg.bot .earth-note a")
    at = earth_at(notes.first.get_attribute("href")) if notes.count() else None
    check(notes.count() == 1 and at is not None and 39 < at[0] < 41.5 and 115 < at[1] < 118,
          f"one Google Earth note over Beijing under the change question ({notes.count()}, {at})")
    ctx.close()


def removed_layer_checks(page):
    """A layer the user removes can come back: Undo right away, or Add back from the Removed layers list."""
    count = lambda: page.locator("#layerList .lrow").count()
    n = count()
    lid = page.locator("#layerList .lrow").last.get_attribute("data-id")
    page.locator(f"#layerList .lrow[data-id='{lid}'] [data-act=rm]").click()
    page.wait_for_timeout(300)
    check(count() == n - 1 and page.locator("#layerList .lundo [data-undo]").count() == 1, "removing a layer offers Undo")
    page.locator("#layerList .lundo [data-undo]").click()
    page.wait_for_function("(id) => !!document.querySelector(`#layerList .lrow[data-id='${id}']`)", arg=lid, timeout=30_000)
    check(count() == n and page.locator("#layerList .lremoved").count() == 0, "Undo puts the layer back")
    page.locator(f"#layerList .lrow[data-id='{lid}'] [data-act=rm]").click()
    page.wait_for_timeout(300)
    page.locator("#layerList .lremoved summary").click()
    check(page.locator("#layerList .lremoved [data-addback]").count() == 1, "the Removed layers list holds the removed layer")
    page.locator("#layerList .lremoved [data-addback]").click()
    page.wait_for_function("(id) => !!document.querySelector(`#layerList .lrow[data-id='${id}']`)", arg=lid, timeout=30_000)
    check(count() == n and page.locator("#layerList .lremoved").count() == 0, "Add back draws the layer again")

def style_checks(page):
    """The style editor: a colour, a field to colour by, Full GIS gets the same style, a reload keeps it, Reset."""
    i = page.evaluate(VECTOR_ROW)
    if i < 0:
        check(False, "a layer with areas, lines or points to style")
        return
    row = page.locator("#layerList .lrow").nth(i)
    lid = row.get_attribute("data-id")
    glyph = lambda: page.locator(f"#layerList .lrow[data-id='{lid}'] svg.gl").inner_html()
    colours = lambda: set(re.findall(r"#[0-9a-f]{6}", glyph(), re.I))
    own = colours()
    row.locator(".lsty").click()
    ed = page.locator(f".lsty-ed[data-for='{lid}']")
    check(ed.count() == 1 and row.locator(".lsty").get_attribute("aria-expanded") == "true", "the layer glyph opens its style editor")
    by = ed.locator("select[data-k=by]")
    if by.count() and by.input_value():   # a layer that came coloured by a field: back to one colour first
        by.select_option("")
        ed = page.locator(f".lsty-ed[data-for='{lid}']")
    ed.locator("button[data-color='#be123c']").click()
    check("#be123c" in glyph(), "a colour picked in the editor shows in the layer glyph")
    ed.locator("input[type=color]").evaluate("(el) => { el.value = '#123456'; el.dispatchEvent(new Event('input')); el.dispatchEvent(new Event('change')); }")
    check("#123456" in glyph(), "any colour from the colour picker works too")
    rng = ed.locator("input[data-k=opacity]")
    if rng.count():
        rng.evaluate("(el) => { el.value = '0.6'; el.dispatchEvent(new Event('input')); el.dispatchEvent(new Event('change')); }")
        check(ed.locator("input[data-k=opacity] + output").inner_text() == "60%", "the opacity slider says what it set")
    page.click("#modeGIS")
    page.wait_for_timeout(500)
    src = page.locator("#geolibre").get_attribute("src") or ""
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(src).query, keep_blank_values=True)
    check(len(q.get("data", [])) >= 1 and len(q["data"]) == len(q.get("style", [])), f"every layer GeoLibre opens has a style ({len(q.get('data', []))} layers)")
    mine = [s for d, s in zip(q.get("data", []), q.get("style", [])) if f"/api/layers/{lid}/" in d]
    doc = page.evaluate("(u) => fetch(u).then((r) => r.json())", mine[0]) if mine and mine[0] else {}
    paints = [v for l in doc.get("layers", []) for k, v in l.get("paint", {}).items() if k in ("fill-color", "line-color", "circle-color")]
    check("#123456" in paints, f"Full GIS gets the colour picked in Map view ({paints[:2]})")
    page.click("#modeMap")
    page.wait_for_timeout(300)
    page.reload()
    page.wait_for_selector(".msg.bot .fb")
    page.wait_for_function("(id) => !!document.querySelector(`#layerList .lrow[data-id='${id}'] svg.gl`)", arg=lid, timeout=60_000)
    # Another layer can redraw the list while this GeoJSON is still fetching.
    # Its provisional glyph exists before addLayer restores the saved style.
    page.wait_for_function("(id) => !!YF.state.layers.get(id)?.sty", arg=lid, timeout=60_000)
    check("#123456" in glyph(), "a reload keeps the style")
    page.click("#btnLayers")
    page.wait_for_timeout(300)
    page.locator(f"#layerList .lrow[data-id='{lid}'] .lsty").click()
    ed = page.locator(f".lsty-ed[data-for='{lid}']")
    nums = ed.locator("select[data-k=by] optgroup[label^='Numbers'] option")
    if nums.count():
        by = ed.locator("select[data-k=by]")
        by.select_option(nums.first.get_attribute("value"))
        ed = page.locator(f".lsty-ed[data-for='{lid}']")
        ranges = page.locator("#mlBody .ml-r").all_inner_texts()
        check(ed.locator("[data-ramp]").count() == 6 and sum("–" in r or "≥" in r for r in ranges) >= 2,
              f"colouring by a number gives classes, ramps and a legend ({len(ranges)} legend rows)")
        ed.locator("[data-ramp='Viridis']").click()
        ed = page.locator(f".lsty-ed[data-for='{lid}']")
        check("#440154" in glyph(), "a ramp picked in the editor recolours the layer")
    ed.locator("[data-act=reset]").click()
    check(colours() == own, f"Reset brings back the layer's own style ({sorted(own)})")


def refine_checks(browser, base, errors):
    """Real UI actions against faked streams, plus the tour on a genuine first visit."""
    from tests.test_refine import version
    shots = Path(os.environ.get('YFINDER_REFINE_SHOTS', ROOT / 'runtime' / 'refine_check'))
    shots.mkdir(parents=True, exist_ok=True)
    ctx = browser.new_context(viewport={'width': 1440, 'height': 1000}, reduced_motion='reduce')
    ctx.add_init_script("sessionStorage.setItem('yf_demo_speed', '100')")
    page = ctx.new_page(); page.on('pageerror', lambda e: errors.append('refine: ' + str(e)))
    page.goto(base); page.wait_for_selector('#refineToggle'); page.wait_for_timeout(1500)
    check(not page.locator('#tour').is_visible(), 'the tour does not cover the page on a first visit')
    page.click('#takeTour')
    check(page.locator('#tour').is_visible(), 'Take the tour opens it')
    page.click('#tourSkip')
    check(not page.locator('#tour').is_visible(), 'Skip closes the tour')
    graph = dict(question='How does canopy relate to heat in Connecticut?', outcome='heat', edges=[{'source':'trees','target':'heat'}],
                 nodes=[dict(id='trees', label='Tree canopy', role='source', core=True), dict(id='heat', label='Heat', role='sink', core=True)])
    chat_requests = []; refine_requests = []
    def stream(route, events):
        route.fulfill(status=200, content_type='text/event-stream', body=''.join('data: ' + json.dumps(e) + '\n\n' for e in events))
    def fake_refine(route):
        req = route.request.post_data_json; refine_requests.append(req)
        v = version(); v['direction'] = req['direction'] if req['direction'] != 'fit' else 'focused'
        variants = [dict(v, question=v['question']), dict(v, question='How does canopy vary with summer temperature across Connecticut towns in 2020?'),
                    dict(v, question='Do Connecticut tracts with more trees have lower summer temperatures in 2020?')]
        rid = 'smoke-refine-' + str(len(refine_requests))
        f = dict(overall='good', extent=dict(label='good', reason='Covers area'), time=dict(label='good', reason='Covers 2020'),
                 resolution=dict(label='good', reason='Tracts'), access=dict(label='open', reason='Open'))
        best = dict(ref='cur:test', title='Tree canopy and temperature', source='Curated', fit=f, access=f['access'])
        stream(route, [dict(type='session', sid='refine-smoke-session'), dict(type='refine_candidates', id=rid, versions=variants, web_pending=True),
                       *[dict(type='refine_check', id=rid, i=i, readiness=['ready','partial','gaps'][i],
                              needs=[dict(measure='Tree canopy', found=i < 2, best=best if i < 2 else None),
                                     dict(measure='Temperature', found=i == 0, best=best if i == 0 else None)]) for i in (2,0,1)],
                       dict(type='refine_web', id=rid, note=None, leads=[dict(version=1, need=1,
                            title='Summer temperature by census tract', url='https://data.example.org/temperature', publisher='City open data')]),
                       dict(type='refine_check', id=rid, i=1, readiness='partial', needs=[
                            dict(measure='Tree canopy', found=True, best=best, web=[]),
                            dict(measure='Temperature', found=True, best=None, via='web', web=[dict(version=1, need=1,
                                 title='Summer temperature by census tract', url='https://data.example.org/temperature', publisher='City open data')])]),
                       dict(type='done', id=rid, elapsed=7, cost_usd=.015, usage={}, model='gpt-6.1-terra')])
    def fake_chat(route):
        req = route.request.post_data_json; chat_requests.append(req)
        if req['message'] == 'No graph please':
            stream(route, [dict(type='text', delta='The earlier comparison still applies.'), dict(type='done', elapsed=1, usage={})]); return
        if req['message'] == 'Failed turn please':
            stream(route, [dict(type='graph', graph=graph), dict(type='error', message='A faked failure.'), dict(type='done', elapsed=1, usage={})]); return
        stream(route, [dict(type='graph', graph=graph), dict(type='text', delta='Compare canopy and heat at the tract level.'),
                       dict(type='choices', options=['Use towns', 'Keep tracts']), dict(type='done', elapsed=1, usage={})])
    page.route('**/api/refine', fake_refine); page.route('**/api/chat', fake_chat)
    for label, width, height, wide in [('desktop',1440,1000,False), ('wide',1800,1100,True), ('phone',390,844,False)]:
        # Switch desktop mode before narrowing: the phone's arrows control sheet height.
        if label == 'phone' and page.locator('body').evaluate("b => b.classList.contains('wide')"):
            page.click('#btnWide')
        page.set_viewport_size(dict(width=width, height=height))
        if page.locator('body').evaluate("b => b.classList.contains('wide')") != wide:
            page.click('#btnWide')
        page.evaluate("document.querySelector('#toast').hidden = true; YF.openTour()")
        for i in range(4):
            check(page.locator('#tourCount').inner_text() == f'{i+1} of 4', f'{label}: tour step {i+1}')
            rect = page.locator('#tour').bounding_box()
            check(rect['x'] >= 0 and rect['y'] >= 0 and rect['x'] + rect['width'] <= width + 1 and rect['y'] + rect['height'] <= height + 1,
                  f'{label}: tour fits screen')
            page.screenshot(path=str(shots / f'{label}-tour-{i+1}.png'))
            if i < 3: page.click('#tourNext')
        page.locator('#tourRefine').uncheck(); check(page.locator('#refineToggle').get_attribute('aria-pressed') == 'false', 'tour checkbox controls preference')
        page.locator('#tourRefine').check(); page.click('#tourNext')
        page.locator('#q').fill('Does green space make people healthier?')
        check(page.locator('#refineFirst').is_visible(), 'five word draft exposes Refine first')
        page.click('#refineToggle'); check(not page.locator('#refineFirst').is_visible(), 'off hides Refine first')
        tip = page.locator('#ask > .near-tip'); tb = tip.bounding_box() if tip.count() else None; sw = page.locator('#refineToggle').bounding_box()
        check(bool(tb) and tip.is_visible() and 0 <= sw['y'] - (tb['y'] + tb['height']) <= 24 and tb['x'] <= sw['x'] + sw['width'] / 2 <= tb['x'] + tb['width'],
              f"the Refine note sits just above its switch ({tb}, {sw})")
        page.click('#refineToggle'); users = page.locator('.msg.user').count()
        page.click('#refineFirst'); page.wait_for_function('!YF.state.busy')
        check(page.locator('.msg.user').count() == users, 'draft refinement adds no user bubble')
        card = page.locator('.refine-card').last
        check(card.locator('.refine-version').count() == 3 and card.locator('.ready').count() == 1, 'stream renders three checked versions')
        check(page.locator('#q').input_value() == '', 'Refine first empties draft')
        check(card.locator('.refine-directions').count() == 1, 'draft card offers all directions')
        check(card.locator('.refine-version[data-i="1"] summary').inner_text() == 'Partial: data found for 2 of 2 needs, 1 on the web', 'web need updates summary without becoming Ready')
        check(card.locator('.refine-version').evaluate_all('(nodes) => nodes.map(n => n.dataset.i).join()') == '0,1,2', 'versions keep their positions as results arrive')
        check('Web finds are leads' in card.locator('.refine-foot').inner_text(), 'footer explains web leads')
        web = card.locator('.refine-web-lead a')
        check(web.count() == 1 and web.get_attribute('rel') == 'noopener noreferrer' and web.get_attribute('target') == '_blank', 'web link opens safely in a new tab')
        card.locator('.refine-version[data-i="1"] summary').click()
        card.locator('summary').first.click(); page.evaluate("document.querySelector('#toast').hidden = true")
        if label == 'phone': page.click('#btnWide')
        card.scroll_into_view_if_needed(); page.screenshot(path=str(shots / f'{label}-card.png')); card.screenshot(path=str(shots / f'{label}-web-card.png'))
        card.locator('[data-r=edit]').first.click(); check('canopy' in page.locator('#q').input_value(), 'Edit fills question box')
        card.locator('[data-r=further]').first.click(); card.locator('.refine-version .refine-chip').filter(has_text='Why and how').first.click()
        page.wait_for_function('!YF.state.busy')
        check(refine_requests[-1]['direction'] == 'deeper', 'Refine further creates a branch')
        page.reload(); page.wait_for_selector('.refine-card')
        card = page.locator('.refine-card').first
        check(card.locator('.refine-web-lead a').count() == 1 and 'Found on the web' in card.text_content(), 'reload restores web leads and web-only need')
        card.locator('[data-r=search]').first.click(); page.wait_for_function('!YF.state.busy')
        check(chat_requests[-1].get('refine', {}).get('i') == 0 and set(chat_requests[-1]['refine']) == {'id','i'}, 'reloaded search sends only ID and index')
        check(page.locator('.refined-tag').count() > 0, 'refined user bubble shows direction tag')
        check(not page.locator('.refine-row').last.is_visible(), 'the eight refinements start folded')
        page.locator('.takeaway [data-t=refine]').click()
        check(page.locator('.refine-row').last.locator('.refine-chip').count() == 8 and page.locator('.refine-row').last.is_visible(), 'one click shows the eight refinements')
        page.locator('.refine-row').last.scroll_into_view_if_needed(); page.screenshot(path=str(shots / f'{label}-row.png'))
        page.click('#refineToggle'); check(not page.locator('.refine-row').last.is_visible() and not page.locator('.takeaway [data-t=refine]').is_visible(), 'off hides the answer row and its button')
        page.click('#refineToggle')
        check(page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), f'{label}: no horizontal overflow')
        page.evaluate("YF.send('No graph please')"); page.wait_for_function('!YF.state.busy')
        check(page.locator('.refine-row').count() == 1, 'turn without graph adds no row')
        page.reload(); page.wait_for_selector('.refine-row.used', state='attached')
        check(page.locator('.refine-row:not(.used)').count() == 0, 'reload preserves used rows after non-graph turn')
        page.evaluate("YF.send('Failed turn please')"); page.wait_for_function('!YF.state.busy')
        check(page.locator('.refine-row').count() == 1, 'failed graph turn adds no row')
        page.click('#btnNew')
    # Tour replay opens the real recorded refinement demo.
    page.evaluate('YF.openTour()')
    for _ in range(3): page.click('#tourNext')
    page.click('#tourDemo'); page.wait_for_selector('.demo-end', timeout=180_000)
    check(page.locator('.refine-card').count() == 2 and page.locator('.refine-version.chosen').count() == 1, 'tour plays the refinement demo and highlights its chosen version')
    ctx.close()


def graph_reading_checks(browser, base, errors):
    """Real replay and restored findings, then a search through the normal chat stream.

    The current recordings contain no relate findings, so restore deterministic
    preview findings over the real mobility demo without changing its recording.
    """
    ctx = browser.new_context(viewport={"width":1440,"height":950})
    ctx.add_init_script("window.YF_TEST=true; sessionStorage.setItem('yf_demo_speed','100'); localStorage.setItem('yf_explore_auto','0')")
    page = ctx.new_page()
    page.on('pageerror', lambda e: errors.append('graph reading: ' + str(e)))
    page.goto(base)
    check(page.locator('#graphReading:visible').count() == 0, 'no graph explanation before a graph exists')
    from demo_text_check import scan
    page.evaluate("""() => {
        const el=document.createElement('section'); el.id='text-check-fixture';
        el.innerHTML='<span>undefined s</span><span>$NaN</span><span>[object Object]</span><span>(null)</span>'
          +'<a href="">Empty</a><a href="/undefined">Missing</a><img src="/null">'
          +'<span hidden>Infinity</span><span>A null hypothesis test</span>';
        document.body.append(el);
    }""")
    found = scan(page, 'fixture', 'Chat')
    check(len(found) == 7, 'text sweep detects visible broken values and targets, ignoring hidden text and null hypothesis')
    page.locator('#text-check-fixture').evaluate('e=>e.remove()')
    thumb_source = (ROOT / 'static/js/map.js').read_text(encoding='utf-8').split('  function thumbSVG(',1)[1].split('\n  //',1)[0].strip()
    thumb_result = page.evaluate("""source => {
        try {
          const thumb=new Function('return (function thumbSVG('+source+')')();
          const ring=Array.from({length:200000},(_,i)=>[Math.cos(i/1000),Math.sin(i/1000)]);
          const svg=thumb({features:[{geometry:{type:'Polygon',coordinates:[ring]}}]},'#123456');
          return svg.startsWith('<svg') && !/NaN|Infinity/.test(svg);
        } catch { return false; }
    }""",thumb_source)
    check(thumb_result, 'detailed geometry produces a finite thumbnail without overflowing the argument stack')
    page.goto(base + '?demo=mobility_health')
    page.wait_for_selector('.demo-end', state='attached', timeout=180_000)
    page.click('.tabs button[data-tab="data"]')
    likely = page.locator('#picks .one.likely')
    check(page.locator('#picks .fitdot.likely').count() > 0 and likely.count() > 0
          and likely.first.inner_text().startswith('Fits, needs a check. Check the'),
          'a fit that needs a check shows its own dot and says what to check')
    pill = page.locator('.rpill', has_text='Data').last.inner_text()
    check(re.search(r'Data \d+ of \d+ fit \(\d+ needs? a check\)', pill) is not None, f'the Data pill counts the fits that need a check: {pill!r}')
    hint = 'Monthly values: one value spans your 6-day window.'
    shown = page.evaluate("""hint => {
        const p = YF.state.picks.find(x => x.fit && x.fit.time); p.fit.time.hint = hint; YFApp.renderData();
        const card = [...document.querySelectorAll('#picks .dcard')].find(c => c.dataset.ref === p.ref);
        return {card: card.querySelector('.fhint')?.textContent || '', guide: YFApp.guideMarkdown(), short: YFApp.guideShort(),
                csv: YFProject.csv([p])};
    }""", hint)
    check(shown['card'] == hint, 'a frequency hint shows on the dataset card')
    check(f'- Time: {hint}' in shown['guide'] and shown['csv'].count(hint) == 1, 'the research guide and the CSV carry the frequency hint')
    check('"Fits, needs a check" means' in shown['guide'] and 'Likely fit' not in shown['guide'] + shown['short'],
          'the research guide says what "Fits, needs a check" means')
    page.click('.tabs button[data-tab="frame"]')
    check(page.locator('#graphReading').is_visible(), 'demo renders graph explanation')
    if not page.locator('#graphReading').count():
        ctx.close()
        return
    # Build findings from real graph links, including an indirect pair.
    sample = page.evaluate("""() => {
        const g=YF.state.graph, es=g.edges.slice(0,2);
        const fs=es.map((e,i)=>({id:'reading-'+i,kind:'relate',edge:[e.source,e.target],rho:i ? .01 : .55,
          chart:i ? null : {type:'groups',inside:[],outside:[]},n:40,headline:'Preview comparison',detail:'Sample only'}));
        const outcome=g.nodes.find(n=>n.id===g.outcome || n.role==='outcome');
        const c=YF.state.conv; c.explore={status:'done',findings:fs,synthesis:{summary:'A preview lead to check.'}};
        // Deliberate missing outcome to exercise the search entry point even
        // when a newer recording happens to have data for every core factor.
        for (const t of c.turns) for (const ev of t.ev) if (ev.type==='graph')
          ev.graph.nodes.filter(n=>n.id===outcome.id).forEach(n=>n.data_coverage='uncovered');
        localStorage.setItem('yf_conversations_v1',JSON.stringify([c]));
        return {outcome:outcome.label,findings:fs};
    }""")
    page.goto(base + '?test=1')
    page.wait_for_function('YF.state.explore?.findings?.length === 2')
    page.click('.tabs button[data-tab="frame"]')
    text = page.locator('#graphReading').inner_text()
    check(sample['outcome'] in text, 'explanation names restored outcome')
    labels = page.evaluate("YF.state.cy.edges('.tested').map(e=>e.data('rl'))")
    check(len(labels) == 2 and all(label in text for label in labels), 'tested prose matches graph numeric labels')
    check('strong difference' in text and 'higher inside' in text and 'no clear relationship' in text and 'across 40 places' in text,
          'tested prose includes strength, effect direction and sample size')
    page.locator('#graphReading a').click()
    check(page.locator('#tab-insights').evaluate("e=>e.classList.contains('on')"), 'explanation links to Insights')
    page.click('.tabs button[data-tab="frame"]')
    requests = []
    def fake_chat(route):
        requests.append(route.request.post_data_json)
        check(page.locator('#graphReading button').is_disabled(), 'graph search is disabled while a turn runs')
        events = [dict(type='text',delta='Search received.'),dict(type='done',elapsed=1,usage={})]
        route.fulfill(status=200,content_type='text/event-stream',body=''.join('data: '+json.dumps(e)+'\n\n' for e in events))
    page.route('**/api/chat', fake_chat)
    button = page.locator('#graphReading button')
    label = button.inner_text().removeprefix('Search data for ')
    button.click()
    page.wait_for_function('!YF.state.busy')
    check(bool(requests) and requests[-1]['message'].startswith('Find data for "'+label+'":'), 'graph search button sends a chat turn')
    check(not button.is_disabled(), 'graph search is enabled after a turn ends')
    # A synthesis-only or chart-type update must refresh prose even when rho is unchanged.
    updated = dict(status='done',findings=sample['findings'])
    updated['findings'][0]['chart'] = None
    page.route('**/api/session/*/explore', lambda route: route.fulfill(json=updated))
    page.click('.tabs button[data-tab="insights"]')
    page.locator('#insHead [data-xa=start]').click()
    page.wait_for_function("!YF.state.explore.synthesis")
    page.click('.tabs button[data-tab="frame"]')
    text = page.locator('#graphReading').inner_text()
    check('ρ +0.55' in text and page.locator('#graphReading a').count() == 0,
          'same-value finding type and synthesis changes refresh prose')
    check(page.evaluate("YF.state.cy.edges('.tested').some(e=>e.data('rl')==='ρ +0.55')"),
          'same-value finding type update refreshes graph label')
    # A new scope makes the findings stale: dimmed with a note, out of the graph and project files, rerun only on a click.
    scope = page.evaluate('YF.state.scope')
    def scope_chat(route):
        events = [dict(type='scope', scope=dict(scope, time_start='1999')), dict(type='done', elapsed=1, usage={})]
        route.fulfill(content_type='text/event-stream', body=''.join('data: '+json.dumps(e)+'\n\n' for e in events))
    page.unroute('**/api/chat', fake_chat)
    page.route('**/api/chat', scope_chat)
    page.evaluate("YF.send('Scope fixture')")
    page.wait_for_function('!YF.state.busy')
    page.click('.tabs button[data-tab="frame"]')
    check(page.evaluate("YF.state.cy.edges('.tested').length") == 0 and 'Checked on' not in page.locator('#graphReading').inner_text(),
          'findings from an earlier scope leave the graph labels and reading')
    check(page.evaluate("!('explore' in YF.projectSnapshot().conversation)"), 'project files leave findings from an earlier scope out')
    page.click('.tabs button[data-tab="insights"]')
    check('Findings are from the earlier scope; explore again' in page.locator('#insHead').inner_text()
          and page.locator('#insList .xcard.old').count() == 2 and page.locator('#xPill').is_hidden(),
          'a new scope marks earlier findings stale, with a note and no map pill')
    page.locator('#insHead [data-xa=start]').click()
    page.wait_for_function("document.querySelectorAll('#insList .xcard.old').length === 0")
    check('earlier scope' not in page.locator('#insHead').inner_text(), 'Explore again brings the findings up to date')
    page.unroute('**/api/chat', scope_chat)
    page.route('**/api/chat', fake_chat)
    graph = dict(question='Hub and thresholds',outcome='o',nodes=[
        dict(id=i,label=label,core=True,data_coverage='covered')
        for i,label in [('a','Upstream A'),('b','Upstream B'),('h','Hub'),('z','Upstream Z'),('o','Outcome')]],
        edges=[dict(source=a,target=b) for a,b in [('a','b'),('b','h'),('z','h'),('h','o')]])
    def fixture_chat(route):
        events = [dict(type='graph',graph=graph),dict(type='done',elapsed=1,usage={})]
        route.fulfill(content_type='text/event-stream',body=''.join('data: '+json.dumps(e)+'\n\n' for e in events))
    page.unroute('**/api/chat', fake_chat)
    page.route('**/api/chat', fixture_chat)
    page.evaluate("YF.state.picks=[]; YF.send('Hub fixture')")
    page.click('.tabs button[data-tab="frame"]')
    text = page.locator('#graphReading').inner_text()
    check('Hub is the hub: 3 factors lead into it on the way to the outcome.' in text and 'Data:' not in text
          and 'Checked on' not in text, 'hub counts distinct upstream factors and no picks shows only graph structure')
    findings = [dict(id='cut-'+str(i),kind='relate',edge=[e['source'],e['target']],rho=value,headline='Threshold',detail='Sample')
                for i,(e,value) in enumerate(zip(graph['edges'],[.099,.1,.3,-.5]))]
    page.evaluate("fs=>{YF.state.picks=[{}]; YF.state.explore={status:'done',findings:fs};}", findings)
    page.evaluate("YF.send('Threshold fixture')")
    page.click('.tabs button[data-tab="frame"]')
    text = page.locator('#graphReading').inner_text()
    check(all(w in text for w in ['no clear relationship','weak relationship','moderate relationship','strong relationship'])
          and text.index('ρ -0.5') < text.index('ρ +0.3') < text.index('ρ +0.1') < text.index('ρ +0.099'),
          'strength boundaries and descending absolute-value ordering')
    check('higher Hub goes with lower Outcome' in text and page.locator('#graphReading button').count() == 0,
          'negative rank direction and fully covered core has no search')
    findings.append(dict(id='indirect',kind='relate',edge=['a','o'],rho=.9,headline='Indirect',detail='Sample'))
    page.evaluate("fs=>YF.state.explore.findings=fs",findings)
    page.evaluate("YF.send('Indirect fixture')")
    page.click('.tabs button[data-tab="frame"]')
    text = page.locator('#graphReading').inner_text()
    check('compared through other factors' in text and 'ρ +0.099' not in text,
          'indirect comparisons are named and limited to four tested links')
    graph['edges'].append(dict(source='h',target='b'))
    page.evaluate("YF.send('Cycle fixture')")
    page.click('.tabs button[data-tab="frame"]')
    check('3 factors lead into it, and it leads to 1 other' in page.locator('#graphReading').inner_text(),
          'cycles terminate without duplicate ancestor counts')
    graph.pop('outcome')
    graph['edges'] = [dict(source='a',target='o')]
    # Remove the other isolated nodes so the unambiguous sink is the outcome.
    graph['nodes'] = [n for n in graph['nodes'] if n['id'] in ('a','o')]
    page.evaluate("YF.send('Sink fixture')")
    page.click('.tabs button[data-tab="frame"]')
    check('Outcome is the outcome.' in page.locator('#graphReading').inner_text(), 'sink fallback identifies an unmarked outcome')
    graph['nodes'][0]['data_coverage'] = 'uncovered'
    page.evaluate("YF.send('Core gap fixture')")
    page.click('.tabs button[data-tab="frame"]')
    check(page.locator('#graphReading button').inner_text() == 'Search data for Upstream A'
          and "can't be tested end to end" not in page.locator('#graphReading').inner_text(),
          'covered outcome searches the first uncovered core factor without an outcome warning')
    graph['nodes'][0]['data_coverage'] = 'partial'
    page.evaluate("YF.send('Partial core fixture')")
    page.click('.tabs button[data-tab="frame"]')
    text = page.locator('#graphReading').inner_text()
    check(page.locator('#graphReading button').count() == 0 and '1 factor fully covered, 1 partly covered.' in text
          and 'Every core factor has data.' in text, 'partial core has data and needs no missing-data button')
    page.evaluate("YF.state.picks=[]; YF.send('No datasets fixture')")
    page.click('.tabs button[data-tab="frame"]')
    check('Checked on' not in page.locator('#graphReading').inner_text() and 'Data:' not in page.locator('#graphReading').inner_text(),
          'existing findings remain hidden until datasets are checked')
    ctx.close()


def paid_checks(browser, base, errors):
    """Both paid entry points, gaps, errors and persistence through the real UI."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
    ctx.add_init_script("window.YF_TEST = true; sessionStorage.setItem('yf_demo_speed', '100')")
    page = ctx.new_page()
    page.on('pageerror', lambda e: errors.append('paid: ' + str(e)))
    page.goto(base + '?demo=foottraffic')
    page.wait_for_selector('.demo-end', state='attached', timeout=180_000)
    covered = page.evaluate("YF.state.graph.nodes.filter(n => n.core).every(n => YF.state.picks.some(p => p.factors.includes(n.id) && ['good','likely','partial'].includes(p.fit.overall)))")
    check(covered and page.locator('.msg.bot').last.locator('.paid-note').count() == 0, 'covered demo answer has no paid gap note')
    page.click('.tabs button[data-tab="data"]')
    check(page.locator('#paidDataRow').is_visible() and page.locator('#btnPaid').is_visible(), 'Data tab offers paid search after demo')
    check(page.locator('#paidDataRow').evaluate("e => !!(e.compareDocumentPosition(document.querySelector('#methods')) & Node.DOCUMENT_POSITION_FOLLOWING)"), 'paid row precedes Methods')
    shots = ROOT / 'runtime' / 'paid_checks'
    shots.mkdir(parents=True, exist_ok=True)
    page.locator('#paidDataRow').scroll_into_view_if_needed()
    page.screenshot(path=str(shots / 'data-entry.png'))
    pick = page.evaluate('YF.state.picks[0]')
    graph = dict(question='A fully covered question?', outcome='a', edges=[], nodes=[
        dict(id='a', label='Visits', role='outcome', core=True), dict(id='b', label='Health', role='driver', core=True)])
    pick['factors'] = ['a', 'b']; pick['fit']['overall'] = 'good'
    requests = []
    def fake(route):
        req = route.request.post_data_json; requests.append(req)
        g = dict(graph)
        if req['message'] in ('Gaps', 'Gaps again'):
            g['question'] = 'A question with gaps?'
            picks = [dict(pick, factors=['a'])]
        else:
            picks = [pick]
        if req['message'] == 'Dead pick':
            g['question'] = 'A question with dead data?'; picks = [dict(pick, verified='unverified')]
        if req['message'] == 'Failed gap':
            g['question'] = 'A failed question?'; picks = []
        events = [dict(type='graph', graph=g), dict(type='recommendations', picks=picks, methods=[])]
        events += [dict(type='error', message='Faked failure')] if req['message'] == 'Failed gap' else [dict(type='text', delta='Done.')]
        events.append(dict(type='done', usage={}, elapsed=1))
        route.fulfill(status=200, content_type='text/event-stream', body=''.join('data: ' + json.dumps(e) + '\n\n' for e in events))
    page.route('**/api/chat', fake)
    page.click('#btnPaid'); page.wait_for_function('!YF.state.busy')
    check(requests[-1].get('mode') == 'paid' and requests[-1]['message'] == 'Search paid and licensed data for this question', 'Data paid button sends mode and visible message')
    check(page.locator('.refined-tag').last.inner_text() == 'Paid data search', 'paid turn shows its tag')
    check(page.locator('#btnPaid').inner_text() == 'Search paid data again', 'completed paid turn changes button label')
    page.evaluate("history.replaceState(null, '', location.pathname)")
    page.reload(); page.wait_for_selector('.refined-tag')
    check('Paid data search' in page.locator('.refined-tag').all_text_contents(), 'saved conversation keeps paid tag')
    before = page.locator('.paid-note').count()
    page.evaluate("YF.send('Covered')"); page.wait_for_function('!YF.state.busy')
    check(page.locator('.paid-note').count() == before, 'fully covered core factors add no chat gap note')
    page.evaluate("YF.send('Gaps')"); page.wait_for_function('!YF.state.busy')
    check(page.locator('.paid-note').count() == before + 1 and 'Health' in page.locator('.paid-note').last.inner_text(), 'chat gap note names uncovered core factor')
    page.locator('.paid-note').last.scroll_into_view_if_needed()
    page.screenshot(path=str(shots / 'chat-entry.png'))
    page.evaluate("YF.send('Gaps again')"); page.wait_for_function('!YF.state.busy')
    check(page.locator('.paid-note').count() == before + 1, 'chat gap note appears once per question')
    page.locator('.paid-note button').last.click(); page.wait_for_function('!YF.state.busy')
    check(requests[-1].get('mode') == 'paid' and page.locator('.msg.bot').last.locator('.paid-note').count() == 0, 'chat link sends paid mode and paid answer has no gap note')
    page.evaluate("YF.send('Failed gap')"); page.wait_for_function('!YF.state.busy')
    check(page.locator('.msg.bot').last.locator('.paid-note').count() == 0, 'failed answer has no paid invitation')
    page.evaluate("YF.send('Dead pick')"); page.wait_for_function('!YF.state.busy')
    check(page.locator('.msg.bot').last.locator('.paid-note').count() == 1, 'unverified picks cannot hide a core gap')
    ctx.close()


BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
LAZY = re.compile(r"dagre|cola", re.I)   # graph layout scripts that load only when a graph needs them


def welcome_checks(browser, base, errors, local):
    """The finished example, a first load without the graph layout scripts, and the daily visit counts: each step
    sent once per page load with only its name, nothing from automated browsers or with Do Not Track."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, user_agent=BROWSER_UA)
    # An ordinary visitor: not marked as automated, so the page counts its steps.
    ctx.add_init_script("Object.defineProperty(Navigator.prototype, 'webdriver', {get: () => false}); window.YF_TEST = true")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"welcome: {e}"))
    scripts, events, lazy = [], [], {}
    def seen(r):
        if r.resource_type == "script":
            scripts.append(r.url)
        if "api/event" in r.url:
            events.append(r.post_data)
    page.on("request", seen)
    page.on("requestfinished", lambda r: lazy.setdefault(r.url, r) if LAZY.search(r.url) and r.resource_type == "script" else None)
    page.goto(base)
    page.wait_for_selector("#seeExample", state="visible")
    page.wait_for_timeout(1500)
    first = [u for u in scripts if LAZY.search(u)]
    check(not first and any("cytoscape" in u for u in scripts), f"the first load skips the graph layout scripts ({first})")
    check(page.locator("#seeExample").inner_text() == "See a finished example" and "Kenya" in page.locator("#exampleWhat").inner_text()
          and page.locator("#welcome").is_visible() and page.locator(".msg.bot").count() == 0,
          "the welcome screen stays as it is and offers one finished example")
    page.wait_for_timeout(300)
    check(events == ['{"e":"landing"}'], f"a page load is counted once, with only the step name ({events})")
    page.click("#seeExample")
    page.wait_for_selector(".demo-end", timeout=180_000)
    page.wait_for_function("!YF.state.busy")
    check(page.locator(".demo-end").inner_text().startswith("Finished example") and page.locator(".takeaway").count() == 1
          and page.evaluate("YF.state.picks.filter(p => p.fit?.overall === 'good').length >= 2 && YF.state.picks.some(p => p.fit?.overall === 'likely')")
          and page.evaluate("sessionStorage.getItem('yf_demo_speed')") is None,
          "the example opens complete, with datasets and their limits, without changing the replay speed")
    page.wait_for_function("YF.state.layers.size > 0", timeout=60_000)
    page.wait_for_timeout(1500)   # map layers arrive after the text and must not move the chat
    check(page.evaluate("document.querySelector('#tab-chat').scrollTop") == 0 and page.locator(".msg.user").first.is_visible(),
          "the example opens at its question, not at the end of the conversation")
    check(not page.locator("#tour").is_visible(), "the tour does not open by itself")
    page.click(".tabs button[data-tab=data]")
    key = page.locator(".dot-key").inner_text()
    check("Fits" in key and "needs a check" in key and "Does not fit" not in key, f"the table explains the dots it shows ({key!r})")
    page.wait_for_function("!!window.cytoscapeDagre", timeout=60_000)
    page.click(".tabs button[data-tab=frame]")
    page.select_option("#layoutSel", "cola")
    page.wait_for_function("!!window.cytoscapeCola", timeout=60_000)
    page.wait_for_timeout(500)
    check(page.evaluate("YF.state.cy && YF.state.cy.nodes().length > 0"), "the graph draws once its layout script arrives")
    page.select_option("#layoutSel", "dagre-tb")
    page.evaluate("sessionStorage.setItem('yf_demo_speed', '100')")
    page.click(".tabs button[data-tab=chat]")
    page.locator(".demo-ctl button").click()   # Replay: the example is counted once per page load
    page.wait_for_timeout(600)
    page.wait_for_function("!YF.state.busy && !!document.querySelector('.demo-end')", timeout=180_000)
    check(events.count('{"e":"example_opened"}') == 1, "opening the example is counted once per page load")
    sizes = {}
    for url, req in lazy.items():
        try:
            resp = req.response()
            sizes[url] = (len(resp.body()), req.sizes().get("responseBodySize", 0))
        except Exception as e:
            print(f"      could not size {url}: {e}")
    raw = sum(v[0] for v in sizes.values()); wire = sum(v[1] for v in sizes.values())
    for url, (n, w) in sizes.items():
        print(f"      on demand: {url.rsplit('/', 1)[-1]} {n:,} bytes ({w:,} on the wire)")
    print(f"      graph layout scripts loaded on demand: {len(sizes)} files, {raw:,} bytes ({wire:,} bytes on the wire)")
    check(len(lazy) == 4, f"all four layout scripts load when needed ({len(lazy)})")
    page.evaluate("localStorage.setItem('yf_last_visit', '2000-01-01')")
    events.clear()
    page.reload()   # the example conversation reopens; the visit still counts
    page.wait_for_function("window.YF")
    page.wait_for_timeout(400)
    stamp = page.evaluate("localStorage.getItem('yf_last_visit')")
    check(sorted(events) == ['{"e":"landing"}', '{"e":"return_visit"}'] and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp or "")),
          f"a visit on a later day counts as a return; the browser keeps only the date ({stamp})")
    if local:
        from yfinder import usage
        d = usage.day()
        check(d.get("ev_landing", 0) >= 2 and d.get("ev_example_opened", 0) >= 1 and d.get("ev_return_visit", 0) >= 1
              and not any(k.startswith("ev_") and k[3:].split("_usd")[0] not in
                          ("landing", "example_opened", "question_asked", "first_recommendation", "source_opened",
                           "guide_saved", "share_created", "return_visit") for k in d),
              "the server keeps daily totals per step and nothing else")
    ctx.close()
    for name, init in (("Do Not Track", "Object.defineProperty(Navigator.prototype, 'doNotTrack', {get: () => '1'})"),
                       ("Global Privacy Control", "Object.defineProperty(Navigator.prototype, 'globalPrivacyControl', {get: () => true})"),
                       ("an automated browser", "")):
        quiet = browser.new_context(viewport={"width": 1280, "height": 800}, user_agent=BROWSER_UA if init else None)
        quiet.add_init_script(("Object.defineProperty(Navigator.prototype, 'webdriver', {get: () => false}); " + init if init else "")
                              + "; window.YF_TEST = true")
        qp = quiet.new_page()
        sent = []
        qp.on("request", lambda r: sent.append(r.url) if "api/event" in r.url else None)
        qp.goto(base)
        qp.wait_for_selector("#seeExample", state="visible")
        qp.click("#seeExample")
        qp.wait_for_selector(".demo-end", timeout=180_000)
        check(not sent and qp.evaluate("localStorage.getItem('yf_last_visit')") is None, f"nothing is counted or stored with {name}")
        quiet.close()


def example_page_checks(browser, base, errors):
    """An example page reads without JavaScript and on a phone, and its button opens the same demo in the app."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, java_script_enabled=False)
    page = ctx.new_page()
    page.goto(base + "examples/")
    check(page.locator("ul.list > li").count() == 6, "the examples index lists six example pages")
    page.click("ul.list > li a.t >> nth=0")
    page.wait_for_load_state()
    n_cards = page.locator("article.ds").count()
    check(page.locator("h1").count() == 1 and n_cards > 0 and page.locator(".answer").count() > 0
          and page.get_by_role("link", name="Open this example in Y-finder").count() == 2,
          f"an example page reads without JavaScript: question, answers and {n_cards} datasets")
    demo = page.url.rstrip("/").rsplit("/", 1)[1]
    ctx.close()
    phone = browser.new_context(viewport={"width": 375, "height": 740}, is_mobile=True, has_touch=True)
    pp = phone.new_page()
    pp.goto(base + "examples/" + demo)
    check(pp.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "an example page fits a phone screen")
    phone.close()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    ctx.add_init_script("window.YF_TEST = true; try { sessionStorage.setItem('yf_demo_speed', '100'); } catch (e) {}")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"example page: {e}"))
    page.goto(base + "examples/" + demo)
    page.get_by_role("link", name="Open this example in Y-finder").first.click()
    page.wait_for_selector(".demo-end", timeout=180_000)
    page.wait_for_function("!YF.state.busy")
    check(page.url.endswith("?demo=" + demo) and page.evaluate("YF.state.picks.length") == n_cards,
          f"the example page's button opens the {demo} demo with the same {n_cards} datasets")
    ctx.close()


def studies_checks(browser, base, errors):
    """No billable request until a click; separate results and catalog shortcuts survive reload."""
    ctx = browser.new_context(viewport={'width': 1440, 'height': 950})
    ctx.add_init_script("window.YF_TEST = true; sessionStorage.setItem('yf_demo_speed', '100')")
    page = ctx.new_page()
    page.on('pageerror', lambda e: errors.append('studies: ' + str(e)))
    requests = []
    card = dict(title='Trees and summer heat', url='https://doi.org/10.1234/example', doi='10.1234/example',
                authors=['A Researcher', 'B Researcher', 'C Researcher'], year=2020, venue='Research Journal',
                citations=12, open_access=True, free_url='https://example.org/paper', found_on=['OpenAlex', 'web'],
                evidence_kind='abstract', abstract='Landsat measured heat across neighborhoods.',
                data=[dict(name='Landsat', canonical='Landsat'), dict(name='PHQ-9 questionnaire', canonical='PHQ-9', kind='instrument')],
                unit='neighborhoods', place='not stated',
                years='not stated', methods='Compared canopy and heat across neighborhoods.', why_similar='Shared tree canopy and heat measures.')
    def fake(route):
        requests.append(route.request.post_data_json)
        question = page.evaluate('YF.state.graph.question')
        result = dict(question=question, studies=[card], groups=[dict(name='Landsat', count=1, kind='dataset'),
                      dict(name='PHQ-9', count=1, kind='instrument')], warnings=[],
                      cost_usd=.014, elapsed=12, usage=dict(input=2000, output=300))
        events = [dict(type='status', text='Searching OpenAlex'), dict(type='studies', result=result)]
        route.fulfill(status=200, content_type='text/event-stream', body=''.join('data: ' + json.dumps(e) + '\n\n' for e in events))
    page.route('**/api/studies', fake)
    page.goto(base + '?test=1')
    page.wait_for_function('window.YF')
    check(page.locator('#studiesTab:visible').count() == 0 and not requests, 'Studies tab hidden and no study request on load')
    page.goto(base + '?demo=yale_trees')
    page.wait_for_selector('.demo-end', state='attached', timeout=180_000)
    check(not requests and page.locator('#studiesTab').is_visible(), 'demo shows the Studies tab but runs no study search')
    check(page.locator('.demo-ctl button').inner_text() == 'Replay this demo' and page.locator('.demo-ctl [data-sp]').count() == 0,
          'a finished demo offers Replay instead of the speed buttons')
    page.click('#studiesTab')
    check(page.locator('.studies-intro').is_visible() and page.locator('#btnStudiesIntro').is_visible() and not requests,
          'Studies tab explains the search and waits for a click')
    page.click('.tabs button[data-tab=data]')
    check(page.locator('#studiesDataRow').is_visible() and page.locator('#btnStudies').is_visible(), 'Data tab offers similar studies after a demo')
    shots = Path(os.environ.get('YFINDER_STUDIES_SHOTS', str(ROOT / 'runtime' / 'studies_checks')))
    shots.mkdir(parents=True, exist_ok=True)
    page.locator('#studiesDataRow').scroll_into_view_if_needed()
    page.screenshot(path=str(shots / 'studies-data-desktop.png'))
    page.click('#btnStudies')
    page.wait_for_selector('.study-card')
    check(len(requests) == 1 and page.locator('#studiesTab').is_visible(), 'one click starts exactly one study request and reveals tab')
    check(page.locator('.studies-data').is_visible() and 'Data named in these studies' in page.locator('.studies-data').inner_text(),
          'study data summary renders (one study per source: "named", not "most often")')
    check('Landsat' in page.locator('.study-card').inner_text(), 'study card includes extracted data and methods')
    check('PHQ-9: 1 study instrument, not a dataset' in page.locator('.studies-data').inner_text()
          and page.locator('[data-study-data]').count() == 1 and 'PHQ-9 questionnaire (instrument)' in page.locator('.study-card').inner_text(),
          'instruments are labelled and not offered as data to find')
    saved = page.evaluate('({sid:YF.state.sid,graph:YF.state.graph,scope:YF.state.scope,picks:YF.state.picks,methods:YF.state.methods,studies:YF.state.studies,turns:1,layers:[]})')
    page.screenshot(path=str(shots / 'studies-desktop.png'))
    with page.expect_request('**/api/catalog/search?*') as catalog_request:
        page.locator('[data-study-data]').click()
    check('keywords_only=1' in catalog_request.value.url, 'study data shortcut uses Catalog without paid query embeddings')
    check(page.locator('#catQ').input_value() == 'Landsat' and page.locator('#tab-catalog').is_visible(), 'Find in Y-finder fills Catalog search without another study request')
    page.evaluate("history.replaceState(null, '', location.pathname)")
    page.reload()
    page.wait_for_selector('#studiesTab', state='visible')
    check(len(requests) == 1, 'reload restores studies without running a search')
    page.click('#studiesTab')
    check(page.locator('.study-card').count() == 1, 'saved conversation restores study cards')
    page.click('.tabs button[data-tab=data]')
    with page.expect_popup() as popup:
        page.click('#btnGuide')
    guide = popup.value
    guide.wait_for_selector('#src', state='attached')
    check('## Similar studies' in guide.locator('#src').text_content() and 'Landsat' in guide.locator('#src').text_content(),
          'downloaded guide includes study data and methods')
    guide.close()
    page.set_viewport_size({'width': 390, 'height': 844})
    if page.locator('#btnHist').get_attribute('aria-expanded') == 'true':
        page.click('#btnHist')
    page.click('.tabs button[data-tab=data]')
    page.locator('#studiesDataRow').scroll_into_view_if_needed()
    page.screenshot(path=str(shots / 'studies-data-phone.png'))
    page.locator('#studiesTab').scroll_into_view_if_needed()
    page.click('#studiesTab')
    page.screenshot(path=str(shots / 'studies-phone.png'))
    check(page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Studies tab does not overflow phone viewport')
    check(page.locator('.tabs').evaluate("e => e.scrollWidth <= e.clientWidth || getComputedStyle(e).overflowX === 'auto'"), 'phone tabs scroll sideways without shrinking labels')
    # Reconcile a cost checkpoint saved by the server after a stream was interrupted.
    partial = dict(saved['studies'][0], studies=[], groups=[], cost_usd=.0123,
                   warnings=['This search was interrupted. The stored cost covers completed calls.'])
    checkpoint = dict(saved, studies=[partial])
    page.route('**/api/session/' + saved['sid'], lambda route: route.fulfill(json=checkpoint))
    page.reload()
    page.wait_for_function('YF.state.studies?.at(-1)?.cost_usd === 0.0123')
    page.locator('#studiesTab').scroll_into_view_if_needed(); page.click('#studiesTab')
    check('0.0123' in page.locator('#studiesResults').inner_text() and len(requests) == 1,
          'reload reconciles an interrupted run and its cost from the server without a search')
    # Studies are shared with the conversation, through the same consent step as Share; the session link is retired.
    check(page.locator('#studiesResults [data-share]').count() == 1 and 'Session link' not in page.locator('#studiesResults').inner_text()
          and page.locator('#studiesResults a[href*="session="]').count() == 0, 'Studies offer Share, not a session link')
    page.locator('#studiesResults [data-share]').click()
    page.wait_for_selector('#dlg[open]')
    check(page.locator('#dlgTitle').inner_text() == 'Share this conversation?', 'Share on the Studies tab asks for consent first')
    page.click('#shareCancel')
    shared = browser.new_context(viewport={'width': 1440, 'height': 950})
    shared.add_init_script('window.YF_TEST = true')
    other = shared.new_page()
    other.on('pageerror', lambda e: errors.append('shared studies: ' + str(e)))
    session_gets = []
    other.on('request', lambda r: session_gets.append(r.url) if '/api/session/' + saved['sid'] in r.url else None)
    other.route('**/api/session/' + saved['sid'], lambda route: route.fulfill(json=saved))
    other.route('**/api/studies', lambda route: (requests.append('unexpected'), route.abort()))
    other.goto(base + '?session=' + saved['sid'])
    other.wait_for_function('window.YF')
    other.wait_for_timeout(500)
    check('Session links are no longer used' in (other.locator('#toast').text_content() or '') and other.locator('.study-card').count() == 0
          and not session_gets and len(requests) == 1, 'an old session link is retired: it explains and opens nothing')
    demo = page.request.get(base + 'static/demos/yale_trees.json').json()
    demo['steps'].append(dict(type='studies', events=[dict(type='studies', result=saved['studies'][0])]))
    demo['final_state']['studies'] = saved['studies']
    other.route('**/static/demos/studies_fixture.json*', lambda route: route.fulfill(json=demo))
    other.route('**/api/demo/studies_fixture/load', lambda route: route.fulfill(json=dict(sid=saved['sid'], layers={})))
    other.evaluate("sessionStorage.setItem('yf_demo_speed', '100')")
    other.goto(base + '?demo=studies_fixture')
    other.wait_for_selector('.demo-end', state='attached', timeout=180_000)
    check(other.locator('.study-card').count() == 1 and len(requests) == 1,
          'recorded studies step replays without a live study request')
    shared.close()
    ctx.close()


def get_data_check(page, take):
    """"Get these data": every recommended dataset once, by how it is reached, with the study area and dates to copy."""
    take.locator("[data-t=get]").click()
    page.wait_for_selector("#dlg[open] .get-data")
    body = page.locator("#dlgBody")
    refs = page.evaluate("YF.state.picks.map(p => p.ref)")
    shown = body.locator("li").evaluate_all("els => els.map(e => e.dataset.ref)")
    check(page.locator("#dlgTitle").inner_text() == "Get these data" and sorted(shown) == sorted(refs), f"Get these data lists each of the {len(refs)} datasets once")
    box = body.locator(".get-box").inner_text()
    check(bool(re.search(r"Area: west -?[\d.]+, south -?[\d.]+, east -?[\d.]+, north -?[\d.]+", box)) and "Dates: " in box, "it gives the study area and dates that download pages ask for")
    links = body.locator("a.btn.primary").evaluate_all("els => els.map(a => [a.href, a.target, a.rel])")
    check(len(links) > 0 and all(h.startswith("http") and t == "_blank" and r == "noopener" for h, t, r in links), f"{len(links)} links open the data pages in a new tab")
    check(not re.search(r"undefined|\[object|NaN", body.inner_text()), "no undefined values in the list")
    page.evaluate("""() => { const s = YF.state; s._keep = [s.picks, s.config]; const f = (overall, label, more) => ({ overall, access: { label, reason: label + ' route' }, ...more });
      s.config = { ...s.config, handbook_refs: ['t:open'] };
      s.picks = [{ ref: 't:alt', title: 'Other', role: 'alternative', url: 'https://example.org/a', fit: f('good', 'open') },
        { ref: 't:yale', title: 'Library', role: 'core', url: 'https://example.org/y', fit: f('likely', 'yale', { overall_reason: 'Check the dates.' }) },
        { ref: 't:open', title: 'Open <b>one</b>', role: 'supporting', url: 'javascript:alert(1)', fit: f('good', 'open') },
        { ref: 't:poor', title: 'Wrong place', role: 'core', url: 'https://example.org/p', fit: f('poor', 'open') }]; window.YFApp.getData(); }""")
    check(body.locator(".get-data > h3").all_inner_texts() == ["Open data", "Sign in with Yale"]
          and body.locator(".get-data > .get-list li").evaluate_all("els => els.map(e => e.dataset.ref)") == ["t:open", "t:yale"], "open data comes first; alternatives and poor fits wait below")
    check(body.locator("details li").count() == 2 and body.locator("details summary").inner_text() == "1 alternative and 1 poor fit", "the rest is folded, not dropped")
    check(body.locator("li[data-ref='t:open'] a").count() == 0 and "No link listed" in body.inner_text() and body.locator("li b b").count() == 0, "an unsafe link is not offered and titles are plain text")
    check(body.locator("[data-g=hb]").count() == 1 and "Before you use it: check the dates." in body.inner_text(), "an access guide only where there is one; a check is named")
    page.evaluate("() => { const s = YF.state; [s.picks, s.config] = s._keep; delete s._keep; }")
    page.click("#dlgClose")


def main():
    for stream in (sys.stdout, sys.stderr):   # the cost line has a cent sign; Windows consoles are not always UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="test a deployed copy instead of a local one (votes are skipped)")
    ap.add_argument("--shots", help="folder for two pictures of the finished demo")
    ap.add_argument("--demo", default="yale_trees", help="demo id to replay (default: yale_trees)")
    ap.add_argument("--settle", type=float, default=2, help="seconds to wait before the pictures (previews draw on a live site)")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright

    base, tmp = (a.url.rstrip("/") + "/", None) if a.url else serve()
    errors = []
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        from project_smoke import project_checks
        if not a.url:  # Never create shares, or count visits, on a deployed site as part of a smoke check.
            project_checks(b, base, errors, check, a.shots or ROOT / 'runtime' / 'save_share')
            welcome_checks(b, base, errors, True)
        example_page_checks(b, base, errors)
        studies_checks(b, base, errors)
        paid_checks(b, base, errors)
        graph_reading_checks(b, base, errors)
        refine_checks(b, base, errors)
        ctx = b.new_context(viewport={"width": 1600, "height": 900})
        ctx.add_init_script("try { sessionStorage.setItem('yf_demo_speed', '100'); } catch (e) {}")  # replay at once
        ctx.add_init_script('window.YF_TEST = true')
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(f"script error: {e}"))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and not NOISE.search(m.text) else None)

        page.goto(base)
        page.wait_for_selector("#demos .demo-card")
        check(page.locator(".welcome-foot a[href='design']").count() == 1, "welcome links to the design notes")
        index = page.request.get(base + "static/demos/index.json").json()["cases"]
        groups = {c["id"]: c.get("group") for c in index}
        featured = page.locator("#demos > .demo-grid .demo-card").evaluate_all("bs => bs.map(b => b.dataset.id)")
        yale = [i for i in featured if groups.get(i) == "yale"]
        check(len(featured) == 6 and 2 <= len(yale) <= 3 and any(groups.get(i) == "catalogs" for i in featured)
              and any(groups.get(i) is None for i in featured), f"the six featured demos mix plain questions, public catalogs and a few Yale cases ({featured})")
        check(page.locator("#demoWrap .sec-h").inner_text() == "Watch a demo", "the demo heading is plain")
        public = [c for c in index if c.get("group") == "catalogs" and c["id"] not in featured]
        if public:
            page.locator("details.more-demos summary").click()
            chip = page.get_by_role("button", name=re.compile(r"^Public catalogs"))
            check(chip.count() == 1, "More demos offers Public catalogs")
            if chip.count():
                chip.click()
                ids = page.locator("#moreGrid .demo-card:visible").evaluate_all("bs => bs.map(b => b.dataset.id)")
                check(set(ids) == {c["id"] for c in public}, "Public catalogs shows exactly the harvested cases not featured above")
                page.locator("#demoQ").fill(public[0]["title"])
                check(page.locator("#moreGrid .demo-card:visible").count() == 1, "catalog filter combines with text search")
                page.locator("#demoQ").fill("no-demo-with-this-name")
                check(page.locator(".demo-none").is_visible(), "catalog search explains an empty result")
                page.locator("#demoQ").fill("")
                page.locator('.demo-chips button[data-t=""]').click()
            page.locator("details.more-demos summary").click()
        card = page.locator(f"#demos .demo-card[data-id='{a.demo}']").first if a.demo else page.locator("#demos .demo-card").first
        if not card.is_visible():   # a demo that sits under "More demos"
            page.locator("details.more-demos summary").first.click()
            page.wait_for_timeout(300)
        card.click()
        page.wait_for_selector(".demo-end", timeout=180_000)
        n_bot = page.locator(".msg.bot").count()
        check(n_bot > 0 and page.locator(".msg.bot .fb").count() == n_bot, f"a Yes/No row under each of the {n_bot} answers")
        cnt = page.locator(".msg.bot .act .cnt").first.inner_text()
        check(bool(re.search(r"\d+k? tokens · (about (\d+¢|\$\d)|under 1¢) · recorded", cnt)), f"cost line reads '{cnt.strip()}'")
        take = page.locator(".msg.bot .takeaway")
        check(take.count() == 1 and page.locator(".msg.bot").last.locator(".takeaway").count() == 1
              and take.locator("button").all_inner_texts() == ["Get these data", "Save research guide", "Share"]
              + ["Refine the question"] * page.locator(".msg.bot").last.locator(".refine-row").count()
              and not any(r.is_visible() for r in page.locator(".msg.bot .refine-row").all()),
              "the last complete answer offers Get these data first, then the guide, Share and one Refine button")
        get_data_check(page, take)

        if tmp:  # votes: local runs only
            page.locator(".msg.bot .fb button[data-v=up]").first.click()
            page.wait_for_function("document.querySelector('.msg.bot .fb').textContent.trim() === 'Thanks.'")
            r = rows(tmp)
            check(len(r) == 1 and r[0]["vote"] == "up" and r[0]["turn"] == 0 and bool(r[0]["demo"]) and bool(r[0]["id"])
                  and r[0]["model"].startswith("gpt-"), "Yes is stored with its turn, demo and model")

        page.click(".tabs button[data-tab=data]")
        page.wait_for_selector("#btnGuide")
        with ctx.expect_page() as pi:
            page.click("#btnGuide")
        g = pi.value
        g.wait_for_load_state()
        text = g.inner_text(".page")
        check(text.startswith("Research guide:"), "the research guide opens in its own tab")
        heads = [h.strip() for h in g.locator("h2").all_inner_texts()]
        check(all(h in heads for h in ("Scope", "Factors behind the question", "Data")), f"guide sections: {heads}")
        check(bool(re.search(r"Fit: (fits your scope|partly fits your scope|a poor fit for your scope|not checked)", text)), "each dataset has a fit line")
        check(not re.search(r"undefined|\[object|NaN", text), "no undefined values in the guide")
        check(g.locator("#copy").count() == 1 and g.locator("#src").text_content().startswith("# Research guide:"), "the guide can be copied as Markdown")
        g.close()
        with ctx.expect_page() as pi:
            page.click("#btnGuideShort")
        g = pi.value
        g.wait_for_load_state()
        short = g.inner_text(".page")
        heads = [h.strip() for h in g.locator("h2").all_inner_texts()]
        check(short.startswith("Research guide, short version:") and heads == ["Best sources", "Gaps", "Next steps"]
              and len(short) < len(text) and not re.search(r"undefined|\[object|NaN", short),
              f"the short version keeps the best sources, gaps and next steps ({heads})")
        g.close()
        page.click(".tabs button[data-tab=chat]")
        with ctx.expect_page() as pi:
            page.locator(".takeaway [data-t=guide]").click()
        g = pi.value
        g.wait_for_load_state()
        check(g.inner_text(".page").startswith("Research guide:"), "Save research guide under the answer opens the same guide")
        g.close()

        page.reload()
        page.wait_for_selector(".msg.bot .fb")
        check(page.locator(".msg.bot").count() == n_bot and page.locator(".msg.bot .fb").count() == n_bot,
              "a reloaded conversation shows every answer again, each with its Yes/No row")
        if tmp:
            last = page.locator(".msg.bot .fb").last
            last.locator("button[data-v=down]").click()
            last.locator("input").fill("smoke test: what was missing")
            last.locator("input").press("Enter")
            page.wait_for_function("[...document.querySelectorAll('.msg.bot .fb')].pop().textContent.trim() === 'Thanks.'")
            r = rows(tmp)
            check(len(r) == 3 and r[1]["vote"] == r[2]["vote"] == "down" and r[1]["id"] == r[2]["id"] and r[1]["id"] != r[0]["id"]
                  and r[2]["comment"].startswith("smoke test") and bool(r[2]["question"]) and r[2]["turn"] >= r[0]["turn"],
                  "No and its comment share one id and name their own turn")

        page.click("#btnLayers")
        # Restoring text finishes before the map style and GeoJSON fetches.
        # Wait for actual layers rather than sampling an empty/provisional list.
        page.wait_for_function("""() => YF.state.mapReady && !YF.state.pending.length && YF.state.layers.size > 0
            && [...YF.state.layers.values()].every(e => e.sty && e.ids.length)""", timeout=60_000)
        lrows = page.evaluate("""() => [...document.querySelectorAll('#layerList .lrow')].map(r => ({
            glyph: (r.querySelector('svg.gl') || {}).getAttribute ? r.querySelector('svg.gl').getAttribute('aria-label') : null,
            eye: Math.round(r.querySelector('[data-act=vis]').getBoundingClientRect().left),
            name: r.querySelector('.nm').textContent.trim() }))""")
        check(bool(lrows) and all(r["glyph"] for r in lrows), f"every layer shows what it is: {sorted({r['glyph'] for r in lrows})}")
        check(len({r["eye"] for r in lrows}) == 1, "the layer buttons line up in columns")
        check(not any(r["name"].endswith(" footprints") and r["name"].split(" ")[0].islower() for r in lrows), "footprint layers have readable names")
        style_checks(page)
        removed_layer_checks(page)
        basemap_checks(page)
        earth_checks(page)
        catalog_checks(page)
        page.wait_for_timeout(900)   # the attribution box folds a moment after the last source arrives
        boxes = page.evaluate("""() => { const a = document.querySelector('.maplibregl-ctrl-attrib'), s = document.querySelector('.maplibregl-ctrl-scale');
            return a && s ? [a.getBoundingClientRect().left, s.getBoundingClientRect().right] : null; }""")
        check(boxes is None or boxes[0] >= boxes[1], f"the map's attribution does not cover the scale bar ({boxes})")

        if a.shots:
            out = Path(a.shots)
            out.mkdir(parents=True, exist_ok=True)
            page.click(".tabs button[data-tab=chat]")
            page.wait_for_timeout(int(a.settle * 1000))
            page.screenshot(path=str(out / "screenshot.jpg"), type="jpeg", quality=88)
            page.click(".tabs button[data-tab=data]")
            page.wait_for_timeout(600)
            page.screenshot(path=str(out / "screenshot_data.jpg"), type="jpeg", quality=88)
            print(f"      pictures saved in {out}")

        d = ctx.new_page()
        resp = d.goto(base + "design")
        check(resp.status == 200 and d.locator("h1").inner_text() == "Y-finder design notes", "the design notes open")
        d.close()

        earth_note_checks(b, base, errors)

        phone = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        phone.add_init_script('window.YF_TEST = true')
        pp = phone.new_page()
        pp.on("pageerror", lambda e: errors.append(f"script error (phone): {e}"))
        pp.goto(base)
        pp.wait_for_selector("#demos .demo-card")
        w = pp.evaluate("[document.documentElement.scrollWidth, innerWidth]")
        check(w[0] <= w[1] + 1, f"no sideways scrolling on a phone ({w[0]} px wide in a {w[1]} px screen)")
        ph = pp.evaluate("""() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
          const tabs = [...document.querySelectorAll('.tabs button')].map((b) => b.getBoundingClientRect().height);
          const small = [...document.querySelectorAll('input:not([type=checkbox]):not([type=file]), select, textarea')]
            .filter((e) => parseFloat(getComputedStyle(e).fontSize) < 16).map((e) => e.id || e.tagName);
          return { ask: r('#ask').height, tab: Math.max(...tabs), small, layersAbove: r('.layers-box').bottom <= r('#panel').top + 1 }; }""")
        check(ph["ask"] < 60, f"the phone ask box is one line ({ph['ask']:.0f} px tall)")
        check(ph["tab"] < 44, f"the phone tabs stay on one line ({ph['tab']:.0f} px tall)")
        check(not ph["small"], f"no text box under 16 px on a phone, which iOS would zoom into ({ph['small']})")
        check(ph["layersAbove"], "the Layers button sits above the chat sheet")
        pp.click("#btnWide"); pp.wait_for_timeout(300)
        full = pp.evaluate("[document.querySelector('#panel').getBoundingClientRect().top, document.querySelector('.topright').getBoundingClientRect().bottom]")
        check(full[1] <= full[0] <= 80, f"the arrows button gives a full-height sheet below the top bar (top {full[0]:.0f}, bar ends {full[1]:.0f})")
        pp.click("#btnWide"); pp.wait_for_timeout(200)
        pp.wait_for_function("window.YF?.state.mapReady", timeout=60_000)
        pp.click("#btnLayers")
        pp.click("#baseHybrid")
        pp.wait_for_timeout(1800)
        grid = pp.locator(".basemap-grid button").evaluate_all("""buttons => buttons.map(b => {
            const r = b.getBoundingClientRect(); return {x:r.x, y:r.y, w:r.width, h:r.height, right:r.right};
        })""")
        check(len(grid) == 6 and all(r["h"] >= 32 and r["x"] >= 0 and r["right"] <= 390 for r in grid)
              and len({r["y"] for r in grid}) == 2, "phone basemaps fit three per row with targets at least 32px tall")
        panel = pp.locator("#layerPanel").bounding_box()
        sheet = pp.locator("#panel").bounding_box()
        check(panel["y"] >= 50 and panel["y"] + panel["height"] <= sheet["y"], "phone Layers panel fits between top bar and folded sheet")
        pp.screenshot(path=str(ROOT / "runtime" / "basemaps" / "panel-phone.png"))
        pp.evaluate("localStorage.setItem('yf_basemap', 'unknown-basemap')")
        pp.reload()
        pp.wait_for_function("window.YF?.state.mapReady", timeout=60_000)
        check(pp.evaluate("YF.state.basemap === 'streets'") and pp.locator("#baseStreets").get_attribute("aria-pressed") == "true",
              "an unknown saved basemap falls back to Streets")
        b.close()

    check(not errors, "no script errors" + (": " + " | ".join(errors[:5]) if errors else ""))
    print("PASS" if not failures else f"{len(failures)} check(s) failed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
