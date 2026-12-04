"""Generic public portal metadata connectors. Never fetch dataset assets."""
from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, quote, urljoin, urlsplit, urlunsplit
import xml.etree.ElementTree as ET

from . import harvest as h

FAMILIES = ('socrata', 'ckan', 'csw', 'records')
PER_PORTAL = 1000  # scanned metadata records, including ineligible records
PAGE_SIZE = 100
SAMPLE_SIZE = 20
SOCRATA = 'https://api.us.socrata.com/api/catalog/v1'
GEO_FORMATS = {'geojson', 'shp', 'shapefile', 'kml', 'kmz', 'gpkg', 'geopackage', 'geotiff', 'tif', 'tiff',
               'wms', 'wfs', 'wmts', 'gml', 'application/geo+json'}


def spatial_format(fmt, link=''):
    fmt = str(fmt or '').lower().strip()
    return fmt in GEO_FORMATS or bool(re.search(r'\.(geojson|shp|kml|kmz|gpkg|tiff?|gml)(\.zip)?$', urlsplit(str(link)).path, re.I))


def linked_services(entries):
    out = []
    for e in entries:
        link = e.get('url') or e.get('href')
        if not isinstance(link, str):
            continue
        label = str(e.get('protocol') or e.get('scheme') or e.get('type') or e.get('format') or '').lower()
        query = {k.lower(): v for k, v in parse_qs(urlsplit(link).query).items()}
        kind = next((k for k in ('wms', 'wfs') if k in label or query.get('service', [''])[0].lower() == k), None)
        layer = e.get('layer') or e.get('name') or query.get('layers', query.get('typenames', query.get('typename', [''])))[0]
        if kind and layer:
            out.append(dict(kind=kind, url=link, layer=layer))
        elif re.search(r'/ImageServer/?$', urlsplit(link).path, re.I):
            out.append(dict(kind='arcgis_image', url=link))
        elif h.sources.arcgis_layer_url(link):
            out.append(dict(kind='arcgis_feature', url=link))
        elif ('ogcapi-features' in label or 'ogc api features' in label) and '/collections/' in link:
            out.append(dict(kind='oapif', url=link))
        elif spatial_format(e.get('format') or e.get('type'), link):
            fmt = h.file_format(e.get('format'), link)
            if fmt:
                out.append(dict(kind='file', url=link, format=fmt))
    return h.service_links(out)


def normalize(family, r, root, portal_title=''):
    if not h.url(root) or not isinstance(r, dict):
        return None
    host = urlsplit(root).netloc.lower()
    # Include the deployment path: two catalogs on one host must not share identifiers.
    namespace = host + urlsplit(root).path.rstrip('/')
    c = dict(kind='dataset', title='', provider=portal_title or host, description='', keywords=[], source=family.upper(),
             access='Check source terms', access_class='unknown', url=None, bbox=None, t0=None, t1=None,
             res_m=None, res_source='', type='Dataset', services=[], region='', license='', updated='', spatial_format=False)
    if family == 'socrata':
        res, md = r.get('resource', {}), r.get('metadata', {})
        rid = res.get('id', '')
        domain = md.get('domain', host)
        if not re.fullmatch(r'[a-z0-9]{4}-[a-z0-9]{4}', str(rid)) or domain.lower() != host:
            return None
        types = {str(t).lower() for t in res.get('columns_datatype', [])}
        geo = res.get('type') == 'map' or bool(types & {'location', 'point', 'line', 'polygon', 'multipoint', 'multiline', 'multipolygon'})
        if not geo:
            return None
        c.update(title=res.get('name'), description=res.get('description'), provider=res.get('attribution') or portal_title or host,
                 url=r.get('permalink') or r.get('link') or root + '/d/' + rid,
                 bbox=r.get('bbox') or res.get('bbox'), license=(md.get('license') or res.get('license') or ''),
                 updated=res.get('data_updated_at') or res.get('updatedAt'), spatial_format=True,
                 keywords=r.get('classification', {}).get('domain_tags', []))
        # Maps can be derived views with no exportable geometry. Only geometry columns prove a GeoJSON export.
        if types & {'location', 'point', 'line', 'polygon', 'multipoint', 'multiline', 'multipolygon'}:
            c['services'] = [dict(kind='file', url=f'https://{host}/resource/{rid}.geojson', format='geojson')]
    elif family == 'ckan':
        rid = r.get('name') or r.get('id')
        if not rid or r.get('private') or r.get('state', 'active') != 'active':
            return None
        extras = {x.get('key'): x.get('value') for x in r.get('extras', []) if isinstance(x, dict)}
        spatial = r.get('spatial') or extras.get('spatial')
        box = None
        if spatial:
            try:
                from .geo import geojson_bbox
                box = h.bbox(spatial) or geojson_bbox(json.loads(spatial) if isinstance(spatial, str) else spatial)
            except (ValueError, TypeError, AttributeError):
                pass
        resources = [x for x in r.get('resources', []) if isinstance(x, dict)]
        fmt = any(spatial_format(x.get('format'), x.get('url', '')) for x in resources)
        svcs = linked_services(resources)
        if not (box or fmt or svcs):
            return None
        org = r.get('organization') or {}
        c.update(title=r.get('title') or rid, description=r.get('notes'), provider=org.get('title') or org.get('name') or portal_title or host,
                 url=root.rstrip('/') + '/dataset/' + quote(str(rid), safe=''), bbox=box,
                 services=svcs, spatial_format=fmt, license=r.get('license_title') or r.get('license_id'),
                 updated=r.get('metadata_modified'), keywords=[t.get('name') for t in r.get('tags', []) if isinstance(t, dict)])
        c['t0'], c['t1'] = h.years(extras.get('temporal_start', '') + '/' + extras.get('temporal_end', ''))
    elif family in ('csw', 'records'):
        p = r.get('properties', {}) if family == 'records' else r
        rid = r.get('id') or p.get('identifier')
        if not rid:
            return None
        box = h.bbox(r.get('bbox') or p.get('bbox'))
        if not box and r.get('geometry'):
            from .geo import geojson_bbox
            box = geojson_bbox(r['geometry'])
        links = [x for x in (r.get('links', []) + p.get('links', [])) if isinstance(x, dict)]
        # A Records API's own GeoJSON describes metadata footprints, not a downloadable dataset.
        data_links = [x for x in links if x.get('rel') not in
                      ('self', 'root', 'parent', 'collection', 'items', 'license', 'describedby', 'queryables',
                       'conformance', 'service-desc', 'service-doc', 'alternate', 'canonical')]
        fmt = any(spatial_format(x.get('format') or x.get('type'), x.get('href') or x.get('url') or '') for x in data_links)
        svcs = linked_services(data_links)
        if not (box or fmt or svcs):
            return None
        c.update(title=p.get('title'), description=p.get('description') or p.get('abstract'), provider=p.get('provider') or portal_title or host,
                 url=p.get('url') or next((x.get('href') or x.get('url') for x in links if x.get('rel') in ('canonical', 'self', 'alternate')), None),
                 bbox=box, services=svcs, spatial_format=fmt, license=p.get('license') or p.get('rights'),
                 updated=p.get('updated') or p.get('modified'), keywords=p.get('keywords', []))
        if not c['url']:
            c['url'] = root.rstrip('/') + ('/items/' if family == 'records' else '?service=CSW&version=2.0.2&request=GetRecordById&elementSetName=full&id=') + quote(str(rid), safe='')
        c['t0'], c['t1'] = h.years(p.get('temporal', ''))
    else:
        return None
    c['id'] = h.text(family + ':' + namespace + '/' + str(rid), 500)
    for k in ('title', 'provider', 'source', 'license', 'updated'):
        c[k] = h.text(c.get(k), 500)
    if c['license']:
        c['access'] = 'License: ' + c['license']
    c['description'] = h.description(c['description'])
    c['keywords'] = h.text(' '.join(map(str, c['keywords'])) if isinstance(c['keywords'], list) else c['keywords'])
    c['bbox'], c['url'] = h.bbox(c['bbox']), h.url(c['url'])
    c['services'] = h.service_links(c['services'])
    c['time'] = f"{c['t0'] or '?'} to {c['t1'] or '?'}" if c['t0'] or c['t1'] else ''
    return c if c['title'] and c['url'] else None


def parse_csw(blob):
    """CSW full Dublin Core and ISO 19139 records, with standard paging attributes."""
    doc = ET.fromstring(blob)
    local = lambda el: el.tag.rsplit('}', 1)[-1]
    search = next((e for e in doc.iter() if local(e) == 'SearchResults'), None)
    if search is None:
        raise ValueError('Not a CSW GetRecords response')
    records = []
    for el in search:
        if local(el) not in ('Record', 'SummaryRecord', 'MD_Metadata', 'MI_Metadata'):
            continue
        def values(name):
            return [' '.join(e.itertext()).strip() for e in el.iter() if local(e) == name]
        def first(*names):
            return next((v for name in names for v in values(name) if v), '')
        box = None
        try:
            if first('westBoundLongitude'):
                box = [float(first(n)) for n in ('westBoundLongitude', 'southBoundLatitude', 'eastBoundLongitude', 'northBoundLatitude')]
            elif first('LowerCorner'):
                box = [float(v) for n in ('LowerCorner', 'UpperCorner') for v in first(n).split()]
        except ValueError:
            pass
        links = []
        for e in el.iter():
            if local(e) in ('URI', 'references') and e.text:
                links.append(dict(url=e.text.strip(), protocol=e.get('protocol') or e.get('scheme'), name=e.get('name')))
            elif local(e) == 'CI_OnlineResource':
                vals = {local(x): ' '.join(x.itertext()).strip() for x in e.iter()}
                links.append(dict(url=vals.get('URL'), protocol=vals.get('protocol'), name=vals.get('name')))
        records.append(dict(id=first('fileIdentifier', 'identifier'), title=first('title'), description=first('abstract', 'description'),
                            bbox=box, links=links, license=first('rights', 'useLimitation', 'otherConstraints'),
                            updated=first('modified', 'dateStamp'), temporal=first('beginPosition') + '/' + first('endPosition')))
    return records, int(search.get('nextRecord', 0)), int(search.get('numberOfRecordsMatched', len(records)))


def page(job, portal, cursor=0, size=PAGE_SIZE):
    family, root = portal['family'], portal['url'].rstrip('/')
    if not h.url(root):
        raise ValueError('Unsafe portal host')
    if family == 'socrata':
        d, _ = job.get(SOCRATA, dict(domains=urlsplit(root).hostname, limit=size, offset=cursor, order='name'))
        records = d.get('results')
        total = d.get('resultSetSize')
    elif family == 'ckan':
        d, _ = job.get(root + '/api/3/action/package_search', dict(rows=size, start=cursor, sort='id asc'))
        if not d.get('success'):
            raise ValueError('CKAN package_search did not succeed')
        records, total = d['result']['results'], d['result']['count']
    elif family == 'csw':
        # ISO includes distribution links, license constraints and dateStamp that many DC projections omit.
        # Fall back to the mandatory Dublin Core schema for catalogs that do not implement ISO.
        import requests
        for schema in ('http://www.isotc211.org/2005/gmd', 'http://www.opengis.net/cat/csw/2.0.2'):
            try:
                blob, _ = job.get(root, dict(service='CSW', version='2.0.2', request='GetRecords', resultType='results',
                                           typeNames='csw:Record', elementSetName='full', outputSchema=schema,
                                           startPosition=int(cursor) + 1, maxRecords=size), binary=True, cap=8 * 1024 * 1024)
                records, nxt, total = parse_csw(blob)
                break
            except (ValueError, requests.RequestException):
                if schema.endswith('2.0.2'):
                    raise
        if not records and total > int(cursor):
            raise ValueError('CSW returned no records before numberOfRecordsMatched')
        return records, nxt - 1 if nxt else None
    else:
        endpoint = root + '/items'
        target = cursor if isinstance(cursor, str) else endpoint
        # Paging must stay within this collection, even for public URLs.
        if urlsplit(target).netloc != urlsplit(root).netloc or urlsplit(target).path.rstrip('/') != urlsplit(endpoint).path.rstrip('/'):
            raise ValueError('Records pagination escaped collection')
        d, _ = job.get(target, None if isinstance(cursor, str) else dict(f='json', limit=size, offset=cursor))
        if d.get('type') != 'FeatureCollection' or not isinstance(d.get('features'), list):
            raise ValueError('Not an OGC Records FeatureCollection')
        records = d['features']
        nxt = next((urljoin(target, x['href']) for x in d.get('links', []) if x.get('rel') == 'next' and x.get('href')), None)
        if not records and nxt:
            raise ValueError('Empty Records page with a next link')
        return records, nxt
    if not isinstance(records, list) or not isinstance(total, int):
        raise ValueError('Invalid catalog pagination')
    if not records and total > cursor:
        raise ValueError('Empty page before catalog total')
    return records, cursor + len(records) if records and cursor + len(records) < total else None


def harvest_portals(job):
    from .portal_discovery import load_registry
    registry = load_registry(job.directory)
    incomplete = False
    for portal in sorted(registry['portals'].values(), key=lambda p: p['id']):
        if portal['family'] != job.source or portal['status'] != 'approved':
            continue
        cursor, scanned, visited = 0, 0, set()
        try:
            while True:
                job.check()
                if str(cursor) in visited:
                    raise ValueError('Pagination cycle')
                visited.add(str(cursor))
                rows, nxt = page(job, portal, cursor, min(PAGE_SIZE, PER_PORTAL - scanned))
                for row in rows[:PER_PORTAL - scanned]:
                    job.emit(row, root=portal['url'], portal_title=portal.get('title', ''))
                scanned += len(rows)
                if nxt is None:
                    break
                if scanned >= PER_PORTAL:
                    raise ValueError('Per-portal metadata cap reached; old cards retained')
                cursor = nxt
            job.counts['portals_complete'] += 1
        except (TimeoutError, InterruptedError):
            raise
        except Exception as e:
            incomplete = True
            job.notes.append(portal['id'] + ': ' + h.text(str(e), 180))
            job.counts['portals_incomplete'] += 1
        job.save()
    if incomplete:
        raise ValueError('Some portals failed or reached their cap; retaining prior family cards')
