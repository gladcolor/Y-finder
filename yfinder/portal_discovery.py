"""Maintained registries -> bounded metadata probes -> evidence-based approval.

All network requests use Harvester.get, including public-host and redirect checks.
Unreachable portals remain candidates; rejection requires unsafe URLs or a valid low-quality sample.
"""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit, urlunsplit
import xml.etree.ElementTree as ET

from . import harvest as h
from . import portal_sources as ps

REGISTRIES = (
    ('socrata_domains', ps.SOCRATA + '/domains', False),
    ('ckan_insights', 'https://raw.githubusercontent.com/dathere/pose-ckanext-metadata/main/dashboard-data/dashboard.json', False),
    ('datashades', 'https://datashades.info/api/portal/list', False),
    ('qgis', 'https://raw.githubusercontent.com/qgis/QGIS/master/python/plugins/MetaSearch/resources/connections-default.xml', True),
    ('ogc', 'https://raw.githubusercontent.com/opengeospatial/ogcapi-records/master/implementations.md', True),
)
MAX_PROBES = 300
DISCOVERY_SECONDS = 2700
MAX_PORTALS = 10000
SOCRATA_SCAN = 10000


def atomic_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8', newline='\n')
    tmp.replace(path)


def load_registry(directory):
    path = Path(directory) / 'portals.json'
    if not path.exists():
        return dict(version=1, portals={}, registries=[])
    return json.loads(path.read_text(encoding='utf-8'))


def portal(family, url, title=''):
    if not isinstance(url, str):
        return None
    url = url.strip().rstrip('/')
    try:
        u = urlsplit(url)
        if u.scheme not in ('http', 'https') or not u.hostname:
            return None
        # Credentials are not stored even in rejected candidates.
        if u.username or u.password:
            return None
        url = urlunsplit((u.scheme.lower(), u.netloc.lower(), u.path, '', ''))
    except ValueError:
        return None
    return dict(id=family + ':' + hashlib.sha256(url.encode()).hexdigest()[:20], family=family,
                url=url, title=h.text(title or u.hostname, 200), status='candidate', reason='Awaiting sample',
                counts={}, last_checked=None)


def registry_entries(name, data):
    result = []
    def add(family, url, title=''):
        p = portal(family, url, title)
        if p:
            result.append(p)
    if name == 'socrata_domains':
        for row in data.get('results', []):
            domain = row.get('domain') or row.get('domain_name') or row.get('domainName') or row.get('thing')
            if isinstance(domain, str) and re.fullmatch(r'[a-zA-Z0-9.-]+', domain):
                add('socrata', 'https://' + domain)
    elif name == 'socrata_catalog':
        for row in data.get('results', []):
            domain = row.get('metadata', {}).get('domain')
            if isinstance(domain, str) and re.fullmatch(r'[a-zA-Z0-9.-]+', domain):
                add('socrata', 'https://' + domain)
    elif name == 'ckan_insights':
        for row in data.get('instances', []):
            if not row.get('gone'):
                add('ckan', row.get('u'), row.get('n', ''))
    elif name == 'datashades':
        for row in data.get('portals', []):
            add('ckan', row.get('Href') or row.get('url') or row.get('URL'), (row.get('SiteInfo') or {}).get('site_title', ''))
    elif name == 'qgis':
        for row in ET.fromstring(data).findall('csw'):
            family = 'records' if row.get('type') == 'OGC API - Records' else 'csw'
            add(family, row.get('url'), row.get('name', ''))
    elif name == 'ogc':
        content = data.decode('utf-8') if isinstance(data, bytes) else data
        # Only named collection endpoints, not docs, item queries, sample records or arbitrary web links.
        for url in re.findall(r'https?://[^\s<>\)\]]+', content):
            u = urlsplit(url.rstrip('.,'))
            if re.search(r'/collections/[^/]+(?:/items)?/?$', u.path):
                add('records', urlunsplit((u.scheme, u.netloc, re.sub(r'/items/?$', '', u.path), '', '')))
    return list({p['id']: p for p in result}.values())


def recent(value, now):
    try:
        stamp = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=dt.timezone.utc)
        age = now - stamp.timestamp()
        return -86400 <= age <= 2 * 366 * 86400
    except (ValueError, TypeError, OverflowError):
        return False


def score(url, cards, sampled, now=None, total=None, count_exact=True):
    now = time.time() if now is None else now
    cards = list({c.get('id') or str(i): c for i, c in enumerate(cards)}.values())
    counts = dict(sampled=sampled, geospatial=len(cards), extent=sum(bool(h.bbox(c.get('bbox'))) for c in cards),
                  spatial_format_or_service=sum(bool(c.get('spatial_format') or c.get('services')) for c in cards),
                  licensed=sum(bool(c.get('license')) and str(c['license']).lower() not in ('unknown', 'none', 'other', 'not specified') for c in cards),
                  recent=sum(recent(c.get('updated'), now) for c in cards))
    counts['portal_geospatial'] = total
    counts['portal_count_exact'] = count_exact if total is not None else None
    failures = []
    if not h.url(url):
        return dict(status='rejected', reason='Unsafe portal host', counts=counts, score=0)
    if total is not None and total < 20:
        return dict(status='rejected' if count_exact else 'candidate',
                    reason='Portal has fewer than 20 geospatial records' if count_exact else 'Partial inventory cannot establish at least 20 geospatial records',
                    counts=counts, score=0)
    if len(cards) < 3:
        return dict(status='candidate' if sampled < 3 else 'rejected', reason='Need at least 3 distinct usable geospatial records', counts=counts, score=0)
    n = len(cards)
    for key, fraction, denominator in [('geospatial', .6, sampled), ('extent', .5, n),
                                       ('spatial_format_or_service', .5, n), ('licensed', .5, n), ('recent', .2, n)]:
        if counts[key] < fraction * denominator:
            failures.append(f'{key} below {fraction:.0%}')
    quality = round(sum(counts[k] / (sampled if k == 'geospatial' else n) for k in
                        ('geospatial', 'extent', 'spatial_format_or_service', 'licensed', 'recent')) / 5, 3)
    return dict(status='rejected' if failures else 'approved', reason='; '.join(failures) if failures else 'Passed all metadata quality gates',
                counts=counts, score=quality)


def priority(p):
    """Rotate weekly cohorts, preferring national/regional catalogs and measured spatial size."""
    label = (p.get('title', '') + ' ' + p['url']).lower()
    national = bool(re.search(r'national|federal|regional|province|state|government|geodata|geoportal|geonetwork|data\.gov|datos\.gob|dati\.gov|opendata\.swiss', label))
    return (int((p.get('last_checked') or 0) // (7 * 86400)), -int(national),
            -(p.get('geospatial_count') or 0), p['id'])


def discover(job, max_probes=MAX_PROBES):
    job.deadline = min(job.deadline, time.monotonic() + DISCOVERY_SECONDS)
    job.request_attempts = 1
    job.request_timeout = (3, 8)
    registry = load_registry(job.directory)
    portals = registry['portals']
    reports = []
    def ingest(name, data):
        entries = registry_entries(name, data)
        added = 0
        for p in entries:
            job.check()
            if p['id'] not in portals and len(portals) < MAX_PORTALS:
                p.update(first_found=time.time(), registry=name)
                portals[p['id']] = p
                added += 1
        return len(entries), added
    def persist():
        registry.update(registries=reports, updated=time.time())
        atomic_json(job.directory / 'portals.json', registry)
    try:
        for name, url, binary in REGISTRIES:
            job.check()
            try:
                data, _ = job.get(url, binary=binary)
                count, added = ingest(name, data)
                reports.append(dict(name=name, url=url, found=count, new=added, status='ok'))
            except (TimeoutError, InterruptedError):
                raise
            except Exception as e:
                reports.append(dict(name=name, url=url, found=0, new=0, status='unavailable', reason=h.text(str(e), 180)))
        # Socrata's /domains endpoint is no longer served on some deployments. Scan the public catalog,
        # extracting domains and geospatial schemas, with explicit coverage limits in the report.
        if not any(p['family'] == 'socrata' for p in portals.values()) or reports[0]['status'] != 'ok':
            offset, added, domains = 0, 0, set()
            try:
                while offset < SOCRATA_SCAN:
                    d, _ = job.get(ps.SOCRATA, dict(limit=1000, offset=offset, order='name'))
                    entries = registry_entries('socrata_catalog', d)
                    domains.update(p['id'] for p in entries)
                    added += ingest('socrata_catalog', d)[1]
                    rows = d.get('results', [])
                    offset += len(rows)
                    if not rows or offset >= d.get('resultSetSize', 0):
                        break
                reports.append(dict(name='socrata_catalog', url=ps.SOCRATA, found=len(domains), new=added, status='ok',
                                    scanned=offset, note='Bounded domain inventory from catalog; not an exhaustive domains list'))
            except (TimeoutError, InterruptedError):
                raise
            except Exception as e:
                reports.append(dict(name='socrata_catalog', url=ps.SOCRATA, found=len(domains), new=added, status='partial', reason=h.text(str(e), 180)))
        persist()
        families = {f: sorted((p for p in portals.values() if p['family'] == f), key=priority) for f in ps.FAMILIES}
        selected = []
        while any(families.values()) and len(selected) < max_probes:
            oldest = min(priority(queue[0])[0] for queue in families.values() if queue)
            for family in ps.FAMILIES:
                if families[family] and priority(families[family][0])[0] == oldest and len(selected) < max_probes:
                    selected.append(families[family].pop(0))
        def probe(original):
            p = copy.deepcopy(original)
            p.pop('detected_api', None)
            p.pop('sample_titles', None)
            family = p['family']
            try:
                job.check()
                if not h.url(p['url']):
                    p.update(score(p['url'], [], 0))
                else:
                    rows, _ = ps.page(job, p, size=ps.SAMPLE_SIZE)
                    if family == 'socrata':
                        ps.enrich_socrata(job, p, rows)
                    cards = []
                    for row in rows[:ps.SAMPLE_SIZE]:
                        try:
                            c = ps.normalize(family, row, p['url'], p.get('title', ''))
                            if c:
                                cards.append(c)
                        except (TypeError, ValueError, KeyError, AttributeError):
                            continue
                    p.update(score(p['url'], cards, min(len(rows), ps.SAMPLE_SIZE), total=p.get('geospatial_count'), count_exact=p.get('count_exact', True)))
                    p['sample_titles'] = [c['title'] for c in cards]
                    p['detected_api'] = family
            except (TimeoutError, InterruptedError):
                raise
            except Exception as e:
                p.update(status='candidate', counts={}, reason='Probe failed: ' + h.text(str(e), 180))
            p['last_checked'] = time.time()
            return p
        checked = 0
        # Four bounded metadata probes share the existing rate-limited safe transport.
        # Workers operate on copies; only this thread writes registry decisions.
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(probe, p) for p in selected]
            try:
                for future in as_completed(futures):
                    p = future.result()
                    portals[p['id']] = p
                    checked += 1
                    job.counts['checked'] += 1
                    if p.get('detected_api'):
                        job.counts['scored'] += 1
                    if p['reason'].startswith('Probe failed:'):
                        job.counts['probe_failed'] += 1
                    persist()
            except BaseException:
                for future in futures:
                    future.cancel()
                raise
        job.counts.update({'portals_' + k: v for k, v in Counter(p['status'] for p in portals.values()).items()})
        job.notes.append(f'{checked} portals checked; pending candidates rotate oldest first on later Saturdays')
    finally:
        persist()
