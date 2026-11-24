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
                      YFINDER_JANITOR="0", YFINDER_LINKCHECK="0")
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


def main():
    for stream in (sys.stdout, sys.stderr):   # the cost line has a cent sign; Windows consoles are not always UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="test a deployed copy instead of a local one (votes are skipped)")
    ap.add_argument("--shots", help="folder for two pictures of the finished demo")
    ap.add_argument("--demo", default="", help="demo id to replay (default: the first card)")
    ap.add_argument("--settle", type=float, default=2, help="seconds to wait before the pictures (previews draw on a live site)")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright

    base, tmp = (a.url.rstrip("/") + "/", None) if a.url else serve()
    errors = []
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        ctx = b.new_context(viewport={"width": 1600, "height": 900})
        ctx.add_init_script("try { sessionStorage.setItem('yf_demo_speed', '100'); } catch (e) {}")  # replay at once
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(f"script error: {e}"))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and not NOISE.search(m.text) else None)

        page.goto(base)
        page.wait_for_selector("#demos .demo-card")
        check(page.locator(".welcome-foot a[href='design']").count() == 1, "welcome links to the design notes")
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
        check(text.startswith("Data guide:"), "the data guide opens in its own tab")
        heads = [h.strip() for h in g.locator("h2").all_inner_texts()]
        check(all(h in heads for h in ("Scope", "Factors behind the question", "Data")), f"guide sections: {heads}")
        check(bool(re.search(r"Fit: (fits your scope|partly fits your scope|a poor fit for your scope|not checked)", text)), "each dataset has a fit line")
        check(not re.search(r"undefined|\[object|NaN", text), "no undefined values in the guide")
        check(g.locator("#copy").count() == 1 and g.locator("#src").text_content().startswith("# Data guide:"), "the guide can be copied as Markdown")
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
        page.wait_for_timeout(400)
        lrows = page.evaluate("""() => [...document.querySelectorAll('#layerList .lrow')].map(r => ({
            glyph: (r.querySelector('svg.gl') || {}).getAttribute ? r.querySelector('svg.gl').getAttribute('aria-label') : null,
            eye: Math.round(r.querySelector('[data-act=vis]').getBoundingClientRect().left),
            name: r.querySelector('.nm').textContent.trim() }))""")
        check(bool(lrows) and all(r["glyph"] for r in lrows), f"every layer shows what it is: {sorted({r['glyph'] for r in lrows})}")
        check(len({r["eye"] for r in lrows}) == 1, "the layer buttons line up in columns")
        check(not any(r["name"].endswith(" footprints") and r["name"].split(" ")[0].islower() for r in lrows), "footprint layers have readable names")
        style_checks(page)
        page.click("#btnLayers")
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

        phone = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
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
        b.close()

    check(not errors, "no script errors" + (": " + " | ".join(errors[:5]) if errors else ""))
    print("PASS" if not failures else f"{len(failures)} check(s) failed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
