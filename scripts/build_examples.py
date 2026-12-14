"""Static example pages from recorded demos:  python scripts/build_examples.py [--check] [--shots]

Writes static/examples/<id>.html for each demo in EXAMPLES, an index page, and the sitemap Flask serves at
/y-finder/sitemap.xml. Every word on a page comes from the recording (question, answers, scope, datasets, methods) or
from the fixed interface wording in TEMPLATE below; nothing is generated. No model calls and no network.

--check   exit 1 when a written page differs from what the recordings give (a demo was re-recorded; run without it)
--shots   also take a 1200x630 JPEG of each finished demo (the Open Graph picture): starts the app on a free local
          port like scripts/ui_smoke.py and replays the recording in headless Chromium. The page loads its usual
          map libraries and basemap tiles; nothing calls a model.
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMOS = ROOT / "static" / "demos"
OUT = ROOT / "static" / "examples"
SITE = "https://app.researcharchitect.ai/y-finder/"
# Six finished demos that show the whole path: a question, a scope, datasets with honest fit labels, and named limits.
EXAMPLES = ["ky_landslides", "catalog_arizona", "beijing_olympics", "az_snowbirds", "mobility_health", "yale_trees"]
SHOT = (1200, 630)
SHOT_MAX = 150 * 1024
SHOT_ALT = "Y-finder at the end of this example: the map and the datasets found"

# The interface wording a page may add around the recording (the test checks every other text node against it).
FIT_LABEL = {"good": "Fits", "likely": "Fits, needs a check", "partial": "Partly fits", "poor": "Poor fit", "unknown": "Not checked"}
ACCESS_LABEL = {"open": "Open", "yale": "Yale access", "request": "Registration", "paid": "Paid", "unknown": "Check access"}
GROUPS = [("core", "Core data"), ("supporting", "Supporting data"), ("alternative", "Alternatives")]
DIM = {"extent": "area", "time": "time", "resolution": "detail"}


def _list(xs):
    return ", ".join(xs[:-1]) + " and " + xs[-1] if len(xs) > 1 else (xs[0] if xs else "")


def _subsets(words):
    out = [[]]
    for w in words:
        out += [s + [w] for s in out]
    return [[w for w in words if w in s] for s in out]   # keep the area, time, detail order


def _one_line_phrases():
    """Every sentence one_line() can write itself (the others are recorded fit reasons)."""
    words = list(DIM.values())
    out = {"Fits your area, time and detail", "Fits your question (a table)", "Details not listed; check the source"}
    for g in _subsets(words):
        if not g:
            continue
        out.add(f"Fits your {_list(g)} (a table)")
        for u in _subsets([w for w in words if w not in g]):
            if u:
                out.add(f"Fits your {_list(g)}; {_list(u)} not listed")
    return out


TEMPLATE = {
    "Y-finder", "Examples", "Example", "Open this example in Y-finder", "Ask your own question", "Question", "Follow-up",
    "Paid data search", "Sources cited in this answer", "The conversation", "Scope after the last answer", "Area",
    "Years", "to", "Detail", "m", "reporting units", "Unit", "Frequency", "default", "Datasets found",
    "Fit compares each dataset with the scope above: its area, years and level of detail.", "Table", "Limits:",
    "Source:", "Methods", "Next steps", "Recorded on", "All examples", "How Y-finder was built and tested",
    "Y-finder examples", "Recorded Y-finder conversations: the question, the scope Y-finder set, the datasets it found "
    "with how well each fits, and the limits it named.", "Open in Y-finder", "Field:", "Curated",
    *FIT_LABEL.values(), *ACCESS_LABEL.values(), *(name for _, name in GROUPS), *_one_line_phrases(),
}


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def src_name(s):
    return "Curated" if s == "YCGS curated" else s   # the old name, still in recorded demos (as in app.js)


def safe_url(u):
    return u if isinstance(u, str) and re.match(r"https?://", u) else ""


def host(u):
    m = re.match(r"https?://([^/?#]+)", u or "")
    return m.group(1) if m else ""


# --------------------------------------------------------------------------- a small, safe Markdown subset
# Recorded answers use paragraphs, "- " bullets, numbered items, **bold** and [text](https://...) links only.
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`\n]+)`")


def _emph(s):
    s = esc(s)
    s = _BOLD.sub(r"<strong>\1</strong>", s)
    return _CODE.sub(r"<code>\1</code>", s)


def inline(s):
    out, pos = [], 0
    for m in _LINK.finditer(s):
        out.append(_emph(s[pos:m.start()]))
        out.append(f'<a href="{esc(m.group(2))}" rel="noopener">{_emph(m.group(1))}</a>')
        pos = m.end()
    out.append(_emph(s[pos:]))
    return "".join(out)


def md_html(text):
    out, para, items, kind = [], [], [], None

    def flush():
        nonlocal para, items, kind
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
        if items:
            out.append(f"<{kind}>" + "".join(f"<li>{inline(' '.join(i))}</li>" for i in items) + f"</{kind}>")
        para, items, kind = [], [], None

    for raw in (text or "").replace("\r", "").split("\n"):
        line = raw.strip()
        bullet = re.match(r"[-*] +(.*)", line)
        number = re.match(r"\d+[.)] +(.*)", line)
        heading = re.match(r"#{1,6} +(.*)", line)
        if not line:
            flush()
        elif bullet or number:
            k = "ul" if bullet else "ol"
            if para or (kind and kind != k):
                flush()
            kind = k
            items.append([(bullet or number).group(1)])
        elif heading:
            flush()
            out.append("<p><strong>" + inline(heading.group(1)) + "</strong></p>")
        elif items:
            items[-1].append(line)   # a wrapped list item
        else:
            para.append(line)
    flush()
    return "\n".join(out)


# --------------------------------------------------------------------------- the recording
def load(demo_id):
    return json.loads((DEMOS / f"{demo_id}.json").read_text(encoding="utf-8"))


def turns(d):
    """Each recorded turn: the message, its mode, the answer text and the sources it cites."""
    out = []
    for s in d.get("steps", []):
        if s.get("type") != "turn":
            continue
        ev = s.get("events", [])
        text = "".join(e.get("delta", "") for e in ev if e.get("type") == "text")
        cites = [c for e in ev if e.get("type") == "citations" for c in e.get("items", []) if safe_url(c.get("url"))]
        out.append({"message": s.get("message", ""), "mode": s.get("mode"), "text": text, "citations": cites})
    return out


def one_line(p):
    """The line the Data tab shows under a dataset (app.js renderData): the first dimension that does not fit, else
    what to check (the badge above says "Fits, needs a check"), else what fits."""
    f = p.get("fit") or {}
    dim = lambda k: f.get(k) or {}
    worst = next((dim(k) for k in ("resolution", "extent", "time") if dim(k).get("label") in ("poor", "partial")), None)
    goods = [w for k, w in DIM.items() if dim(k).get("label") == "good"]
    table_no_detail = p.get("data_type") == "table" and dim("resolution").get("label") == "unknown"
    unknown = [w for k, w in DIM.items() if dim(k).get("label") == "unknown" and not (k == "resolution" and table_no_detail)]
    likely = not worst and f.get("overall") == "likely" and f.get("overall_reason")
    if worst:
        return worst.get("reason", ""), worst.get("label")
    if likely:
        return likely, "likely"
    if not unknown:
        return (f"Fits your {_list(goods) or 'question'} (a table)" if table_no_detail else "Fits your area, time and detail"), f.get("overall", "unknown")
    if goods:
        return f"Fits your {_list(goods)}; {_list(unknown)} not listed", "unknown"
    return "Details not listed; check the source", "unknown"


def description(d, limit=200):
    """Title plus the recording's own summary of what it is based on, cut at a word boundary."""
    text = re.sub(r"\s+", " ", f"{d['title']} {d.get('based_on', '')}").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


# --------------------------------------------------------------------------- page parts
def style():
    """The app's own colors, font, badges and fit dots (copied from static/app.css), and a plain reading layout."""
    css = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
    root = re.search(r":root \{.*?\n\}", css, re.S).group(0)
    rules = "\n".join(line for line in css.splitlines() if re.match(r"\.(badge|fitdot)[ .,{]", line))
    return root + "\n" + rules + """
* { box-sizing: border-box; }
body { margin: 0; font-family: var(--font); color: var(--ink); background: var(--soft); font-size: 16px; line-height: 1.55; }
a { color: var(--navy-2); }
.top { background: var(--navy); color: #fff; padding: 10px 16px; font-size: 15px; }
.top a { color: #fff; text-decoration: none; font-weight: 600; }
.top a + a { font-weight: 400; margin-left: 14px; opacity: .9; }
main { max-width: 780px; margin: 0 auto; padding: 18px 16px 40px; background: var(--bg); }
h1 { font-size: 27px; line-height: 1.25; margin: 6px 0 8px; color: var(--navy); }
h2 { font-size: 20px; margin: 30px 0 10px; color: var(--navy); border-bottom: 1px solid var(--line); padding-bottom: 4px; }
h3 { font-size: 16px; margin: 20px 0 8px; color: var(--ink-2); }
h4 { font-size: 16px; margin: 0 0 4px; }
.kicker, .who, .based, .muted { color: var(--muted); }
.kicker { font-size: 13px; margin: 0; }
.who { margin: 0 0 6px; }
.based { font-size: 14px; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0; }
.btn { display: inline-block; border: 1px solid var(--card-line); background: #fff; border-radius: 18px; padding: 7px 14px;
  color: var(--navy); text-decoration: none; font-size: 14px; }
.btn.primary { background: var(--navy); color: #fff; border-color: var(--navy); }
figure { margin: 10px 0; }
figure img { width: 100%; height: auto; border: 1px solid var(--card-line); border-radius: 8px; display: block; }
.turn { border-left: 3px solid var(--card-line); padding: 2px 0 2px 14px; margin: 16px 0; }
.tag { font-size: 12px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; margin: 0; }
.q { font-weight: 600; margin: 2px 0 8px; }
.answer p, .answer li { margin: 6px 0; }
.cites { font-size: 14px; color: var(--ink-2); }
.cites ul { margin: 4px 0; padding-left: 20px; }
dl.scope { display: grid; grid-template-columns: max-content 1fr; gap: 4px 14px; margin: 8px 0; }
dl.scope dt { color: var(--muted); }
dl.scope dd { margin: 0; }
.assumed { font-size: 11px; color: var(--muted); border: 1px solid var(--line); border-radius: 8px; padding: 0 5px; margin-left: 6px; }
.ds { border: 1px solid var(--card-line); border-radius: 10px; padding: 10px 12px; margin: 8px 0; }
.ds .badges { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; margin: 2px 0 4px; }
.ds .src { font-size: 13px; color: var(--muted); margin: 2px 0; }
.ds .one { margin: 4px 0; font-size: 15px; }
.ds .one.poor { color: var(--poor); } .ds .one.partial { color: var(--partial); } .ds .one.good, .ds .one.likely { color: var(--good); }
.ds .fhint { color: var(--partial); font-size: 14px; }
.ds p { margin: 4px 0; font-size: 15px; }
.ds .link { font-size: 14px; overflow-wrap: anywhere; }
.list { list-style: none; padding: 0; }
.list li { border: 1px solid var(--card-line); border-radius: 10px; padding: 10px 12px; margin: 8px 0; }
.list .t { font-weight: 600; font-size: 17px; }
footer { font-size: 13px; color: var(--muted); margin-top: 30px; border-top: 1px solid var(--line); padding-top: 10px; }
@media (max-width: 520px) { body { font-size: 15px; } h1 { font-size: 23px; } dl.scope { grid-template-columns: 1fr; } dl.scope dd { margin-bottom: 6px; } }
"""


def head(title, desc, url, image=None, jsonld=None, og_type="article"):
    tags = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{esc(title)}</title>",
        f'<meta name="description" content="{esc(desc)}">',
        f'<link rel="canonical" href="{esc(url)}">',
        f'<meta property="og:type" content="{og_type}">',
        '<meta property="og:site_name" content="Y-finder">',
        f'<meta property="og:title" content="{esc(title)}">',
        f'<meta property="og:description" content="{esc(desc)}">',
        f'<meta property="og:url" content="{esc(url)}">',
    ]
    if image:
        tags += [f'<meta property="og:image" content="{esc(image)}">',
                 f'<meta property="og:image:width" content="{SHOT[0]}">', f'<meta property="og:image:height" content="{SHOT[1]}">',
                 f'<meta property="og:image:alt" content="{esc(SHOT_ALT)}">',
                 '<meta name="twitter:card" content="summary_large_image">', f'<meta name="twitter:image" content="{esc(image)}">']
    else:
        tags.append('<meta name="twitter:card" content="summary">')
    tags += [f'<meta name="twitter:title" content="{esc(title)}">', f'<meta name="twitter:description" content="{esc(desc)}">',
             ICON]
    if jsonld:
        tags.append('<script type="application/ld+json">' + json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/") + "</script>")
    return "<head>\n" + "\n".join(tags) + "\n<style>\n" + style() + "</style>\n</head>"


def _icon():
    """The app's own tab icon (static/index.html)."""
    m = re.search(r'<link rel="icon"[^>]*>', (ROOT / "static" / "index.html").read_text(encoding="utf-8"))
    return m.group(0) if m else ""


ICON = _icon()


def nav():
    return '<header class="top"><a href="../">Y-finder</a><a href="./">Examples</a></header>'


def scope_html(s):
    if not s:
        return ""
    a = set(s.get("assumed") or [])
    tag = lambda k: '<span class="assumed" title="Y-finder chose this default">default</span>' if k in a else ""
    res = s.get("spatial_resolution_m")
    rows = [("Area", "extent", f"<span>{esc(s.get('extent_name', ''))}</span>"),
            ("Years", "time", f"<span>{esc(s.get('time_start', ''))}</span> to <span>{esc(s.get('time_end', ''))}</span>"),
            ("Detail", "resolution", f"<span>{esc(res)}</span> m" if res not in (None, "") else "reporting units"),
            ("Unit", "unit", f"<span>{esc(s.get('unit_of_analysis', ''))}</span>"),
            ("Frequency", "frequency", f"<span>{esc(s.get('temporal_frequency', ''))}</span>")]
    dl = "".join(f"<dt>{name}{tag(k)}</dt><dd>{value}</dd>" for name, k, value in rows)
    return (f'<h2>Scope after the last answer</h2>\n<dl class="scope">{dl}</dl>\n'
            + (f'<p class="muted">{esc(s["rationale"])}</p>' if s.get("rationale") else ""))


def dataset_html(p):
    f = p.get("fit") or {}
    overall = f.get("overall", "unknown")
    line, cls = one_line(p)
    acc = (f.get("access") or {}).get("label") or "unknown"
    badges = [f'<span class="badge {esc(overall)}"><span class="fitdot {esc(overall)}"></span>{esc(FIT_LABEL.get(overall, overall))}</span>']
    if p.get("data_type") == "table":
        badges.append('<span class="badge unknown">Table</span>')
    if acc not in ("open", "unknown"):
        badges.append(f'<span class="badge {esc(acc)}">{esc(ACCESS_LABEL.get(acc, acc))}</span>')
    src = [x for x in (src_name(p.get("source")), p.get("resolution"), p.get("time")) if x]
    url = safe_url(p.get("url"))
    return "\n".join(x for x in [
        f'<article class="ds"><h4>{esc(p.get("title", ""))}</h4>',
        f'<div class="badges">{"".join(badges)}</div>',
        ('<p class="src">' + " · ".join(f"<span>{esc(x)}</span>" for x in src) + "</p>") if src else "",
        f'<p class="one {esc(cls)}">{esc(line)}</p>' if line else "",
        f'<p class="fhint">{esc((f.get("time") or {})["hint"])}</p>' if (f.get("time") or {}).get("hint") else "",
        f"<p>{esc(p['why'])}</p>" if p.get("why") else "",
        f"<p><b>Limits:</b> <span>{esc(p['limitations'])}</span></p>" if p.get("limitations") else "",
        f'<p class="link">Source: <a href="{esc(url)}" rel="noopener">{esc(host(url))}</a></p>' if url else "",
        "</article>"] if x)


def datasets_html(picks):
    if not picks:
        return ""
    out = ['<h2>Datasets found</h2>', '<p class="muted">Fit compares each dataset with the scope above: its area, years and level of detail.</p>']
    for role, name in GROUPS:
        g = [p for p in picks if (p.get("role") or "supporting") == role]
        if g:
            out.append(f"<h3>{name}</h3>")
            out += [dataset_html(p) for p in g]
    return "\n".join(out)


def methods_html(fs):
    ms, steps = fs.get("methods") or [], (fs.get("next_steps") or [])[:3]
    out = []
    if ms:
        out.append("<h2>Methods</h2>\n<ul>" + "".join(
            f"<li><b>{esc(m.get('name', ''))}</b>" + (f" <span class=\"muted\">{esc(m['tools'])}</span>" if m.get("tools") else "")
            + (f"<br><span>{esc(m['why'])}</span>" if m.get("why") else "") + "</li>" for m in ms) + "</ul>")
    if steps:
        out.append("<h2>Next steps</h2>\n<ol>" + "".join(f"<li>{esc(s)}</li>" for s in steps) + "</ol>")
    return "\n".join(out)


def turn_html(i, t):
    tag = "Paid data search" if t.get("mode") == "paid" else ("Question" if i == 0 else "Follow-up")
    cites = ""
    if t["citations"]:
        cites = ('<div class="cites">Sources cited in this answer<ul>' + "".join(
            f'<li><a href="{esc(c["url"])}" rel="noopener">{esc(re.sub(r"\s+", " ", c.get("title") or host(c["url"])).strip())}</a></li>'
            for c in t["citations"]) + "</ul></div>")
    return (f'<section class="turn"><p class="tag">{tag}</p>\n<p class="q">{esc(t["message"])}</p>\n'
            f'<div class="answer">\n{md_html(t["text"])}\n</div>{cites}</section>')


def example_page(d):
    did = d["id"]
    url = f"{SITE}examples/{did}"
    image = f"{SITE}examples/{did}.jpg"
    title = f"{d['title']} | Y-finder example"
    desc = description(d)
    jsonld = {"@context": "https://schema.org", "@type": "WebPage", "name": d["title"], "description": desc, "url": url,
              "inLanguage": "en", "isPartOf": {"@type": "WebSite", "name": "Y-finder", "url": SITE}}
    fs = d.get("final_state") or {}
    body = [
        nav(), "<main>",
        f'<p class="kicker">Example · <span>{esc(d.get("field", ""))}</span></p>' if d.get("field") else '<p class="kicker">Example</p>',
        f"<h1>{esc(d['title'])}</h1>",
        f'<p class="who">{esc(d["who"])}</p>' if d.get("who") else "",
        f'<p class="based">{esc(d["based_on"])}</p>' if d.get("based_on") else "",
        f'<p class="actions"><a class="btn primary" href="../?demo={esc(did)}">Open this example in Y-finder</a>'
        '<a class="btn" href="../">Ask your own question</a></p>',
        f'<figure><img src="{esc(did)}.jpg" width="{SHOT[0]}" height="{SHOT[1]}" alt="{esc(SHOT_ALT)}" loading="lazy"></figure>',
        "<h2>The conversation</h2>",
        *(turn_html(i, t) for i, t in enumerate(turns(d))),
        scope_html(fs.get("scope")),
        datasets_html(fs.get("picks") or []),
        methods_html(fs),
        f'<p class="actions"><a class="btn primary" href="../?demo={esc(did)}">Open this example in Y-finder</a>'
        '<a class="btn" href="../">Ask your own question</a></p>',
        f'<footer>Recorded on <span>{esc(d.get("recorded", ""))}</span>. <a href="./">All examples</a> · '
        '<a href="../design">How Y-finder was built and tested</a></footer>',
        "</main>"]
    return ("<!DOCTYPE html>\n<html lang=\"en\">\n" + head(title, desc, url, image, jsonld) + "\n<body>\n"
            + "\n".join(x for x in body if x) + "\n</body>\n</html>\n")


INDEX_INTRO = ("Recorded Y-finder conversations: the question, the scope Y-finder set, the datasets it found with how "
               "well each fits, and the limits it named.")


def index_page(demos):
    url = f"{SITE}examples/"
    items = "".join(
        f'<li><a class="t" href="{esc(d["id"])}">{esc(d["title"])}</a>'
        + (f'<br><span class="muted">Field:</span> <span>{esc(d["field"])}</span>' if d.get("field") else "")
        + (f'<br><span class="muted">{esc(d["who"])}</span>' if d.get("who") else "")
        + f'<br><a href="../?demo={esc(d["id"])}">Open in Y-finder</a></li>' for d in demos)
    body = [nav(), "<main>", "<h1>Y-finder examples</h1>", f"<p>{INDEX_INTRO}</p>", f'<ul class="list">{items}</ul>',
            '<p class="actions"><a class="btn primary" href="../">Ask your own question</a></p>',
            '<footer><a href="../design">How Y-finder was built and tested</a></footer>', "</main>"]
    return ("<!DOCTYPE html>\n<html lang=\"en\">\n" + head("Y-finder examples", INDEX_INTRO, url, f"{SITE}examples/{demos[0]['id']}.jpg", og_type="website")
            + "\n<body>\n" + "\n".join(body) + "\n</body>\n</html>\n")


def sitemap(demos):
    urls = [(SITE, None), (f"{SITE}examples/", max(d.get("recorded", "") for d in demos) or None)]
    urls += [(f"{SITE}examples/{d['id']}", d.get("recorded") or None) for d in demos]
    urls.append((f"{SITE}design", None))
    rows = "".join(f"  <url><loc>{esc(u)}</loc>" + (f"<lastmod>{esc(m)}</lastmod>" if m else "") + "</url>\n" for u, m in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{rows}</urlset>\n'


def build():
    """{file name: text} for everything this script writes except the pictures."""
    demos = [load(i) for i in EXAMPLES]
    files = {f"{d['id']}.html": example_page(d) for d in demos}
    files["index.html"] = index_page(demos)
    files["sitemap.xml"] = sitemap(demos)
    return files


# --------------------------------------------------------------------------- the pictures
def jpeg_size(data):
    """(width, height) from a JPEG's start-of-frame marker."""
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker, length = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + length
    return None


def shots(settle=4.0):
    sys.path.insert(0, str(ROOT / "scripts"))
    from playwright.sync_api import sync_playwright
    from ui_smoke import serve
    base, _ = serve()
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        for demo_id in EXAMPLES:
            ctx = b.new_context(viewport={"width": SHOT[0], "height": SHOT[1]}, device_scale_factor=1)
            ctx.add_init_script("window.YF_TEST = true; try { sessionStorage.setItem('yf_demo_speed', '100'); } catch (e) {}")
            page = ctx.new_page()
            page.goto(f"{base}?demo={demo_id}")
            page.wait_for_selector(".demo-end", timeout=180_000)
            page.wait_for_function("window.YF && !YF.state.busy && YF.state.mapReady", timeout=60_000)
            page.click(".tabs button[data-tab=data]")
            page.evaluate("document.querySelectorAll('.toast').forEach(t => t.remove())")
            try:
                page.wait_for_function("YF.map.areTilesLoaded()", timeout=20_000)
            except Exception:
                print(f"  {demo_id}: tiles still loading after 20 s")
            page.wait_for_timeout(int(settle * 1000))
            page.evaluate("document.querySelectorAll('.toast').forEach(t => t.remove())")
            for q in (85, 80, 75, 70, 65, 60, 55, 50, 45, 40):
                data = page.screenshot(type="jpeg", quality=q)
                if len(data) <= SHOT_MAX:
                    break
            (OUT / f"{demo_id}.jpg").write_bytes(data)
            print(f"  {demo_id}.jpg {jpeg_size(data)} quality {q}, {len(data):,} bytes")
            ctx.close()
        b.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when a written page is out of date")
    ap.add_argument("--shots", action="store_true", help="also take the 1200x630 pictures (local app, headless Chromium)")
    ap.add_argument("--settle", type=float, default=4, help="seconds to let map tiles draw before each picture")
    a = ap.parse_args()
    files = build()
    if a.check:
        stale = [n for n, t in files.items() if not (OUT / n).exists() or (OUT / n).read_text(encoding="utf-8") != t]
        print("out of date: " + ", ".join(stale) if stale else f"{len(files)} files up to date")
        return 1 if stale else 0
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        with open(OUT / name, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    print(f"wrote {len(files)} files to {OUT}")
    if a.shots:
        shots(a.settle)
    return 0


if __name__ == "__main__":
    sys.exit(main())
