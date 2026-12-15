"""Recorded demo cases must replay cleanly: every turn finishes, no errors, layers are inlined,
the saved run passed its own checks, and the server can load the end state for live follow-ups."""
import json
from pathlib import Path

import pytest

from yfinder import session
from yfinder.app import create_app
from yfinder.personas import evaluate

ROOT = Path(__file__).resolve().parent.parent
DEMOS = sorted((ROOT / "static" / "demos").glob("*.json"))
DEMOS = [p for p in DEMOS if p.name != "index.json"]
CASES = {c["id"]: c for c in json.loads((ROOT / "yfinder" / "data" / "demo_cases.json").read_text(encoding="utf-8"))["cases"]}


@pytest.mark.skipif(not DEMOS, reason="no recorded demos yet (run scripts/record_demos.py)")
@pytest.mark.parametrize("path", DEMOS, ids=[p.stem for p in DEMOS])
def test_demo_replays_cleanly(path):
    d = json.loads(path.read_text(encoding="utf-8"))
    assert d["id"] in CASES, "demo not defined in demo_cases.json"
    turns = [s for s in d["steps"] if s["type"] == "turn"]
    assert turns and len(turns) == sum(s["type"] == "turn" for s in CASES[d["id"]]["steps"])
    for t in turns:
        types = [e["type"] for e in t["events"]]
        assert types[-1] == "done", "turn did not finish"
        assert "error" not in types, [e for e in t["events"] if e["type"] == "error"]
        assert "text" in types, "no answer text"
    for e in (ev for s in d["steps"] for ev in s.get("events", []) if ev["type"] == "layer"):
        if e["layer"]["kind"] == "geojson":
            assert e["layer"]["id"] in d["layers"], "vector layer not inlined"
        else:
            assert e["layer"]["tiles"][0].startswith("https://")
    assert d["eval"]["all"], {k: v for k, v in d["eval"]["checks"].items() if not v["pass"]}
    assert d["final_state"]["graph"] and d["final_state"]["scope"]
    assert path.stat().st_size < 4_000_000, "demo file too large for quick loading"


@pytest.mark.skipif(not DEMOS, reason="no recorded demos yet")
def test_demo_checks_match_case_definitions():
    for path in DEMOS:
        d = json.loads(path.read_text(encoding="utf-8"))
        assert set(d["eval"]["checks"]) - {"no_errors"} == set(CASES[d["id"]]["checks"]), d["id"]


@pytest.mark.skipif(not DEMOS, reason="no recorded demos yet")
def test_demo_load_endpoint(tmp_path):
    session.LAYER_DIR = tmp_path
    c = create_app().test_client()
    d = json.loads(DEMOS[0].read_text(encoding="utf-8"))
    r = c.post(f"/api/demo/{d['id']}/load")
    assert r.status_code == 200
    s = session.peek(r.json["sid"])
    assert s.graph and s.picks and s.prev_response_id
    for old, new in r.json["layers"].items():
        assert c.get("/" + new["url"]).status_code == 200
    assert c.post("/api/demo/../../x/load").status_code == 404
    assert c.post("/api/demo/nope/load").status_code == 404


def test_every_demo_check_is_a_known_check():
    from tests.test_persona_eval import CASES as CHECK_CASES
    known = {c[0] for c in CHECK_CASES}
    for cid, case in CASES.items():
        assert case.get("checks"), f"{cid} has no checks"
        assert set(case["checks"]) <= known, (cid, set(case["checks"]) - known)
        evaluate({"graph": None, "scope": None, "picks": [], "methods": [], "tools": [], "errors": [], "text": "",
                  "choices": [], "elapsed": 0}, case["checks"])  # must not raise


@pytest.mark.parametrize("path", [p for p in DEMOS if CASES[p.stem].get('group') == 'catalogs'],
                         ids=lambda p: p.stem)
def test_public_catalog_demo_has_harvested_data_on_the_map(path):
    d = json.loads(path.read_text(encoding='utf-8'))
    prefixes = ('hub:', 'agol:', 'ogm:', 'hdx:', 'cmr:', 'gibs:', 'stac:', 'aws:')
    picks = [p for p in d['final_state']['picks'] if p['ref'].startswith(prefixes)]
    assert len({p['ref'] for p in picks}) >= 2, 'needs two distinct harvested datasets'
    layers = [e['layer'] for s in d['steps'] for e in s.get('events', []) if e['type'] == 'layer']
    matched = [l for l in layers if any(l['title'].startswith(p['title']) for p in picks)]
    assert matched, 'a scope outline alone is not a harvested data preview'
    assert any(l['kind'] == 'raster' or d['layers'][l['id']]['features'] for l in matched)
    # A layer left in final_state after a tracking error would otherwise disappear on replay.
    for layer in d['final_state']['layers']:
        if layer['kind'] == 'geojson':
            assert layer['id'] in d['layers'], 'final vector layer missing from the replay'


def test_old_time_wording_is_replaced_only_when_the_label_stays():
    from collections import Counter
    from scripts import refit_demos
    def pick(t0, t1):
        return {"t0": t0, "t1": t1, "fit": {"extent": {"label": "good", "reason": "Covers your study area"}, "overall": "partial",
                "time": {"label": "partial", "reason": "Covers 2022 of your 2022 window"}, "resolution": {"label": "good", "reason": "ok"}}}
    scope = {"time_start": "2022-06-01", "time_end": "2022-08-31"}
    p, n = pick("2022-07-25", "2022-11-30"), Counter()
    refit_demos.refit(p["fit"], scope, p, n)
    assert p["fit"]["time"] == {"label": "partial", "reason": "Covers 25 July to 31 August 2022 of your June to August 2022 window"}
    assert n["dates spelled out"] == 1
    q = pick("2022-01-01", "2022-12-31")   # now a full fit: a recorded label is never changed here
    refit_demos.refit(q["fit"], scope, q, Counter())
    assert q["fit"]["time"] == {"label": "partial", "reason": "Covers 2022 of your 2022 window"}


def test_no_recording_says_it_covers_its_own_window_in_part():
    import re
    for f in (Path(__file__).resolve().parent.parent / "static" / "demos").glob("*.json"):
        assert not re.search(r'Covers ([^"]+?) of your \1 window', f.read_text(encoding="utf-8")), f.name
