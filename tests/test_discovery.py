"""Saved metadata fixtures; no data downloads, model calls or external DNS."""
import datetime as dt
import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from yfinder import harvest as h

FIXTURES = Path(__file__).parent / 'fixtures' / 'discovery'


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    from tests.test_harvest import offline_dns
    # Use the same deterministic public/private DNS rules as the existing harvest tests.
    offline_dns.__wrapped__(monkeypatch)


def fixture(name):
    p = FIXTURES / name
    return json.loads(p.read_text(encoding='utf-8')) if p.suffix == '.json' else p.read_bytes()


@pytest.mark.parametrize('family', ['socrata', 'ckan', 'csw', 'records'])
def test_connector_normalizes_only_geospatial(family):
    from yfinder import portal_sources as ps
    r = fixture(family + ('.xml' if family == 'csw' else '.json'))
    if family == 'csw':
        r = ps.parse_csw(r)[0][0]
    c = h.normalize(family, r, root='https://data.example.org', portal_title='Agency')
    assert c and c['id'].startswith(family + ':data.example.org/')
    assert c['title'] and c['url'].startswith('https://')
    assert c['bbox'] == [-73, 41, -72, 42]
    assert c['services'] and c['license'] and c['updated']
    assert h.normalize(family, {}, root='https://data.example.org') is None
    assert h.normalize(family, r, root='https://127.0.0.1') is None


def test_registry_fixtures():
    from yfinder import portal_discovery as pd
    expected = {'socrata_domains': 'socrata', 'ckan_insights': 'ckan', 'datashades': 'ckan', 'qgis': 'csw', 'ogc': 'records'}
    for name, family in expected.items():
        ext = '.xml' if name == 'qgis' else '.md' if name == 'ogc' else '.json'
        rows = pd.registry_entries(name, fixture(name + ext))
        assert rows and any(p['family'] == family for p in rows)
        assert all(p['url'] and p['id'] for p in rows)


def test_scoring_requires_evidence_and_safe_host():
    from yfinder.portal_discovery import score
    now = dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc).timestamp()
    c = dict(title='Flood', bbox=[-73, 41, -72, 42], license='CC-BY-4.0', updated='2026-11-01',
             services=[dict(kind='file', url='https://example.org/x.geojson', format='geojson')])
    assert score('https://example.org', [c] * 3, 5, now)['status'] == 'approved'
    assert score('https://127.0.0.1', [c] * 5, 5, now)['status'] == 'rejected'
    assert score('https://example.org', [c] * 2, 2, now)['status'] == 'candidate'
    assert score('https://example.org', [dict(c, license='', updated='1990-01-01')] * 5, 5, now)['status'] == 'rejected'
    assert score('https://example.org', [c] * 3, 6, now)['status'] == 'rejected'


def test_found_privacy_dedup_cap_and_threads(tmp_path, monkeypatch):
    from yfinder import found
    monkeypatch.setattr(found, 'MAX_CARDS', 5)
    meta = dict(title='Flood', provider='Agency', url='https://example.org/flood', bbox=[-73, 41, -72, 42],
                question='PRIVATE QUESTION', why='PRIVATE REASON', user='PRIVATE USER', t0=2020,
                services=[dict(kind='file', url='https://example.org/flood.geojson', format='geojson')])
    assert not found.remember(meta, checked=False, directory=tmp_path)
    assert not found.remember(dict(meta, url='https://127.0.0.1'), checked=True, directory=tmp_path)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda _: found.remember(meta, checked=True, directory=tmp_path), range(20)))
    p = tmp_path / 'found.jsonl'
    rows = p.read_text(encoding='utf-8').splitlines()
    assert len(rows) == 1
    c = json.loads(rows[0])
    assert c['title'] == 'Flood' and c['bbox'] == meta['bbox'] and c['t0'] == 2020
    assert c['services'] and 'PRIVATE' not in rows[0] and 'question' not in c
    for i in range(9):
        found.remember(dict(meta, url=f'https://example.org/{i}'), checked=True, directory=tmp_path)
    assert len(p.read_text(encoding='utf-8').splitlines()) == 5


def test_news_counts_expiry_and_endpoint(tmp_path, monkeypatch):
    from yfinder import catalog_news as news
    from yfinder.app import create_app
    monkeypatch.setattr(news, 'DIRECTORY', tmp_path)
    p = tmp_path / 'ckan.jsonl'
    p.write_text(json.dumps(dict(id='ckan:1')) + '\n', encoding='utf-8')
    result = news.record_run(tmp_path, now=1000000)
    assert result['week']['cards']['ckan'] == {'new': 1, 'removed': 0}
    assert news.record_run(tmp_path, now=1000010)['week']['new_cards'] == 1
    p.write_text('', encoding='utf-8')
    result = news.record_run(tmp_path, now=1000020)
    assert result['day']['cards']['ckan']['removed'] == 1
    monkeypatch.setattr(news.time, 'time', lambda: 1000020)
    assert create_app().test_client().get('/api/catalog/news').json['week']['new_cards'] == 1
    assert news.read_news(tmp_path, now=1000000 + 8 * 86400)['week']['new_cards'] == 0


def test_new_daily_plan():
    spec = importlib.util.spec_from_file_location('harvest_cli', Path(__file__).parents[1] / 'scripts/harvest.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    for day in range(1, 8):
        groups = [g for g, *_ in cli.daily_plan(dt.date(2027, 1, day))]
        assert any('found' in g for g in groups)
    assert any('discovery' in g for g, *_ in cli.daily_plan(dt.date(2027, 1, 2)))
    assert any(set(('socrata', 'ckan', 'csw', 'records')) <= set(g) for g, *_ in cli.daily_plan(dt.date(2027, 1, 3)))


@pytest.mark.parametrize('family', ['socrata', 'ckan', 'csw', 'records'])
def test_saved_connector_pages_and_request_bounds(family):
    from yfinder import portal_sources as ps
    calls = []
    row = fixture(family + ('.xml' if family == 'csw' else '.json'))
    def get(url, params=None, **kw):
        calls.append((url, params, kw))
        if family == 'socrata':
            return dict(results=[row], resultSetSize=2), {}
        if family == 'ckan':
            return dict(success=True, result=dict(results=[row], count=2)), {}
        if family == 'csw':
            return row.replace(b'nextRecord="0"', b'nextRecord="2"').replace(b'numberOfRecordsMatched="1"', b'numberOfRecordsMatched="2"'), {}
        return dict(type='FeatureCollection', features=[row], links=[dict(rel='next', href='?offset=1')]), {}
    job = type('Job', (), {'get': staticmethod(get)})()
    root = 'https://data.example.org' + ('/collections/metadata' if family == 'records' else '')
    rows, nxt = ps.page(job, dict(family=family, url=root), size=10)
    assert len(rows) == 1 and nxt
    assert calls[0][1].get('limit', calls[0][1].get('rows', calls[0][1].get('maxRecords'))) == 10
    if family == 'records':
        with pytest.raises(ValueError, match='escaped'):
            ps.page(job, dict(family=family, url=root), 'https://127.0.0.1/items')


def test_portal_failures_caps_and_cycles_keep_old_cards(tmp_path, monkeypatch):
    from yfinder import portal_sources as ps, portal_discovery as pd
    from yfinder.harvest_sources import Harvester
    p = pd.portal('ckan', 'https://data.example.org')
    p['status'] = 'approved'
    pd.atomic_json(tmp_path / 'portals.json', dict(portals={p['id']: p}))
    old = dict(id='ckan:old', title='Old metadata', url='https://data.example.org/old')
    path = tmp_path / 'ckan.jsonl'
    path.write_text(json.dumps(old) + '\n', encoding='utf-8')
    monkeypatch.setattr(ps, 'PER_PORTAL', 1)
    monkeypatch.setattr(ps, 'page', lambda *a, **k: ([fixture('ckan.json')], 1))
    job = Harvester('ckan', tmp_path, seconds=10)
    job.run()
    assert not job.state['complete'] and job.counts['portals_incomplete'] == 1
    assert 'ckan:old' in {json.loads(line)['id'] for line in path.read_text(encoding='utf-8').splitlines()}
    assert len(path.read_text(encoding='utf-8').splitlines()) == 2
    monkeypatch.setattr(ps, 'PER_PORTAL', 100)
    job = Harvester('ckan', tmp_path, seconds=10)
    job.run()
    assert any('cycle' in n.lower() for n in job.notes)


def test_discovery_registries_probe_persistence_and_retries(tmp_path, monkeypatch):
    from yfinder import portal_sources as ps, portal_discovery as pd
    from yfinder.harvest_sources import Harvester
    monkeypatch.setattr(pd, 'REGISTRIES', tuple((name, 'https://example.org/' + name, name in ('qgis', 'ogc'))
                                              for name in ('socrata_domains', 'ckan_insights', 'datashades', 'qgis', 'ogc')))
    def get(url, **kw):
        name = url.rsplit('/', 1)[-1]
        ext = '.xml' if name == 'qgis' else '.md' if name == 'ogc' else '.json'
        return fixture(name + ext), {}
    # All probe records have the same high-quality metadata, while one registry row is private.
    monkeypatch.setattr(ps, 'page', lambda *a, **kw: ([fixture('ckan.json')] * 5, None))
    monkeypatch.setattr(ps, 'normalize', lambda *a: dict(title='Flood', bbox=[-73,41,-72,42], license='CC-BY',
                                                       updated='2026-11-01', spatial_format=True))
    job = Harvester('discovery', tmp_path, seconds=10)
    monkeypatch.setattr(job, 'get', get)
    pd.discover(job, max_probes=20)
    job.out.close()
    registry = pd.load_registry(tmp_path)
    assert len(registry['registries']) == 5
    assert any(p['status'] == 'rejected' and 'Unsafe' in p['reason'] for p in registry['portals'].values())
    assert any(p['status'] == 'approved' for p in registry['portals'].values())
    assert all(p['last_checked'] for p in registry['portals'].values())


def test_found_hook_only_checked_non_catalog_picks(tmp_path, monkeypatch):
    from yfinder import found, agent, agent_tools, session, verify
    from yfinder.catalog import Catalog
    monkeypatch.setattr(found, 'DIRECTORY', tmp_path)
    monkeypatch.setenv('YFINDER_LINKCHECK', '1')
    def check(picks, kinds=('web',)):  # web links before the answer, live-search links after it
        for p in picks:
            if p['verified'] in kinds:
                p['link_checked'] = p['url'] != 'https://example.org/dead'
        return []
    monkeypatch.setattr(agent_tools, '_check_web_links', check)   # recommend_data, before the answer
    monkeypatch.setattr(verify, '_check_web_links', check)        # the background check after it
    monkeypatch.setattr(found, 'link_ok', lambda url: pytest.fail('duplicate link check'))
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: Catalog([]))
    s = session.get(None)
    s.graph = {'nodes': [], 'edges': []}
    s.citations = {'https://example.org/web', 'https://example.org/dead'}
    s.seen['live:one'] = dict(ref='live:one', title='Live dataset', url='https://example.org/live',
                              question='PRIVATE QUESTION')
    agent.h_recommend_data(s, dict(picks=[dict(ref='live:one'), dict(ref='https://example.org/web', title='Web dataset'),
                                        dict(ref='https://example.org/dead', title='Dead dataset'),
                                        dict(ref='https://example.org/guess', title='Unverified dataset')]))
    agent.wait_link_checks()
    rows = [json.loads(line) for line in (tmp_path / 'found.jsonl').read_text(encoding='utf-8').splitlines()]
    assert {row['title'] for row in rows} == {'Live dataset', 'Web dataset'}
    assert 'PRIVATE' not in json.dumps(rows)


def test_found_link_check_requires_positive_safe_redirects(monkeypatch):
    from yfinder import found
    calls = []
    class Response:
        status_code = 302
        is_redirect = True
        headers = {'Location': 'https://127.0.0.1/private'}
        def __enter__(self): return self
        def __exit__(self, *args): pass
    def get(url, **kw):
        calls.append(url)
        assert kw['stream'] and not kw['allow_redirects']
        return Response()
    monkeypatch.setattr(found.requests, 'get', get)
    assert not found.link_ok('https://example.org/data')
    assert len(calls) == 1
    Response.status_code, Response.is_redirect = 403, False
    assert not found.link_ok('https://example.org/data')
    Response.status_code = 200
    assert found.link_ok('https://example.org/data')


def test_news_portal_decisions_and_no_repeat(tmp_path):
    from yfinder import catalog_news as news, portal_discovery as pd
    p = pd.portal('ckan', 'https://data.example.org')
    p.update(status='rejected', reason='licensed below 50%')
    pd.atomic_json(tmp_path / 'portals.json', dict(portals={p['id']: p}))
    result = news.record_run(tmp_path, now=1000)
    assert result['week']['new_portals'] == 1
    assert result['week']['portals']['rejected'][0]['reason'] == 'licensed below 50%'
    result = news.record_run(tmp_path, now=1100)
    assert len(result['week']['portals']['rejected']) == 1
    p.update(status='approved', reason='Passed all metadata quality gates')
    pd.atomic_json(tmp_path / 'portals.json', dict(portals={p['id']: p}))
    result = news.record_run(tmp_path, now=1200)
    assert result['day']['portals']['approved'][0]['status'] == 'approved'
    assert news.read_news(tmp_path, now=1000 + 8*86400)['week']['new_portals'] == 0


def test_record_self_geojson_is_metadata_not_drawable():
    from yfinder import portal_sources as ps
    row = fixture('records.json')
    row['links'] = [dict(rel='self', href='https://data.example.org/collections/metadata/items/flood', type='application/geo+json')]
    c = ps.normalize('records', row, 'https://data.example.org/collections/metadata')
    assert c and c['services'] == [] and not c['spatial_format']


def test_news_initial_baseline_does_not_announce_existing_catalog(tmp_path):
    from yfinder import catalog_news as news
    p = tmp_path / 'ckan.jsonl'
    p.write_text(json.dumps(dict(id='ckan:old')) + '\n', encoding='utf-8')
    assert news.record_run(tmp_path, now=1000, baseline=True)['week']['new_cards'] == 0
    with p.open('a', encoding='utf-8') as f:
        f.write(json.dumps(dict(id='ckan:new')) + '\n')
    assert news.record_run(tmp_path, now=1100)['week']['new_cards'] == 1


def test_found_drops_private_queries_but_keeps_dataset_identifiers():
    from yfinder.found import candidate
    assert candidate(dict(title='Data', url='https://example.org/data?q=PRIVATE')) is None
    assert candidate(dict(title='Data', url='https://example.org/data?token=SECRET')) is None
    assert candidate(dict(title='Data', url='https://example.org/data?id=123'))['url'].endswith('?id=123')


def test_iso_csw_uses_metadata_identifier_before_citation_identifier():
    from yfinder import portal_sources as ps
    blob = b'''<GetRecordsResponse><SearchResults nextRecord="0" numberOfRecordsMatched="1">
      <MD_Metadata><fileIdentifier>metadata-uuid</fileIdentifier>
      <identifier>shared-citation-code</identifier><title>Flood</title></MD_Metadata>
      </SearchResults></GetRecordsResponse>'''
    assert ps.parse_csw(blob)[0][0]['id'] == 'metadata-uuid'


def test_scoring_rejects_nonspatial_and_duplicate_samples():
    from yfinder.portal_discovery import score
    assert score('https://example.org', [], 20)['status'] == 'rejected'
    c = dict(id='same', title='Flood', bbox=[-73, 41, -72, 42], license='CC-BY',
             updated='2026-11-01', spatial_format=True)
    assert score('https://example.org', [c] * 20, 20)['status'] == 'rejected'


def test_socrata_dead_domain_registry_uses_saved_catalog_fallback(tmp_path, monkeypatch):
    from yfinder import portal_discovery as pd
    from yfinder.harvest_sources import Harvester
    monkeypatch.setattr(pd, 'REGISTRIES', (('socrata_domains', 'https://example.org/domains', False),))
    job = Harvester('discovery', tmp_path, seconds=10)
    def get(url, params=None, **kw):
        if url.endswith('/domains'):
            raise ValueError('HTTP 404')
        return dict(results=[fixture('socrata.json')], resultSetSize=1), {}
    monkeypatch.setattr(job, 'get', get)
    job.run()
    saved = pd.load_registry(tmp_path)
    assert job.state['complete']
    assert saved['registries'][0]['status'] == 'unavailable'
    assert saved['registries'][1]['name'] == 'socrata_catalog'
    assert saved['registries'][1]['found'] == 1 and saved['registries'][1]['scanned'] == 1
    assert next(iter(saved['portals'].values()))['family'] == 'socrata'
