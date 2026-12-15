"""Public catalog service validation, map templates and bounded feature requests."""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import re
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests

from . import licensed, sources, vector
from .geo import geojson_bbox, valid_bbox

KINDS = {'wms', 'wmts', 'xyz', 'arcgis_feature', 'arcgis_image', 'wfs', 'oapif', 'file', 'arcgis_vector', 'tilejson', 'ogc_vector', 'pmtiles'}
RASTER = {'wms', 'wmts', 'xyz', 'arcgis_image'}
MAX_BYTES = 12 * 1024 * 1024


def public_url(url, resolve=True):
    """An https URL without credentials on a public host. resolve=False checks the address only (no DNS lookup):
    enough to show a Map button or to hand a tile template to the browser; the server's own fetches resolve."""
    if not isinstance(url, str) or not url.startswith('https://') or len(url) > 4096 or licensed.blocked(url):
        return False
    try:
        u = urlsplit(url)
        _ = u.port
        if u.username or u.password or any(ord(c) < 32 for c in url) or not u.hostname:
            return False
        if resolve:
            return sources.safe_url(url)
        host = u.hostname.lower()
        if host == 'localhost' or host.endswith(('.localhost', '.local', '.internal')):
            return False
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return True
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified)
    except (ValueError, OSError):
        return False


def usable(s, resolve=True):
    if not isinstance(s, dict) or s.get('kind') not in KINDS or not public_url(s.get('url'), resolve):
        return False
    kind = s['kind']
    if kind in ('wms', 'wfs'):
        return isinstance(s.get('layer'), str) and bool(s['layer'].strip())
    if kind in ('wmts', 'xyz'):
        return all('{' + k + '}' in s['url'] for k in ('z', 'x', 'y'))
    if kind == 'arcgis_feature':
        return bool(sources.arcgis_layer_url(s['url']))
    if kind == 'arcgis_image':
        return bool(re.search(r'/ImageServer/?(?:\?.*)?$', s['url'], re.I))
    return True


def available(card, resolve=False):
    from .arcgis_access import blocked_reason
    if blocked_reason(card):
        return []
    entries = card.get('services') or []
    entries = entries if isinstance(entries, list) else []
    out = [s for s in entries[:6] if usable(s, resolve)]
    # Old harvested cards may retain a direct vector asset URL but predate the
    # services schema. Infer it without mutating the read-only catalog index.
    from .vector_tiles import detect
    direct_kind = detect(card.get('url'), card.get('type'))
    if direct_kind:
        direct = {'kind': direct_kind, 'url': card.get('url')}
        if usable(direct, resolve) and direct not in out:
            out.append(direct)
    legacy = card.get('service_url')
    if legacy:
        from .vector_tiles import detect
        kind = 'arcgis_feature'
        if detect(legacy, card.get('type')):
            kind = detect(legacy, card.get('type'))
        elif re.search(r'/ImageServer/?(?:\?.*)?$', str(legacy), re.I):
            kind = 'arcgis_image'
        elif urlsplit(str(legacy)).path.lower().endswith(('.kml', '.kmz')):
            kind = 'file'
        s = {'kind': kind, 'url': legacy}
        if usable(s, resolve) and s not in out:
            out.append(s)
    return out


def choose(card):
    # Features preserve attributes for analysis; imagery and scanned maps should retain their raster rendering.
    image = re.search(r'image|raster|scanned|\bmaps?\b|aerial|satellite', str(card.get('type', '')), re.I)
    image = image or 'scanned map' in str(card.get('title', '')).lower()
    order = (['wms', 'wmts', 'xyz', 'arcgis_image', 'arcgis_feature', 'oapif', 'wfs', 'file'] if image else
             ['arcgis_feature', 'oapif', 'wfs', 'file', 'wms', 'wmts', 'xyz', 'arcgis_image'])
    order += ['arcgis_vector', 'tilejson', 'ogc_vector', 'pmtiles']
    return min(available(card), key=lambda s: order.index(s['kind']), default=None)


def _date(value):
    try:
        value = str(value or '')
        if re.fullmatch(r'\d{4}', value):
            value += '-12-31'
        return dt.date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def selected_date(s, scope=None):
    if not any(s.get(k) for k in ('time_start', 'time_end', 'time_default')):
        return 'default'
    want = _date((scope or {}).get('time_end')) or _date(s.get('time_default')) or _date(s.get('time_end'))
    if not want:
        return s.get('time_default') or 'default'
    start, end = _date(s.get('time_start')), _date(s.get('time_end'))
    return min(max(want, start or want), end or want)


def _query(url, params):
    u = urlsplit(url)
    keys = {k.lower() for k in params}
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k.lower() not in keys]
    q.extend(params.items())
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode(q, safe='{},:'), ''))


def raster(s, scope=None):
    if not usable(s, resolve=False) or s['kind'] not in RASTER:  # the browser fetches the tiles, not this server
        raise ValueError('Not a usable public HTTPS image service')
    kind, url = s['kind'], s['url']
    date = selected_date(s, scope) if '{time}' in url else None
    if kind in ('xyz', 'wmts'):
        tile = url.replace('{time}', date) if date else url
    elif kind == 'arcgis_image':
        u = urlsplit(url)
        url = urlunsplit((u.scheme, u.netloc, u.path.rstrip('/') + '/exportImage', u.query, ''))
        tile = _query(url, dict(bbox='{bbox-epsg-3857}', bboxSR=3857, imageSR=3857,
                                size='256,256', format='png', f='image'))
    else:
        version = s.get('version') or '1.1.1'
        params = dict(SERVICE='WMS', REQUEST='GetMap', VERSION=version, LAYERS=s['layer'], STYLES='',
                      FORMAT=s.get('format') or 'image/png', TRANSPARENT='true', WIDTH=256, HEIGHT=256,
                      BBOX='{bbox-epsg-3857}')
        params['CRS' if version.startswith('1.3') else 'SRS'] = 'EPSG:3857'
        tile = _query(url, params)
    out = dict(tiles=[tile], minzoom=int(s.get('minzoom', 0)), maxzoom=int(s.get('maxzoom', 18)))
    if date and date != 'default':
        out['date'] = date
    return out


def wmts_preview(url, item):
    """Read one bounded WMTS capabilities document; use only Web Mercator matrices."""
    import xml.etree.ElementTree as ET
    from .stac import fetch_json
    blob = fetch_json(url, timeout=5, raw=True)
    try:
        root = ET.fromstring(blob)
    except ET.ParseError as e:
        raise ValueError('Invalid WMTS capabilities') from e
    ns = {'w':'http://www.opengis.net/wmts/1.0', 'o':'http://www.opengis.net/ows/1.1'}
    matrices = {m.findtext('o:Identifier', '', ns): m for m in root.findall('.//w:Contents/w:TileMatrixSet', ns)
                if any(c in m.findtext('o:SupportedCRS', '', ns) for c in ('3857','900913'))}
    layers = root.findall('.//w:Contents/w:Layer', ns)
    selected = [l for l in layers if l.findtext('o:Identifier', '', ns) in (item.get('scene_id'), item.get('collection'))]
    if not selected and len(layers) == 1:
        selected = layers
    for layer in selected:
        matrix = next((l.findtext('w:TileMatrixSet', '', ns) for l in layer.findall('w:TileMatrixSetLink', ns)
                       if l.findtext('w:TileMatrixSet', '', ns) in matrices), None)
        if matrix is None:
            continue
        ids = [m.findtext('o:Identifier', '', ns) for m in matrices[matrix].findall('w:TileMatrix', ns)]
        # Arbitrary matrix identifiers cannot be substituted with XYZ zooms.
        if not ids or ids != [str(i) for i in range(len(ids))]:
            continue
        resource = next((r for r in layer.findall('w:ResourceURL', ns) if r.get('resourceType') == 'tile'
                         and r.get('format') in ('image/png','image/jpeg')), None)
        style = layer.findtext('w:Style/o:Identifier', 'default', ns)
        if resource is not None:
            tile = resource.get('template', '')
            for key, value in dict(TileMatrixSet=matrix, TileMatrix='{z}', TileCol='{x}', TileRow='{y}', Style=style).items():
                tile = tile.replace('{'+key+'}',value)
            tile = urljoin(url,tile)
            if public_url(tile, resolve=False):
                return dict(tiles=[tile], minzoom=0, maxzoom=min(20,len(ids)-1))
    return None


def fetch_features(s, bbox, max_features=2000, max_bytes=MAX_BYTES):
    """One bounded page in CRS84, clipped even if a server ignores bbox/count. No unbounded pagination."""
    if not usable(s) or s['kind'] not in ('wfs', 'oapif'):
        raise ValueError('Only public HTTPS WFS and OGC API Features collections can be queried')
    if not valid_bbox(bbox):
        raise ValueError('Set a study area to fetch features')
    cap = min(4000, max(1, int(max_features)))
    byte_cap = min(MAX_BYTES, max(1, int(max_bytes)))
    box = ','.join(str(v) for v in bbox)
    url = s['url']
    if s['kind'] == 'wfs':
        params = dict(service='WFS', version='2.0.0', request='GetFeature', typeNames=s['layer'],
                      outputFormat='application/json', srsName='EPSG:4326', bbox=box + ',urn:ogc:def:crs:OGC:1.3:CRS84', count=cap)
    else:
        u = urlsplit(url)
        path = u.path.rstrip('/')
        if not path.endswith('/items'):
            path += '/items'
        url = urlunsplit((u.scheme, u.netloc, path, u.query, ''))
        params = dict(f='json', bbox=box, limit=cap)
    started = time.monotonic()
    try:
        for hop in range(6):
            if not public_url(url):
                raise ValueError('Service redirected to a host that is not allowed')
            if time.monotonic() - started > 45:
                raise ValueError('Service response timed out')
            u = urlsplit(url)
            controlled = {k.lower() for k in params} | {'count', 'maxfeatures', 'limit', 'startindex', 'offset'}
            query = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k.lower() not in controlled]
            request_url = urlunsplit((u.scheme, u.netloc, u.path, urlencode(query), ''))
            r = requests.get(request_url, params=params, headers=sources.HEADERS, stream=True,
                             timeout=(10, 30), allow_redirects=False)
            try:
                if r.status_code in (301, 302, 303, 307, 308):
                    url = urljoin(url, r.headers.get('Location', ''))
                    continue
                if r.status_code != 200:
                    raise ValueError(f'Service answered {r.status_code}')
                if int(r.headers.get('Content-Length') or 0) > byte_cap:
                    raise ValueError('Service response is too large')
                chunks, size = [], 0
                for chunk in r.iter_content(65536):
                    size += len(chunk)
                    if size > byte_cap:
                        raise ValueError('Service response is too large')
                    if time.monotonic() - started > 45:
                        raise ValueError('Service response timed out')
                    chunks.append(chunk)
                data = json.loads(b''.join(chunks))
                if not isinstance(data, dict) or data.get('type') != 'FeatureCollection' or not isinstance(data.get('features'), list):
                    raise ValueError('Service did not return a GeoJSON FeatureCollection')
                features = []
                for f in data['features']:
                    if not isinstance(f, dict) or not isinstance(f.get('geometry'), dict):
                        continue
                    fb = geojson_bbox(f['geometry'])
                    if fb and not (fb[2] < bbox[0] or fb[0] > bbox[2] or fb[3] < bbox[1] or fb[1] > bbox[3]):
                        features.append(f)
                        if len(features) >= cap:
                            break
                fc, _, _ = vector.slim(features, bbox)
                return fc or {'type': 'FeatureCollection', 'features': []}
            finally:
                r.close()
        raise ValueError('Too many service redirects')
    except (requests.RequestException, json.JSONDecodeError) as e:
        raise ValueError(f'Could not read service GeoJSON: {type(e).__name__}') from e
