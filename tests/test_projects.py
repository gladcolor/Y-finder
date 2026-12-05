"""Portable project and share boundaries. All operations are local."""
import gzip
import json
import os
import time

import pytest

from yfinder import app as app_module, session


def project():
    return dict(format='yfinder-project', version=1, saved_at='2026-12-04', app_version='test', conversation={
        'id': 'old', 'title': 'Trees', 'sid': 'secret-session', 'rid': 'resp_secret', 'model': 'evil',
        'turns': [{'q': 'Trees?', 'ev': [
            {'type': 'session', 'sid': 'hidden'},
            {'type': 'layer', 'layer': {'id': 'x', 'title': 'Upload', 'kind': 'geojson', 'source': 'upload',
                                        'url': 'https://evil.example/file', 'data': {'features': [1]},
                                        'tiles': ['https://evil.example/tile'], 'cog_key': 'secret'}},
            {'type': 'graph', 'graph': {'question': 'Trees?', 'nodes': [{'id': 'x'}], 'edges': [], 'outcome': 'x'}},
            {'type': 'scope', 'scope': {'bbox': [-73, 41, -72, 42], 'time_start': '2015', 'time_end': '2024'}},
            {'type': 'recommendations', 'picks': [{'ref': 'pc:landsat-c2-l2', 'title': 'Landsat', 'role': 'core'}]},
            {'type': 'done', 'response_id': 'resp_hidden', 'usage': {'input': 12}}]}], 'studies': []})


@pytest.fixture
def shares(tmp_path, monkeypatch):
    from yfinder import shares
    monkeypatch.setattr(shares, 'SHARE_DIR', tmp_path / 'shares')
    monkeypatch.setattr(app_module, 'ACCESS_CODE', '')
    shares._rate.clear()
    shares._day.clear()
    return app_module.create_app().test_client(), shares


def test_share_roundtrip_and_tokens(shares):
    client, store = shares
    made = client.post('/api/share', json=project())
    assert made.status_code == 201
    j = made.json
    assert len(j['id']) >= 22 and j['url'].endswith('?p=' + j['id'])
    path = store.SHARE_DIR / (j['id'] + '.json.gz')
    raw = gzip.decompress(path.read_bytes()).decode()
    assert j['delete_token'] not in raw
    for secret in ('secret-session', 'resp_secret', 'resp_hidden', 'evil.example', 'cog_key', 'features'):
        assert secret not in raw
    assert client.get('/api/share/' + j['id']).json['conversation']['title'] == 'Trees'
    changed = project()
    changed['conversation']['title'] = 'Changed'
    for method in ('put', 'delete'):
        assert getattr(client, method)('/api/share/' + j['id'], json=changed,
                                       headers={'X-Delete-Token': 'wrong'}).status_code == 403
    assert client.put('/api/share/' + j['id'], json=changed,
                      headers={'X-Delete-Token': j['delete_token']}).status_code == 200
    assert client.get('/api/share/' + j['id']).json['conversation']['title'] == 'Changed'
    assert client.delete('/api/share/' + j['id'], headers={'X-Delete-Token': j['delete_token']}).status_code == 200
    assert client.get('/api/share/' + j['id']).status_code == 404


def test_share_validation_limits_and_expiry(shares, monkeypatch):
    client, store = shares
    for bad in ({}, [], {**project(), 'version': 2}, {**project(), 'conversation': {'turns': 'bad'}}):
        assert client.post('/api/share', json=bad).status_code == 400
    for ident in ('unknown', '..', '../private', '%2e%2e%2fprivate', 'a' * 24):
        assert client.get('/api/share/' + ident).status_code == 404
    assert client.post('/api/share', data='x' * (1024 * 1024 + 1), content_type='application/json').status_code == 413
    monkeypatch.setattr(store, 'MAX_STORED', 10)
    assert client.post('/api/share', json=project()).status_code == 413
    monkeypatch.setattr(store, 'MAX_STORED', 300 * 1024)
    j = client.post('/api/share', json=project()).json
    path = store.SHARE_DIR / (j['id'] + '.json.gz')
    os.utime(path, (time.time() - 91 * 86400,) * 2)
    assert client.get('/api/share/' + j['id']).status_code == 404
    from yfinder import janitor
    janitor.sweep()
    assert not path.exists()
    monkeypatch.setattr(store, 'SHARE_MAX_BYTES', 1)
    assert client.post('/api/share', json=project()).status_code == 507


def test_share_rate_and_access(shares, monkeypatch):
    client, store = shares
    monkeypatch.setattr(app_module, 'ACCESS_CODE', 'test-code')
    assert client.post('/api/share', json=project()).status_code == 401
    monkeypatch.setattr(app_module, 'ACCESS_CODE', '')
    monkeypatch.setattr(store, 'SHARE_RATE_PER_HOUR', 2)
    assert client.post('/api/share', json=project()).status_code == 201
    assert client.post('/api/share', json=project()).status_code == 201
    assert client.post('/api/share', json=project()).status_code == 429
    monkeypatch.setattr(store, 'SHARE_DAILY_CAP', 2)
    assert client.post('/api/share', json=project(), headers={'X-Real-IP': 'other'}).status_code == 429


def test_notebook_scope_and_handbook(shares, monkeypatch):
    from yfinder import handbooks
    client, _ = shares
    monkeypatch.setattr(handbooks, 'get', lambda ref: {'markdown': '## Python example\n```python\nbbox = [0, 0, 1, 1]\nyears = [2000, 2001]\nprint(bbox, years)\n```'})
    r = client.post('/api/project/notebook', json=project())
    assert r.status_code == 200
    nb = r.json
    assert nb['nbformat'] == 4 and len(nb['cells']) == 4
    code = ''.join(nb['cells'][-1]['source'])
    assert 'bbox = [-73, 41, -72, 42]' in code and 'years = [2015, 2024]' in code
    assert 'secret-session' not in json.dumps(nb)
    try:
        import nbformat
    except ImportError:
        return
    nbformat.validate(nb)


def test_project_drops_preview_samples_but_keeps_findings():
    from yfinder import projects
    p = project()
    p['conversation']['explore'] = {'findings': [{'headline': 'Heat', 'detail': 'Summary', 'numbers': {'n': 12},
        'chart': {'type': 'scatter', 'points': [[1, 2], [3, 4]]},
        'focus': {'add': [{'url': 'https://evil.example/data', 'data': {'features': [1]}}], 'points': [[1, 2]]}}]}
    finding = projects.validate(p)['conversation']['explore']['findings'][0]
    assert finding['numbers']['n'] == 12 and finding['detail'] == 'Summary'
    assert 'chart' not in finding and 'focus' not in finding


def test_notebook_fallback_comments_every_line(shares, monkeypatch):
    from yfinder import handbooks
    client, _ = shares
    monkeypatch.setattr(handbooks, 'get', lambda ref: None)
    p = project()
    picks = p['conversation']['turns'][0]['ev'][4]['picks']
    picks[0]['access'] = 'Register\nprint("untrusted")'
    code = ''.join(client.post('/api/project/notebook', json=p).json['cells'][-1]['source'])
    assert all(line.startswith('#') for line in code.splitlines())


def test_redraw_limits_previews_to_requested_core_picks(shares, monkeypatch):
    client, _ = shares
    from yfinder import previews
    s = session.get(None)
    s.picks = [{'ref': 'core', 'role': 'core'}, {'ref': 'support', 'role': 'supporting'}]
    calls = []
    monkeypatch.setattr(previews, 'start', lambda s, refs=None: calls.append(refs))
    assert client.post(f'/api/session/{s.sid}/previews', json={'refs': ['core']}).status_code == 200
    assert calls == [['core']]
    client.post(f'/api/session/{s.sid}/previews', json={'refs': []})
    assert calls == [['core']]


def test_share_links_support_subpath_deployments(shares, monkeypatch):
    client, _ = shares
    monkeypatch.setattr(app_module, 'PUBLIC_BASE', '')
    j = client.post('/api/share', json=project()).json
    assert j['url'] == '?p=' + j['id']  # Browser resolves against its own public page address.
    monkeypatch.setattr(app_module, 'PUBLIC_BASE', 'https://example.org/y-finder/')
    j = client.post('/api/share', json=project()).json
    assert j['url'] == 'https://example.org/y-finder/?p=' + j['id']


def test_notebook_removes_literal_credentials(shares, monkeypatch):
    from yfinder import handbooks
    client, _ = shares
    monkeypatch.setattr(handbooks, 'get', lambda ref: {'markdown': '```python\nAPI_KEY = "private-value"\nurl = "https://example.org?token=private-query"\n```'})
    raw = client.post('/api/project/notebook', json=project()).get_data(as_text=True)
    assert 'private-value' not in raw and 'private-query' not in raw


@pytest.mark.parametrize('event', [
    {'type': 'graph', 'graph': {'nodes': [None], 'edges': []}},
    {'type': 'recommendations', 'picks': [None]},
    {'type': 'scope', 'scope': 'bad'},
])
def test_malformed_replay_events_are_rejected(shares, event):
    client, _ = shares
    p = project()
    p['conversation']['turns'][0]['ev'].append(event)
    assert client.post('/api/share', json=p).status_code == 400
