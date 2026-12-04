"""Resolve public vector tile metadata to a self-contained MapLibre style."""
from __future__ import annotations

import copy
from urllib.parse import urljoin, urlsplit

from . import services
from .stac import fetch_json

KINDS = {'arcgis_vector', 'tilejson', 'ogc_vector', 'pmtiles'}


def detect(url, typ='', metadata=None):
    path = str(url).split('?')[0].lower()
    typ = str(typ).lower()
    if '/vectortileserver' in path:
        return 'arcgis_vector'
    if path.endswith('.pmtiles') or 'pmtiles' in typ:
        return 'pmtiles'
    if (metadata or {}).get('vector_layers') or 'tilejson' in typ or 'tilejson' in path:
        return 'tilejson'
    if ('tiles' in typ and ('vector' in typ or 'mapbox' in typ or 'protobuf' in typ)) or ('/tiles' in path and any(t in typ for t in ('mapbox-vector-tile', 'protobuf'))):
        return 'ogc_vector'
    return None


def plain(names, tiles=None, url=None):
    src = {'type': 'vector', **({'url': url} if url else {'tiles': tiles})}
    layers = []
    for name in names[:100]:
        for kind, geom, paint in [('fill', 'Polygon', {'fill-color': '#367b9c', 'fill-opacity': 0.45}),
                                  ('line', 'LineString', {'line-color': '#246380', 'line-width': 1.5}),
                                  ('circle', 'Point', {'circle-color': '#247a92', 'circle-radius': 3})]:
            layers.append({'id': str(name) + '-' + kind, 'type': kind, 'source': 'data', 'source-layer': str(name),
                           'filter': ['==', ['geometry-type'], geom], 'paint': paint})
    return {'version': 8, 'sources': {'data': src}, 'layers': layers}


def _url(base, href):
    result = urljoin(base, href)
    if not services.public_url(result, resolve=False):
        raise ValueError('Vector style contains a non-public HTTPS URL')
    return result


def resolve(doc, base):
    doc = copy.deepcopy(doc)
    for name, src in list(doc.get('sources', {}).items())[:20]:
        if src.get('type') != 'vector':
            raise ValueError('Only vector sources are supported in a vector tile style')
        if src.get('url'):
            tjurl = _url(base, src.pop('url'))
            tj = fetch_json(tjurl + ('&f=pjson' if '?' in tjurl else '?f=pjson'))
            if not tj.get('tiles'):
                raise ValueError('Vector source has no tile templates')
            tile_base = tjurl.rstrip('/') + '/' if urlsplit(tjurl).path.rstrip('/').lower().endswith('vectortileserver') else tjurl
            src.update(tiles=[_url(tile_base, t) for t in tj['tiles'][:4]],
                       minzoom=tj.get('minzoom', 0), maxzoom=min(24, tj.get('maxzoom', 22)))
        else:
            src['tiles'] = [_url(base, t) for t in src.get('tiles', [])[:4]]
    if len(doc.get('sources', {})) > 20 or len(doc.get('layers', [])) > 1000:
        raise ValueError('Vector style exceeds source or layer limit')
    for key in ('glyphs', 'sprite'):
        if isinstance(doc.get(key), str):
            doc[key] = _url(base, doc[key])
        elif key in doc:
            raise ValueError('Unsupported vector style resource format')
    sources = doc.get('sources', {})
    doc['layers'] = [l for l in doc.get('layers', []) if l.get('source') in sources
                     and l.get('type') in ('fill', 'line', 'circle', 'symbol', 'fill-extrusion')]
    if not doc['layers']:
        raise ValueError('Vector style has no drawable layers')
    return doc


def style(s):
    if not services.usable(s):
        raise ValueError('Vector service must use public HTTPS')
    kind, url = s['kind'], s['url']
    if kind == 'arcgis_vector':
        root = url.rstrip('/') + '/resources/styles/root.json'
        return resolve(fetch_json(root), root)
    if kind == 'pmtiles':
        # Header and metadata are fetched by the vendored browser protocol. Plain
        # style layers are constructed after getMetadata() returns vector_layers.
        return {'version': 8, 'sources': {'data': {'type': 'vector', 'url': 'pmtiles://' + url}},
                'layers': [], 'pmtiles': url}
    d = fetch_json(url)
    own = next((l['href'] for l in d.get('links', []) if l.get('rel') in ('style', 'stylesheet') and l.get('href')), None)
    if own:
        root = _url(url, own)
        return resolve(fetch_json(root), root)
    if d.get('version') == 8 and 'sources' in d:
        return resolve(d, url)
    if kind == 'ogc_vector' and not d.get('tiles'):
        links = [l for l in d.get('links', []) if l.get('rel') in ('item', 'tile', 'tiles')
                 and any(t in l.get('type', '') for t in ('mapbox-vector-tile', 'protobuf'))]
        tiles = [l['href'].replace('{tileMatrix}', '{z}').replace('{tileRow}', '{y}').replace('{tileCol}', '{x}') for l in links]
        d['tiles'] = tiles
        d['vector_layers'] = d.get('vector_layers') or ([{'id': s['layer']}] if s.get('layer') else [])
    names = [v['id'] for v in d.get('vector_layers', []) if v.get('id')]
    if not names or not d.get('tiles'):
        raise ValueError('Service does not publish vector_layers and tile templates')
    out = plain(names, [_url(url, t) for t in d['tiles'][:4]])
    for key in ('minzoom', 'maxzoom', 'bounds', 'attribution', 'scheme'):
        if key in d:
            out['sources']['data'][key] = d[key]
    matrix = str(d.get('tileMatrixSetURI') or '')
    if matrix and not any(k in matrix for k in ('WebMercator', '3857', 'GoogleMapsCompatible')):
        raise ValueError('Only Web Mercator vector tile matrices are supported')
    return out
