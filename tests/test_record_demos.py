"""The real recorder must use a session that can own downloaded public layers."""
import json

from scripts import record_demos
from yfinder import downloads, session


def test_recorder_defaults_to_current_model(monkeypatch, tmp_path):
    import sys
    from yfinder import models
    calls = []
    monkeypatch.setattr(models, 'current', lambda: 'gpt-99-terra')
    monkeypatch.setattr(record_demos, 'OUT', str(tmp_path))
    (tmp_path / 'docs').mkdir()
    monkeypatch.setattr(record_demos, 'ROOT', str(tmp_path))
    monkeypatch.setattr(record_demos, 'record', lambda case, model: (calls.append(model) or
                        (case['id'], 1, 0, {'passed': 0, 'total': 0})))
    monkeypatch.setattr(sys, 'argv', ['record_demos.py', '--only', 'catalog_kenya'])
    record_demos.main()
    assert calls == ['gpt-99-terra']


def test_recorder_inlines_public_layer_for_case_with_underscore(tmp_path, monkeypatch):
    monkeypatch.setattr(record_demos, 'OUT', str(tmp_path))
    monkeypatch.setattr(session, 'LAYER_DIR', tmp_path)

    def turn(s, message, model):
        # Public WFS and file adapters validate this before tracking their layers.
        downloads.session_dir(s.sid)
        fc = {'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [36, 0]}, 'properties': {}}
        ]}
        layer = session.save_layer(fc, 'Public clinic', 'HDX')
        s.layers.append(layer)
        yield {'type': 'layer', 'layer': layer}
        yield {'type': 'text', 'delta': 'Combine clinics with county boundaries.'}
        yield {'type': 'done', 'usage': {}, 'elapsed': 0}

    monkeypatch.setattr(record_demos.agent, 'run_turn', turn)
    case = dict(id='catalog_test', title='Clinic access', field='Health', who='Fictional researcher',
                shows=['A public clinic'], steps=[{'type': 'turn', 'message': 'Map the clinic'}], checks={})
    record_demos.record(case, 'gpt-6.1-terra')
    saved = json.loads((tmp_path / 'catalog_test.json').read_text(encoding='utf-8'))
    assert len(saved['layers']) == 1
    assert next(iter(saved['layers'].values()))['features'][0]['geometry']['coordinates'] == [36, 0]


def test_refine_recording_checks_its_choice_and_source_retention():
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / 'static/demos/refine_student.json'
    d = json.loads(path.read_text(encoding='utf-8'))
    first, turn, second = d['steps']
    assert first['type'] == second['type'] == 'refine'
    i = first['chosen']
    candidates = next(e for e in first['events'] if e['type'] == 'refine_candidates')
    checked = next(e for e in first['events'] if e['type'] == 'refine_check' and e['i'] == i)
    assert checked['readiness'] in ('ready', 'partial')
    assert turn['message'] == candidates['versions'][i]['question']
    assert turn['refine'] == dict(id=candidates['id'], i=i)
    refs = {n['best']['ref'] for n in checked['needs'] if n['found']}
    picks = next(e['picks'] for e in reversed(turn['events']) if e['type'] == 'recommendations')
    assert refs & {p['ref'] for p in picks}
    assert d['refine_validation']['retained']


def test_recorder_preserves_explicit_studies_step(tmp_path, monkeypatch):
    monkeypatch.setattr(record_demos, 'OUT', str(tmp_path))
    result = dict(question='Trees?', studies=[], groups=[], cost_usd=.012)
    def run(s):
        s.studies = [result]
        yield dict(type='studies', result=result)
    monkeypatch.setattr(record_demos.studies, 'run', run)
    case = dict(id='studies_test', title='Study test', field='Environment', who='Researcher',
                shows=[], checks={}, steps=[dict(type='studies')])
    record_demos.record(case, 'gpt-6.1-terra')
    saved = json.loads((tmp_path / 'studies_test.json').read_text(encoding='utf-8'))
    assert saved['steps'][0]['events'] == [dict(type='studies', result=result)]
    assert saved['final_state']['studies'] == [result]
