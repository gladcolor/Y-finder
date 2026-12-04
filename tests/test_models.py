"""The chat always uses the newest Terra model, found once a day; no network here (requests is faked)."""
import json

import pytest

from yfinder import config, models


def test_newest_picks_the_highest_terra_only():
    ids = ["gpt-5.6-terra", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.1-sol-healthcare", "gpt-6.1-terra-2026-10-01",
           "gpt-6-luna", "gpt-6.10-terra-mini", None, 7]
    assert models.newest(ids) == "gpt-6.1-terra"
    assert models.newest(ids + ["gpt-6.10-terra"]) == "gpt-6.10-terra"   # 6.10 is newer than 6.2, not older
    assert models.newest(ids + ["gpt-7-terra"]) == "gpt-7-terra"
    assert models.newest(["gpt-6.2-sol"]) is None


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(models, "STATE", tmp_path / "model.json")
    monkeypatch.setattr(models, "_cache", {"model": None, "checked": 0.0})
    monkeypatch.setattr(models, "openai_key", lambda: "test-key")
    calls = {"list": ["gpt-6.1-terra"], "works": True, "tried": []}
    monkeypatch.setattr(models, "_list", lambda key: calls["list"])

    def post(url, headers, timeout, json):  # the test call to the Responses API
        calls["tried"].append(json["model"])
        assert url.endswith("/responses") and json["tools"] and json["reasoning"]
        return type("R", (), {"status_code": 200 if calls["works"] else 400})()
    monkeypatch.setattr(models.requests, "post", post)
    return calls


def test_refresh_switches_only_after_a_test_call_works(fake):
    assert models.refresh(now=1) == "gpt-6.1-terra" and fake["tried"] == []      # same model: no test call
    fake["list"] = ["gpt-6.1-terra", "gpt-6.2-terra"]
    fake["works"] = False
    assert models.refresh(now=2) == "gpt-6.1-terra"                              # newer, but it failed: keep
    assert json.loads(models.STATE.read_text())["rejected"] == "gpt-6.2-terra"
    fake["works"] = True
    assert models.refresh(now=3) == "gpt-6.2-terra" and fake["tried"] == ["gpt-6.2-terra"] * 2
    models._cache.update(model=None)
    assert models._load()["model"] == "gpt-6.2-terra"                            # kept across restarts


def test_current_never_waits_for_the_lookup(fake, monkeypatch):
    monkeypatch.setattr(models, "PINNED", "")
    monkeypatch.setattr(models, "CHECK", True)
    started = []
    monkeypatch.setattr(models.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda self: started.append(1)})())
    assert models.current() == models.FALLBACK and started == [1]                 # first call: lookup in background
    assert models.current() == models.FALLBACK and started == [1]                 # not again within the day
    models.STATE.write_text(json.dumps({"model": "gpt-6.2-terra", "checked": 9e12}))
    models._cache.update(model=None)
    assert models.current() == "gpt-6.2-terra"
    models.STATE.write_text(json.dumps({"model": "../../etc", "checked": 9e12}))
    models._cache.update(model=None, checked=9e12)
    assert models.current() == models.FALLBACK                                    # a bad state file is ignored
    monkeypatch.setattr(models, "PINNED", "gpt-6-luna")
    assert models.current() == "gpt-6-luna"


def test_a_failed_lookup_keeps_the_model_and_retries_within_hours(fake, monkeypatch):
    def boom(key):
        raise OSError("offline")
    monkeypatch.setattr(models, "_list", boom)
    models._cache.update(model="gpt-6.1-terra", checked=0.0)
    models._busy = True
    models._refresh_in_background()
    assert models._cache["model"] == "gpt-6.1-terra" and not models._busy
    due = models._cache["checked"] + models.EVERY - __import__("time").time()   # seconds until the next lookup
    assert models.RETRY - 5 < due <= models.RETRY


def test_a_newer_terra_is_priced_like_the_known_one():
    assert config.price_for("gpt-6.2-terra") == config.PRICES["gpt-6.1-terra"]
    assert config.price_for("gpt-6.1-sol") == config.PRICES["gpt-6.1-sol"]
    assert config.price_for("someone-else") is None
