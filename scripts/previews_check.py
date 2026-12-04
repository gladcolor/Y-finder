"""Time-limited, read-only network checks using the harvested catalog. Never calls a model.

python scripts/previews_check.py [--screenshots]
Writes evidence to runtime/previews_check. Set YFINDER_CATALOG_INDEX to a read-only index.
"""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.update(YFINDER_MODEL_CHECK='0', YFINDER_PREVIEWS='0', YFINDER_BROWSER='0', YFINDER_JANITOR='0',
                  YFINDER_LINKCHECK='0', YFINDER_EXPLORE_MODEL='0')
from yfinder import cog, stac, vector_tiles, services, session
from yfinder.catalog_index import sqlite3

OUT = ROOT / 'runtime' / 'previews_check'
OUT.mkdir(parents=True, exist_ok=True)


def tile_coord(bbox, z=10):
    lon, lat = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    lat = max(-85, min(85, lat))
    return z, int((lon + 180) / 360 * 2**z), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2**z)


def catalogs(db):
    cases = [
        ('data.geo.admin.ch', 'ch.swisstopo.swissimage-dop10', [7.35,46.9,7.5,47.0], '2020-01-01/2026-12-01'),
        ('New Zealand Imagery', '01GK2DPV3T9PC8C9QG7FH1GQDQ', [176.05,-37.80,176.43,-37.62], '2022-01-01/2022-12-31'),
        ('New Zealand Elevation', '01HQMAFJ2C1TGPNP15QVVT42JX', [168.57,-45.19,168.96,-44.91], '2016-01-01/2016-12-31'),
        ('OpenTopography Raster DEM Data Catalog', 'OTSDEM.012012.26911.1', [-115,46.47,-114.64,46.62], '2000-01-01/2026-12-01'),
        ('WorldPop STAC API', 'ABW', [-70.07,12.41,-69.86,12.63], '2020-01-01/2025-12-31'),
        ('Capella Space Open Data', 'capella-open-data-abidjan', [-4.2,5.1,-3.8,5.5], '2020-01-01/2026-12-01'),
        ('Digital Earth Australia', 'ga_ls8c_ard_3', [149,-35.6,149.4,-35.1], '2023-01-01/2023-12-31'),
        ('FedEO Clearinghouse', None, [7,46,8,47], '2020-01-01/2020-12-31'),
        ('Copernicus Data Space Ecosystem', 'sentinel-2-l1c', [7,46,8,47], '2023-06-01/2023-06-10'),
        ('Earth Search', 'sentinel-2-c1-l2a', [7,46,8,47], '2023-06-01/2023-06-10'),
        ('Maxar Open Data Catalog (ARD format)', 'BayofBengal-Cyclone-Mocha-May-23', [91.8,19.9,93,21.7], '2023-05-01/2023-05-31'),
        ('CBERS and Amazonia-1 on AWS', 'CBERS4-MUX', [-48,-16,-47,-15], '2021-01-01/2023-12-31')]
    results = []
    for source, cid, box, when in cases:
        cards = [json.loads(r[0]) for r in db.execute('select payload from cards where source=?', ('STAC: '+source,))]
        card = next((c for c in cards if c['stac']['collection'] == cid), cards[0] if cards else None)
        started = time.monotonic()
        row = dict(catalog=source, ref=card['id'] if card else None, bbox=box, datetime=when, path='none')
        try:
            if not card: raise ValueError('No harvested card')
            rows = stac.search(card, box, when, None, 8)
            row['items'] = len(rows)
            if not rows: raise ValueError('No matching scenes within bounded search')
            s = session.get(None)
            for it in rows: s.stac_items[it['id']] = it
            it = rows[min(5, len(rows)-1)] if source == 'New Zealand Elevation' else rows[0]
            p = stac.preview(s, it)
            row['selected_path'] = p['preview_path']
            z,x,y = tile_coord(it['bbox'], 15 if source.startswith('New Zealand') or source == 'data.geo.admin.ch' else 8)
            t0 = time.perf_counter(); cpu = time.process_time()
            if p['preview_path'] == 'COG':
                raw = cog.tile(s, p['key'], z,x,y)
            elif p.get('tiles'):
                url = p['tiles'][0].replace('{z}',str(z)).replace('{x}',str(x)).replace('{y}',str(y))
                r = stac.requests.get(url, timeout=8); r.raise_for_status(); raw=r.content
            else:
                r = stac.requests.get(p['image'], timeout=8); r.raise_for_status(); raw=r.content
            if not raw: raise ValueError('Empty preview response')
            row.update(path=p['preview_path'], tile_bytes=len(raw), tile_seconds=round(time.perf_counter()-t0,3),
                       cpu_seconds=round(time.process_time()-cpu,3), scene=it['scene_id'])
            name = source.replace(' ', '_').replace('/', '_')
            (OUT / (name + '.png')).write_bytes(raw)
            layer = dict(id='check-' + str(len(results)), kind='raster', title=card['title'] + ' ('+p['preview_path']+')',
                         source=source, **p)
            layer['map_only'] = True
            row['layer'] = layer
            row['sid'] = s.sid
            row['item'] = it
        except Exception as e:
            row['reason'] = type(e).__name__ + ': ' + str(e)[:240]
        row['seconds'] = round(time.monotonic()-started,2)
        results.append(row)
        print(json.dumps({k:v for k,v in row.items() if k not in ('item','layer')},ensure_ascii=False),flush=True)
        (OUT/'catalogs.json').write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding='utf-8')
    return results


def vectors(db):
    groups = {k: [] for k in vector_tiles.KINDS}
    # Legacy index payloads need inference; do not mutate the live index.
    query = "select payload from cards where payload like '%VectorTileServer%' or payload like '%.pmtiles%' or payload like '%tilejson%' or payload like '%ogc_vector%'"
    counts = {k:0 for k in groups}
    for (raw,) in db.execute(query):
        card = json.loads(raw)
        candidates = card.get('services', []) + [{'url':card.get('service_url') or card.get('url'), 'kind': None}]
        for sv in candidates:
            kind = sv.get('kind') if sv.get('kind') in groups else vector_tiles.detect(sv.get('url'), card.get('type'))
            if kind:
                counts[kind] += 1
                if len(groups[kind]) < 10: groups[kind].append((card, dict(sv, kind=kind)))
                break
    result=[]
    for kind, cards in sorted(groups.items()):
        if not cards:
            result.append(dict(kind=kind, available=counts[kind], status='No harvested cards of this kind in supplied index'))
        for card, sv in cards:
            row=dict(kind=kind, ref=card['id'], title=card['title'], url=sv['url'], available=counts[kind])
            try:
                style=vector_tiles.style(sv)
                if style.get('pmtiles'):
                    r=stac.requests.get(sv['url'],headers={'Range':'bytes=0-126'},timeout=5)
                    if r.status_code != 206 or not r.content.startswith(b'PMTiles'): raise ValueError('No PMTiles range header')
                else:
                    src=next(iter(style['sources'].values()))
                    template=src['tiles'][0]
                    z,x,y=tile_coord(card.get('bbox') or [-180,-70,180,70],max(10,src.get('minzoom',0)))
                    url=template.replace('{z}',str(z)).replace('{x}',str(x)).replace('{y}',str(y))
                    r=stac.requests.get(url,timeout=5);r.raise_for_status()
                    if not r.content or r.headers.get('Content-Type','').startswith(('text/','application/json')):
                        raise ValueError('No nonempty vector tile at check coordinate')
                row['status']='style and tile fetched (browser drawing checked separately)'
                row['layer']=dict(id='vector-check-'+str(len(result)),kind='vector_tiles',title=card['title'],source=card['source'],
                                  bbox=card.get('bbox'),vector_style=style,map_only=True)
            except Exception as e: row['status']=type(e).__name__+': '+str(e)[:200]
            result.append(row);print(json.dumps({k:v for k,v in row.items() if k!='layer'}),flush=True)
    (OUT/'vectors.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result


def screenshots(rows, vectors):
    import threading
    from werkzeug.serving import make_server
    from yfinder.app import create_app
    from playwright.sync_api import sync_playwright
    srv=make_server('127.0.0.1',0,create_app(),threaded=True)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader'])
        page=browser.new_page(viewport={'width':1500,'height':950})
        errors=[]
        tile_responses=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('response',lambda r:tile_responses.append({'url':r.url,'status':r.status}) if '/api/cog/' in r.url else None)
        page.goto(f'http://127.0.0.1:{srv.server_port}/',wait_until='domcontentloaded')
        page.wait_for_function('window.YF?.state.mapReady',timeout=60000)
        page.evaluate("()=>{YF.checkErrors=[];YF.map.on('error',e=>YF.checkErrors.push(String(e.error?.message||e.error||'map error')))}")
        if page.locator('body').evaluate("b=>b.classList.contains('wide')"): page.click('#btnWide')
        chosen=[]
        for source in ('data.geo.admin.ch','New Zealand Elevation'):
            row=next((r for r in rows if r['catalog']==source and r.get('layer')),None)
            if row: chosen.append((source,row['layer']))
        vt=next((r for r in vectors if r.get('layer')),None)
        if vt: chosen.append(('vector_tiles',vt['layer']))
        for name, layer in chosen:
            tile_responses.clear()
            page.evaluate('''async d=>{for(const id of [...YF.state.layers.keys()])YF.removeLayer(id);
                await YF.addLayer(d); const b=d.bbox; YF.map.fitBounds([[b[0],b[1]],[b[2],b[3]]],{duration:0,padding:45});}''',layer)
            page.wait_for_timeout(1000)
            try: page.wait_for_function('YF.map.areTilesLoaded()',timeout=45000)
            except Exception: pass
            page.wait_for_timeout(1000)
            page.screenshot(path=str(OUT/(name+'.map.png')))
            check=page.evaluate('''()=>({layers:[...YF.state.layers.values()].map(e=>({id:e.d.id,ids:e.ids})),rendered:YF.map.queryRenderedFeatures().length})''')
            (OUT/(name+'.browser.json')).write_text(json.dumps(dict(check=check,errors=errors,tiles=tile_responses),indent=2))
        for row in vectors:
            if not row.get('layer'): continue
            try:
                layer=row['layer']
                page.evaluate('YF.checkErrors=[]')
                page.evaluate('''async d=>{for(const id of [...YF.state.layers.keys()])YF.removeLayer(id);
                  const e=await YF.addLayer(d); if(!e)throw new Error('Layer could not be added');
                  const b=e.d.bbox; if(!b)throw new Error('No layer bounds');
                  YF.map.fitBounds([[b[0],b[1]],[b[2],b[3]]],{duration:0,padding:45});}''',layer)
                page.wait_for_timeout(3500)
                check=page.evaluate('''id=>{const e=YF.state.layers.get(id);return e ? {style_layers:e.ids.length,
                  rendered:YF.map.queryRenderedFeatures({layers:e.ids}).length} : {style_layers:0,rendered:0}}''',layer['id'])
                row['browser']=check
                row['drawn']=check['rendered']>0
                map_errors=page.evaluate('YF.checkErrors')
                if not row['drawn']: row['browser_reason']='; '.join(map_errors[:3]) or 'No visible features at harvested extent after 3.5 seconds'
            except Exception as e: row['browser_reason']=str(e)[:200]
        (OUT/'vectors.json').write_text(json.dumps(vectors,indent=2),encoding='utf-8')
        browser.close()
    srv.shutdown()


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--screenshots',action='store_true')
    parser.add_argument('--screenshots-only',action='store_true');args=parser.parse_args()
    if args.screenshots_only:
        rows=json.loads((OUT/'catalogs.json').read_text(encoding='utf-8'))
        v=json.loads((OUT/'vectors.json').read_text(encoding='utf-8'))
        for row in rows:
            if not row.get('item') or not row.get('layer'): continue
            s=session.get(None);it=row['item'];s.stac_items[it['id']]=it
            row['layer'].update(stac.preview(s,it))
        screenshots(rows,v)
    else:
        path=os.environ['YFINDER_CATALOG_INDEX'].replace('\\','/')
        db=sqlite3.connect('file:'+path+'?mode=ro',uri=True)
        rows=catalogs(db); v=vectors(db)
        if args.screenshots: screenshots(rows,v)
