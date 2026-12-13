"""Generic public portal metadata connectors. Never fetch dataset assets."""
from __future__ import annotations

import json
import re
import time
from urllib.parse import parse_qs, quote, urljoin, urlsplit, urlunsplit
import xml.etree.ElementTree as ET

from . import harvest as h

FAMILIES = ('socrata', 'ckan', 'csw', 'records')
PER_PORTAL = 1000  # scanned metadata records, including ineligible records
PER_FAMILY = 12500  # at most 50,000 new records across the four families per run
PAGE_SIZE = 100
SAMPLE_SIZE = 20
SOCRATA = 'https://api.us.socrata.com/api/catalog/v1'
GEO_FORMATS = {'geojson', 'shp', 'shapefile', 'kml', 'kmz', 'gpkg', 'geopackage', 'geotiff', 'tif', 'tiff',
               'wms', 'wfs', 'wmts', 'gml', 'application/geo+json', 'cog', 'arcgis rest', 'esri rest'}
GEO_TYPES = {'location', 'point', 'line', 'polygon', 'multipoint', 'multiline', 'multipolygon'}
CKAN_SPATIAL_FILTER = '(' + ' OR '.join('res_format:"' + f + '"' for f in sorted(GEO_FORMATS | {f.upper() for f in GEO_FORMATS})) + ' OR extras_spatial:* OR spatial:* OR (res_format:CSV AND extras_latitude:* AND extras_longitude:*))'


def socrata_geo(row):
    res = row.get('resource', {})
    return res.get('type') == 'map' or bool({str(t).lower() for t in res.get('columns_datatype', [])} & GEO_TYPES)


def socrata_inventory(job, portal):
    """The Discovery API has no schema filter. Enumerate maps/datasets, then select typed geometry.

    Cache the selected inventory for a day. Never call a keyword match an exact geometry count.
    A capped enumeration publishes a lower bound, not an invented portal total.
    """
    from .portal_discovery import atomic_json
    import hashlib
    path = job.directory / ('socrata-' + hashlib.sha256(portal['url'].encode()).hexdigest()[:20] + '.json')
    if path.exists():
        saved = json.loads(path.read_text(encoding='utf-8'))
        if time.time() - saved['at'] < 86400:
            portal.update(geospatial_count=saved['count'], count_exact=saved['exact'])
            return saved['rows']
    selected, offset, total = {}, 0, 1
    while offset < min(total, 10000):
        d, _ = job.get(SOCRATA, dict(domains=urlsplit(portal['url']).hostname, only='datasets,maps',
                                    limit=1000, offset=offset, order='name'))
        rows, total = d.get('results'), d.get('resultSetSize')
        if not isinstance(rows, list) or not isinstance(total, int):
            raise ValueError('Invalid Socrata catalog inventory')
        for row in rows:
            if socrata_geo(row):
                selected[row['resource']['id']] = row
        if not rows:
            if offset < total:
                raise ValueError('Empty Socrata inventory before catalog total')
            break
        offset += len(rows)
    rows = sorted(selected.values(), key=lambda r: (r['resource'].get('type') == 'map', r['resource']['id']))
    portal.update(geospatial_count=len(rows), count_exact=offset >= total)
    atomic_json(path, dict(at=time.time(), rows=rows, count=len(rows), exact=offset >= total))
    return rows


def enrich_socrata(job, portal, rows):
    """Bounded aggregate queries only; cached successes and failures, no feature downloads."""
    from .portal_discovery import atomic_json
    from .geo import geojson_bbox
    import hashlib
    path = job.directory / ('soda-extents-' + hashlib.sha256(portal['url'].encode()).hexdigest()[:20] + '.json')
    cache = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    parents = {}
    if any(r.get('resource', {}).get('parent_fxf') for r in rows):
        parents = {r['resource']['id']: r['resource'] for r in socrata_inventory(job, portal)}
    for row in rows[:SAMPLE_SIZE]:
        res = row.get('resource', {})
        rid = str(res.get('id', ''))
        if not re.fullmatch(r'[a-z0-9]{4}-[a-z0-9]{4}', rid):
            continue
        host = urlsplit(portal['url']).hostname
        if row.get('metadata', {}).get('domain', host) != host:
            continue
        if not res.get('columns_field_name'):
            parent = next((parents[x] for x in res.get('parent_fxf', []) if x in parents and parents[x].get('columns_field_name')), None)
            if parent:
                res = parent
                rid = str(parent['id'])
                row['geometry_asset'] = rid
        if not re.fullmatch(r'[a-z0-9]{4}-[a-z0-9]{4}', rid):
            continue
        key = host + '/' + rid
        entry = cache.get(key, {})
        if time.time() - entry.get('at', 0) > 7 * 86400:
            box = None
            fields = res.get('columns_field_name', [])
            types = res.get('columns_datatype', [])
            columns = [(f, str(t).lower()) for f, t in zip(fields, types) if str(t).lower() in GEO_TYPES
                       and re.fullmatch(r'[a-zA-Z_][a-zA-Z0-9_]*', str(f))]
            columns.sort(key=lambda item: item[1] == 'location')
            column = (columns[0][0] + ('::point' if columns[0][1] == 'location' else '')) if columns else None
            try:
                if column:
                    d, _ = job.get(f'https://{host}/resource/{rid}.json',
                                   {'$select': f'extent({column}) as extent', '$limit': 1}, cap=65536)
                    geom = d[0].get('extent') if d else None
                    if isinstance(geom, str):
                        geom = json.loads(geom)
                    if isinstance(geom, dict):
                        box = h.bbox(geojson_bbox(geom))
            except (TimeoutError, InterruptedError):
                raise
            except Exception:
                pass  # missing evidence stays unknown
            entry = cache[key] = dict(at=time.time(), bbox=box)
            atomic_json(path, cache)
        if entry.get('bbox'):
            row['bbox'] = entry['bbox']


def spatial_format(fmt, link=''):
    fmt = str(fmt or '').lower().strip()
    return (fmt in GEO_FORMATS or bool(re.search(r'(?:^|[: -])(?:wms|wfs|wmts)(?:$|[: -])', fmt))
            or bool(re.search(r'\.(geojson|shp|kml|kmz|gpkg|tiff?|gml)(\.zip)?$', urlsplit(str(link)).path, re.I)))


def linked_services(entries):
    out = []
    for e in entries:
        link = e.get('url') or e.get('href')
        if not isinstance(link, str):
            continue
        label = str(e.get('protocol') or e.get('scheme') or e.get('type') or e.get('format') or '').lower()
        query = {k.lower(): v for k, v in parse_qs(urlsplit(link).query).items()}
        kind = next((k for k in ('wms', 'wfs') if k in label or query.get('service', [''])[0].lower() == k), None)
        layer = e.get('layer') or query.get('layers', query.get('typenames', query.get('typename', [''])))[0] or e.get('name')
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


def junk_title(title):
    """Only explicit placeholders/removal notices, not legitimate surveys or testing stations."""
    title = h.text(title).lower()
    return bool(re.search(r'\bplease (?:remove|delete)\b|\bsample record\b', title)
                or re.fullmatch(r'(?:untitled|dummy(?: dataset)?|test(?: dataset| record| map)?)(?:[ _-]*\d+)?[.! ]*', title))


def usable_services(services, health=None, now=None):
    """Do not advertise catalog HTML pages as files or recently confirmed missing endpoints."""
    now = time.time() if now is None else now
    result = []
    for service in services:
        if service['kind'] in ('wms', 'wfs'):
            layer = service.get('layer', '')
            if layer.lower() in ('wms', 'wfs', 'wmts') or not re.fullmatch(r'[\w:./,-]+', layer):
                continue
        path = urlsplit(service['url']).path.rstrip('/')
        if service['kind'] == 'file' and not re.search(r'\.(?:geojson|json|kml|kmz|csv|shp|zip)$', path, re.I):
            if re.search(r'/dataset/[^/]+(?:/resource/[^/]+)?$|/explore/dataset/[^/]+/export$|/home/(?:item|webmap/viewer)\.html$', path, re.I):
                continue
        evidence = (health or {}).get(service['url'], {})
        if evidence.get('status') in (404, 410) and 0 <= now - evidence.get('at', 0) < 7 * 86400:
            continue
        result.append(service)
    return result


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
        asset = r.get('geometry_asset') or rid
        if (types & GEO_TYPES or r.get('geometry_asset')) and re.fullmatch(r'[a-z0-9]{4}-[a-z0-9]{4}', str(asset)):
            c['services'] = [dict(kind='file', url=f'https://{host}/resource/{asset}.geojson', format='geojson')]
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
        if extras.get('latitude') and extras.get('longitude'):
            for resource in resources:
                if h.file_format(resource.get('format'), resource.get('url', '')) == 'csv':
                    fmt = True
                    svcs.extend(h.service_links([dict(kind='file', url=resource.get('url'), format='csv')]))
        if not (box or fmt or svcs):
            return None
        org = r.get('organization') or {}
        c.update(title=r.get('title') or rid, description=r.get('notes'), provider=org.get('title') or org.get('name') or portal_title or host,
                 url=root.rstrip('/') + '/dataset/' + quote(str(rid), safe=''), bbox=box,
                 services=svcs, spatial_format=fmt, license=r.get('license_title') or r.get('license_id'),
                 updated=r.get('metadata_modified'), keywords=[t.get('name') for t in r.get('tags', []) if isinstance(t, dict)])
        c['t0'], c['t1'] = h.years(extras.get('temporal_start', '') + '/' + extras.get('temporal_end', ''))
        h.put_dates(c, *h.date_span([extras.get('temporal_start')], [extras.get('temporal_end')]))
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
        fmt = any(spatial_format(x.get('format') or x.get('type') or x.get('protocol') or x.get('scheme'), x.get('href') or x.get('url') or '') for x in data_links)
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
        if isinstance(p.get('temporal'), str) and p['temporal'].count('/') == 1:  # CSW "begin/end"
            h.put_dates(c, *h.date_span(*([v] for v in p['temporal'].split('/'))))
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
    c['services'] = usable_services(h.service_links(c['services']))
    c['time'] = f"{c['t0'] or '?'} to {c['t1'] or '?'}" if c['t0'] or c['t1'] else ''
    return c if c['title'] and c['url'] and not junk_title(c['title']) else None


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
        if getattr(job, 'source', None) == 'socrata':
            # Harvest the actual catalog cursor, beyond the bounded discovery inventory.
            # Socrata cannot filter geometry on the server; normalize drops non-spatial rows.
            d, _ = job.get(SOCRATA, dict(domains=urlsplit(root).hostname, only='datasets,maps',
                                        limit=size, offset=cursor, order='name'))
            records, total = d.get('results'), d.get('resultSetSize')
        elif hasattr(job, 'directory'):
            inventory = socrata_inventory(job, portal)
            records, total = inventory[cursor:cursor + size], len(inventory)
        else:  # small transport-only clients can still inspect the wire protocol
            d, _ = job.get(SOCRATA, dict(domains=urlsplit(root).hostname, only='datasets,maps', limit=size, offset=cursor, order='name'))
            records, total = d.get('results'), d.get('resultSetSize')
            portal['geospatial_count'] = total
    elif family == 'ckan':
        d, _ = job.get(root + '/api/3/action/package_search', dict(rows=size, start=cursor, sort='id asc', fq=CKAN_SPATIAL_FILTER))
        if not d.get('success'):
            raise ValueError('CKAN package_search did not succeed')
        records, total = d['result']['results'], d['result']['count']
        portal.update(geospatial_count=total, count_exact=True)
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
        portal.update(geospatial_count=total, count_exact=True)
        return records, nxt - 1 if nxt and int(cursor) + len(records) < total else None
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
        if isinstance(d.get('numberMatched'), int):
            portal.update(geospatial_count=d['numberMatched'], count_exact=True)
        nxt = next((urljoin(target, x['href']) for x in d.get('links', []) if x.get('rel') == 'next' and x.get('href')), None)
        if not records and nxt:
            raise ValueError('Empty Records page with a next link')
        return records, nxt
    if not isinstance(records, list) or not isinstance(total, int):
        raise ValueError('Invalid catalog pagination')
    if not records and total > cursor:
        raise ValueError('Empty page before catalog total')
    return records, cursor + len(records) if records and cursor + len(records) < total else None


def commit_progress(job):
    """Commit cursors only after the family output has settled. A crash replays a page safely."""
    from .portal_discovery import atomic_json
    if 'portal_progress' in job.state:
        atomic_json(job.directory / (job.source + '.progress.json'), job.state['portal_progress'])


PORTAL_TRIES = 3  # runs in a row a portal may fail before this sweep goes on without it


def harvest_portals(job):
    """One run through the approved portals of a family, from their saved cursors. A run ends in one of three ways,
    reported apart: the time limit (TimeoutError), a metadata cap (MetadataCap: PER_PORTAL or PER_FAMILY records
    scanned; the cursors are saved) or failures (SourceErrors: those portals are tried again on the next run; one that
    fails PORTAL_TRIES runs in a row is left out of this sweep, so the others are refreshed again next week)."""
    from .harvest_sources import MetadataCap, SourceErrors
    from .portal_discovery import load_registry
    registry = load_registry(job.directory)
    path = job.directory / (job.source + '.progress.json')
    progress = json.loads(path.read_text(encoding='utf-8')) if path.exists() else dict(portals={})
    if progress.get('version') != 2:
        progress = dict(version=2, portals={})
    states = progress['portals']
    job.state['portal_progress'] = progress
    portals = [p for p in registry['portals'].values() if p['family'] == job.source and p['status'] == 'approved']
    job.preserve_portal_cards = bool(portals)
    if portals and all(states.get(p['id'], {}).get('done') for p in portals):
        # Begin a new sweep only after every approved portal has completed the previous sweep.
        for p in portals:
            states[p['id']] = dict(cursor=0, done=False, last_run=0)
    portals.sort(key=lambda p: (states.get(p['id'], {}).get('last_run', 0), p['id']))
    scanned_family, capped, failed = 0, 0, 0
    for portal in portals:
        state = states.setdefault(portal['id'], dict(cursor=0, done=False, last_run=0))
        if state['done']:
            continue
        if scanned_family >= PER_FAMILY:
            capped += 1
            continue
        cursor, scanned, visited = state['cursor'], 0, set()
        state['last_run'] = time.time()
        try:
            while scanned < PER_PORTAL and scanned_family < PER_FAMILY:
                job.check()
                if str(cursor) in visited:
                    raise ValueError('Pagination cycle')
                visited.add(str(cursor))
                size = min(PAGE_SIZE, PER_PORTAL - scanned, PER_FAMILY - scanned_family)
                rows, nxt = page(job, portal, cursor, size)
                if len(rows) > size:
                    raise ValueError('Portal exceeded requested page size')
                for row in rows:
                    job.emit(row, root=portal['url'], portal_title=portal.get('title', ''))
                # No cursor advances until every row was emitted and the page flushed.
                job.out.flush()
                scanned += len(rows)
                scanned_family += len(rows)
                if nxt is None:
                    state.update(done=True, cursor=0)
                    job.counts['portals_complete'] += 1
                    break
                if str(nxt) in visited:
                    raise ValueError('Pagination cycle')
                state['cursor'] = cursor = nxt
            state.pop('fails', None)
            if not state['done']:
                capped += 1
                job.counts['portals_incomplete'] += 1
                job.notes.append(portal['id'] + ': Per-portal or family metadata cap reached; continuation saved')
        except (TimeoutError, InterruptedError):
            raise
        except Exception as e:
            job.notes.append(portal['id'] + ': ' + h.text(str(e), 180))
            job.counts['portals_incomplete'] += 1
            state['fails'] = state.get('fails', 0) + 1
            if state['fails'] >= PORTAL_TRIES:
                state.update(done=True, cursor=0, skipped=True)
                job.counts['portals_skipped'] += 1
                job.notes.append(f"{portal['id']}: failed {PORTAL_TRIES} runs in a row; left out of this sweep")
            else:
                failed += 1
        job.save()
    if capped and scanned_family >= PER_FAMILY:
        job.notes.append('Per-family metadata cap reached; continuation saved')
    job.save(units=[sum(bool(states[p['id']]['done']) for p in portals), len(portals)])
    # Continuation pages merge old cards, including pages completed on earlier runs.
    # Source deletions are not inferred from a multi-run, non-snapshot enumeration.
    if failed:
        raise SourceErrors(f'{failed} portal{"s" if failed > 1 else ""} failed' + (f', {capped} stopped at the metadata cap' if capped else ''))
    if capped or any(not states[p['id']]['done'] for p in portals):
        raise MetadataCap(f'{capped} portal{"s" if capped != 1 else ""} stopped at the metadata cap')
