import json
import threading
import time
from pathlib import Path

import pytest

from tests.test_discovery import public_dns, fixture


def test_recommend_returns_while_found_card_is_written(tmp_path, monkeypatch):
    import requests
    from yfinder import agent, found, session, previews
    from yfinder.catalog import Catalog
    entered, release = threading.Event(), threading.Event()
    monkeypatch.setattr(found, 'DIRECTORY', tmp_path)
    monkeypatch.setenv('YFINDER_LINKCHECK', '1')
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: Catalog([]))
    monkeypatch.setattr(previews, 'start', lambda *a: None)
    monkeypatch.setattr(agent.sources, '_public_host', lambda h: True)
    class Response:
        status_code = 200
        def close(self): pass
    monkeypatch.setattr(requests, 'get', lambda *a, **kw: Response())  # the web link opens (checked before the answer)
    learn = found.learn
    def slow_learn(picks, catalog):
        entered.set()
        release.wait(3)
        learn(picks, catalog)
    monkeypatch.setattr(found, 'learn', slow_learn)
    monkeypatch.setattr(found, 'link_ok', lambda u: pytest.fail('duplicate link request'))
    s = session.get(None)
    s.citations = {'https://example.org/map'}
    try:
        started = time.monotonic()
        agent.h_recommend_data(s, {'picks': [dict(ref='https://example.org/map', title='Map')]})
        assert time.monotonic() - started < .5
        assert entered.wait(1)
    finally:
        release.set()
        agent.wait_link_checks()
    cards = [json.loads(x) for x in (tmp_path / 'found.jsonl').read_text().splitlines()]
    assert len(cards) == 1 and cards[0]['title'] == 'Map'


@pytest.mark.parametrize('name,total', [('ckan_search.json', 341), ('ckan_search_live.json', 40)])
def test_targeted_ckan_query_and_count(name, total):
    from yfinder import portal_sources as ps
    calls = []
    def get(url, params=None, **kw):
        calls.append(params)
        return json.loads((Path(__file__).parent / ('fixtures/discovery/' + name)).read_text(encoding='utf-8')), {}
    job = type('Job', (), {'get': staticmethod(get)})()
    p = dict(family='ckan', url='https://data.example.org')
    ps.page(job, p, size=20)
    assert p['geospatial_count'] == total
    query = calls[0]['fq'].lower()
    assert all(x in query for x in ('geojson', 'shp', 'gpkg', 'wms', 'wfs', 'wmts', 'spatial', 'cog', 'arcgis'))


@pytest.mark.parametrize('name,expected', [('soda_extent.json', [-73,41,-72,42]),
    ('soda_extent_live.json', [-113.71298197985078,53.341530607592716,-113.28731342887656,53.71513129860006])])
def test_socrata_targeted_and_cached_extent(tmp_path, name, expected):
    from yfinder import portal_sources as ps
    calls = []
    row = fixture('socrata.json')
    row['resource'].pop('bbox')
    row['resource']['columns_field_name'] = ['the_geom']
    def get(url, params=None, **kw):
        calls.append((url, params, kw))
        if '/resource/' in url:
            return json.loads((Path(__file__).parent / ('fixtures/discovery/' + name)).read_text(encoding='utf-8')), {}
        return dict(results=[row], resultSetSize=1), {}
    job = type('Job', (), {'get': staticmethod(get), 'directory': tmp_path})()
    p = dict(family='socrata', url='https://data.example.org')
    rows, _ = ps.page(job, p, size=20)
    ps.enrich_socrata(job, p, rows)
    ps.enrich_socrata(job, p, rows)
    assert p['geospatial_count'] == 1 and p['count_exact']
    assert 'only' in calls[0][1]
    assert rows[0]['bbox'] == expected
    assert len([x for x in calls if '/resource/' in x[0]]) == 1
    assert calls[1][1]['$select'] == 'extent(the_geom) as extent'


def test_score_uses_portal_size():
    from yfinder.portal_discovery import score
    cards = [dict(id=str(i), title='Map', bbox=[-73,41,-72,42], license='CC-BY',
                  updated='2026-11-01', spatial_format=True) for i in range(3)]
    assert score('https://example.org', cards, 3, total=100)['status'] == 'approved'
    assert score('https://example.org', cards, 3, total=3)['status'] == 'rejected'


def test_harvest_resumes_and_rotates_under_family_cap(tmp_path, monkeypatch):
    from yfinder import portal_sources as ps, portal_discovery as pd
    from yfinder.harvest_sources import Harvester
    portals = [pd.portal('ckan', 'https://data.example.org/' + str(i)) for i in range(2)]
    for p in portals:
        p['status'] = 'approved'
    pd.atomic_json(tmp_path / 'portals.json', dict(portals={p['id']: p for p in portals}))
    calls = []
    def page(job, p, cursor=0, size=100):
        calls.append((p['url'], cursor))
        row = fixture('ckan.json')
        row['name'] = 'map' + str(cursor)
        return [row], cursor + 1 if cursor < 2 else None
    monkeypatch.setattr(ps, 'page', page)
    monkeypatch.setattr(ps, 'PER_PORTAL', 1)
    monkeypatch.setattr(ps, 'PER_FAMILY', 1)
    for _ in range(6):
        job = Harvester('ckan', tmp_path, seconds=10)
        job.run()
    assert len(calls) == 6
    assert calls[0][0] != calls[1][0]
    assert sorted(cursor for _, cursor in calls) == [0, 0, 1, 1, 2, 2]
    cards = [json.loads(x) for x in (tmp_path / 'ckan.jsonl').read_text().splitlines()]
    assert len(cards) == 6
    assert job.state['complete']


def test_failed_page_replays_without_skipping(tmp_path, monkeypatch):
    from yfinder import portal_sources as ps, portal_discovery as pd
    from yfinder.harvest_sources import Harvester
    p = pd.portal('ckan', 'https://data.example.org')
    p['status'] = 'approved'
    pd.atomic_json(tmp_path / 'portals.json', dict(portals={p['id']: p}))
    monkeypatch.setattr(ps, 'page', lambda *a: ([fixture('ckan.json')], 10))
    job = Harvester('ckan', tmp_path, seconds=10)
    monkeypatch.setattr(job, 'emit', lambda *a, **kw: (_ for _ in ()).throw(InterruptedError('stopped')))
    job.run()
    progress = json.loads((tmp_path / 'ckan.progress.json').read_text())
    assert progress['portals'][p['id']]['cursor'] == 0


def test_soda_location_is_cast_and_map_uses_declared_parent(tmp_path, monkeypatch):
    from yfinder import portal_sources as ps
    parent = fixture('socrata.json')
    parent['resource'].update(columns_datatype=['Location'], columns_field_name=['location'])
    row = dict(resource=dict(id='maps-1234', name='Flood map', type='map', parent_fxf=['abcd-1234']),
               metadata=dict(domain='data.example.org'))
    monkeypatch.setattr(ps, 'socrata_inventory', lambda *a: [parent, row])
    calls = []
    def get(url, params=None, **kw):
        calls.append((url, params))
        return json.loads((Path(__file__).parent / 'fixtures/discovery/soda_extent.json').read_text()), {}
    job = type('Job', (), {'directory': tmp_path, 'get': staticmethod(get)})()
    ps.enrich_socrata(job, dict(url='https://data.example.org'), [row])
    assert calls[0][0].endswith('/abcd-1234.json')
    assert calls[0][1]['$select'] == 'extent(location::point) as extent'
    card = ps.normalize('socrata', row, 'https://data.example.org')
    assert card['bbox'] == [-73,41,-72,42]
    assert card['services'][0]['url'].endswith('/abcd-1234.geojson')


def test_known_empty_portal_is_rejected():
    from yfinder.portal_discovery import score
    assert score('https://example.org', [], 0, total=0)['status'] == 'rejected'


def test_partial_inventory_does_not_prove_portal_is_too_small():
    from yfinder.portal_discovery import score
    assert score('https://example.org', [], 0, total=0, count_exact=False)['status'] == 'candidate'


@pytest.mark.parametrize('code', [200, 302, 403, 429, 404])
def test_learning_requires_positive_reused_response(monkeypatch, code):
    from yfinder import agent
    class Response:
        status_code = code
        def close(self): pass
    monkeypatch.setenv('YFINDER_LINKCHECK', '1')
    import requests
    monkeypatch.setattr(requests, 'get', lambda *a, **kw: Response())
    pick = dict(ref='web', verified='web', url='https://example.org/data')
    agent._check_web_links([pick])
    assert pick['link_checked'] == (code == 200)
    assert bool(pick.get('link_dead')) == (code == 404)


def test_discovery_probes_overlap_but_commit_decisions_serially(tmp_path, monkeypatch):
    from yfinder import portal_sources as ps, portal_discovery as pd
    from yfinder.harvest_sources import Harvester
    ps_fixture = fixture('ckan.json')
    portals = [pd.portal('ckan', 'https://data.example.org/' + str(i)) for i in range(4)]
    pd.atomic_json(tmp_path / 'portals.json', dict(portals={p['id']: p for p in portals}))
    monkeypatch.setattr(pd, 'REGISTRIES', ())
    barrier = threading.Barrier(4, timeout=2)
    def page(job, p, **kw):
        barrier.wait()
        return [ps_fixture], None
    monkeypatch.setattr(ps, 'page', page)
    # Registry refresh is deliberately empty; inventory fallback must not run in this test.
    monkeypatch.setattr(pd, 'SOCRATA_SCAN', 0)
    job = Harvester('discovery', tmp_path, seconds=10)
    try:
        pd.discover(job, max_probes=4)
    finally:
        job.out.close()
    assert job.counts['scored'] == 4 and job.counts['checked'] == 4


def test_ckan_csv_requires_declared_coordinate_pair():
    from yfinder import portal_sources as ps
    row = dict(name='stations', title='Stations', resources=[dict(format='CSV', url='https://example.org/stations.csv')])
    assert ps.normalize('ckan', row, 'https://example.org') is None
    row['extras'] = [dict(key='latitude', value='lat'), dict(key='longitude', value='lon')]
    card = ps.normalize('ckan', row, 'https://example.org')
    assert card and card['spatial_format'] and card['services'][0]['format'] == 'csv'


def test_socrata_harvest_pages_past_discovery_inventory(tmp_path):
    from yfinder import portal_sources as ps
    calls = []
    def get(url, params=None, **kw):
        calls.append(params)
        return dict(results=[fixture('socrata.json')], resultSetSize=25000), {}
    job = type('Job', (), {'source': 'socrata', 'directory': tmp_path, 'get': staticmethod(get)})()
    p = dict(family='socrata', url='https://data.example.org', geospatial_count=100)
    rows, nxt = ps.page(job, p, cursor=21000, size=1)
    assert len(rows) == 1 and nxt == 21001
    assert calls[0]['offset'] == 21000 and calls[0]['limit'] == 1
    assert p['geospatial_count'] == 100  # raw catalog total is not the geospatial count


@pytest.mark.parametrize('title', ['Physiographic Map of North and Central Eurasia (Sample record, please remove!)',
                                  'Test dataset', 'Untitled', 'Dummy dataset'])
def test_explicit_junk_records_are_excluded(title):
    from yfinder import portal_sources as ps
    row = fixture('ckan.json')
    row['title'] = title
    assert ps.normalize('ckan', row, 'https://example.org') is None


def test_legitimate_testing_data_are_kept():
    from yfinder import portal_sources as ps
    row = fixture('ckan.json')
    row['title'] = 'Water quality testing stations'
    assert ps.normalize('ckan', row, 'https://example.org')


def test_untested_portals_precede_already_covered_families(tmp_path, monkeypatch):
    from yfinder import portal_sources as ps, portal_discovery as pd
    from yfinder.harvest_sources import Harvester
    old = pd.portal('records', 'https://example.org/collections/old')
    old['last_checked'] = 1234567890
    new = [pd.portal('ckan', 'https://example.org/' + str(i)) for i in range(4)]
    pd.atomic_json(tmp_path / 'portals.json', dict(portals={p['id']: p for p in [old] + new}))
    monkeypatch.setattr(pd, 'REGISTRIES', ())
    monkeypatch.setattr(pd, 'SOCRATA_SCAN', 0)
    monkeypatch.setattr(ps, 'page', lambda *a, **k: ([fixture('ckan.json')], None))
    job = Harvester('discovery', tmp_path, seconds=10)
    try:
        pd.discover(job, max_probes=2)
    finally:
        job.out.close()
    saved = pd.load_registry(tmp_path)['portals']
    assert saved[old['id']]['last_checked'] == 1234567890
    assert sum(bool(saved[p['id']]['last_checked']) for p in new) == 2


def test_catalog_landing_page_is_not_a_drawable_file():
    from yfinder import portal_sources as ps
    row = fixture('ckan.json')
    row['resources'] = [dict(format='GeoJSON', url='https://opendata.transport.nsw.gov.au/data/dataset/speed-zones')]
    card = ps.normalize('ckan', row, 'https://example.org')
    assert card and card['spatial_format'] and not card['services']


def test_recent_definitive_service_failure_is_suppressed(tmp_path):
    from yfinder import portal_discovery as pd
    from yfinder.harvest_sources import Harvester
    link = 'https://data.example.org/flood.geojson'
    pd.atomic_json(tmp_path / 'service-health.json', {link: dict(status=404, at=time.time())})
    job = Harvester('ckan', tmp_path, seconds=10)
    try:
        job.emit(fixture('ckan.json'), root='https://data.example.org')
        job.out.flush()
        card = json.loads(job.write_path.read_text(encoding='utf-8'))
        assert card and not card['services']
    finally:
        job.out.close()


def test_stale_service_failure_is_retried(tmp_path):
    from yfinder import portal_discovery as pd
    from yfinder.harvest_sources import Harvester
    link = 'https://data.example.org/flood.geojson'
    pd.atomic_json(tmp_path / 'service-health.json', {link: dict(status=404, at=time.time()-8*86400)})
    job = Harvester('ckan', tmp_path, seconds=10)
    try:
        job.emit(fixture('ckan.json'), root='https://data.example.org')
        job.out.flush()
        card = json.loads(job.write_path.read_text(encoding='utf-8'))
        assert card['services']
    finally:
        job.out.close()


def test_protocol_is_spatial_evidence_but_generic_name_is_not_a_layer():
    from yfinder import portal_sources as ps
    row = ps.parse_csw(fixture('csw.xml'))[0][0]
    row['links'][0]['name'] = 'Visningstjänst (WMS)'
    card = ps.normalize('csw', row, 'https://example.org')
    assert card['spatial_format'] and not card['services']


def test_explicit_query_layer_precedes_resource_label():
    from yfinder import portal_sources as ps
    entries = [dict(format='WMS', name='Preview this Dataset', url='https://example.org/wms?layers=actual_layer')]
    assert ps.linked_services(entries)[0]['layer'] == 'actual_layer'


def test_csw_total_stops_nonzero_next_record_at_end():
    from yfinder import portal_sources as ps
    blob = fixture('csw.xml').replace(b'nextRecord="0"', b'nextRecord="2"')
    job = type('Job', (), {'get': staticmethod(lambda *a, **kw: (blob, {}))})()
    _, nxt = ps.page(job, dict(family='csw', url='https://example.org'), size=1)
    assert nxt is None
