"""Public service metadata survives harvesting without accepting unsafe links."""
import json
from pathlib import Path

import pytest

from yfinder import harvest as h

FIXTURES = Path(__file__).parent / 'fixtures' / 'harvest'


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    monkeypatch.setattr(h.sources, '_public_host', lambda host: host not in ('127.0.0.1', 'localhost'))


def test_ogm_service_references():
    record = json.loads((FIXTURES / 'ogm_services.json').read_text(encoding='utf-8'))
    refs = json.loads(record['dct_references_s'])
    refs['http://schema.org/downloadUrl'] = [{'url': 'https://example.com/data.zip', 'label': 'Shapefile'}]
    record['dct_references_s'] = json.dumps(refs)
    card = h.normalize('ogm', record, repo='mit')
    assert {s['kind'] for s in card['services']} == {'wms', 'wfs', 'file'}
    assert all(s.get('layer') == record['gbl_wxsIdentifier_s'] for s in card['services'] if s['kind'] in ('wms', 'wfs'))
    assert all(s['url'].startswith('https://') for s in card['services'])
    record['dct_references_s'] = json.dumps({'http://www.opengis.net/def/serviceType/ogc/wms': 'http://example.com/wms', 'http://schema.org/url': 'https://example.com'})
    assert h.normalize('ogm', record)['services'] == []


def test_hdx_geodata_resources_keep_format_and_limit():
    record = json.loads((FIXTURES / 'hdx_services.json').read_text(encoding='utf-8'))
    card = h.normalize('hdx', record)
    assert card['services'] and all(s['kind'] == 'file' for s in card['services'])
    assert any(s['format'] == 'geojson' for s in card['services'])
    record['resources'] = [{'url': 'https://example.com/%s.csv' % i, 'format': 'CSV'} for i in range(9)]
    record['resources'] += [{'url': 'http://example.com/bad.geojson', 'format': 'GeoJSON'}, {'url': 'https://127.0.0.1/data.geojson', 'format': 'GeoJSON'}]
    services = h.normalize('hdx', record)['services']
    assert len(services) == 6
    record['resources'] = [{'url': 'https://example.com/data.csv', 'format': 'CSV', 'has_coordinates': False}]
    assert not h.normalize('hdx', record)['services']


@pytest.mark.parametrize('source', ['agol', 'hub'])
@pytest.mark.parametrize('suffix,kind', [('ImageServer', 'arcgis_image'), ('FeatureServer/2', 'arcgis_feature'), ('MapServer/1', 'arcgis_feature'), ('data.kml', 'file')])
def test_arcgis_extra_service_types(source, suffix, kind):
    props = {'title': 'Public data', 'extent': [[-74, 40], [-72, 42]], 'url': 'https://example.com/arcgis/rest/services/test/' + suffix, 'type': 'KML' if kind == 'file' else 'Image Service'}
    record = {'id': 'public', 'properties': props} if source == 'hub' else dict(props, id='public')
    c = h.normalize(source, record)
    assert c['services'][0]['kind'] == kind
    if kind == 'file':
        assert c['services'][0]['format'] == 'kml'


def test_gibs_capabilities_and_metadata():
    records = list(h.parse_gibs_capabilities((FIXTURES / 'gibs.xml').read_bytes()))
    assert len(records) == 3
    cards = [h.normalize('gibs', r) for r in records]
    assert len({c['url'] for c in cards}) == len(cards)
    assert all(c['id'].startswith('gibs:') and c['source'] == 'NASA GIBS' for c in cards)
    assert all(c['access'] == 'Open (no account)' and c['bbox'] for c in cards)
    for c in cards:
        service = c['services'][0]
        assert service['kind'] == 'wmts'
        assert all(token in service['url'] for token in ('{time}', '{z}', '{x}', '{y}'))
        assert service['maxzoom'] >= 0 and service['tilematrixset']
        assert service['format'] in ('image/png', 'image/jpeg')
        if service.get('time_start'):
            assert c['t0'] == int(service['time_start'][:4])
            assert c['t1'] == int(service['time_end'][:4])


def test_hub_uploaded_kml_without_url():
    record = {'id': 'a' * 32, 'properties': {'title': 'Uploaded KML', 'type': 'KML', 'extent': [[-74, 40], [-72, 42]]}}
    card = h.normalize('hub', record)
    assert card['services'] == [{'kind': 'file', 'url': 'https://www.arcgis.com/sharing/rest/content/items/' + 'a' * 32 + '/data', 'format': 'kml'}]


def test_ogm_scanned_maps_keep_imagery_type_and_older_identifiers():
    record = json.loads((FIXTURES / 'ogm_services.json').read_text(encoding='utf-8'))
    record['layer_slug_s'] = record.pop('id')
    record['dc_title_s'] = record.pop('dct_title_s')
    record['layer_id_s'] = record.pop('gbl_wxsIdentifier_s')
    record['gbl_resourceClass_sm'] = ['Maps']
    card = h.normalize('ogm', record)
    assert card['type'] == 'Scanned maps'
    assert card['services'][0]['layer'] == record['layer_id_s']
