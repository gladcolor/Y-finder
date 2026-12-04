"""Google basemaps: off without a key; one session per map type, reused until shortly before it expires."""
import time

import pytest

from yfinder import google_tiles as g


class Resp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    g._sessions.clear()
    monkeypatch.delenv("GOOGLE_MAPS_KEY", raising=False)


def test_off_without_a_key():
    assert not g.enabled()
    with pytest.raises(ValueError):
        g.tiles("roadmap")


def test_one_session_per_type_reused_and_renewed(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_KEY", "test-key")
    calls = []

    def post(url, params=None, json=None, timeout=None):
        calls.append(json)
        return Resp(200, {"session": f"s{len(calls)}", "expiry": str(int(time.time()) + 13 * 86400), "tileWidth": 256})
    monkeypatch.setattr(g.requests, "post", post)
    t = g.tiles("satellite")
    assert calls[0]["mapType"] == "satellite" and calls[0]["layerTypes"] == ["layerRoadmap"]  # labels on the imagery
    assert t["tiles"][0].startswith("https://tile.googleapis.com/v1/2dtiles/{z}/{x}/{y}?session=s1&key=test-key")
    assert "viewport?session=s1" in t["viewport"]
    g.tiles("satellite")
    assert len(calls) == 1  # reused
    g._sessions["satellite"]["expiry"] = int(time.time()) + 600  # under an hour left
    assert g.tiles("satellite")["tiles"][0].count("session=s2") == 1
    with pytest.raises(ValueError):
        g.tiles("streetview")


def test_a_refused_session_is_an_error_not_a_broken_map(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_KEY", "test-key")
    monkeypatch.setattr(g.requests, "post", lambda *a, **k: Resp(403, {}))
    with pytest.raises(ValueError):
        g.tiles("roadmap")
