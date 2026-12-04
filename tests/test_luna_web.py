"""Luna routing, provenance, page safety and billing; all external calls are faked."""
import json
from types import SimpleNamespace as Obj

import pytest

from yfinder import agent, config, models, session, sources, websearch


def response(rows, urls):
    return Obj(output_text=json.dumps({"results": rows}), usage=Obj(input_tokens=1000, output_tokens=200,
        input_tokens_details=Obj(cached_tokens=100)), output=[Obj(type="web_search_call", action=Obj(
            sources=[Obj(url=u) for u in urls]))])


@pytest.fixture
def luna(monkeypatch):
    monkeypatch.setenv("YFINDER_WEB_SEARCH", "luna")
    monkeypatch.setattr(sources, "_public_host", lambda h: h == "data.example")
    sent = []
    replies = []
    def create(**kw):
        sent.append(kw)
        return replies.pop(0)
    monkeypatch.setattr(websearch, "client", lambda: Obj(responses=Obj(create=create)), raising=False)
    return sent, replies


def test_luna_keeps_only_sourced_public_clean_unique_urls(luna):
    sent, replies = luna
    urls = ["https://data.example/a?utm_source=x", "https://127.0.0.1/secret", "file:///etc/passwd"]
    replies.append(response([{"title": "Data", "url": u, "summary": "word " * 90} for u in
        urls + ["https://data.example/invented", urls[0]]], urls))
    rows = websearch.search("trees", 3)
    assert [r["url"] for r in rows] == ["https://data.example/a"]
    assert len(rows[0]["summary"].split()) == 60
    assert sent[0]["model"] == "gpt-6-luna"
    assert sent[0]["include"] == ["web_search_call.action.sources"]


def test_luna_accepts_url_citations_and_enforces_count(luna):
    _, replies = luna
    r = response([{"url": "http://data.example/a"}, {"url": "https://data.example/b"}], [])
    r.output = [Obj(type="message", content=[Obj(annotations=[Obj(type="url_citation", url="http://data.example/a"),
        Obj(type="url_citation", url="https://data.example/b")])])]
    replies.append(r)
    assert [x["url"] for x in websearch.search("x", 1)] == ["http://data.example/a"]


def test_read_page_refuses_private_hosts_and_redirects(luna, monkeypatch):
    opened = []
    def get(url, **kw):
        opened.append(url)
        return Obj(status_code=302, headers={"Location": "http://127.0.0.1/secret"}, close=lambda: None)
    monkeypatch.setattr(websearch, "_page_get", get, raising=False)
    with pytest.raises(websearch.WebError, match="public"):
        websearch.fetch("http://127.0.0.1/secret")
    assert opened == []
    with pytest.raises(websearch.WebError, match="public"):
        websearch.fetch("https://data.example/start")
    assert opened == ["https://data.example/start"]


def test_read_page_extracts_text_caps_size_and_closes(luna, monkeypatch):
    closed = []
    raw = b"<html><title>Trees</title><script>secret()</script><p>" + b"tree " * 2000 + b"</p></html>"
    monkeypatch.setattr(websearch, "_page_get", lambda *a, **kw: Obj(status_code=200,
        headers={"Content-Type": "text/html"}, encoding="utf-8", iter_content=lambda n: [raw],
        close=lambda: closed.append(True)), raising=False)
    page = websearch.fetch("http://data.example/a#section")
    assert page["title"] == "Trees" and "secret" not in page["content"]
    assert page["truncated"] and len(page["content"]) == 8000 and closed == [True]
    assert page["url"] == "http://data.example/a"


def test_model_families_and_pins_are_independent(monkeypatch):
    monkeypatch.setattr(models, "CHECK", False)
    monkeypatch.setattr(models, "PINNED", "")
    monkeypatch.delenv("YFINDER_SEARCH_MODEL", raising=False)
    assert models.current("luna") == "gpt-6-luna"
    assert models.current() == "gpt-6.1-terra"
    monkeypatch.setenv("YFINDER_SEARCH_MODEL", "gpt-7-luna")
    monkeypatch.setattr(models, "PINNED", "gpt-7-terra")
    assert models.current("luna") == "gpt-7-luna" and models.current() == "gpt-7-terra"


def test_luna_refresh_tests_before_switching_and_has_own_state(monkeypatch, tmp_path):
    monkeypatch.setattr(models, "STATE", tmp_path / "model.json")
    monkeypatch.setattr(models, "_luna_cache", {"model": None, "checked": 0.0}, raising=False)
    monkeypatch.setattr(models, "openai_key", lambda: "fake")
    monkeypatch.setattr(models, "_list", lambda key: ["gpt-6.2-terra", "gpt-6.1-luna", "gpt-6.1-luna-mini"])
    monkeypatch.setattr(models, "_works", lambda model, key: False)
    assert models.refresh(now=1, family="luna") == "gpt-6-luna"
    monkeypatch.setattr(models, "_works", lambda model, key: True)
    assert models.refresh(now=2, family="luna") == "gpt-6.1-luna"
    assert json.loads((tmp_path / "model_luna.json").read_text())["model"] == "gpt-6.1-luna"
    assert not models.STATE.exists()


def test_luna_daily_lookup_is_independent_of_busy_terra(monkeypatch, tmp_path):
    monkeypatch.setattr(models, "STATE", tmp_path / "model.json")
    monkeypatch.setattr(models, "CHECK", True)
    monkeypatch.delenv("YFINDER_SEARCH_MODEL", raising=False)
    monkeypatch.setattr(models, "_busy", True)
    monkeypatch.setattr(models, "_luna_busy", False)
    monkeypatch.setattr(models, "_luna_cache", {"model": None, "checked": 0.0})
    started = []
    monkeypatch.setattr(models.threading, "Thread", lambda **kw: Obj(start=lambda: started.append(kw["target"])))
    assert models.current("luna") == "gpt-6-luna"
    assert len(started) == 1
    assert models.current("luna") == "gpt-6-luna" and len(started) == 1
    (tmp_path / "model_luna.json").write_text(json.dumps({"model": "gpt-6.1-luna", "checked": 9e12}))
    models._luna_cache.update(model=None)
    assert models.current("luna") == "gpt-6.1-luna"


def test_turn_cost_includes_side_cost():
    assert config.turn_cost({"input": 1000, "output": 200, "side_cost_usd": .010191},
                            "gpt-6.1-terra") == .0122


@pytest.mark.parametrize("provider", ["luna", "openai"])
def test_turn_routes_search_and_bills_actual_model(luna, monkeypatch, provider):
    sent, replies = luna
    monkeypatch.setenv("YFINDER_WEB_SEARCH", provider)
    replies.append(response([{"title": "Trees", "url": "https://data.example/a"}], ["https://data.example/a"]))
    n = []
    def create(**kw):
        n.append(kw)
        if len(n) == 1:
            item = Obj(type="function_call", name="web_search", call_id="c1", arguments='{"query":"trees","count":3}') if provider == "luna" else Obj(
                type="web_search_call", id="w1", action=Obj(query="trees", sources=[Obj(url="https://data.example/a")]))
            return iter([Obj(type="response.output_item.done", item=item), Obj(type="response.completed", response=Obj(id="r1", usage=None))])
        return iter([Obj(type="response.completed", response=Obj(id="r2", usage=None))])
    monkeypatch.setattr(agent, "client", lambda: Obj(responses=Obj(create=create)))
    s = session.get(None)
    try:
        events = list(agent.run_turn(s, "Find trees", model="gpt-6.1-terra"))
        assert "https://data.example/a" in s.citations
        done = events[-1]
        assert done["type"] == "done"
        assert done["cost_usd"] == (.0102 if provider == "luna" else .01)
        if provider == "luna":
            assert n[0]["tools"][-2:]==websearch.FUNCTION_TOOLS and len(sent) == 1
            assert done["usage"]["search_usage"][0]["model"] == "gpt-6-luna"
        else:
            assert n[0]["tools"][-1] == {"type": "web_search"} and not sent
    finally:
        session.reset(s.sid)


def test_bad_search_json_is_still_billed_and_usage_is_scoped(luna):
    _, replies = luna
    r = response([], [])
    r.output_text = "unreadable"
    replies.append(r)
    with websearch.capture_usage() as outer:
        with websearch.capture_usage() as inner:
            with pytest.raises(websearch.WebError, match="unreadable"):
                websearch.search("trees")
        assert outer == []
    assert len(inner) == 1 and inner[0]["cost_usd"] == pytest.approx(.010191)
    assert inner[0]["cached"] == 100


def test_luna_handbook_searches_with_luna_and_writes_with_terra(luna):
    _, replies = luna
    replies.append(response([{"title": "Trees", "url": "https://data.example/a"}], ["https://data.example/a"]))
    sent = []
    def create(**kw):
        sent.append(kw)
        if len(sent) == 1:
            return Obj(id="r1", output_text="", output=[Obj(type="function_call", name="web_search", call_id="c1",
                arguments='{"query":"trees","count":3}')])
        assert "https://data.example/a" in kw["input"][0]["output"]
        return Obj(id="r2", output=[], output_text="The handbook")
    result = websearch.respond(Obj(responses=Obj(create=create)), "gpt-6.1-terra", "Write the handbook")
    assert result == "The handbook"
    assert all(k["model"] == "gpt-6.1-terra" and k["tools"] == websearch.FUNCTION_TOOLS for k in sent)


def test_read_page_enforces_size_limit_before_and_during_download(luna, monkeypatch):
    closed = []
    r = Obj(status_code=200, headers={"Content-Type": "text/html", "Content-Length": "99999999"},
            encoding="utf-8", close=lambda: closed.append(True))
    monkeypatch.setattr(websearch, "_page_get", lambda *a, **kw: r, raising=False)
    with pytest.raises(websearch.WebError, match="too large"):
        websearch.fetch("https://data.example/a")
    r.headers.pop("Content-Length")
    r.iter_content = lambda n: [b"x" * (2 * 1024 * 1024 + 1)]
    with pytest.raises(websearch.WebError, match="too large"):
        websearch.fetch("https://data.example/a")
    assert closed == [True, True]


def test_page_network_failure_is_actionable(luna, monkeypatch):
    def get(*a, **kw):
        raise websearch.requests.Timeout()
    monkeypatch.setattr(websearch, "_page_get", get, raising=False)
    with pytest.raises(websearch.WebError, match="try another source"):
        websearch.fetch("https://data.example/a")


def test_page_connection_pins_public_address_and_preserves_tls_hostname(luna, monkeypatch):
    import urllib3
    seen = {}
    monkeypatch.setattr(sources.socket, "getaddrinfo", lambda *a, **kw: [(2, 1, 6, "", ("93.184.216.34", 443))])
    raw = Obj(status=200, headers={"Content-Type": "text/plain"},
              stream=lambda n, decode_content: [b"A public page " * 20], close=lambda: None)
    class Pool:
        def __init__(self, host, **kw):
            seen.update(host=host, **kw)
        def urlopen(self, method, target, **kw):
            seen.update(method=method, target=target, request=kw)
            return raw
        def close(self):
            seen["closed"] = True
    monkeypatch.setattr(urllib3, "HTTPSConnectionPool", Pool)
    page = websearch.fetch("https://data.example/a?q=b")
    assert page["content"].startswith("A public page")
    assert seen["host"] == "93.184.216.34"
    assert seen["server_hostname"] == seen["assert_hostname"] == "data.example"
    assert seen["request"]["headers"]["Host"] == "data.example"
    assert seen["request"]["redirect"] is False and seen["closed"]
    assert seen["target"] == "/a?q=b"


def test_page_connection_rejects_dns_rebinding_after_public_check(luna, monkeypatch):
    monkeypatch.setattr(sources.socket, "getaddrinfo", lambda *a, **kw: [(2, 1, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(websearch.WebError, match="public"):
        websearch.fetch("https://data.example/a")


def test_page_connection_tries_another_validated_address(luna, monkeypatch):
    import urllib3
    monkeypatch.setattr(sources.socket, "getaddrinfo", lambda *a, **kw: [
        (2, 1, 6, "", (ip, 443)) for ip in ("93.184.216.34", "1.1.1.1")])
    opened, closed = [], []
    class Pool:
        def __init__(self, host, **kw):
            self.host = host
            opened.append(host)
        def urlopen(self, *a, **kw):
            if self.host == "93.184.216.34":
                raise urllib3.exceptions.ConnectTimeoutError("unreachable")
            return Obj(status=200, headers={"Content-Type": "text/plain"},
                stream=lambda *a, **kw: [b"The second validated public address works."], close=lambda: None)
        def close(self):
            closed.append(self.host)
    monkeypatch.setattr(urllib3, "HTTPSConnectionPool", Pool)
    assert "second validated" in websearch.fetch("https://data.example/a")["content"]
    assert opened == closed == ["93.184.216.34", "1.1.1.1"]
