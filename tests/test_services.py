import json
from urllib.parse import parse_qs, urlsplit

import pytest

from yfinder import catalog, sources


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    monkeypatch.setattr(sources, '_public_host', lambda h: h not in ('127.0.0.1', 'localhost', '10.0.0.1'))


def svc(kind, **kw):
    return dict({'kind': kind, 'url': 'https://example.org/service'}, **kw)


@pytest.mark.parametrize('kind', ['wms', 'wfs', 'oapif', 'wmts', 'xyz', 'arcgis_feature', 'arcgis_image', 'file'])
def test_drawable_service_kinds(kind):
    s = svc(kind, layer='roads')
    if kind in ('wmts', 'xyz'):
        s['url'] += '/{z}/{x}/{y}.png'
    elif kind == 'arcgis_feature':
        s['url'] = 'https://example.org/arcgis/rest/services/Roads/FeatureServer/0'
    elif kind == 'arcgis_image':
        s['url'] += '/ImageServer'
    assert catalog.drawable_service({'services': [s]})


def test_service_validation():
    from yfinder import services
    for u in ('http://example.org/a', 'https://127.0.0.1/a', 'https://u:p@example.org/a'):
        assert not services.usable(svc('file', **{'url': u}))
        assert not catalog.drawable_service({'services': [dict(kind='file', url=u)]})
    assert not services.usable(svc('wms'))
    assert not services.usable(svc('wmts'))
    assert not services.usable(svc('iiif'))


def test_templates_and_date_clamp():
    from yfinder import services
    t = services.raster(svc('wms', layer='a b', url='https://example.org/wms?token=public'))
    q = parse_qs(urlsplit(t['tiles'][0]).query)
    assert q['LAYERS'] == ['a b'] and q['token'] == ['public']
    assert q['BBOX'] == ['{bbox-epsg-3857}'] and q['SRS'] == ['EPSG:3857']
    assert 'exportImage?' in services.raster(svc('arcgis_image', url='https://example.org/ImageServer'))['tiles'][0]
    for kind in ('wmts', 'xyz'):
        s = svc(kind, url='https://example.org/{time}/{z}/{y}/{x}.png', time_start='2020-01-01',
                time_end='2021-12-31', time_default='2021-06-01', maxzoom=6)
        for want, date in [('2019-01-01', '2020-01-01'), ('2023-01-01', '2021-12-31'),
                           ('2020-08-03', '2020-08-03'), (None, '2021-06-01')]:
            t = services.raster(s, {'time_end': want})
            assert t['date'] == date and '/' + date + '/' in t['tiles'][0]
            assert t['maxzoom'] == 6


def test_static_tiles_do_not_claim_a_study_date():
    from yfinder import services
    t = services.raster(svc('wmts', url='https://example.org/{time}/{z}/{x}/{y}.png'), {'time_end': '2026-12-04'})
    assert '/default/' in t['tiles'][0] and not t.get('date')


@pytest.mark.parametrize('date,expected', [('2023-09-01', '2023-09-01'),
                                        ('2010-01-01', '2020-01-01'), (None, '2023-09-30')])
def test_catalog_map_date_preserves_study_window(monkeypatch, date, expected):
    from yfinder import agent
    from yfinder.session import Session
    card = dict(id='gibs:test', title='Dated imagery', services=[svc(
        'wmts', url='https://example.org/{time}/{z}/{y}/{x}.png',
        time_start='2020-01-01', time_end='2024-12-31')])
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: type('Catalog', (), {'get': lambda self, ref: card})())
    s = Session(sid='test-map-date')
    s.scope = dict(bbox=[7, 46, 9, 47], time_start='2023-08-01', time_end='2023-09-30')
    before = dict(s.scope)
    _, events, _ = agent.h_map_catalog_layer(s, dict(ref=card['id'], date=date))
    layer = next(e['layer'] for e in events if e['type'] == 'layer')
    assert layer['date'] == expected
    assert '/' + expected + '/' in layer['tiles'][0]
    assert s.scope == before


def test_catalog_map_rejects_invalid_date_before_drawing(monkeypatch):
    from yfinder import agent
    from yfinder.session import Session
    s = Session(sid='test-map-date')
    with pytest.raises(agent.ToolError, match='YYYY-MM-DD'):
        agent.h_map_catalog_layer(s, {'ref': 'gibs:test', 'date': '2023-02-31'})
    assert not s.layers


def test_preference():
    from yfinder import services
    entries = [svc('wms', layer='x'), svc('file'), svc('wfs', layer='x'), svc('oapif')]
    assert services.choose({'services': entries})['kind'] == 'oapif'
    assert services.choose({'type': 'Scanned maps', 'services': entries})['kind'] == 'wms'


def test_existing_image_and_kml_cards():
    from yfinder import services
    for link, kind in [('https://example.org/a/ImageServer', 'arcgis_image'),
                       ('https://example.org/a.kml', 'file')]:
        card = {'service_url': link}
        assert catalog.drawable_service(card)
        assert services.choose(card)['kind'] == kind


class Reply:
    def __init__(self, data=None, status=200, headers=None):
        self.data = data or {'type': 'FeatureCollection', 'features': []}
        self.status_code = status
        self.headers = headers or {}
        self.closed = False

    def iter_content(self, size):
        yield json.dumps(self.data).encode()

    def close(self):
        self.closed = True


@pytest.mark.parametrize('kind', ['wfs', 'oapif'])
def test_features_bbox_caps_and_clipping(monkeypatch, kind):
    from yfinder import services
    calls = []
    feats = [dict(type='Feature', geometry=dict(type='Point', coordinates=[i, i]), properties={}) for i in (1, 2, 20)]
    reply = Reply({'type': 'FeatureCollection', 'features': feats})
    def get(url, **kw):
        calls.append((url, kw))
        return reply
    monkeypatch.setattr(services.requests, 'get', get)
    fc = services.fetch_features(svc(kind, layer='roads'), [0, 0, 3, 3], max_features=1)
    assert len(fc['features']) == 1 and fc['features'][0]['geometry']['coordinates'] == [1, 1]
    url, kw = calls[0]
    assert not kw['allow_redirects'] and kw['stream'] and kw['timeout']
    q = kw['params']
    assert q['bbox'].startswith('0,0,3,3')
    if kind == 'wfs':
        assert q['typeNames'] == 'roads' and q['count'] == 1 and q['srsName'] == 'EPSG:4326'
    else:
        assert url.endswith('/items') and q['limit'] == 1
    assert reply.closed


@pytest.mark.parametrize('kind', ['wfs', 'oapif'])
def test_features_safety_redirects_sizes(monkeypatch, kind):
    from yfinder import services
    calls = []
    def get(url, **kw):
        calls.append(url)
        return Reply(status=302, headers={'Location': 'https://10.0.0.1/private'})
    monkeypatch.setattr(services.requests, 'get', get)
    with pytest.raises(ValueError):
        services.fetch_features(svc(kind, layer='a'), [0, 0, 1, 1])
    assert len(calls) == 1
    for u in ('http://example.org', 'https://127.0.0.1'):
        with pytest.raises(ValueError):
            services.fetch_features(dict(kind=kind, url=u, layer='a'), [0, 0, 1, 1])
    monkeypatch.setattr(services.requests, 'get', lambda *a, **k: Reply(headers={'Content-Length': '999999999'}))
    with pytest.raises(ValueError, match='large'):
        services.fetch_features(svc(kind, layer='a'), [0, 0, 1, 1])
    monkeypatch.setattr(services.requests, 'get', lambda *a, **k: Reply())
    with pytest.raises(ValueError, match='large'):
        services.fetch_features(svc(kind, layer='a'), [0, 0, 1, 1], max_bytes=2)


@pytest.mark.parametrize('kind', ['wfs', 'oapif'])
def test_feature_query_replaces_stale_parameters_and_survives_redirect(monkeypatch, kind):
    from yfinder import services
    asked = []
    def get(url, **kw):
        asked.append((url, kw['params']))
        return Reply(status=302, headers={'Location': 'https://example.org/new?limit=999999&token=ok'}) if len(asked) == 1 else Reply()
    monkeypatch.setattr(services.requests, 'get', get)
    services.fetch_features(svc(kind, layer='a', url='https://example.org/collection?REQUEST=GetCapabilities&bbox=old&token=ok&limit=999999'), [0, 0, 1, 1], max_features=7)
    for url, params in asked:
        query = parse_qs(urlsplit(url).query)
        assert 'bbox' not in query and query.get('token') == ['ok']
        assert params['bbox'].startswith('0,0,1,1')
        if kind == 'wfs':
            assert 'REQUEST' not in query and params['request'] == 'GetFeature'
        else:
            assert 'limit' not in query and params['limit'] == 7


@pytest.mark.parametrize('kind', ['arcgis_feature', 'oapif', 'wfs', 'file', 'wms', 'wmts', 'xyz', 'arcgis_image'])
def test_agent_dispatch_and_preview(monkeypatch, kind):
    from yfinder import agent, agent_tools, downloads, previews, services
    from yfinder.session import Session
    s = Session('test-services')
    s.scope = {'bbox': [0, 0, 3, 3], 'time_end': '2030-01-01'}
    entry = svc(kind, layer='roads')
    if kind == 'arcgis_feature':
        entry['url'] = 'https://example.org/arcgis/rest/services/Roads/FeatureServer/0'
    if kind == 'arcgis_image':
        entry['url'] += '/ImageServer'
    if kind in ('wmts', 'xyz'):
        entry.update(url='https://example.org/{time}/{z}/{x}/{y}.png', time_end='2024-03-05')
    card = dict(id='test:service', title='Test layer', services=[entry])
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: {'test:service': card})
    fc = dict(type='FeatureCollection', features=[dict(type='Feature', geometry=dict(type='Point', coordinates=[1, 1]), properties={})])
    calls = []
    monkeypatch.setattr(sources, 'arcgis_query', lambda *a, **kw: calls.append('arcgis_feature') or fc)
    monkeypatch.setattr(services, 'fetch_features', lambda sv, *a, **kw: calls.append(sv['kind']) or fc)
    layer = dict(id='mock', kind='geojson', title='test', n=1)
    monkeypatch.setattr(agent_tools, 'save_layer', lambda *a, **kw: dict(layer))
    monkeypatch.setattr(downloads, 'track', lambda *a: None)
    def add(*a, **kw):
        calls.append('file')
        return dict(layers=[dict(layer)], bytes=100, format='geojson', file='roads.geojson', notes=[])
    monkeypatch.setattr(downloads, 'add', add)
    res, events, _ = agent.h_map_catalog_layer(s, {'ref': card['id']})
    assert res['ok'] and events[0]['type'] == 'layer'
    if kind in services.RASTER:
        assert events[0]['layer']['kind'] == 'raster'
        if kind in ('wmts', 'xyz'):
            assert '2024-03-05' in events[0]['layer']['title']
    else:
        assert calls == [kind] and events[0]['layer']['kind'] == 'geojson'
    s.layers.clear()
    pv = previews.build(s, {'ref': card['id'], 'meta': card, 'role': 'core'})
    assert pv['status'] == 'ready' and pv['layers']


def test_agent_prefers_features(monkeypatch):
    from yfinder import agent, agent_tools
    from yfinder.session import Session
    entry = svc('arcgis_feature', url='https://example.org/arcgis/rest/services/Roads/FeatureServer/0')
    card = dict(id='test:choose', title='Roads', services=[svc('file'), entry, svc('wms', layer='roads')])
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: {'test:choose': card})
    calls = []
    monkeypatch.setattr(agent_tools, 'h_map_feature_service', lambda s, a: calls.append(a['url']) or ({}, [], ''))
    agent.h_map_catalog_layer(Session('choice'), {'ref': card['id']})
    assert calls == [entry['url']]


def test_map_button_files_use_download_rate_limit(monkeypatch):
    from yfinder import app as app_module, agent
    card = dict(id='test:file', title='Roads', services=[svc('file')])
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: {'test:file': card})
    monkeypatch.setattr(app_module, '_allow_download', lambda: 'Too many downloads')
    def never(*a, **kw):
        pytest.fail('Rate-limited Map request must not download')
    monkeypatch.setattr(agent, 'h_map_catalog_layer', never)
    client = app_module.create_app().test_client()
    response = client.post('/api/map_layer', json={'ref': card['id']})
    assert response.status_code == 429
def test_catalog_search_preserves_dataset_description(monkeypatch):
    from yfinder import agent
    from yfinder.session import Session
    item = dict(id='stac:country/water_3', title='water_3', source='STAC', kind='dataset',
                description='Wet and dry observations from satellite imagery across Australia.')
    class Catalog:
        def search(self, *args, **kwargs):
            return [item]
        def get(self, ref):
            return item
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: Catalog())
    result, _, _ = agent.h_search_catalog(Session(sid='search-description'), {'query': 'water Australia'})
    assert result['results'][0]['description'] == item['description']


def test_catalog_file_mapping_forwards_layer_choice(monkeypatch):
    from yfinder import agent, downloads
    from yfinder.session import Session
    card = dict(id='hdx:boundaries', title='Administrative boundaries', services=[svc('file')])
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: {'hdx:boundaries': card})
    calls = []
    def add(s, url, title, **kwargs):
        calls.append(kwargs)
        return dict(layers=[], bytes=100, format='shp', file='boundaries.zip', notes=[])
    monkeypatch.setattr(downloads, 'add', add)
    agent.h_map_catalog_layer(Session(sid='catalog-layer-choice'), dict(ref=card['id'], layer='admin1'))
    assert calls == [dict(select_layer='admin1', require_selection=True)]
    agent.h_map_catalog_layer(Session(sid='catalog-layer-inspect'), dict(ref=card['id'], layer=None))
    agent.h_map_catalog_layer(Session(sid='catalog-legacy-button'), dict(ref=card['id']))
    assert calls[1:] == [dict(select_layer=None, require_selection=True),
                         dict(select_layer=None, require_selection=False)]


def test_explicit_imagery_date_cannot_be_silently_ignored(monkeypatch):
    from yfinder import agent
    from yfinder.session import Session
    card = dict(id='ogm:static-wms', title='Unspecified-time imagery', services=[svc('wms', layer='image')])
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: {card['id']: card})
    s = Session(sid='explicit-date-static-service')
    s.scope = dict(bbox=[140, -38, 145, -35], time_start='1986', time_end='2022')
    with pytest.raises(agent.ToolError, match='date support'):
        agent.h_map_catalog_layer(s, dict(ref=card['id'], date='2022-11-01'))
    assert not s.layers and s.scope['time_end'] == '2022'


