import json
import ipaddress
from pathlib import Path
import socket

import pytest

from yfinder import harvest as h
from yfinder.catalog_index import build_index, Index, dedup_keys
from yfinder.catalog import Catalog


@pytest.fixture(autouse=True)
def offline_dns(monkeypatch):
    """Keep saved-fixture tests independent of external DNS availability."""
    def resolve(host, port, **kw):
        try:
            address = str(ipaddress.ip_address(host))
        except ValueError:
            address = '127.0.0.1' if host == 'localhost' or host.endswith(('.local', '.internal')) else '93.184.216.34'
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (address, port))]
    monkeypatch.setattr(h.sources.socket, 'getaddrinfo', resolve)


def sample(**kw):
    return dict(id='test:1', kind='dataset', title='Flood hazard', provider='Agency',
                description='Flood hazard mapping', source='STAC: Test', keywords=[],
                url='https://example.com/flood', access_class='open', **kw)


def test_safety():
    assert h.url('https://127.0.0.1/x') is None
    assert h.url('javascript:alert(1)') is None
    assert h.url('https://user:password@example.com/x') is None
    assert h.url('https://example.com:invalid/x') is None
    assert h.url('https://example.com/x\n') is None
    assert h.url('https://example.com/x') == 'https://example.com/x'
    assert h.text('<b>Hello</b>\x00\x1b world') == 'Hello world'
    assert h.bbox([0, 0, float('nan'), 10]) is None
    assert h.bbox([-200, 0, 10, 20]) is None
    assert h.bbox('1234') is None
    assert h.bbox([0, 0, 100, 2, 3, 200]) == [0, 0, 2, 3]
    assert h.years('2001-01-01/2020-12-31') == (2001, 2020)
    assert h.years('2050-01-01/2100-12-31') == (2050, 2100)
    assert h.years('99999') == (None, None)


def test_duplicate_keys_preserve_unicode_and_url_path_case():
    assert dedup_keys({'title': '森林', 'provider': '大学'})[1] != dedup_keys({'title': '道路', 'provider': '大学'})[1]
    assert dedup_keys({'url': 'https://example.com/A'})[0] != dedup_keys({'url': 'https://example.com/a'})[0]


def test_index_and_merge(tmp_path, monkeypatch):
    p = tmp_path / 'cards.jsonl'
    p.write_text('\n'.join(json.dumps(c) for c in [sample(), dict(sample(), id='test:2',
        title='Flood hazard raster', url='https://example.com/other', access_class='paid')]), encoding='utf-8')
    db = tmp_path / 'index.sqlite'
    assert build_index([p], db)['total'] == 2
    idx = Index(db)
    assert len(idx.search(['flood'], access='open')) == 1
    assert len(idx.search(['flood'], access='paid')) == 1
    assert not idx.search(['flood'], kind='tool')
    assert not idx.search(['flood'], source='HDX')
    assert len(idx.search(['stac'])) == 2
    assert idx.get('test:1')['title'] == 'Flood hazard'
    monkeypatch.setenv('YFINDER_CATALOG_INDEX', str(db))
    cat = Catalog([dict(sample(), id='cur:1', source='Curated')])
    out = cat.search('flood hazard')
    assert out[0]['id'] == 'cur:1'
    assert 'test:1' not in [c['id'] for c in out]
    assert cat.get('test:2')['access_class'] == 'paid'
    monkeypatch.setenv('YFINDER_CATALOG_INDEX', str(tmp_path / 'missing'))
    assert cat.search('flood')[0]['id'] == 'cur:1'


@pytest.mark.parametrize('source', ['stac', 'agol', 'hub', 'cmr', 'hdx', 'ogm', 'aws'])
def test_real_normalizers(source):
    fixture = Path(__file__).parent / 'fixtures' / 'harvest' / (source + '.json')
    record = json.loads(fixture.read_text(encoding='utf-8'))
    card = h.normalize(source, record, catalog_slug='test', catalog_title='Test', repo='test')
    assert card and card['id'].startswith(source + ':')
    assert card['title'] and h.url(card['url'])
    assert not card['bbox'] or h.bbox(card['bbox'])
    assert len(card['description']) <= 403


def test_metadata_details():
    root = Path(__file__).parent / 'fixtures' / 'harvest'
    ogm = json.loads((root / 'ogm.json').read_text(encoding='utf-8'))
    c = h.normalize('ogm', ogm, repo='library')
    assert c['access_class'] == 'request'
    assert 'institution' in c['access']
    ogm.pop('dct_accessRights_s', None)
    ogm.pop('dc_rights_s', None)
    assert h.normalize('ogm', ogm, repo='library')['access_class'] == 'unknown'
    hub = json.loads((root / 'hub.json').read_text(encoding='utf-8'))
    c = h.normalize('hub', hub)
    assert c['bbox'] and c['service_url'].endswith('FeatureServer')
    assert c['provider'] == 'University of Houston'
    aws = json.loads((root / 'aws.json').read_text(encoding='utf-8'))
    aws['Resources'] = [{'RequesterPays': True}]
    aws['Description'] = '**Climate** [documentation](https://example.com)'
    assert h.normalize('aws', aws)['access_class'] == 'paid'
    assert h.normalize('aws', aws)['description'] == 'Climate documentation'
    cmr = json.loads((root / 'cmr.json').read_text(encoding='utf-8'))
    c = h.normalize('cmr', cmr)
    assert c['url'] in [v.get('URL') for v in cmr['umm'].get('RelatedUrls', [])] or c['url'].startswith('https://search.earthdata.nasa.gov/search?')
    cmr['meta']['has-granules'] = False
    cmr['umm']['RelatedUrls'] = [{'Type': 'VIEW RELATED INFORMATION', 'URL': 'https://example.com/documentation'}]
    assert h.normalize('cmr', cmr) is None
    cmr['meta']['granule-count'] = 7
    assert h.normalize('cmr', cmr)['has_granules'] is True
    assert h.envelope('ENVELOPE(-73, -72, 42, 41)') == [-73, 41, -72, 42]
    assert h.resolution({'XDimension': 2, 'Unit': 'Kilometers'}) == 2000
    assert h.resolution({'minimum': 10, 'maximum': 60}) == 10
    stac = json.loads((root / 'stac.json').read_text(encoding='utf-8'))
    stac['extent']['temporal']['interval'] = [[None, '2020-12-31T00:00:00Z']]
    c = h.normalize('stac', stac, catalog_slug='test', catalog_title='Test')
    assert c['t0'] is None and c['t1'] == 2020
    stac['summaries'] = {}
    stac.pop('gsd', None)
    stac['eo:bands'] = [{'gsd': 30}]
    assert h.normalize('stac', stac, catalog_slug='test', catalog_title='Test')['res_m'] == 30


def test_latest_versions(tmp_path):
    p = tmp_path / 'cmr.jsonl'
    cards = [dict(sample(), id='cmr:' + v, short_name='product', version=v) for v in ('2', '10', '9')]
    p.write_text('\n'.join(map(json.dumps, cards)), encoding='utf-8')
    assert h.latest_cmr(p) == 2
    assert json.loads(p.read_text())['version'] == '10'


def test_app_without_index(tmp_path, monkeypatch):
    from yfinder.app import create_app
    monkeypatch.setenv('YFINDER_CATALOG_INDEX', str(tmp_path / 'absent.sqlite'))
    client = create_app().test_client()
    assert client.get('/api/catalog/search?q=Sentinel-2').json['results']
    assert client.get('/api/catalog/search?q=flood&source=HDX').json['results'] == []


def test_index_scope_reranks_good_extent(tmp_path, monkeypatch):
    cards = [dict(sample(), id='test:local', provider='Local', bbox=[-74, 40, -71, 43]),
             dict(sample(), id='test:distant', provider='Distant', bbox=[10, 10, 20, 20], url='https://example.com/remote')]
    p = tmp_path / 'cards.jsonl'
    p.write_text('\n'.join(map(json.dumps, cards)), encoding='utf-8')
    db = tmp_path / 'index.sqlite'
    build_index([p], db)
    monkeypatch.setenv('YFINDER_CATALOG_INDEX', str(db))
    cards = Catalog([]).search('flood', scope={'bbox': [-73, 41, -72, 42]})
    assert cards[0]['id'] == 'test:local' and cards[0]['fit']['extent']['label'] == 'good'
    assert cards[-1]['fit']['extent']['label'] == 'poor'


def test_new_specific_terms_beat_a_generic_base_match(tmp_path, monkeypatch):
    existing = [dict(sample(), id='cur:flood', source='Curated')]
    existing += [dict(sample(), id=f'cur:ref{i}', source='Curated', title=f'Reference item {i}',
                      description='Reference', url=f'https://example.com/ref/{i}') for i in range(50)]
    new = dict(sample(), id='stac:tasmania', title='Flood microplastic kelp Tasmania', url='https://example.com/tasmania')
    p = tmp_path / 'cards.jsonl'
    p.write_text(json.dumps(new) + '\n', encoding='utf-8')
    db = tmp_path / 'index.sqlite'
    build_index([p], db)
    monkeypatch.setenv('YFINDER_CATALOG_INDEX', str(db))
    assert Catalog(existing).search('flood microplastic kelp Tasmania')[0]['id'] == 'stac:tasmania'


def test_resume_after_torn_line(tmp_path):
    from yfinder.harvest_sources import Harvester
    p = tmp_path / 'agol.jsonl'
    p.write_text(json.dumps(sample()) + '\n{"id":', encoding='utf-8')
    job = Harvester('agol', tmp_path, resume=True)
    assert job.seen == {'test:1'}
    job.out.close()
    assert len(p.read_text().splitlines()) == 1


def test_hub_partition_and_pagination():
    from yfinder.harvest_sources import _arcgis
    from collections import Counter
    class Fake:
        state = {}
        notes = []
        counts = Counter()
        calls = []
        records = []
        def save(self, **kw):
            self.state.update(kw)
        def get(self, endpoint, params):
            self.calls.append(params.copy())
            if len(self.calls) == 1:
                return {'numberMatched': 10000}, {}
            return {'numberMatched': 1, 'features': [{'id': str(len(self.calls))}]}, {}
        def emit(self, record):
            self.records.append(record)
    job = Fake()
    _arcgis(job, True)
    assert len(job.records) == 2
    assert job.counts['date_partitions'] == 1
    assert all('filter' in p and 'q' not in p for p in job.calls)


def test_cmr_cursor_is_ascii_json():
    from yfinder.harvest_sources import harvest_cmr
    class Fake:
        state = {'after': '["Terre Adélie",1]'}
        def save(self, **kw):
            pass
        def get(self, endpoint, params, headers):
            assert headers['CMR-Search-After'].isascii()
            assert json.loads(headers['CMR-Search-After'])[0] == 'Terre Adélie'
            return {'items': []}, {}
    harvest_cmr(Fake())


def test_agent_harvest_filters(monkeypatch):
    from yfinder import agent
    from yfinder.session import Session
    seen = {}
    class FakeCatalog:
        def search(self, query, **kw):
            seen.update(kw)
            return []
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: FakeCatalog())
    agent.h_search_catalog(Session('test-harvest'), {'query': 'flood', 'source': 'HDX', 'access': 'request'})
    assert seen['source'] == 'HDX' and seen['access'] == 'request'
    tool = next(t for t in agent.TOOLS if t.get('name') == 'search_catalog')
    assert 'paid' in tool['parameters']['properties']['access']['enum']
    assert 'source' in tool['parameters']['properties']


def test_stac_walk_pagination_without_items(tmp_path, monkeypatch):
    from yfinder.harvest_sources import Harvester
    from copy import deepcopy
    record = json.loads((Path(__file__).parent / 'fixtures/harvest/stac.json').read_text(encoding='utf-8'))
    inventory = [dict(slug='one', title='One', url='https://example.com/root', isApi=True),
                 dict(slug='two', title='Two', url='https://example.com/other', isApi=False)]
    def get(endpoint, *args, **kw):
        if endpoint.endswith('/api/catalogs'):
            return inventory, {}
        c = deepcopy(record)
        c['id'] = endpoint.rsplit('/', 1)[-1]
        c['links'] = [{'rel': 'self', 'href': endpoint}, {'rel': 'items', 'href': 'https://example.com/items'}]
        if endpoint.endswith('/root'):
            return {'collections': [c], 'links': [{'rel': 'next', 'href': '/next'}]}, {}
        assert not endpoint.endswith('/items')
        return c, {}
    job = Harvester('stac', tmp_path)
    monkeypatch.setattr(job, 'get', get)
    job.run()
    cards = [json.loads(l) for l in job.path.read_text().splitlines()]
    assert len(cards) == 3
    assert set(job.state['catalogs_done']) == {'one', 'two'}
    assert len({c['id'] for c in cards}) == 3


def test_hub_batch_pages_are_checkpointed_in_order():
    from yfinder.harvest_sources import _arcgis
    from collections import Counter
    class Fake:
        state = {}
        notes = []
        counts = Counter()
        records = []
        def save(self, **kw):
            self.state.update(kw)
        def get(self, endpoint, params):
            start = params['startindex']
            return {'numberMatched': 550, 'features': [{'id': i} for i in range(start, min(start + 100, 551))]}, {}
        def emit(self, record):
            self.records.append(record['id'])
    job = Fake()
    _arcgis(job, True)
    assert job.records == list(range(1, 551))
    assert job.state['tasks'] == []


def test_living_atlas_group_comes_from_portal_metadata():
    from yfinder.harvest_sources import living_atlas_group
    class Fake:
        state = {}
        notes = []
        def get(self, endpoint, params):
            if endpoint.endswith('/portals/self'):
                return {'livingAtlasGroupQuery': 'title:"LAW Search" AND owner:Esri_LivingAtlas'}, {}
            assert params['q'] == 'title:"LAW Search" AND owner:Esri_LivingAtlas'
            return {'results': [{'id': '47dd57c9a59d458c86d3d6b978560088'}]}, {}
    assert living_atlas_group(Fake()) == '47dd57c9a59d458c86d3d6b978560088'


def test_retry_after_longer_than_budget_stops_source(tmp_path, monkeypatch):
    from yfinder import harvest_sources as hs
    job = hs.Harvester('stac', tmp_path, seconds=10)
    class Response:
        is_redirect = False
        status_code = 429
        headers = {'Retry-After': '120'}
        def close(self):
            pass
    class Session:
        def get(self, *args, **kw):
            return Response()
    job._local.session = Session()
    monkeypatch.setattr(hs.time, 'sleep', lambda seconds: None)
    try:
        with pytest.raises(ValueError, match='rate limit'):
            job.get('https://example.com')
    finally:
        job.out.close()
        job.session.close()


@pytest.mark.parametrize('source', ['stac', 'agol', 'hub', 'cmr', 'hdx'])
def test_missing_stable_id_is_dropped(source):
    r = json.loads((Path(__file__).parent / 'fixtures/harvest' / (source + '.json')).read_text(encoding='utf-8'))
    for key in ('id', 'name'):
        r.pop(key, None)
    if source == 'hub':
        r['properties'].pop('id', None)
    if source == 'cmr':
        r['meta'].pop('concept-id', None)
    assert h.normalize(source, r, catalog_slug='test', catalog_title='Test') is None


def test_metadata_transport_never_reads_dataset_body(tmp_path):
    from yfinder.harvest_sources import Harvester
    job = Harvester('stac', tmp_path)
    class Response:
        is_redirect = False
        status_code = 200
        headers = {'Content-Type': 'text/csv'}
        def raise_for_status(self):
            pass
        def close(self):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def iter_content(self, *args):
            raise AssertionError('Dataset bytes must not be read')
    class Session:
        def get(self, *args, **kw):
            return Response()
    job._local.session = Session()
    try:
        with pytest.raises(ValueError, match='metadata'):
            job.get('https://example.com/resource')
    finally:
        job.out.close()
        job.session.close()


def test_hub_connections_stay_bounded_across_batches(tmp_path, monkeypatch):
    from yfinder import harvest_sources as hs
    import threading
    class Response:
        is_redirect = False
        status_code = 200
        headers = {'Content-Type': 'application/json'}
        def __init__(self, start):
            self.data = {'numberMatched': 1050, 'features': [{'id': f'{i:032x}', 'properties': {
                'title': 'Trees', 'extent': [[0, 0], [1, 1]], 'url': 'https://example.com/FeatureServer'}}
                for i in range(start, min(start + 100, 1051))]}
        def raise_for_status(self):
            pass
        def close(self):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def iter_content(self, *args):
            return [json.dumps(self.data).encode()]
    class Session:
        def __init__(self):
            self.headers = {}
        def get(self, endpoint, params, **kw):
            threading.Event().wait(0.02)
            return Response(params['startindex'])
        def close(self):
            pass
    monkeypatch.setattr(hs.requests, 'Session', Session)
    monkeypatch.setattr(hs.time, 'sleep', lambda seconds: None)
    job = hs.Harvester('hub', tmp_path)
    job.run()
    assert len(job.seen) == 1050
    assert len(job._sessions) <= 5  # main requester plus four reusable page workers


def _index(tmp_path, monkeypatch, cards):
    p = tmp_path / 'cards.jsonl'
    p.write_text('\n'.join(map(json.dumps, cards)), encoding='utf-8')
    db = tmp_path / 'index.sqlite'
    build_index([p], db)
    monkeypatch.setenv('YFINDER_CATALOG_INDEX', str(db))


def test_harvested_cards_take_at_most_three_places_and_one_per_series(tmp_path, monkeypatch):
    """Thousands of publishers post "Wetlands" or five versions of one product: while good long-standing cards
    match, the agent sees at most three harvested ones, one per series; weak old matches give their places up."""
    existing = [dict(sample(), id=f'cur:w{i}', source='Curated', title=f'Wetland reference {i}', description='Wetland',
                     url=f'https://example.com/cur/{i}') for i in range(6)]
    series = [dict(sample(), id=f'stac:v{i}', provider='ESA', title=f'Wetland map Europe version {i}', keywords='wetland map europe',
                   description='Wetland map Europe', url=f'https://example.com/esa/{i}') for i in range(4)]  # the best matches
    others = [dict(sample(), id=f'hub:o{i}', provider=f'Town {i}', title=f'Wetland map Europe {i}', source='ArcGIS Hub',
                   description='Wetland map Europe', url=f'https://example.com/town/{i}') for i in range(6)]
    _index(tmp_path, monkeypatch, series + others)
    import yfinder.catalog as catalog_module
    weak_share = catalog_module.WEAK
    monkeypatch.setattr(catalog_module, 'WEAK', 0)  # here every old card counts as a good match
    out = Catalog(existing).search('wetland map europe', limit=8)
    monkeypatch.setattr(catalog_module, 'WEAK', weak_share)
    harvested = [c for c in out if not c['id'].startswith('cur:')]
    assert len(harvested) == 3 and sum(c['id'].startswith('stac:v') for c in harvested) <= 1
    assert sum(c['id'].startswith('cur:') for c in out) == 5
    weak = [dict(sample(), id=f'wb:{i}', source='World Bank WDI', title=f'Bribery incidence {i}', description='Europe',
                 url=f'https://example.com/wb/{i}') for i in range(6)]
    out = Catalog(weak).search('wetland map europe', limit=8)  # weak old matches do not hold places
    assert sum(not c['id'].startswith('wb:') for c in out) >= 6
    browse = Catalog(existing).search('wetland map europe', limit=8, source='ArcGIS Hub')  # one source: no cap
    assert len(browse) == 6


def test_place_weight_keeps_cards_about_the_study_place():
    from yfinder.catalog import place_weight
    kenya = {'bbox': [34.5, -0.4, 35.1, 0.2], 'extent_name': 'Kisumu, Kenya'}
    assert place_weight({'region': 'Kenya'}, kenya) == 1.0
    assert place_weight({'region': 'Ireland'}, kenya) == 0.35
    assert place_weight({'region': 'Global'}, kenya) == 0.75
    assert place_weight({'region': 'Ireland', 'bbox': [-10, 51, -6, 55]}, kenya) == 1.0  # the fit check sees it
    assert place_weight({'region': 'Ireland'}, None) == 1.0


def test_local_layers_are_found_in_a_crowded_index(tmp_path, monkeypatch):
    """Hundreds of towns publish "Zoning Districts": the study area's own layer must still reach the list."""
    far = [dict(sample(), id=f'hub:z{i}', source='ArcGIS Hub', provider=f'City {i}', title='Zoning Districts Zoning Districts',
                description='Zoning districts zoning', url=f'https://example.com/z/{i}', bbox=[-122.6 + i * 0.001, 47.1, -122.3, 47.4])
           for i in range(300)]
    here = dict(sample(), id='hub:newhaven', source='ArcGIS Hub', provider='City of New Haven', title='Zoning Districts',
                description='Zoning', url='https://example.com/nh', bbox=[-72.99, 41.25, -72.86, 41.35])
    _index(tmp_path, monkeypatch, far + [here])
    out = Catalog([]).search('zoning districts', limit=8, scope={'bbox': [-73.0, 41.24, -72.85, 41.36], 'extent_name': 'New Haven'})
    assert out and out[0]['id'] == 'hub:newhaven'


def test_working_file_names_score_below_described_layers(tmp_path, monkeypatch):
    from yfinder.catalog import FILE_TITLE
    assert FILE_TITLE.fullmatch('M_proposal_gdb') and FILE_TITLE.fullmatch('waterbury_parcels')
    assert not FILE_TITLE.fullmatch('Parcel zoning') and not FILE_TITLE.fullmatch('USA Detailed Streams')
    _index(tmp_path, monkeypatch, [
        dict(sample(), id='hub:file', provider='A', title='parcel_zoning', url='https://example.com/a'),
        dict(sample(), id='hub:named', provider='B', title='Parcel zoning', url='https://example.com/b')])
    score = {c['id']: c['score'] for c in Catalog([]).search('parcel zoning')}
    assert score['hub:named'] > score['hub:file']


def test_a_refresh_that_stops_early_keeps_the_cards_it_did_not_reach(tmp_path, monkeypatch):
    """Hub takes hours: a monthly refresh that hits its time limit must not shrink the catalog."""
    from yfinder import harvest_sources as hs
    old = [dict(sample(), id=f'aws:{i}', title=f'Old {i}') for i in range(5)]
    (tmp_path / 'aws.jsonl').write_text('\n'.join(map(json.dumps, old)) + '\n', encoding='utf-8')
    monkeypatch.setattr(hs.h, 'normalize', lambda source, record, **kw: record)

    def stops_early(job):
        job.emit(dict(sample(), id='aws:0', title='Old 0, updated'))
        job.emit(dict(sample(), id='aws:new', title='New'))
        raise TimeoutError('Source stopped at configured time limit')
    monkeypatch.setattr(hs, 'harvest_aws', stops_early, raising=False)
    report = hs.Harvester('aws', tmp_path).run()
    cards = {c['id']: c for c in map(json.loads, (tmp_path / 'aws.jsonl').read_text(encoding='utf-8').splitlines())}
    assert set(cards) == {f'aws:{i}' for i in range(5)} | {'aws:new'}
    assert cards['aws:0']['title'] == 'Old 0, updated'
    assert report['status'] == 'time' and report['cards'] == 2 and (tmp_path / 'aws.jsonl.part').exists()  # it continues

    def finishes(job):
        job.emit(dict(sample(), id='aws:only', title='Only'))
    monkeypatch.setattr(hs, 'harvest_aws', finishes, raising=False)
    report = hs.Harvester('aws', tmp_path).run()  # the same refresh ends: what it never found drops out
    ids = [json.loads(l)['id'] for l in (tmp_path / 'aws.jsonl').read_text(encoding='utf-8').splitlines()]
    assert sorted(ids) == ['aws:0', 'aws:new', 'aws:only'] and report['status'] == 'done' and report['runs'] == 2
    assert not (tmp_path / 'aws.jsonl.part').exists()
    hs.Harvester('aws', tmp_path).run()  # a new refresh finished in one run replaces the file
    assert [json.loads(l)['id'] for l in (tmp_path / 'aws.jsonl').read_text(encoding='utf-8').splitlines()] == ['aws:only']


def test_harvested_cards_keep_exact_dates_next_to_their_years(tmp_path):
    """STAC, CMR, HDX and portal records give full dates; the years stay as they were, the dates ride along to the
    index row that fit.py receives."""
    from yfinder import portal_sources as ps
    root = Path(__file__).parent / 'fixtures'
    load = lambda name: json.loads((root / name).read_text(encoding='utf-8'))
    stac = h.normalize('stac', load('harvest/stac.json'), catalog_slug='test', catalog_title='Test')
    assert (stac['t0'], stac['t1'], stac['date_start'], stac['date_end']) == (2016, 2026, '2016-06-29', '2026-12-02')
    cmr = h.normalize('cmr', load('harvest/cmr.json'))
    assert cmr['date_start'] == '1970-01-01' and cmr['t1'] is None and 'date_end' not in cmr  # still running
    hdx = h.normalize('hdx', load('harvest/hdx.json'))
    assert hdx['date_start'] == hdx['date_end'] == '2017-05-23' and hdx['t0'] == hdx['t1'] == 2017
    years_only = load('harvest/stac.json')
    years_only['extent']['temporal']['interval'] = [['2001', None]]
    loose = h.normalize('stac', years_only, catalog_slug='test', catalog_title='Test')
    assert loose['t0'] == 2001 and 'date_start' not in loose and 'date_end' not in loose
    record = load('discovery/ckan.json')
    record['extras'] += [{'key': 'temporal_start', 'value': '2010-05-01'}, {'key': 'temporal_end', 'value': '2012'}]
    ckan = ps.normalize('ckan', record, 'https://data.example.org')
    assert (ckan['t0'], ckan['t1'], ckan['date_start']) == (2010, 2012, '2010-05-01') and 'date_end' not in ckan
    assert h.iso_date('2021-02-30') is None and h.iso_date('2021') is None and h.iso_date('2020-02-29T00:00Z') == '2020-02-29'
    assert h.date_span(['2020-05-01'], ['2019-01-01']) == (None, None)  # an end before the start is not exact
    p = tmp_path / 'stac.jsonl'
    p.write_text(json.dumps(stac) + '\n', encoding='utf-8')
    build_index([p], tmp_path / 'index.sqlite')
    row = Index(tmp_path / 'index.sqlite').get(stac['id'])
    assert (row['date_start'], row['date_end'], row['t0']) == ('2016-06-29', '2026-12-02', 2016)


def test_old_maps_count_half_unless_the_study_is_about_the_past(tmp_path, monkeypatch):
    _index(tmp_path, monkeypatch, [
        dict(sample(), id='ogm:chart', provider='A', title='Rainfall chart of the United States', t0=1880, t1=1880,
             url='https://example.com/chart'),
        dict(sample(), id='ogm:stations', provider='B', title='Rainfall stations of the United States', t0=2015, t1=2015,
             url='https://example.com/stations')])
    assert Catalog([]).search('rainfall united states')[0]['id'] == 'ogm:stations'
    assert Catalog([]).search('historical rainfall united states')[0]['id'] == 'ogm:chart'
    assert Catalog([]).search('rainfall united states', scope={'time_start': '1870', 'time_end': '1900'})[0]['id'] == 'ogm:chart'


def test_daily_plan_updates_recent_changes_nightly_and_everything_monthly():
    import datetime as dt
    import importlib.util
    spec = importlib.util.spec_from_file_location('harvest_cli', Path(__file__).resolve().parent.parent / 'scripts' / 'harvest.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    first = cli.daily_plan(dt.date(2027, 1, 1))
    assert first == [(cli.ALL, None, 36000)] and cli.ALL[-1] == 'hub'  # full, Hub last
    weekday = cli.daily_plan(dt.date(2027, 1, 6))  # a Wednesday
    assert (('agol', 'cmr', 'hdx', 'hub'), 3, 7200) in weekday and not any('stac' in g for g, *_ in weekday)
    sunday = cli.daily_plan(dt.date(2027, 1, 3))
    assert any(set(g) == {'stac', 'ogm', 'gibs'} and since is None for g, since, _ in sunday)


def test_an_update_since_a_date_merges_and_asks_only_for_recent_records(tmp_path, monkeypatch):
    from yfinder import harvest_sources as hs
    old = [dict(sample(), id=f'hdx:{i}', title=f'Old {i}') for i in range(3)]
    (tmp_path / 'hdx.jsonl').write_text('\n'.join(map(json.dumps, old)) + '\n', encoding='utf-8')
    monkeypatch.setattr(hs.h, 'normalize', lambda source, record, **kw: record)
    asked = []

    def get(url, params=None, *a, **k):
        asked.append(params)
        return {'success': True, 'result': {'count': 1, 'results': [dict(sample(), id='hdx:1', title='Old 1, updated')]}}, {}
    job = hs.Harvester('hdx', tmp_path, since=1_800_000_000)
    monkeypatch.setattr(job, 'get', get)
    job.run()
    assert 'metadata_modified:[2027-01-15T08:00:00Z TO NOW]' in asked[0]['fq']
    cards = {c['id']: c['title'] for c in map(json.loads, (tmp_path / 'hdx.jsonl').read_text(encoding='utf-8').splitlines())}
    assert cards == {'hdx:0': 'Old 0', 'hdx:1': 'Old 1, updated', 'hdx:2': 'Old 2'}  # a finished update still merges
    assert hs.Harvester('stac', tmp_path, since=1_800_000_000).since is None  # STAC cannot ask for recent changes


def test_harvested_arcgis_layers_can_be_drawn_from_their_card(tmp_path, monkeypatch):
    from yfinder import agent, catalog as catalog_module
    layer = dict(sample(), id='agol:abc', source='ArcGIS Online', title='Bus stops',
                 service_url='https://services.arcgis.com/x/arcgis/rest/services/Stops/FeatureServer')
    image = dict(layer, id='agol:img', service_url='https://gis.example.gov/arcgis/rest/services/NAIP/ImageServer')
    assert catalog_module.card(layer)['map'] is True and catalog_module.card(image)['map'] is True
    assert agent.mappable(layer) and agent.mappable(image)
    _index(tmp_path, monkeypatch, [layer])
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: Catalog([]))
    asked = {}

    def query(url, bbox, *a, **k):
        asked['url'] = url
        return {'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'properties': {'name': 'Stop 1'}, 'geometry': {'type': 'Point', 'coordinates': [-72.9, 41.3]}}]}
    monkeypatch.setattr(agent.sources, 'arcgis_query', query)
    from yfinder import session
    session.LAYER_DIR = tmp_path / 'layers'
    s = session.get(None)
    res, events, _ = agent.h_map_catalog_layer(s, {'ref': 'agol:abc'})
    assert asked['url'].endswith('/FeatureServer') and events and events[0]['type'] == 'layer'


def test_index_browse_pages_and_skips_absent_values(tmp_path, monkeypatch):
    """A browse pages with an offset; a filter for a value no harvested card has (Yale access, tools) returns at once."""
    cards = [dict(sample(), id=f'test:{i}', url=f'https://example.com/{i}') for i in range(5)]
    p = tmp_path / 'cards.jsonl'
    p.write_text('\n'.join(map(json.dumps, cards)), encoding='utf-8')
    db = tmp_path / 'index.sqlite'
    build_index([p], db)
    ix = Index(db)
    assert [c['id'] for c in ix.search([], limit=2, offset=3)] == ['test:3', 'test:4']
    assert ix.values('kind') == {'dataset'} and 'yale' not in ix.values('access')
    opened = []
    real = Index.connect
    monkeypatch.setattr(Index, 'connect', lambda self: opened.append(1) or real(self))
    assert ix.search([], kind='tool') == [] and ix.search([], access='yale') == [] and opened == []


def test_warm_reads_the_filter_values_once_per_index_file(tmp_path, monkeypatch):
    from yfinder import catalog_index
    p = tmp_path / 'cards.jsonl'
    p.write_text(json.dumps(sample()), encoding='utf-8')
    db = tmp_path / 'index.sqlite'
    build_index([p], db)
    monkeypatch.setenv('YFINDER_CATALOG_INDEX', str(db))
    kinds, access = catalog_index.warm()
    assert kinds == {'dataset'} and access
    assert any(k[0] == str(db) for k in catalog_index._values_cache)

