"""Static checks of the front end (there is no JavaScript test runner on this workstation).

Every element the script looks up by id must exist in index.html or in a template the script builds, scripts
from CDNs must be pinned to a version, and the page must not load a script twice."""
import re
from pathlib import Path
from tests.frontend_js import front_end_js

ROOT = Path(__file__).resolve().parent.parent
JS = front_end_js()   # static/projects.js, static/js/*.js and static/app.js
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")


def test_six_accessible_basemaps_and_provider_attributions():
    for ident, name in (("baseStreets", "Streets"), ("baseSat", "Satellite"), ("baseHybrid", "Hybrid"),
                        ("baseColour", "Colour"), ("baseTopo", "Topographic"), ("baseDark", "Dark")):
        button = re.search(rf'<button\b[^>]*id="{ident}"[^>]*>{name}</button>', HTML)
        assert button, f"missing basemap button: {name}"
        assert 'type="button"' in button[0] and 'aria-pressed=' in button[0]
    for credit in ("Vantor", "Earthstar Geographics", "HERE", "Garmin", "Intermap", "GEBCO", "USGS",
                   "GIS User Community", "https://www.openstreetmap.org/copyright", "Esri Korea"):
        assert credit in JS, f"missing basemap attribution: {credit}"
    for service in ("World_Imagery", "Reference/World_Transportation", "Reference/World_Boundaries_and_Places",
                    "World_Topo_Map", "World_Street_Map", "Canvas/World_Dark_Gray_Base", "Canvas/World_Dark_Gray_Reference"):
        assert service in JS


def test_every_id_the_script_uses_exists():
    used = set(re.findall(r"""\$\(\s*['"]#([A-Za-z][\w-]*)""", JS))
    defined = set(re.findall(r"""\bid=["']([A-Za-z][\w-]*)["']""", HTML)) | set(re.findall(r"""\bid=\\?["']([A-Za-z][\w-]*)""", JS))
    missing = sorted(used - defined)
    assert not missing, f"ids used in the page script but defined nowhere: {missing}"


def test_cdn_scripts_are_pinned_and_loaded_once():
    srcs = re.findall(r"""<script[^>]+src=["']([^"']+)["']""", HTML)
    cdn = [s for s in srcs if s.startswith("http")]
    assert cdn, "expected CDN scripts"
    for s in cdn:
        assert re.search(r"[@/]\d+\.\d+(\.\d+)?/", s + "/"), f"unpinned CDN script: {s}"
    assert len(srcs) == len(set(srcs)), "a script is loaded twice"


def test_dark_text_on_light_and_no_leftover_debug():
    assert "console.log(" not in JS, "remove debug logging"
    assert "debugger" not in JS
    # every colour token the CSS uses is defined on :root
    used = set(re.findall(r"var\(--([\w-]+)", CSS + JS))
    defined = set(re.findall(r"--([\w-]+)\s*:", CSS))
    fallback_ok = {"muted", "ink"}  # used with a fallback value where they appear
    assert not (used - defined - fallback_ok), f"undefined CSS variables: {sorted(used - defined - fallback_ok)}"


def test_no_control_characters_in_source():
    """A patch once turned the regex word boundary into a backspace character, so "hours" never matched."""
    bad = []
    for p in list((ROOT / "yfinder").glob("*.py")) + list((ROOT / "tests").glob("*.py")) + list((ROOT / "scripts").glob("*.py")) + \
            [ROOT / "static" / "app.js", ROOT / "static" / "app.css", ROOT / "static" / "index.html"] + \
            sorted((ROOT / "static" / "js").glob("*.js")):
        for i, line in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
            if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", line):
                bad.append(f"{p.name}:{i}")
    assert not bad, bad


def test_stylesheet_comments_are_closed_and_braces_balance():
    """An unclosed /* in app.css silently swallows every rule after it."""
    css = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
    assert css.count("/*") == css.count("*/")
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert body.count("{") == body.count("}")


def test_layer_rows_say_what_each_layer_is():
    """Layers panel, legend and popups draw a glyph per geometry (image, areas, lines, points, footprints, study box)."""
    js = front_end_js()
    for k in ("image", "polygon", "line", "point", "footprint", "scope", "boundary"):
        assert f"k === '{k}'" in js or f"{k}:" in js
    assert js.count("layerGlyph(e)") >= 3 and "layerGlyph(entry)" in js
    assert 'class="lgap"' in js  # image layers keep an empty download slot so the buttons line up


def test_phone_layout_rules():
    """Phones: text boxes are at least 16 px (iOS zooms into smaller ones and stays zoomed), the sheet is sized with svh
    (the screen with the browser's toolbars showing), things over the map follow the measured sheet height, the ask
    box is one line, and the arrows button gives a taller sheet instead of being hidden."""
    phone = CSS[CSS.index("/* ---------- phones: panel becomes a bottom sheet"):]
    assert re.search(r"@media \(max-width: 720px\), \(pointer: coarse\) \{\s*input[^{]*, select, textarea \{ font-size: 16px", CSS)
    assert "62svh" in phone and "bottom: calc(var(--sheet-h" in phone
    assert "#btnWide { display: none" not in phone
    assert "body.sheet-full:not(.collapsed) .panel" in phone
    assert 'rows="1"' in HTML and "interactive-widget=resizes-content" in HTML
    for name in ("function setSheet(", "function foldFor(", "function fitTopBar(", "'--sheet-h'", "foldFor('Gis', gis)"):
        assert name in JS, name


def test_layer_styles_are_edited_in_map_view_and_reach_full_gis():
    """One style per layer: Map view draws it, the editor in Layers changes it, and every layer GeoLibre opens gets its
    style file at the same position (GeoLibre pairs ?data= and ?style= by position)."""
    for name in ("function paintOf(", "function applyStyle(", "function styleEditor(", "function wireStyleEditor(",
                 "function gisStyleUrl(", "api/gl_style.json?s=", "keepStyle(e.d.id", 'data-act="sty"'):
        assert name in JS, name
    gl = JS[JS.index("function geolibreURL("):JS.index("function loadGeoLibre(")]
    assert "p.append('data', x.data); p.append('style', x.style)" in gl
    assert "['step', ['to-number', ['get', s.property]" in JS and "['match', ['to-string', ['get', s.property]]" in JS
    assert ".lsty-ed" in CSS and ".lrow .lsty" in CSS


def test_graph_layout_scripts_load_only_when_a_graph_needs_them():
    """dagre, webcola and their Cytoscape plugins are not on the first load; app.js loads them, pinned, for a graph."""
    srcs = re.findall(r"""<script[^>]+src=["']([^"']+)["']""", HTML)
    assert any("/cytoscape/3." in s for s in srcs)   # cytoscape itself stays: the Frame tab draws with it
    assert not [s for s in srcs if re.search(r"dagre|cola", s)]
    libs = JS[JS.index("const GRAPH_LIBS"):JS.index("const graphLibLoads")]
    urls = re.findall(r"'(https://[^']+)'", libs)
    assert len(urls) == 4 and all(re.search(r"[@/]\d+\.\d+\.\d+/", u) for u in urls)
    assert "graphLib(layoutLib(state.layout))" in JS[JS.index("function renderGraph("):]
    run = JS[JS.index("function runLayout("):]
    assert "if (!graphLibReady(opts.name))" in run[:run.index("\n  }\n")]


def test_welcome_offers_one_finished_example_and_a_mixed_demo_grid():
    import json
    cases = {c["id"]: c for c in json.loads((ROOT / "static" / "demos" / "index.json").read_text(encoding="utf-8"))["cases"]}
    example = re.search(r"const EXAMPLE_DEMO = '([a-z_]+)'", JS)[1]
    assert example in cases and cases[example].get("group") != "yale"   # anyone's question, not a Yale case
    recs = [e for s in json.loads((ROOT / "static" / "demos" / f"{example}.json").read_text(encoding="utf-8"))["steps"]
            for e in s.get("events") or [] if e["type"] == "recommendations"]
    fits = [p["fit"]["overall"] for p in recs[-1]["picks"]]
    assert fits.count("good") >= 2 and not {"poor", "partial"} & set(fits)   # it shows what a good answer looks like
    featured = re.findall(r"'([a-z_]+)'", re.search(r"const FEATURED = \[([^\]]+)\]", JS)[1])
    groups = [cases[i].get("group") for i in featured]
    assert len(featured) == 6 and all(i in cases for i in featured) and example not in featured
    assert 2 <= groups.count("yale") <= 3 and "catalogs" in groups and None in groups
    assert '>See a finished example</button>' in HTML and 'id="exampleWrap"' in HTML and 'hidden' in HTML[HTML.index('id="exampleWrap"'):][:60]
    assert "playDemo(EXAMPLE_DEMO, {example: true})" in JS and "opt.example ? 100" in JS
    assert "Watch a demo: research cases" not in JS


def test_takeaway_row_under_a_complete_answer():
    assert "if (!m.failed && m.el && ((state.picks || []).length || m.graphQuestion)) takeawayRow(m);" in JS
    row = JS[JS.index("function takeawayRow("):JS.index("function shareNow(")]
    assert row.index(">Get these data</button>") < row.index(">Save research guide</button>") < row.index(">Share</button>")
    assert row.count("btn primary") == 1 and 'class="btn primary" data-t="get"' in row
    assert "= getData;" in row and "guideOpen(false)" in row and "shareNow" in row
    assert "'Refine the question'" in row and "row.hidden = true" in row and "'aria-expanded'" in row
    assert '>Save research guide</button><button class="btn" id="btnGuideShort"' in JS
    short = JS[JS.index("function guideShort("):JS.index("function guideMarkdown(")]
    assert all(h in short for h in ("'## Best sources'", "'## Gaps'", "'## Next steps'"))
    assert ".takeaway {" in CSS and ".welcome-example {" in CSS and ".hist-shares {" in CSS
