"""Access is based on real item metadata, never on public sharing alone."""
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from yfinder import catalog, harvest, previews, services
from yfinder.catalog_index import Index, build_index

FIXTURES = Path(__file__).parent / 'fixtures' / 'harvest'


def item(name):
    return json.loads((FIXTURES / ('arcgis_' + name + '.json')).read_text(encoding='utf-8'))


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(harvest.sources, '_public_host', lambda host: True)
    def no_network(*a, **kw):
        pytest.fail('Unexpected network request')
    monkeypatch.setattr(requests, 'get', no_network)


@pytest.mark.parametrize('source', ['agol', 'hub'])
@pytest.mark.parametrize('name,expected', [('subscriber', 'request'), ('naip', 'request'),
                                          ('premium_clean', 'paid'), ('premium', 'paid'), ('ordinary', 'open')])
def test_normalizer_uses_real_keywords(source, name, expected):
    raw = item(name)
    record = {'id': raw['id'], 'properties': raw} if source == 'hub' else raw
    card = harvest.normalize(source, record)
    assert card['access_class'] == expected
    if expected != 'open':
        assert card['access_evidence']
        assert 'organizational account' in card['access']
        assert ('uses credits' in card['access']) == (expected == 'paid')
    else:
        assert card['access'] == 'Public service; check license terms'


def test_premium_wins_and_unrelated_keywords_are_not_restrictions():
    raw = item('ordinary')
    raw['typeKeywords'] = ['Requires Subscription', 'Requires Credits']
    card = harvest.normalize('agol', raw)
    assert card['access_class'] == 'paid'
    assert card['access_evidence'] == raw['typeKeywords']
    raw['typeKeywords'] = ['source-embedded-premium-default-site', 'Not Requires Credits']
    assert harvest.normalize('agol', raw)['access_class'] == 'open'


def test_index_repairs_ids_and_hub_service_aliases(tmp_path):
    from yfinder.arcgis_access import labels, service_key
    raw = item('subscriber')
    old = harvest.normalize('agol', raw)
    old.update(access_class='open', access='Public service; check license terms')
    old.pop('access_evidence', None)
    alias = dict(old, id='hub:another-item_0', source='ArcGIS Hub', service_url=raw['url'] + '/0')
    ordinary = harvest.normalize('agol', item('ordinary'))
    other = dict(alias, id='stac:unrelated', source='STAC: unrelated')
    path = tmp_path / 'agol.jsonl'
    path.write_text('\n'.join(map(json.dumps, [old, alias, ordinary, other])), encoding='utf-8')
    overlay = {'checked_at': '2026-12-04', 'items': [dict(id=raw['id'], service_url=raw['url'], **labels(raw))]}
    op = tmp_path / 'arcgis_access.json'
    op.write_text(json.dumps(overlay), encoding='utf-8')
    db = tmp_path / 'index.sqlite'
    assert build_index([path], db)['total'] == 4
    ix = Index(db)
    assert ix.get(old['id'])['access_class'] == 'request'
    assert ix.get(alias['id'])['access_class'] == 'request'
    assert ix.get(alias['id'])['access_checked_at'] == '2026-12-04'
    assert ix.get(other['id'])['access_class'] == 'open'
    assert [c['id'] for c in ix.search([], access='open')] == [ordinary['id'], other['id']]
    assert not catalog.card(ix.get(alias['id'])).get('map')
    assert catalog.card(ix.get(alias['id']))['access_evidence'] == ['Requires Subscription']
    assert service_key(raw['url'] + '/?f=json') == service_key(raw['url'])


@pytest.mark.parametrize('name', ['subscriber', 'premium_clean'])
def test_restricted_cards_cannot_draw_or_preview(name, monkeypatch):
    from yfinder import agent
    card = harvest.normalize('agol', item(name))
    assert not catalog.drawable_service(card)
    assert not catalog.card(card).get('map')
    assert services.available(card) == []
    assert services.choose(card) is None
    s = SimpleNamespace(layers=[], scope={})
    result = previews.build(s, {'ref': card['id'], 'meta': card})
    assert result['status'] == 'none' and 'organizational account' in result['note']
    assert not s.layers
    monkeypatch.setattr(agent.catalog_mod, 'load', lambda: SimpleNamespace(get=lambda ref: card))
    assert not agent.mappable(card)
    with pytest.raises(agent.ToolError, match='organizational account'):
        agent.h_map_catalog_layer(s, {'ref': card['id']})


def test_web_item_preview_checks_fetched_keywords(monkeypatch):
    monkeypatch.setattr(requests, 'get', lambda *a, **kw: SimpleNamespace(json=lambda: item('subscriber')))
    result = previews._arcgis(SimpleNamespace(scope={}), {'ref': 'web'}, {'url': 'https://www.arcgis.com/home/item.html?id=' + item('subscriber')['id']})
    assert result['status'] == 'none' and 'organizational account' in result['note']


def test_failed_refresh_preserves_overlay(tmp_path):
    from yfinder.arcgis_access import refresh
    op = tmp_path / 'arcgis_access.json'
    previous = b'{"checked_at":"2026-01-01","items":[]}'
    op.write_bytes(previous)
    def fail(url, params):
        raise requests.Timeout('offline')
    assert refresh(tmp_path, get=fail, pause=0)['status'] == 'kept'
    assert op.read_bytes() == previous


def test_refresh_complete_atomic_and_weekly(tmp_path):
    from yfinder.arcgis_access import refresh
    calls = []
    def get(url, params):
        calls.append(params)
        if url.endswith('portals/self'):
            return {'livingAtlasGroupQuery': 'title:"LAW Search" AND owner:esri'}
        if url.endswith('community/groups'):
            return {'results': [{'id': '47dd57c9a59d458c86d3d6b978560088'}]}
        return {'total': 2, 'results': [item('subscriber'), item('premium_clean')], 'nextStart': -1}
    result = refresh(tmp_path, get=get, pause=0, today=dt.date(2026, 12, 4))
    assert result['status'] == 'updated'
    assert result['classes'] == {'request': 1, 'paid': 1}
    saved = json.loads((tmp_path / 'arcgis_access.json').read_text(encoding='utf-8'))
    assert saved['checked_at'] == '2026-12-04' and len(saved['items']) == 2
    assert 'access:public' in calls[-1]['q']
    assert refresh(tmp_path, get=get, pause=0, today=dt.date(2026, 12, 5))['status'] == 'current'
    assert len(calls) == 3


@pytest.mark.parametrize('failure', ['cap', 'api_error', 'partial', 'loop', 'unclassified'])
def test_incomplete_refresh_never_replaces_snapshot(tmp_path, failure):
    from yfinder.arcgis_access import refresh
    op = tmp_path / 'arcgis_access.json'
    previous = b'{"checked_at":"2026-01-01","items":[]}'
    op.write_bytes(previous)
    def get(url, params):
        if failure == 'api_error':
            return {'error': {'code': 500}}
        if url.endswith('portals/self'):
            return {'livingAtlasGroupQuery': 'title:"LAW Search"'}
        if url.endswith('community/groups'):
            return {'results': [{'id': '47dd57c9a59d458c86d3d6b978560088'}]}
        return {'total': 5, 'results': [item('ordinary' if failure == 'unclassified' else 'subscriber')], 'nextStart': 1 if failure == 'loop' else 2 if failure == 'cap' else -1}
    assert refresh(tmp_path, get=get, pause=0, max_requests=3)['status'] == 'kept'
    assert op.read_bytes() == previous
