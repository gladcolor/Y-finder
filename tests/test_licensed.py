"""Licensed cards (paid, licensed and restricted data): storage, the validator, ranking, and never fetching the
domains that forbid automated reading. No test calls OpenAI or the network."""
import copy
import json
import sys
from pathlib import Path

import pytest
import requests

from yfinder import catalog, licensed, session
from yfinder.catalog import Catalog

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts import check_licensed, merge_licensed  # noqa: E402


def good(**kw):
    c = {
        "id": "lic:acme_traffic", "kind": "dataset", "title": "Acme Traffic road speed metrics",
        "provider": "Acme Data", "distributor": None,
        "description": "Average road speeds and traffic counts for road segments in US metro areas, from vehicle probes.",
        "keywords": "traffic road speed congestion vehicle probe travel time segments metro commute roads counts acme",
        "access": "Paid license from the vendor; academic terms on request.", "access_class": "paid",
        "url": "https://acme.example.com/traffic", "region": "US", "time": "2019 to present, monthly",
        "t0": "2019-01-01", "t1": None, "unit": "Road segment", "res_m": None, "type": "Table",
        "license": "proprietary", "license_url": "https://acme.example.com/terms",
        "pricing_url": "https://acme.example.com/pricing", "sample_url": None, "yale_note": None,
        "checked_on": "2026-12-14",
        "provenance": {"method": "public page read", "from": ["https://acme.example.com/traffic"]},
    }
    c.update(kw)
    return c


def lic_item(n, text="traffic road speed congestion", **kw):
    c = good(id=f"lic:v{n}", title=f"Vendor {n} {text} data", provider=f"Vendor {n}", description=text,
             url=f"https://v{n}.example.com/p")
    c.update(kw, source="Licensed", bbox=[-180.0, 17.5, -64.5, 72.0])
    return c


def open_item(n, text="traffic road speed congestion", **kw):
    return dict(id=f"open:{n}", kind="dataset", source="Earth Engine", title=f"Open {n} {text}", provider=f"City {n}",
                description=text, url=f"https://city{n}.example.com/d", access_class="open", **kw)


# --------------------------------------------------------------------------- the validator
def test_a_good_card_passes():
    assert licensed.validate([good()], []) == ([], [])


@pytest.mark.parametrize("field", licensed.FIELDS)
def test_every_field_is_required(field):
    c = good()
    del c[field]
    errs, _ = licensed.validate([c], [])
    assert any(f"missing field '{field}'" in e for e in errs)


@pytest.mark.parametrize("change,part", [
    ({"id": "cur:x"}, "lic:"), ({"id": "lic:Has Caps"}, "lic:"), ({"kind": "tool"}, "kind"),
    ({"access_class": "open"}, "access_class"), ({"access_class": "yale"}, "yale_note"),
    ({"yale_note": "Ask the library"}, "only for access_class"),
    ({"license": ""}, "license"), ({"license": None}, "license"),
    ({"url": "http://acme.example.com/x"}, "https"), ({"pricing_url": "ftp://x.example.com/p"}, "https"),
    ({"sample_url": "not a url"}, "https"), ({"license_url": "http://acme.example.com/t"}, "https"),
    ({"checked_on": "14 Dec 2026"}, "checked_on"), ({"checked_on": "2026-13-40"}, "checked_on"),
    ({"t0": "2019"}, "t0"), ({"t0": "2020-01-01", "t1": "2019-01-01"}, "after"),
    ({"description": "x" * 351}, "description"), ({"access": "x" * 251}, "access"),
    ({"type": "Spreadsheet"}, "type"), ({"res_m": "30"}, "res_m"), ({"res_m": -1}, "res_m"),
    ({"extra": 1}, "unknown field"), ({"title": ""}, "title"),
    ({"provenance": {"method": "guess", "from": ["https://a.example.com/x"]}}, "provenance.method"),
    ({"provenance": {"method": "public page read", "from": []}}, "provenance.from"),
    ({"provenance": {"method": "public page read", "from": ["http://a.example.com/x"]}}, "provenance.from"),
])
def test_validator_errors(change, part):
    errs, _ = licensed.validate([good(**change)], [])
    assert errs and any(part in e for e in errs), errs


def test_description_of_exactly_350_characters_is_fine():
    assert licensed.validate([good(description="d" * 350)], [])[0] == []


@pytest.mark.parametrize("text", [
    "Costs $500 a year", "from 1,200 USD", "USD 900", "EUR 40", "about €2,000", "£300 per license", "5000 dollars",
    "99 per month", "$ 12", "billed at 250/year", "20% discount for universities", "starts from 10 per user",
])
def test_price_figures_never_pass(text):
    for field in ("description", "access", "time", "keywords", "yale_note", "title"):
        extra = {"access_class": "yale"} if field == "yale_note" else {}
        c = good(**extra)
        c[field] = text if field != "keywords" else c["keywords"] + " " + text
        errs, _ = licensed.validate([c], [])
        assert any("price figure" in e and f"'{field}'" in e for e in errs), (field, text, errs)
    c = good()
    c["provenance"] = {"method": "public page read", "from": ["https://a.example.com/x"], "note": "paid $20"}
    assert any("price figure" in e for e in licensed.validate([c], [])[0])


@pytest.mark.parametrize("text", [
    "Pricing is on request; see the pricing page.", "30 m pixels, 5 day revisit", "Monthly from 2019 to present",
    "Per-capita counts for 2020", "10 to 30 metres resolution", "Covers 2,500 cities", "1 to 3 sentences per year of data",
])
def test_ordinary_numbers_are_not_prices(text):
    assert licensed.validate([good(description=text)], [])[0] == []


def test_ids_urls_and_titles_must_be_unique():
    a, b = good(), good(id="lic:other", title="Totally different product", provider="Other Co", url="https://other.example.com/p")
    assert licensed.validate([a, b], [])[0] == []
    assert any("id already used" in e for e in licensed.validate([a, good(url="https://other.example.com/x")], [])[0])
    errs = licensed.validate([a, good(id="lic:dup_url", title="Another thing", provider="Z", url="https://www.acme.example.com/traffic/")], [])[0]
    assert any("url duplicates card 1" in e for e in errs)
    # the same vendor may point two products at one product page: a warning only
    errs, warns = licensed.validate([a, good(id="lic:dup_url2", title="Another thing", url="https://www.acme.example.com/traffic/")], [])
    assert errs == [] and any("url duplicates card 1" in w for w in warns)
    errs = licensed.validate([a, good(id="lic:same", url="https://x.example.com/n")], [])[0]
    assert any("almost the same" in e for e in errs)
    errs, warns = licensed.validate([a, good(id="lic:near", url="https://x.example.com/n", title="Acme Traffic road speed metric")], [])
    assert errs == [] and any("almost the same" in w for w in warns)


def test_duplicates_of_existing_catalog_cards_fail_but_old_licensed_cards_do_not():
    cur = {"id": "cur:acme", "title": "Acme Traffic road speed metrics", "provider": "Acme Data", "url": "https://acme.example.com/traffic"}
    errs = licensed.validate([good()], [cur])[0]
    assert any("catalog card cur:acme" in e for e in errs)
    errs = licensed.validate([good(id="cur:zzz")], [])[0]
    assert errs
    errs = licensed.validate([good(url="https://u.example.com/z", title="Brand new", provider="P")],
                             [dict(cur, url="https://acme.example.com/traffic?x=1", title="x", provider="y")])[0]
    assert errs == []
    # a lic: card already in the catalog is replaced by the merge, so it is not a duplicate
    assert licensed.validate([good()], [dict(good(), source="Licensed")])[0] == []
    clash = dict(cur, id="lic:acme_traffic", url="https://elsewhere.example.com/", title="Zzz", provider="Q")
    assert licensed.validate([good()], [dict(clash, id="cur:acme_traffic")])[0] == []
    assert any("id already exists" in e for e in licensed.validate([good(id="lic:cur_a", url="https://u.example.com/z", title="N", provider="P")], [dict(clash, id="lic:cur_a")])) is False
    taken = licensed.validate([good(id="lic:zed", url="https://u.example.com/z", title="N", provider="P")], [dict(clash, id="lic:zed")])[0]
    assert taken == []  # an existing lic: card is replaced, not a clash


@pytest.mark.parametrize("domain", licensed.NO_FETCH_DOMAINS)
def test_provenance_from_may_not_name_a_blocked_domain(domain):
    c = good(provenance={"method": "public page read", "from": [f"https://www.{domain}/page", "https://ok.example.com/x"]})
    errs = licensed.validate([c], [])[0]
    assert any("must not be fetched" in e for e in errs)
    # a card built from search results may cite where a snippet came from: nothing was fetched there
    c = good(provenance={"method": "search results and third-party pages", "from": [f"https://www.{domain}/page"]})
    assert licensed.validate([c], [])[0] == []
    assert licensed.validate([good(url=f"https://{domain}/product")], [])[0] == []  # a link for people is fine


def test_the_blocked_list_is_the_card_spec_list():
    assert set(licensed.NO_FETCH_DOMAINS) == {
        "datarade.ai", "costar.com", "placer.ai", "aws.amazon.com", "advanresearch.com", "veraset.com", "cuebiq.com",
        "spectus.ai", "azira.com", "inrix.com", "data-axle.com", "capellaspace.com", "umbra.space", "app.snowflake.com"}


def test_check_script_exit_codes_and_messages(tmp_path, capsys):
    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps({"cards": [good()]}))
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"cards": [good(description="costs $5,000", access_class="open")]}))
    assert check_licensed.main([str(ok)]) == 0
    assert check_licensed.main([str(bad)]) == 1
    out = capsys.readouterr().out
    assert "price figure" in out and "access_class" in out and "ERROR" in out
    notjson = tmp_path / "x.json"
    notjson.write_text("{")
    assert check_licensed.main([str(notjson)]) == 1
    assert check_licensed.main([]) == 2


def test_the_committed_licensed_file_is_valid():
    path = ROOT / "yfinder" / "data" / "licensed.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw["cards"], list)
    errs, _ = licensed.validate(raw["cards"], licensed.existing_cards())
    assert errs == []


# --------------------------------------------------------------------------- storage, build and merge
def test_cards_load_as_catalog_items_with_a_box(tmp_path):
    p = tmp_path / "licensed.json"
    p.write_text(json.dumps({"cards": [good(), good(id="lic:x", region="Europe"), good(id="lic:y", region=None)]}))
    a, b, c = licensed.load_cards(p)
    assert a["source"] == b["source"] == "Licensed" and a["kind"] == "dataset"
    assert a["bbox"] == licensed.region_bbox("US")  # a box from the region, as for curated cards
    assert b["bbox"] and c["bbox"] is None and a["res_source"] is None


def test_the_build_uses_the_licensed_file(monkeypatch):
    from scripts import build_catalog
    monkeypatch.setattr(licensed, "LICENSED_FILE", ROOT / "yfinder" / "data" / "licensed.json")
    real = json.loads((ROOT / "yfinder" / "data" / "licensed.json").read_text(encoding="utf-8"))["cards"]
    got = build_catalog.load_licensed()
    assert [c["id"] for c in got] == [c["id"] for c in real]
    assert all(c["id"].startswith("lic:") for c in got)


def test_merge_replaces_licensed_cards_and_keeps_everything_else(tmp_path):
    cat_path = ROOT / "yfinder" / "data" / "catalog.json"
    shipped = cat_path.read_text(encoding="utf-8")
    work = tmp_path / "catalog.json"
    work.write_text(shipped, encoding="utf-8", newline="")
    lic = tmp_path / "licensed.json"
    lic.write_text(json.dumps({"cards": []}))
    # first take out the shipped licensed cards, to get a catalog without any
    real = json.loads((ROOT / "yfinder" / "data" / "licensed.json").read_text(encoding="utf-8"))["cards"]
    assert merge_licensed.merge_files(lic, work) == (0, len(real), [])
    raw = work.read_text(encoding="utf-8")
    # merging nothing into a catalog without licensed cards changes nothing, byte for byte
    n, before, errs = merge_licensed.merge_files(lic, work)
    assert (n, before, errs) == (0, 0, [])
    assert work.read_bytes() == raw.encode("utf-8")
    base = json.loads(raw)
    cards = [good(), good(id="lic:two", title="Second thing", provider="Other", url="https://o.example.com/2", region="Europe")]
    lic.write_text(json.dumps({"cards": cards}))
    assert merge_licensed.merge_files(lic, work) == (2, 0, [])
    merged = json.loads(work.read_text(encoding="utf-8"))
    ids = [i["id"] for i in merged["items"]]
    assert ids.count("lic:acme_traffic") == 1 and len(ids) == len(base["items"]) + 2
    assert [i for i in merged["items"] if not i["id"].startswith("lic:")] == base["items"]  # same cards, same order
    assert merged["meta"]["counts"]["licensed"] == 2
    assert merged["meta"]["counts"]["total"] == base["meta"]["counts"]["total"] + 2
    assert {k: v for k, v in merged["meta"].items() if k != "counts"} == {k: v for k, v in base["meta"].items() if k != "counts"}
    # the cards sit after the curated ones, where a full build puts them
    last_curated = max(n for n, i in enumerate(merged["items"]) if i.get("source") == "Curated")
    assert ids[last_curated + 1:last_curated + 3] == ["lic:acme_traffic", "lic:two"]
    first = next(i for i in merged["items"] if i["id"] == "lic:acme_traffic")
    assert first["source"] == "Licensed" and first["bbox"]
    # again with one card fewer: the old ones are dropped, the counts follow
    lic.write_text(json.dumps({"cards": cards[:1]}))
    assert merge_licensed.merge_files(lic, work) == (1, 2, [])
    again = json.loads(work.read_text(encoding="utf-8"))
    assert again["meta"]["counts"]["licensed"] == 1 and again["meta"]["counts"]["total"] == base["meta"]["counts"]["total"] + 1
    # and with none: back to the original bytes
    lic.write_text(json.dumps({"cards": []}))
    assert merge_licensed.merge_files(lic, work) == (0, 1, [])
    assert work.read_bytes() == raw.encode("utf-8")
    # and the shipped cards merge back to the shipped catalog
    lic.write_text(json.dumps({"cards": real}))
    assert merge_licensed.merge_files(lic, work) == (len(real), 0, [])
    assert work.read_bytes() == shipped.encode("utf-8")


def test_merge_refuses_invalid_cards_and_writes_nothing(tmp_path):
    work = tmp_path / "catalog.json"
    work.write_text(json.dumps({"meta": {"counts": {"total": 1}}, "items": [{"id": "cur:a", "source": "Curated"}]}))
    before = work.read_bytes()
    lic = tmp_path / "licensed.json"
    lic.write_text(json.dumps({"cards": [good(description="$5 a month")]}))
    n, old, errs = merge_licensed.merge_files(lic, work)
    assert errs and work.read_bytes() == before


def test_merged_cards_are_found_by_keyword_search_and_browse_and_chips():
    items = [open_item(1, "bus ridership"), lic_item(1, "foot traffic visits pedestrians", access_class="paid"),
             lic_item(2, "mortgage records", access_class="request")]
    cat = Catalog(items)
    assert [c["id"] for c in cat.search("pedestrians visits", semantic=False)] == ["lic:v1"]
    assert [c["id"] for c in cat.search("mortgage", access="request", semantic=False)] == ["lic:v2"]
    assert [c["id"] for c in cat.browse("any", access="paid")] == ["lic:v1"]
    assert [c["id"] for c in cat.browse("Licensed")] == ["lic:v1", "lic:v2"]


def test_card_carries_the_links_and_checked_date_never_a_price():
    it = lic_item(1, pricing_url="https://v1.example.com/pricing", license_url="https://v1.example.com/terms",
                  sample_url="https://v1.example.com/sample", checked_on="2026-12-14")
    c = catalog.card(it)
    assert c["source"] == "Licensed" and c["pricing_url"].endswith("/pricing") and c["checked_on"] == "2026-12-14"
    assert c["license_url"].endswith("/terms") and c["sample_url"].endswith("/sample")
    assert "pricing_url" not in catalog.card(open_item(1))


def test_licensed_cards_are_embedded_like_curated_ones(monkeypatch):
    """The nightly run embeds vectors.all_cards(); every card of the catalog, licensed ones included, is in it, and
    its text is built from the same fields. The test never calls OpenAI."""
    from yfinder import vectors
    cat = Catalog([lic_item(1, "foot traffic visits"), dict(open_item(2), source="Curated")])
    monkeypatch.setattr(catalog, "load", lambda: cat)
    cards = list(vectors.all_cards(Path("no-such-harvest-dir")))
    assert {c["id"] for c in cards} == {"lic:v1", "open:2"}
    text = vectors.card_text(next(c for c in cards if c["id"] == "lic:v1"))
    assert "foot traffic visits" in text and "Vendor 1" in text


# --------------------------------------------------------------------------- ranking
def ids(out):
    return [c["id"] for c in out]


def test_licensed_cards_get_no_curated_boost():
    cur = dict(open_item(1, "traffic road speed"), source="Curated", id="cur:a", title="Alpha traffic road speed")
    plain = lic_item(1, "traffic road speed", title="Alpha traffic road speed", provider="Alpha")
    plain["id"] = "lic:a"
    out = Catalog([plain, cur]).search("traffic road speed", access="any", semantic=False, limit=5)
    by = {c["id"]: c["score"] for c in out}
    assert by["cur:a"] > by["lic:a"] * 1.3  # curated boost 1.35; the licensed card has none


def test_at_most_two_licensed_cards_and_never_above_the_best_open_card():
    items = [lic_item(n, "traffic road speed congestion traffic traffic") for n in range(1, 6)]
    items += [open_item(1, "road"), open_item(2, "traffic road")]
    out = Catalog(items).search("traffic road speed congestion", semantic=False, limit=10)
    got = ids(out)
    assert sum(i.startswith("lic:") for i in got) == 2
    first_open = min(n for n, i in enumerate(got) if i.startswith("open:"))
    assert all(n > first_open for n, i in enumerate(got) if i.startswith("lic:"))
    assert len(got) == 4  # the other licensed cards do not take the free places


def test_licensed_cards_can_stand_alone_when_no_open_card_matches():
    out = Catalog([lic_item(n) for n in range(1, 5)] + [open_item(1, "bus ridership")]).search("traffic road", semantic=False)
    assert len(out) == 2 and all(i.startswith("lic:") for i in ids(out))


@pytest.mark.parametrize("access", ["paid", "yale", "request"])
def test_with_an_access_filter_licensed_cards_rank_normally(access):
    items = [lic_item(n, "traffic road speed congestion traffic traffic", access_class=access) for n in range(1, 6)]
    items += [open_item(1, "road"), open_item(2, "traffic")]
    out = Catalog(items).search("traffic road speed congestion", access=access, semantic=False, limit=10)
    assert len(out) == 5 and all(i.startswith("lic:") for i in ids(out))


def test_the_licensed_source_filter_browses_without_the_cap():
    items = [lic_item(n, "traffic road speed congestion traffic traffic") for n in range(1, 6)] + [open_item(1, "road")]
    out = Catalog(items).search("traffic road speed", source="Licensed", semantic=False, limit=10)
    assert len(out) == 5


def test_licensed_cards_are_not_grouped_into_versions():
    a = lic_item(1, "traffic road speed", title="Acme Traffic 2021", provider="Acme")
    b = lic_item(2, "traffic road speed", title="Acme Traffic 2022", provider="Acme")
    a["access_class"] = b["access_class"] = "paid"
    out = Catalog([a, b]).search("acme traffic", access="paid", semantic=False)
    assert sorted(ids(out)) == ["lic:v1", "lic:v2"] and not any("versions" in c for c in out)


def test_existing_curated_paid_cards_keep_their_place():
    cur = dict(open_item(1, "foot traffic visits poi"), source="Curated", id="cur:advan", access_class="yale", title="Advan weekly")
    lic = lic_item(1, "foot traffic visits poi")
    out = Catalog([cur, lic, open_item(2, "road")]).search("foot traffic visits poi", semantic=False)
    assert ids(out)[0] == "cur:advan" and ids(out).count("cur:advan") == 1


def test_cap_helpers():
    out = [(5.0, lic_item(1), None), (4.0, open_item(1), None), (3.0, lic_item(2), None), (2.0, lic_item(3), None)]
    kept = licensed.cap_any(out)
    assert [it["id"] for _, it, _ in kept] == ["open:1", "lic:v1", "lic:v2"] and kept[1][0] < 4.0
    assert licensed.cap_any([(1.0, lic_item(1), None)]) == [(1.0, lic_item(1), None)]
    done = licensed.settle_any([{"id": "lic:a", "source": "Licensed"}, {"id": "o", "source": "X"},
                                {"id": "lic:b", "source": "Licensed"}, {"id": "lic:c", "source": "Licensed"}])
    assert [c["id"] for c in done] == ["o", "lic:a", "lic:b"]


def test_chips_and_the_search_endpoint(monkeypatch):
    from yfinder.app import create_app
    cat = Catalog([lic_item(1, "foot traffic visits", access_class="paid", pricing_url="https://v1.example.com/pricing"),
                   lic_item(2, "foot traffic panel", access_class="request"), open_item(1, "foot traffic count")])
    monkeypatch.setattr(catalog, "_catalog", cat)
    c = create_app().test_client()
    r = c.get("/api/catalog/search?q=&kind=dataset&access=paid&limit=50").json["results"]
    assert ids(r) == ["lic:v1"] and r[0]["pricing_url"].endswith("/pricing") and r[0]["source"] == "Licensed"
    r = c.get("/api/catalog/search?q=&kind=dataset&access=request&limit=50").json["results"]
    assert ids(r) == ["lic:v2"]
    r = c.get("/api/catalog/search?q=foot+traffic&kind=dataset&access=paid&keywords_only=1").json["results"]
    assert ids(r) == ["lic:v1"]
    r = c.get("/api/catalog/search?q=&source=Licensed&limit=50").json["results"]
    assert set(ids(r)) == {"lic:v1", "lic:v2"}
    html = c.get("/").get_data(as_text=True)
    assert 'data-access="paid"' in html and 'data-access="request"' in html and 'data-access="yale"' in html


# --------------------------------------------------------------------------- never fetch blocked domains
@pytest.mark.parametrize("url,expected", [
    ("https://datarade.ai/data-products/x", True), ("https://www.datarade.ai/x", True), ("https://DATARADE.AI/x", True),
    ("https://docs.advanresearch.com/a", True), ("https://aws.amazon.com/marketplace/pp/x", True),
    ("https://app.snowflake.com/x", True), ("https://umbra.space/sample", True), ("https://datarade.ai.evil.com/x", False),
    ("https://notdatarade.ai/x", False), ("https://amazon.com/x", False), ("https://www.snowflake.com/x", False),
    ("https://deweydata.io/x", False), ("", False), (None, False), ("not a url", False), ("https://[bad", False),
])
def test_blocked_domains(url, expected):
    assert licensed.blocked(url) is expected


@pytest.fixture()
def no_network(monkeypatch):
    """Any real request fails the test; the adapter guard still sits above this."""
    calls = []

    def fail(self, request, *a, **k):
        calls.append(request.url)
        raise AssertionError(f"a request was sent to {request.url}")
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", licensed_send(fail))
    return calls


def licensed_send(inner):
    """The guarded send, wrapped around a fake transport (a copy of what install_guard installs)."""
    def guarded(self, request, *a, **k):
        if licensed.blocked(request.url):
            raise requests.exceptions.ConnectionError("blocked")
        return inner(self, request, *a, **k)
    return guarded


def test_the_installed_guard_stops_every_requests_call_to_a_blocked_domain():
    assert getattr(requests.adapters.HTTPAdapter.send, "_yf_guard", False)
    for url in ("https://datarade.ai/x", "https://sub.placer.ai/y"):
        with pytest.raises(requests.RequestException) as e:
            requests.get(url, timeout=1)
        assert isinstance(e.value, licensed.NotFetched)
    s = requests.Session()
    with pytest.raises(licensed.NotFetched):
        s.get("https://aws.amazon.com/marketplace", timeout=1)


def test_link_checks_skip_blocked_domains_and_do_not_call_them_dead(monkeypatch):
    from yfinder import found, verify
    monkeypatch.setenv("YFINDER_LINKCHECK", "1")
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("requested")))
    assert verify._link_dead("https://datarade.ai/data-products/x") is False
    assert getattr(verify._link_evidence, "positive", None) is False
    pick = {"ref": "https://placer.ai/x", "url": "https://placer.ai/x", "verified": "web"}
    assert verify._check_web_links([pick]) == [] and pick["verified"] == "web" and pick["link_checked"] is False
    monkeypatch.setattr(found.h, "url", lambda u: u)
    assert found.link_ok("https://veraset.com/x") is False


def test_the_assistant_never_reads_a_blocked_page(monkeypatch):
    from yfinder import websearch
    monkeypatch.setattr(websearch, "public_page_url", lambda u: True)
    monkeypatch.setattr(websearch, "_page_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("fetched")))
    with pytest.raises(websearch.WebError):
        websearch._read_page("https://datarade.ai/data-products/x")
    monkeypatch.undo()
    from yfinder import browser
    assert browser.allowed("https://cuebiq.com/x") is False


def test_previews_services_and_the_build_check_skip_blocked_domains(monkeypatch):
    from yfinder import previews, services, sources
    from scripts import build_catalog
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("requested")))
    monkeypatch.setattr(sources, "safe_url", lambda u: True)
    pick = {"ref": "x:1"}
    meta = {"url": "https://inrix.com/data", "access_class": "open"}
    assert previews._landing(session.Session("t"), pick, meta) is None
    assert services.public_url("https://azira.com/MapServer", resolve=False) is False
    assert build_catalog.check_urls([{"id": "lic:a", "url": "https://datarade.ai/x"}]) == {"lic:a": None}


def test_a_licensed_pick_is_verified_by_the_catalog_without_a_request(monkeypatch):
    from yfinder import agent, verify
    card = lic_item(1, access_class="paid", url="https://datarade.ai/data-products/x")
    monkeypatch.setattr(catalog, "_catalog", Catalog([card]))
    monkeypatch.setenv("YFINDER_LINKCHECK", "1")
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("requested")))
    monkeypatch.setattr(verify, "_link_dead", lambda url: (_ for _ in ()).throw(AssertionError("link check")))
    s = session.get(None)
    try:
        s.scope = {"bbox": [-94, 41, -93, 42]}
        blank = {"factors": [], "role": "core", "why": "", "limitations": "", "spatial_resolution_m": None, "time_start": None,
                 "time_end": None, "coverage": None, "data_type": "spatial", "title": "t"}
        res, _ev, _label = agent.h_recommend_data(s, {"picks": [dict(blank, ref="lic:v1")], "methods": [], "next_steps": []})
        assert res["picks"][0]["verified"] == "catalog"
        agent.wait_link_checks()
        ui = [p for p in s.picks if p["ref"] == "lic:v1"][0]
        assert ui["verified"] == "catalog" and ui["source"] == "Licensed" and "link_dead" not in ui
        assert ui["access_class"] == "paid"
    finally:
        session.reset(s.sid)


def test_picks_carry_the_links_for_the_data_tab(monkeypatch):
    from yfinder import agent
    card = lic_item(1, access_class="paid", pricing_url="https://v1.example.com/pricing", checked_on="2026-12-14")
    monkeypatch.setattr(catalog, "_catalog", Catalog([card]))
    s = session.get(None)
    try:
        s.scope = {"bbox": [-94, 41, -93, 42]}
        blank = {"factors": [], "role": "core", "why": "", "limitations": "", "spatial_resolution_m": None, "time_start": None,
                 "time_end": None, "coverage": None, "data_type": "spatial", "title": "t"}
        agent.h_recommend_data(s, {"picks": [dict(blank, ref="lic:v1")], "methods": [], "next_steps": []})
        p = s.picks[0]
        assert p["pricing_url"].endswith("/pricing") and p["checked_on"] == "2026-12-14"
    finally:
        session.reset(s.sid)


def test_front_end_shows_links_without_prices():
    js = (ROOT / "static" / "js" / "core.js").read_text(encoding="utf-8")
    app = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "licLinks" in js and "'Pricing'" in js and "'Terms'" in js and "'Sample'" in js and "checked " in js
    assert app.count("licLinks(") >= 2 and "Pricing: <" in app


def test_a_licensed_card_with_a_stray_word_match_stays_out_of_open_results():
    open_card = {"id": "x:open", "source": "HDX", "title": "Flood extent"}
    out = [(10.0, open_card, None), (9.0, lic_item(1), None), (5.0, lic_item(2), None)]
    assert [it["id"] for _, it, _ in licensed.cap_any(out)] == ["x:open", lic_item(1)["id"]]
    # with no open result at all there is nothing to compare with
    assert len(licensed.cap_any([(0.5, lic_item(1), None)])) == 1
