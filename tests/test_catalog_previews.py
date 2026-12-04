import io
import json
import threading
from pathlib import Path

import pytest

from yfinder import sources, services
from yfinder.session import Session


def test_api_and_static_search(monkeypatch):
    from yfinder import stac
    item = json.loads((Path(__file__).parent / 'fixtures' / 'preview_item.json').read_text())
    seen = []
    def fetch(url, **kw):
        seen.append((url, kw))
        if url.endswith('/collection.json'):
            return {'id': 'dem', 'links': [{'rel': 'item', 'href': 'item.json'}]}
        if url.endswith('/item.json'):
            return item
        if url.endswith('/collections/dem'):
            return {'id': 'dem', 'summaries': {'eo:cloud_cover': {}},
                    'links': [{'rel': 'root', 'href': 'https://example.org/api'}]}
        if url.endswith('/api'):
            return {'links': [{'rel': 'search', 'href': 'search', 'method': 'POST'}]}
        return {'features': [item]}
    monkeypatch.setattr(stac, 'fetch_json', fetch)
    for url in ['https://example.org/api/collections/dem', 'https://example.org/collection.json']:
        rows = stac.search({'id': 'stac:test/dem', 'stac': {'url': url, 'collection': 'dem'}},
                           [7, 46, 8, 47], '2020-01-01/2024-12-31', 30, 4)
        assert len(rows) == 1 and rows[0]['assets']['elevation']['href'].startswith('https://')
        assert rows[0]['catalog_ref'] == 'stac:test/dem'
    assert any('query' in kw.get('body', {}) for _, kw in seen)
    assert not stac.search({'stac': {'url': 'https://example.org/collection.json'}},
                           [0, 0, 1, 1], None, None, 2)
    relative={**item,'links':[{'rel':'self','href':'https://example.org/collections/dem/items/scene'}],
              'assets':{'data':{'href':'../dem.tif'}}}
    normalized=stac.item_summary(relative,'https://example.org/search',{'id':'stac:test/dem'})
    assert normalized['assets']['data']['href']=='https://example.org/collections/dem/dem.tif'


def test_preview_choice_and_session(monkeypatch):
    from yfinder import stac, cog
    monkeypatch.setattr(services, 'public_url', lambda u, resolve=True: u.startswith('https://example.org/'))
    monkeypatch.setattr(cog, 'probe_asset', lambda a: None)
    s = Session('test')
    it = json.loads((Path(__file__).parent / 'fixtures' / 'preview_item.json').read_text())
    it = stac.item_summary(it, 'https://example.org/item.json', {'id': 'stac:test/dem'})
    s.stac_items[it['id']] = it
    p = stac.preview(s, it)
    assert p['preview_path'] == 'COG' and 'url=' not in p['tiles'][0]
    assert 'key=' in p['tiles'][0] and p['colormap'] == 'terrain'
    assert cog.lookup(s, p['key'])['href'] == it['assets']['elevation']['href']
    with pytest.raises(ValueError):
        cog.register(s, {**it, 'id': 'invented'}, 'elevation')
    it['tilejson'] = 'https://example.org/tilejson.json'
    monkeypatch.setattr(sources, 'stac_tiles', lambda _: {'tiles': ['https://example.org/{z}/{x}/{y}.png']})
    assert stac.preview(s, it)['preview_path'] == 'own tiles'
    it.pop('tilejson'); it['assets'].pop('elevation')
    assert stac.preview(s, it)['preview_path'] == 'thumbnail'


@pytest.mark.parametrize('url', ['http://example.org/a.tif', 'https://127.0.0.1/a.tif', 'https://10.0.0.1/a.tif'])
def test_cog_bad_urls(url):
    from yfinder import cog
    with pytest.raises(ValueError):
        cog.validate_asset({'href': url})


def test_signin_not_attempted(monkeypatch):
    from yfinder import cog, stac
    monkeypatch.setattr(cog.requests, 'get', lambda *a, **k: pytest.fail('must not request sign-in asset'))
    with pytest.raises(ValueError, match='needs an account'):
        cog.validate_asset({'href': 'https://download.dataspace.copernicus.eu/file.tif'})
    it={'assets':{'thumbnail':{'href':'https://example.org/thumb.png','auth:refs':['login']}},'bbox':[0,0,1,1]}
    with pytest.raises(ValueError,match='needs an account'):
        stac.preview(Session('account'),it)


def test_redirect_private_and_size(monkeypatch):
    from yfinder import cog
    monkeypatch.setattr(services, 'public_url', lambda u, resolve=True: u.startswith('https://example.org/'))
    class R:
        status_code = 302
        headers = {'Location': 'https://127.0.0.1/private'}
        def close(self): pass
    monkeypatch.setattr(cog.requests, 'get', lambda *a, **kw: R())
    with pytest.raises(ValueError):
        cog.RangeFile('https://example.org/a.tif').read(32)
    with pytest.raises(ValueError):
        cog.RangeFile('https://example.org/a.tif').read(cog.MAX_READ_BYTES + 1)


def test_vector_kinds_and_relative_style(monkeypatch):
    from yfinder import vector_tiles, harvest, catalog
    monkeypatch.setattr(sources, '_public_host', lambda _: True)
    for kind in ('arcgis_vector', 'tilejson', 'ogc_vector', 'pmtiles'):
        url = 'https://example.org/a.pmtiles' if kind == 'pmtiles' else 'https://example.org/VectorTileServer'
        service = {'kind': kind, 'url': url}
        assert harvest.service_links([service]) and catalog.drawable_service({'services': [service]})
    monkeypatch.setattr(vector_tiles, 'fetch_json', lambda u: {
        'version': 8, 'sources': {'esri': {'type': 'vector', 'url': '../../'}},
        'sprite': '../sprites/sprite', 'glyphs': '../fonts/{fontstack}/{range}.pbf',
        'layers': [{'id': 'roads', 'source': 'esri', 'source-layer': 'roads', 'type': 'line'}]}
        if 'root.json' in u else {'tiles': ['tile/{z}/{y}/{x}.pbf']})
    style = vector_tiles.style({'kind': 'arcgis_vector', 'url': 'https://example.org/VectorTileServer'})
    assert style['sources']['esri']['tiles'][0].startswith('https://example.org/')
    assert style['glyphs'].startswith('https://example.org/')
    plain = vector_tiles.plain(['roads', 'buildings'], ['https://example.org/{z}/{x}/{y}.pbf'])
    assert {l['type'] for l in plain['layers']} == {'fill', 'line', 'circle'}


def test_cog_endpoint_and_tiny_cog(monkeypatch, tmp_path):
    import numpy as np
    import rasterio
    from rasterio.transform import from_bounds
    from yfinder import cog, session
    from yfinder.app import create_app
    path = tmp_path / 'tiny.tif'
    with rasterio.open(path, 'w', driver='COG', width=256, height=256, count=1,
                       dtype='uint16', crs='EPSG:4326', transform=from_bounds(-180, -85, 180, 85, 256, 256)) as ds:
        ds.write(np.arange(65536, dtype='uint16').reshape(1, 256, 256))
    raw = path.read_bytes()
    class R:
        status_code = 206
        def __init__(self, lo, hi):
            self.data = raw[lo:hi+1]
            self.headers = {'Content-Range': f'bytes {lo}-{lo+len(self.data)-1}/{len(raw)}'}
        def iter_content(self, _): yield self.data
        def close(self): pass
    def get(url, **kw):
        assert kw['allow_redirects'] is False
        lo, hi = map(int, kw['headers']['Range'][6:].split('-'))
        return R(lo, min(hi, len(raw)-1))
    monkeypatch.setattr(services, 'public_url', lambda u, resolve=True: u.startswith('https://example.org/'))
    monkeypatch.setattr(cog.requests, 'get', get)
    s = session.get(None)
    it = {'id': 'tiny', 'catalog_ref': 'stac:test/dem', 'assets': {'dem': {'href': 'https://example.org/tiny.tif'}}}
    s.stac_items['tiny'] = it
    p = cog.register(s, it, 'dem')
    app = create_app().test_client()
    url = f'/api/cog/0/0/0.png?sid={s.sid}&key={p["key"]}'
    resp = app.get(url)
    assert resp.status_code == 200, resp.data
    assert resp.data.startswith(b'\x89PNG') and len(resp.data) < cog.MAX_OUTPUT_BYTES
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as pool:
        parallel=list(pool.map(lambda x:cog.tile(s,p['key'],1,x,0),(0,1)))
    assert all(tile.startswith(b'\x89PNG') for tile in parallel)
    assert app.get(url + '&url=https://example.org/other.tif').status_code == 400
    assert app.get(url.replace(p['key'], 'wrong')).status_code == 404
    session.reset(s.sid)
    assert app.get(url).status_code == 404


def test_cog_concurrency_timeout_and_cache(monkeypatch):
    from yfinder import cog
    s = Session('limits')
    s.cog_assets = {'one': {'href': 'https://example.org/a.tif'}}
    active, maximum = 0, 0
    entered = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    def render(*_):
        nonlocal active, maximum
        with lock:
            active += 1; maximum = max(maximum, active)
            if active == 2: entered.set()
        release.wait(5)
        with lock: active -= 1
        return b'png'
    monkeypatch.setattr(cog, '_render', render)
    threads = [threading.Thread(target=cog.tile, args=(s, 'one', 2, i, 0)) for i in (0, 1)]
    for t in threads: t.start()
    assert entered.wait(2)
    with pytest.raises(ValueError, match='busy'):
        cog.tile(s, 'one', 2, 2, 0)
    release.set()
    for t in threads: t.join()
    assert maximum == 2
    monkeypatch.setattr(cog, '_render', lambda *_: pytest.fail('must use cache'))
    assert cog.tile(s, 'one', 2, 0, 0) == b'png'
    monkeypatch.setattr(cog, '_render', lambda *_: b'x' * (cog.MAX_OUTPUT_BYTES + 1))
    with pytest.raises(ValueError, match='size'):
        cog.tile(s, 'one', 2, 3, 0)
    monkeypatch.setattr(cog, '_render', lambda *_: release.wait(0.1) or b'png')
    release.clear()
    monkeypatch.setattr(cog, 'TILE_SECONDS', 0.01)
    with pytest.raises(ValueError, match='timed out'):
        cog.tile(s, 'one', 3, 0, 0)
    release.set()


def test_static_limits(monkeypatch):
    from yfinder import stac
    calls = []
    def fetch(url, **kw):
        calls.append(url)
        return {'links': [{'rel': 'child', 'href': f'https://example.org/{len(calls)}'}]}
    monkeypatch.setattr(stac, 'fetch_json', fetch)
    assert not stac.search({'stac': {'url': 'https://example.org/start'}}, [0, 0, 1, 1])
    assert len(calls) <= stac.MAX_PAGES


def test_collection_identity_and_post_pagination(monkeypatch):
    from yfinder import stac, harvest
    monkeypatch.setattr(sources, '_public_host', lambda _: True)
    card = harvest.normalize('stac', {'type':'Collection', 'id':'wanted', 'title':'Wanted',
        'links':[{'rel':'root','href':'https://example.org/catalog.json'}]},
        document_url='https://example.org/wanted/collection.json',root='https://example.org/catalog.json')
    assert card['stac']['url'] == 'https://example.org/wanted/collection.json'
    assert card['stac']['root'] == 'https://example.org/catalog.json'
    fixture = json.loads((Path(__file__).parent/'fixtures'/'preview_item.json').read_text())
    def fetch(url, **kw):
        if url.endswith('/collection'):
            return {'type':'Collection','id':'wanted','links':[{'rel':'search','href':'https://example.org/search','method':'POST'}]}
        if kw.get('body',{}).get('token'):
            return {'features':[{**fixture,'collection':'wanted'}]}
        return {'features':[], 'links':[{'rel':'next','href':url,'method':'POST','body':{'token':'next'},'merge':True}]}
    monkeypatch.setattr(stac,'fetch_json',fetch)
    rows=stac.search({'id':'stac:test/wanted','stac':{'url':'https://example.org/collection','collection':'wanted'}}, [7,46,8,47])
    assert len(rows)==1
    def wrong(url, **kw):
        return {**fixture,'collection':'other'}
    monkeypatch.setattr(stac,'fetch_json',wrong)
    assert not stac.search({'id':'stac:test/wanted','stac':{'url':'https://example.org/item','collection':'wanted'}},[7,46,8,47])


def test_wmts_and_tilejson_previews(monkeypatch):
    from yfinder import stac
    xml = b'''<Capabilities xmlns="http://www.opengis.net/wmts/1.0" xmlns:o="http://www.opengis.net/ows/1.1"><Contents>
    <Layer><o:Identifier>dem</o:Identifier><Style><o:Identifier>default</o:Identifier></Style>
    <TileMatrixSetLink><TileMatrixSet>merc</TileMatrixSet></TileMatrixSetLink>
    <ResourceURL resourceType="tile" format="image/png" template="https://example.org/{TileMatrix}/{TileCol}/{TileRow}.png"/></Layer>
    <TileMatrixSet><o:Identifier>merc</o:Identifier><o:SupportedCRS>EPSG:3857</o:SupportedCRS>
    <TileMatrix><o:Identifier>0</o:Identifier></TileMatrix></TileMatrixSet></Contents></Capabilities>'''
    monkeypatch.setattr(stac, 'fetch_json', lambda *a, **k: xml if k.get('raw') else {'tiles':['./{z}/{x}/{y}.png']})
    monkeypatch.setattr(sources, '_public_host', lambda _: True)
    it = {'collection':'dem','bbox':[0,0,1,1], 'links':[{'rel':'wmts','href':'https://example.org/wmts.xml'}]}
    p=stac.preview(Session('wmts'),it)
    assert p['preview_path']=='own tiles' and p['tiles']==['https://example.org/{z}/{x}/{y}.png']
    t=sources.stac_tiles('https://example.org/test-unique/tilejson.json')
    assert t['tiles']==['https://example.org/test-unique/{z}/{x}/{y}.png']


def test_failed_cog_falls_back_to_thumbnail(monkeypatch):
    from yfinder import stac, cog
    monkeypatch.setattr(sources, '_public_host', lambda _: True)
    s=Session('fallback')
    it=stac.item_summary(json.loads((Path(__file__).parent/'fixtures'/'preview_item.json').read_text()),
                         'https://example.org/item',{'id':'stac:test/dem'})
    s.stac_items[it['id']]=it
    def broken(_): raise ValueError('No range support')
    monkeypatch.setattr(cog,'probe_asset',broken)
    assert stac.preview(s,it)['preview_path']=='thumbnail'
    def timeout(_): raise stac.requests.Timeout('network stalled')
    monkeypatch.setattr(cog,'probe_asset',timeout)
    assert stac.preview(s,it)['preview_path']=='thumbnail'


def test_mosaic_catalog_identity(monkeypatch):
    from yfinder import agent
    s=Session('identity');s.scope={'bbox':[0,0,2,1]}
    a=dict(id='a',collection='dem',catalog_ref='stac:one/dem',bbox=[0,0,1,1],datetime='2022-01-01T00:00:00Z')
    b=dict(a,id='b',catalog_ref='stac:two/dem',bbox=[1,0,2,1])
    s.stac_items={'a':a,'b':b}
    assert not agent._mosaic_partners(s,a)


def test_cache_eviction_and_expired_session(monkeypatch):
    from yfinder import cog, session
    import time
    s=Session('eviction');s.cog_assets={'key':{'href':'https://example.org/a.tif'}}
    cog._cleanup(s);s.cog_assets={'key':{'href':'https://example.org/a.tif'}}
    with cog._lock:
        cog._cache.clear();cog._cache_bytes=0
    monkeypatch.setattr(cog,'CACHE_BYTES',5)
    calls=[]
    monkeypatch.setattr(cog,'_render',lambda entry,z,x,y: calls.append(x) or b'png')
    cog.tile(s,'key',2,0,0);cog.tile(s,'key',2,1,0);cog.tile(s,'key',2,0,0)
    assert calls==[0,1,0] and cog._cache_bytes<=5
    s.last=time.time()-session.SESSION_TTL-1
    with pytest.raises(ValueError,match='expired'): cog.tile(s,'key',2,0,0)
    cog._cleanup(s)


def test_metadata_redirect_and_size(monkeypatch):
    from yfinder import stac
    monkeypatch.setattr(services,'public_url',lambda u,resolve=True: u.startswith('https://example.org/'))
    calls=[]
    class R:
        status_code=302
        headers={'Location':'https://127.0.0.1/secret'}
        def close(self): pass
    def request(*a,**kw):
        assert not kw['allow_redirects'];calls.append(a);return R()
    monkeypatch.setattr(stac.requests,'request',request)
    with pytest.raises(ValueError,match='public HTTPS'): stac.fetch_json('https://example.org/start')
    assert len(calls)==1


def test_vector_normalizers_and_ogc(monkeypatch):
    from yfinder import harvest, vector_tiles
    monkeypatch.setattr(sources,'_public_host',lambda _: True)
    c=harvest.normalize('agol',{'id':'abc','title':'Roads','type':'Vector Tile Service','extent':[[0,0],[1,1]],
                              'url':'https://example.org/VectorTileServer'})
    assert c['services']==[{'kind':'arcgis_vector','url':'https://example.org/VectorTileServer'}]
    assert vector_tiles.detect('https://example.org/a.pmtiles')=='pmtiles'
    assert services.choose({'url':'https://example.org/a.pmtiles'})['kind']=='pmtiles'
    assert vector_tiles.detect('https://example.org/tiles','application/vnd.mapbox-vector-tile')=='ogc_vector'
    monkeypatch.setattr(vector_tiles,'fetch_json',lambda u:{'vector_layers':[{'id':'roads'}],
        'links':[{'rel':'item','type':'application/vnd.mapbox-vector-tile','href':'./{tileMatrix}/{tileRow}/{tileCol}.pbf'}]})
    style=vector_tiles.style({'kind':'ogc_vector','url':'https://example.org/tiles'})
    assert style['sources']['data']['tiles']==['https://example.org/{z}/{y}/{x}.pbf']


def test_tilejson_style_relative_file_paths(monkeypatch):
    from yfinder import vector_tiles
    monkeypatch.setattr(sources,'_public_host',lambda _: True)
    monkeypatch.setattr(vector_tiles,'fetch_json',lambda _: {'tiles':['../tiles/{z}/{x}/{y}.pbf']})
    d={'sources':{'data':{'type':'vector','url':'./maps/index.json'}},
       'layers':[{'id':'roads','source':'data','source-layer':'roads','type':'line'}]}
    out=vector_tiles.resolve(d,'https://example.org/style.json')
    assert out['sources']['data']['tiles']==['https://example.org/tiles/{z}/{x}/{y}.pbf']
