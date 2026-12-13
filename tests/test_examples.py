"""Example pages: built from recorded demos only, tagged for search engines and link previews, served by small routes
with the right headers; private links and API answers are not indexed."""
import importlib.util
import json
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

import pytest

from yfinder.app import create_app

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "examples"
_spec = importlib.util.spec_from_file_location("build_examples", ROOT / "scripts" / "build_examples.py")
bx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bx)
DEMO_IDS = {c["id"] for c in json.loads((ROOT / "static" / "demos" / "index.json").read_text(encoding="utf-8"))["cases"]}
SITE = "https://app.researcharchitect.ai/y-finder/"


class Page(HTMLParser):
    """Text nodes in the body, meta tags, links, images and JSON-LD of one page."""

    def __init__(self, text):
        super().__init__()
        self.texts, self.meta, self.links, self.hrefs, self.imgs, self.ld = [], {}, {}, [], [], []
        self.body = False
        self.skip = 0
        self.ld_open = False
        self.title = ""
        self.in_title = False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "body":
            self.body = True
        if tag in ("script", "style"):
            self.skip += 1
            self.ld_open = tag == "script" and a.get("type") == "application/ld+json"
        if tag == "title":
            self.in_title = True
        if tag == "meta":
            self.meta[a.get("name") or a.get("property")] = a.get("content")
        if tag == "link":
            self.links[a.get("rel")] = a.get("href")
        if tag == "a":
            self.hrefs.append(a.get("href"))
        if tag == "img":
            self.imgs.append(a)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1
            self.ld_open = False
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.ld_open:
            self.ld.append(json.loads(data))
        if self.in_title:
            self.title += data
        if self.body and not self.skip and data.strip():
            self.texts.append(data)


def norm(s):
    return re.sub(r"\s+", " ", str(s)).strip()


def strings(x):
    """Every string and number in a recording."""
    if isinstance(x, dict):
        for v in x.values():
            yield from strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from strings(v)
    elif isinstance(x, (str, int, float)) and not isinstance(x, bool):
        yield norm(x)


def page(name):
    return Page((OUT / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def client():
    return create_app().test_client()


def test_every_page_builds_and_the_written_files_are_current():
    files = bx.build()
    assert set(files) == {f"{i}.html" for i in bx.EXAMPLES} | {"index.html", "sitemap.xml"}
    assert len(bx.EXAMPLES) == 6 and set(bx.EXAMPLES) <= DEMO_IDS
    for name, text in files.items():
        assert (OUT / name).read_text(encoding="utf-8") == text, f"{name} is stale: run python scripts/build_examples.py"
        assert b"\r\n" not in (OUT / name).read_bytes()


@pytest.mark.parametrize("demo_id", bx.EXAMPLES)
def test_example_page_tags(demo_id):
    d = bx.load(demo_id)
    p = page(f"{demo_id}.html")
    url = f"{SITE}examples/{demo_id}"
    assert p.title == f"{d['title']} | Y-finder example"
    desc = p.meta["description"]
    assert 50 < len(desc) <= 201 and norm(f"{d['title']} {d['based_on']}").startswith(desc.rstrip("…"))
    assert p.links["canonical"] == url and p.meta["og:url"] == url
    assert p.meta["og:title"] == p.meta["twitter:title"] == p.title
    assert p.meta["og:description"] == p.meta["twitter:description"] == desc
    assert p.meta["og:image"] == p.meta["twitter:image"] == f"{url}.jpg"
    assert (p.meta["og:image:width"], p.meta["og:image:height"]) == ("1200", "630")
    assert p.meta["twitter:card"] == "summary_large_image" and p.meta["og:type"] == "article"
    assert p.meta["viewport"].startswith("width=device-width")   # reads on a phone
    ld, = p.ld
    assert ld["@type"] == "WebPage" and ld["url"] == url and ld["name"] == d["title"] and ld["description"] == desc
    assert [i["src"] for i in p.imgs] == [f"{demo_id}.jpg"]


@pytest.mark.parametrize("demo_id", bx.EXAMPLES)
def test_preview_picture(demo_id):
    data = (OUT / f"{demo_id}.jpg").read_bytes()
    assert data[:2] == b"\xff\xd8" and len(data) <= 150 * 1024
    assert bx.jpeg_size(data) == (1200, 630)


@pytest.mark.parametrize("demo_id", bx.EXAMPLES)
def test_links_resolve_to_the_demo_and_the_recorded_sources(demo_id):
    d = bx.load(demo_id)
    p = page(f"{demo_id}.html")
    picks = d["final_state"]["picks"]
    recorded = set(strings(d))
    internal = [h for h in p.hrefs if not h.startswith("http")]
    assert internal.count(f"../?demo={demo_id}") == 2 and internal.count("../") >= 3   # nav, and the two button rows
    for h in internal:
        m = re.fullmatch(r"\.\./\?demo=([a-z0-9_]+)", h)
        assert (m and m.group(1) in DEMO_IDS) or h in ("../", "./", "../design"), h
    external = [h for h in p.hrefs if h.startswith("http")]
    assert external and all(h in recorded for h in external)   # every outside link is a recorded URL
    assert {p_["url"] for p_ in picks} <= set(external)         # a link to each dataset's source
    text = (OUT / f"{demo_id}.html").read_text(encoding="utf-8")
    for p_ in picks:   # each dataset with its fit label
        assert bx.esc(p_["title"]) in text
    labels = re.findall(r'<span class="badge (\w+)"><span class="fitdot \1"></span>([^<]+)</span>', text)
    assert sorted(l for l, _ in labels) == sorted(p_["fit"]["overall"] for p_ in picks)
    assert all(bx.FIT_LABEL[k] == v for k, v in labels)


@pytest.mark.parametrize("name", [f"{i}.html" for i in bx.EXAMPLES] + ["index.html"])
def test_no_text_outside_the_recording(name):
    """Every text node is recorded text (question, answer, scope, datasets, methods) or fixed interface wording."""
    ids = bx.EXAMPLES if name == "index.html" else [name[:-5]]
    corpus = "\0".join(s for i in ids for s in [*strings(bx.load(i)), *(norm(t["text"]) for t in bx.turns(bx.load(i)))])   # answers stream in pieces
    p = page(name)
    assert len(p.texts) > 10
    for raw in p.texts:
        raw = norm(raw)
        t = raw.strip(" ·.")   # separators between recorded values
        assert not t or raw in bx.TEMPLATE or t in bx.TEMPLATE or t in corpus, f"not from the recording: {t!r}"


def test_template_wording_is_plain():
    assert all("—" not in t and "!" not in t for t in bx.TEMPLATE)


def test_index_lists_every_example():
    p = page("index.html")
    for i in bx.EXAMPLES:
        assert i in p.hrefs and f"../?demo={i}" in p.hrefs
    assert p.links["canonical"] == f"{SITE}examples/" and p.meta["og:type"] == "website"
    assert p.meta["og:image"].startswith(f"{SITE}examples/") and (OUT / p.meta["og:image"].rsplit("/", 1)[1]).exists()


def test_sitemap_lists_the_app_and_every_example():
    root = ET.fromstring((OUT / "sitemap.xml").read_bytes())
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [u.findtext("s:loc", namespaces=ns) for u in root.findall("s:url", ns)]
    assert locs[0] == SITE and f"{SITE}examples/" in locs and all(l.startswith(SITE) for l in locs)
    assert {f"{SITE}examples/{i}" for i in bx.EXAMPLES} <= set(locs)
    assert len(locs) == len(set(locs))


def test_example_routes(client):
    r = client.get("/examples")
    assert r.status_code == 301 and r.headers["Location"] == "examples/"   # relative: the app sits under /y-finder/
    r = client.get("/examples/")
    assert r.status_code == 200 and r.mimetype == "text/html" and b"Y-finder examples" in r.data
    r = client.get("/examples/ky_landslides")
    assert r.status_code == 200 and r.mimetype == "text/html" and b"Open this example in Y-finder" in r.data
    assert r.headers["Cache-Control"] == "no-cache"
    r = client.get("/examples/ky_landslides.jpg")
    assert r.status_code == 200 and r.mimetype == "image/jpeg" and "max-age" in r.headers["Cache-Control"]
    for bad in ("/examples/nope", "/examples/index", "/examples/sitemap.xml", "/examples/KY", "/examples/..%2Fapp",
                "/examples/ky_landslides.html", "/examples/x.png"):
        assert client.get(bad).status_code == 404, bad
    r = client.get("/sitemap.xml")
    assert r.status_code == 200 and r.mimetype == "application/xml" and b"<urlset" in r.data


def test_noindex_for_private_links_and_api_only(client):
    assert "X-Robots-Tag" not in client.get("/").headers
    for q in ("/?p=abc123", "/?watch=tok", "/?session=old"):
        assert client.get(q).headers.get("X-Robots-Tag") == "noindex", q
    assert client.get("/?demo=ky_landslides").headers.get("X-Robots-Tag") is None
    assert client.get("/api/config").headers.get("X-Robots-Tag") == "noindex"
    assert client.get("/api/demo/nope/load").headers.get("X-Robots-Tag") == "noindex"   # errors too
    for path in ("/examples/", "/examples/ky_landslides", "/sitemap.xml", "/design"):
        assert "X-Robots-Tag" not in client.get(path).headers, path


def test_main_page_tags(client):
    p = Page(client.get("/").data.decode("utf-8"))
    assert p.links["canonical"] == SITE and p.meta["og:url"] == SITE
    assert len(p.title) > 20 and p.meta["og:title"] == p.title and 80 < len(p.meta["description"]) <= 220
    img = p.meta["og:image"]
    assert img == p.meta["twitter:image"] and img.startswith(f"{SITE}examples/") and img.endswith(".jpg")
    assert (OUT / img.rsplit("/", 1)[1]).exists() and p.meta["twitter:card"] == "summary_large_image"
    assert "examples/" in p.hrefs   # the welcome screen links to the example pages
