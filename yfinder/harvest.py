"""Normalizers for public catalog metadata. Missing metadata stays unknown."""
from __future__ import annotations

from contextlib import closing
import html
import json
import math
import re
import unicodedata
from urllib.parse import urlparse
from urllib.parse import quote

from . import sources
from .geo import valid_bbox


def text(value, limit=400):
    value = html.unescape(str(value or ''))
    value = re.sub(r'<[^>]*>', ' ', value)
    value = ''.join(c for c in value if not unicodedata.category(c).startswith('C') or c in '\n\t')
    value = re.sub(r'\s+', ' ', value).strip()
    return value if len(value) <= limit else value[:limit].rsplit(' ', 1)[0] + '...'


def description(value):
    value = html.unescape(str(value or ''))
    value = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', value)
    value = re.sub(r'[#*_`>|]', '', value)
    return text(value)


def url(value):
    if not isinstance(value, str) or len(value) > 4096 or any(unicodedata.category(c).startswith('C') for c in value):
        return None
    try:
        p = urlparse(value)
        _ = p.port  # reject malformed or out-of-range ports before storing the link
        if p.username or p.password or p.scheme not in ('http', 'https'):
            return None
        return value if sources.safe_url(value) else None
    except (ValueError, OSError):
        return None


def bbox(value):
    if not isinstance(value, (list, tuple)) or any(isinstance(v, bool) for v in value):
        return None
    if len(value) == 6:  # STAC / GeoJSON 3D bounds: min x/y/z, max x/y/z
        value = [value[i] for i in (0, 1, 3, 4)]
    if valid_bbox(value):
        return [float(v) for v in value]
    return None


def years(value):
    ys = [int(y) for y in re.findall(r'(?<!\d)(\d{4})(?!\d)', str(value or ''))]
    # Climate projections routinely extend to 2100 or 2300; reject sentinels,
    # not legitimate future coverage.
    ys = [y for y in ys if 1000 <= y <= 3000]
    return (min(ys), max(ys)) if ys else (None, None)


def envelope(value):
    m = re.search(r'ENVELOPE\s*\(([^)]+)\)', str(value), re.I)
    if m:
        try:
            w, e, n, s = map(float, m.group(1).split(','))
            return bbox([w, s, e, n])
        except ValueError:
            pass
    return None


def union_boxes(boxes):
    boxes = [normalized for b in boxes if (normalized := bbox(b))]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)] if boxes else None


def resolution(value):
    vals = []
    def walk(v):
        if isinstance(v, dict):
            unit = str(v.get('Unit', 'Meters')).lower()
            for k, x in v.items():
                if k in ('XDimension', 'YDimension', 'HorizontalResolution', 'minimum', 'maximum'):
                    try:
                        factor = 1000 if 'kilo' in unit else 1 if unit in ('meters', 'meter', 'm') else None
                        if factor:
                            vals.append(float(x) * factor)
                    except (TypeError, ValueError):
                        pass
                elif isinstance(x, (dict, list)):
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, (float, int)):
            vals.append(float(v))
    walk(value)
    vals = [v for v in vals if math.isfinite(v) and 0 < v < 1e8]
    return min(vals) if vals else None


def version_key(value):
    return tuple((1, int(p)) if p.isdigit() else (0, p.lower()) for p in re.findall(r'\d+|[^\d]+', str(value or '')))


def latest_cmr(path):
    """Compact on disk, retaining one highest-version eligible collection per short name."""
    from .catalog_index import sqlite3
    path = __import__('pathlib').Path(path)
    staging = path.with_suffix('.versions.sqlite')
    staging.unlink(missing_ok=True)
    dropped = 0
    with closing(sqlite3.connect(staging)) as db:
        db.execute('CREATE TABLE latest(name TEXT PRIMARY KEY, version TEXT, payload TEXT)')
        with path.open(encoding='utf-8') as f:
            for line in f:
                c = json.loads(line)
                if str(c.get('url', '')).startswith('https://www.earthdata.nasa.gov/data/catalog/C'):
                    c['url'] = 'https://search.earthdata.nasa.gov/search?p=' + quote(str(c.get('concept_id') or c['id'][4:]), safe='')
                    line = json.dumps(c, ensure_ascii=False)
                name = c.get('short_name') or c['id']
                old = db.execute('SELECT version FROM latest WHERE name=?', (name,)).fetchone()
                if old:
                    dropped += 1
                    if version_key(c.get('version')) <= version_key(old[0]):
                        continue
                db.execute('INSERT OR REPLACE INTO latest VALUES(?,?,?)', (name, c.get('version'), line.strip()))
        tmp = path.with_suffix('.latest.jsonl')
        with tmp.open('w', encoding='utf-8') as out:
            for row in db.execute('SELECT payload FROM latest ORDER BY name'):
                out.write(row[0] + '\n')
    tmp.replace(path)
    staging.unlink(missing_ok=True)
    return dropped


def normalize(source, r, **ctx):
    c = dict(kind='dataset', title='', provider='', description='', keywords=[], source='',
             access='Check source terms', access_class='unknown', url=None, region='', bbox=None,
             t0=None, t1=None, time='', res_m=None, res_source='', type='Dataset')
    if source == 'stac':
        if r.get('type') != 'Collection':
            return None
        cid = text(r.get('id'), 500)
        if not cid:
            return None
        c.update(id=f"stac:{ctx.get('catalog_slug', 'catalog')}/{cid}", title=r.get('title') or cid,
                 description=r.get('description'), source='STAC: ' + ctx.get('catalog_title', 'Catalog'),
                 provider=', '.join(p.get('name', '') for p in r.get('providers', [])), keywords=r.get('keywords', []))
        links = r.get('links', [])
        c['url'] = next((l.get('href') for rel in ('self', 'about', 'root') for l in links if l.get('rel') == rel and url(l.get('href'))), ctx.get('root'))
        c['bbox'] = union_boxes(r.get('extent', {}).get('spatial', {}).get('bbox', []))
        intervals = r.get('extent', {}).get('temporal', {}).get('interval', [])
        intervals = [i for i in intervals if isinstance(i, list) and len(i) == 2]
        starts = [years(i[0])[0] for i in intervals]
        ends = [years(i[1])[1] for i in intervals]
        c['t0'] = min(starts) if starts and all(y is not None for y in starts) else None
        c['t1'] = max(ends) if ends and all(y is not None for y in ends) else None
        summaries = r.get('summaries', {})
        bands = r.get('eo:bands') or summaries.get('eo:bands', [])
        c['res_m'] = resolution(r.get('gsd') or summaries.get('gsd') or [b.get('gsd') for b in bands if isinstance(b, dict)])
        c['res_source'] = 'STAC gsd' if c['res_m'] else ''
        c['license'] = text(r.get('license'))
        c['access_class'] = 'open' if r.get('license') not in (None, '', 'proprietary', 'various') else 'unknown'
        c['access'] = 'License: ' + (c['license'] or 'check source')
        c['stac'] = {'collection': cid, 'url': c['url']}
    elif source in ('agol', 'hub'):
        p = r.get('properties', {}) if source == 'hub' else r
        cid = r.get('id') or p.get('id')
        if not cid:
            return None
        extent = p.get('extent')
        if isinstance(extent, dict):
            from .geo import geojson_bbox
            extent = geojson_bbox(extent)
        if isinstance(extent, list) and len(extent) == 2 and isinstance(extent[0], list):
            extent = extent[0] + extent[1]
        service = p.get('url') or p.get('serviceUrl')
        if not url(service):
            service = next((l.get('href') for l in r.get('links', []) if l.get('rel') in ('download', 'service', 'enclosure') and url(l.get('href'))), None)
        if not url(service) or not bbox(extent):
            return None
        c.update(id=f'{source}:{cid}', title=p.get('title') or p.get('name'), provider=p.get('orgName') or p.get('source') or p.get('orgId') or p.get('owner'),
                 description=p.get('description') or p.get('snippet'), keywords=p.get('tags') or p.get('keywords') or [],
                 source='ArcGIS Online' if source == 'agol' else 'ArcGIS Hub', bbox=extent,
                 url='https://www.arcgis.com/home/item.html?id=' + str(cid), service_url=service,
                 type=p.get('type') or 'Service', access='Public service; check license terms', access_class='open')
        if p.get('orgId'):
            c['publishing_org_id'] = text(p['orgId'])
    elif source == 'cmr':
        u = r.get('umm', r)
        meta = r.get('meta', {})
        links = [x for x in u.get('RelatedUrls', []) if x.get('Type') in ('GET DATA', 'GET SERVICE', 'VIEW RELATED INFORMATION') and url(x.get('URL'))]
        access_links = [x for x in links if x.get('Type') in ('GET DATA', 'GET SERVICE')]
        try:
            granule_count = max(0, int(meta.get('granule-count') or 0))
        except (TypeError, ValueError, OverflowError):
            granule_count = 0
        has_granules = meta.get('has-granules') is True or granule_count > 0
        if not access_links and not has_granules:
            return None
        cid = meta.get('concept-id')
        if not cid:
            return None
        c.update(id=f'cmr:{cid}', title=u.get('EntryTitle') or u.get('ShortName'), description=u.get('Abstract'),
                 provider=meta.get('provider-id'), source='NASA Earthdata', concept_id=cid,
                 short_name=u.get('ShortName'), version=u.get('Version'), keywords=[x.get('ScienceKeyword', x.get('Category', '')) for x in u.get('ScienceKeywords', [])],
                 url=next((x['URL'] for x in links if x.get('Type') == 'VIEW RELATED INFORMATION'),
                          f'https://search.earthdata.nasa.gov/search?p={quote(str(cid), safe="")}'),
                 access='Free Earthdata login', access_class='request')
        c['has_granules'] = has_granules
        c['granule_count'] = granule_count
        c['access_url'] = access_links[0]['URL'] if access_links else None
        rects = u.get('SpatialExtent', {}).get('HorizontalSpatialDomain', {}).get('Geometry', {}).get('BoundingRectangles', [])
        c['bbox'] = union_boxes([[b.get('WestBoundingCoordinate'), b.get('SouthBoundingCoordinate'), b.get('EastBoundingCoordinate'), b.get('NorthBoundingCoordinate')] for b in rects])
        temporals = u.get('TemporalExtents', [])
        c['t0'], c['t1'] = years(temporals)
        if any(t.get('EndsAtPresentFlag') or any(not rr.get('EndingDateTime') for rr in t.get('RangeDateTimes', [])) for t in temporals):
            c['t1'] = None
        c['res_m'] = resolution(u.get('SpatialExtent', {}).get('HorizontalSpatialDomain', {}).get('ResolutionAndCoordinateSystem', {}).get('HorizontalDataResolution', {}))
        c['res_source'] = 'CMR HorizontalDataResolution' if c['res_m'] else ''
        c['download_url'] = next((x['URL'] for x in links if x.get('Type') == 'GET DATA'), None)
    elif source == 'hdx':
        if not r.get('name') or r.get('private') or r.get('state', 'active') != 'active':
            return None
        org = r.get('organization') or {}
        c.update(id='hdx:' + str(r.get('name')), title=r.get('title'), description=r.get('notes'),
                 source='HDX', provider=org.get('title') or org.get('name'), keywords=[t.get('name') for t in r.get('tags', [])],
                 url='https://data.humdata.org/dataset/' + str(r.get('name')), region=', '.join(g.get('title') or g.get('name', '') for g in r.get('groups', [])),
                 access='Public; ' + str(r.get('license_title') or 'check license'), access_class='open')
        c['t0'], c['t1'] = years(r.get('dataset_date'))
        spatial = r.get('spatial')
        if spatial:
            try:
                from .geo import geojson_bbox
                c['bbox'] = geojson_bbox(json.loads(spatial) if isinstance(spatial, str) else spatial)
            except (ValueError, TypeError, KeyError):
                pass
    elif source == 'ogm':
        def val(*keys):
            v = next((r[k] for k in keys if r.get(k)), '')
            return ', '.join(map(str, v)) if isinstance(v, list) else v
        cid = val('id', 'layer_slug_s', 'uuid')
        refs = val('dct_references_s')
        try:
            refs = json.loads(refs) if isinstance(refs, str) else refs
        except (ValueError, TypeError):
            refs = {}
        link = next((v for v in refs.values() if url(v)), None)
        if not cid or not link:
            return None
        rights = text(val('dct_accessRights_s', 'dc_rights_s')).lower()
        restricted = rights == 'restricted'
        c.update(id=f"ogm:{ctx.get('repo', 'unknown')}/{cid}", title=val('dct_title_s', 'dc_title_s'),
                 provider=val('schema_provider_s', 'dct_publisher_sm', 'dc_publisher_s') or ctx.get('repo'),
                 description=val('dct_description_sm', 'dc_description_s'), source='OpenGeoMetadata: ' + str(ctx.get('repo', 'institution')),
                 keywords=val('dcat_keyword_sm', 'dc_subject_sm'), url=link, region=val('dct_spatial_sm', 'dct_spatial_sm'),
                 access='Holding institution users only' if restricted else 'Public; check source terms' if rights == 'public' else 'Access not listed; check the holding institution',
                 access_class='request' if restricted else 'open' if rights == 'public' else 'unknown',
                 bbox=envelope(val('locn_geometry', 'solr_geom')), type=val('gbl_resourceType_sm', 'dc_format_s') or 'Dataset')
        c['t0'], c['t1'] = years(val('gbl_indexYear_im', 'dct_temporal_sm', 'solr_year_i'))
    elif source == 'aws':
        slug = ctx.get('slug') or r.get('_slug')
        if not slug:
            return None
        tags = r.get('Tags', [])
        if not re.search(r'satellite|imagery|earth observation|climate|weather|geospatial|elevation|lidar|ocean|geoscience|remote sensing|mapping|hydrolog|atmospher|meteorolog', ' '.join(tags) + ' ' + str(r.get('Description', '')), re.I):
            return None
        paid = any(x.get('RequesterPays') for x in r.get('Resources', []))
        c.update(id='aws:' + slug, title=r.get('Name'), description=r.get('Description'), provider=r.get('ManagedBy'),
                 keywords=tags, source='AWS Open Data', url=r.get('Documentation') or r.get('Contact'),
                 access_class='paid' if paid else 'open', access='Requester-pays bucket' if paid else 'Public AWS data; check license and compute costs')
    else:
        return None
    c['description'] = description(c.get('description'))
    for k in ('title', 'provider', 'source', 'region', 'access', 'type'):
        c[k] = text(c.get(k))
    c['keywords'] = text(' '.join(map(str, c['keywords'])) if isinstance(c['keywords'], list) else c['keywords'])
    c['id'] = text(c.get('id'), 500)
    for k in ('short_name', 'version', 'concept_id', 'license', 'publishing_org_id'):
        if k in c:
            c[k] = text(c[k], 200)
    c['url'] = url(c.get('url'))
    if c.get('stac'):
        c['stac'] = {'collection': text(c['stac']['collection'], 500), 'url': c['url']}
    for k in ('service_url', 'download_url', 'access_url', 'thumbnail'):
        if k in c:
            c[k] = url(c[k])
    c['bbox'] = bbox(c.get('bbox'))
    c['time'] = f"{c['t0'] or '?'} to {c['t1'] or 'present / unspecified'}" if c['t0'] or c['t1'] else ''
    return c if c['id'] and c['title'] and c['url'] else None
