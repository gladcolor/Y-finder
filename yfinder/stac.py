"""Bounded public STAC discovery and preview selection, independent of a publisher's tiler."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from urllib.parse import urljoin, urlencode

import requests

from . import services, sources
from .geo import valid_bbox, geojson_bbox

MAX_PAGES, MAX_ITEMS, MAX_SECONDS = 16, 100, 20


def fetch_json(url, body=None, timeout=8, raw=False):
    """Bounded JSON with HTTPS/DNS checks at every redirect, including next-page links."""
    start = time.monotonic()
    for _ in range(5):
        if not services.public_url(url, resolve=True):
            raise ValueError('Catalog URL must be public HTTPS')
        remaining = timeout - (time.monotonic() - start)
        if remaining <= 0:
            raise ValueError('Catalog request timed out')
        r = requests.request('POST' if body is not None else 'GET', url, json=body,
                             headers=sources.HEADERS, timeout=(min(3, remaining), min(5, remaining)),
                             stream=True, allow_redirects=False)
        try:
            if r.status_code in (301, 302, 303, 307, 308):
                url = urljoin(url, r.headers.get('Location', ''))
                continue
            if r.status_code in (401, 403):
                raise ValueError('needs an account')
            r.raise_for_status()
            chunks, size = [], 0
            for chunk in r.iter_content(65536):
                size += len(chunk)
                if size > 4 * 1024 * 1024 or time.monotonic() - start > timeout:
                    raise ValueError('Catalog response exceeds size or time limit')
                chunks.append(chunk)
            if raw:
                return b''.join(chunks)
            result = json.loads(b''.join(chunks))
            if not isinstance(result, dict):
                raise ValueError('Expected a JSON object')
            return result
        finally:
            r.close()
    raise ValueError('Too many catalog redirects')


def item_summary(f, base, card):
    p = f.get('properties') or {}
    base = next((urljoin(base, l['href']) for l in f.get('links', []) if l.get('rel') == 'self' and l.get('href')), base)
    assets = {str(k): {**a, 'href': urljoin(base, a['href'])} for k, a in (f.get('assets') or {}).items()
              if isinstance(a, dict) and isinstance(a.get('href'), str)}
    links = [{**l, 'href': urljoin(base, l['href'])} for l in f.get('links', []) if isinstance(l.get('href'), str)]
    ref = card.get('id') or ''
    raw_id = str(f.get('id') or '')
    identity = hashlib.sha256((ref + ':' + raw_id).encode()).hexdigest()[:16]
    bounds = f.get('bbox')
    if isinstance(bounds, list) and len(bounds) == 6:
        bounds = [bounds[i] for i in (0, 1, 3, 4)]
    return dict(id=identity + ':' + raw_id, scene_id=raw_id, catalog_ref=ref,
                collection=f.get('collection') or (card.get('stac') or {}).get('collection'),
                datetime=p.get('datetime') or p.get('start_datetime'), end_datetime=p.get('end_datetime'),
                cloud_cover=p.get('eo:cloud_cover'), gsd=p.get('gsd'),
                bbox=bounds or geojson_bbox(f.get('geometry') or {}), geometry=f.get('geometry'),
                assets=assets, links=links, url=base, source=card.get('source') or 'STAC', product_title=card.get('title') or '',
                tilejson=(assets.get('tilejson') or {}).get('href'),
                preview=(assets.get('rendered_preview') or {}).get('href'))


def _matches(it, bbox, when, cloud):
    b = it.get('bbox')
    if valid_bbox(bbox) and valid_bbox(b) and (b[2] < bbox[0] or b[0] > bbox[2] or b[3] < bbox[1] or b[1] > bbox[3]):
        return False
    if when and it.get('datetime'):
        parts = when.split('/')
        lo, hi = (parts + parts)[:2] if len(parts) == 1 else parts[:2]
        day, end = it['datetime'][:10], (it.get('end_datetime') or it['datetime'])[:10]
        if (lo not in ('', '..') and end < lo[:10]) or (hi not in ('', '..') and day > hi[:10]):
            return False
    return cloud is None or it.get('cloud_cover') is None or it['cloud_cover'] <= float(cloud)


def search(card, bbox, when=None, cloud=None, limit=8):
    info = card.get('stac') or {}
    base = info.get('url') or card.get('url')
    if not base:
        raise ValueError('This harvested card has no STAC collection URL')
    start = time.monotonic()
    def get(url, **kw):
        left = MAX_SECONDS - (time.monotonic() - start)
        if left <= 0:
            raise ValueError('STAC search time limit reached')
        return fetch_json(url, timeout=min(8, left), **kw)
    def belongs(it):
        return not info.get('collection') or not it.get('collection') or it['collection'] == info['collection']
    try:
        collection = get(base)
    except (ValueError, requests.HTTPError):
        # Older harvests used an HTML about-link for collections without an
        # absolute self link. Recover only through this harvested catalog's
        # registered root; the browser cannot choose either URL.
        slug = str(card.get('id', '')).removeprefix('stac:').split('/')[0]
        registry = sources._cached('stac:registry', 86400, lambda: _registry()) if slug else []
        registered = next((e.get('url') for e in registry if e.get('slug') == slug), None)
        if not registered:
            raise
        base = registered
        collection = get(base)
    cid = info.get('collection')
    if collection.get('collections'):
        summary = next((c for c in collection['collections'] if c.get('id') == cid), None)
        if summary:
            self_url = next((l.get('href') for l in summary.get('links', []) if l.get('rel') == 'self'), None)
            base = urljoin(base, self_url) if self_url else base.rstrip('/') + '/' + str(cid)
            collection = get(base)
    root_link = next((l['href'] for l in collection.get('links', []) if l.get('rel') == 'root'), None)
    root_url = urljoin(base, root_link) if root_link else base
    root = collection if root_url == base else get(root_url)
    search_links = [l for d in (collection, root) for l in d.get('links', []) if l.get('rel') == 'search']
    search_links.sort(key=lambda l: l.get('method', 'GET').upper() != 'POST')
    search_link = next(iter(search_links), None)
    # Some API collections omit a search link but advertise Item Search conformance at the root.
    if not search_link and any('item-search' in c for c in root.get('conformsTo', [])):
        search_link = {'href': root_url.rstrip('/') + '/search', 'method': 'POST'}
    cap = max(1, min(int(limit), 20))
    out, visited, examined = [], set(), 0
    if search_link:
        url = urljoin(root_url.rstrip('/') + '/', search_link['href'])
        body = dict(collections=[info.get('collection') or collection.get('id')], bbox=bbox, limit=cap)
        if when:
            def timestamp(v, end=False):
                if len(v) == 10:
                    return v + ('T23:59:59Z' if end else 'T00:00:00Z')
                return v
            dates = when.split('/')
            body['datetime'] = '/'.join(timestamp(v, i == 1) for i, v in enumerate(dates))
        if cloud is not None and 'eo:cloud_cover' in collection.get('summaries', {}):
            body['query'] = {'eo:cloud_cover': {'lte': float(cloud)}}
        post = search_link.get('method', 'GET').upper() == 'POST'
        if not post:
            q = {k: ','.join(map(str, v)) if isinstance(v, list) else json.dumps(v) if isinstance(v, dict) else v
                 for k, v in body.items()}
            url += ('&' if '?' in url else '?') + urlencode(q)
        for _ in range(MAX_PAGES):
            identity = (url, json.dumps(body, sort_keys=True) if post else '')
            if identity in visited:
                break
            visited.add(identity)
            try:
                page = get(url, body=body if post else None)
            except requests.HTTPError as e:
                if e.response.status_code != 400 or 'query' not in body:
                    raise
                body.pop('query')
                if not post:
                    from urllib.parse import urlsplit, urlunsplit, parse_qsl
                    parts = urlsplit(url)
                    query = [(k, v) for k, v in parse_qsl(parts.query) if k != 'query']
                    url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
                page = get(url, body=body if post else None)
            for f in page.get('features', [])[:MAX_ITEMS - examined]:
                examined += 1
                it = item_summary(f, url, card)
                if belongs(it) and _matches(it, bbox, when, cloud):
                    out.append(it)
                if len(out) >= cap:
                    return out
            nxt = next((l for l in page.get('links', []) if l.get('rel') == 'next'), None)
            if not nxt or examined >= MAX_ITEMS:
                break
            url = urljoin(url, nxt['href']); post = nxt.get('method', 'GET').upper() == 'POST'
            body = {**body, **nxt.get('body', {})} if nxt.get('merge') else nxt.get('body', body)
    else:
        queue = [(base, collection)]
        for _ in range(MAX_ITEMS):
            if not queue or len(visited) >= MAX_PAGES or time.monotonic() - start > MAX_SECONDS:
                break
            url, doc = queue.pop(0)
            if url in visited:
                continue
            visited.add(url)
            doc = doc if doc is not None else get(url)
            if doc.get('type') == 'Collection' and cid and doc.get('id') != cid:
                continue
            if doc.get('type') == 'Feature':
                examined += 1
                it = item_summary(doc, url, card)
                if belongs(it) and _matches(it, bbox, when, cloud):
                    out.append(it)
                if len(out) >= cap:
                    break
            else:
                wanted = str(info.get('collection') or '').lower()
                title = str(card.get('title') or '').lower()
                links = [l for l in doc.get('links', []) if l.get('rel') in ('item', 'child', 'next') and l.get('href')]
                def priority(l):
                    href = l['href'].lower()
                    return (0 if wanted and wanted in href or title and title == str(l.get('title', '')).lower() else
                            1 if 'by-capital' in href else 2)
                links.sort(key=priority)
                exact = [l for l in links if priority(l) == 0]
                if exact:
                    links = exact
                queue = [(urljoin(url, l['href']), None) for l in links[:MAX_ITEMS]] + queue
                queue = queue[:MAX_ITEMS]
    return out


def _registry():
    url = 'https://stacindex.org/api/catalogs'
    # Registry is an array; use the same strict URL/redirect rules as catalog JSON.
    if not services.public_url(url, resolve=True):
        return []
    r = requests.get(url, timeout=5, allow_redirects=False)
    try:
        if r.status_code != 200 or len(r.content) > 2 * 1024 * 1024:
            return []
        d = r.json()
        return d if isinstance(d, list) else []
    finally:
        r.close()


def preview(s, it):
    from . import cog
    b = it.get('bbox')
    assets = it.get('assets') or {}
    access_note = 'Source data needs an account' if any(cog.needs_account(a) for a in assets.values()) else ''
    reasons = [access_note] if access_note else []
    tilejson = it.get('tilejson')
    if tilejson and not it.get('catalog_ref'):
        t = sources.stac_tiles(tilejson)
        if t and t.get('tiles'):
            return dict(t, bbox=t.get('bounds') or b, preview_path='own tiles')
    links = it.get('links') or []
    candidates = [a for a in (it.get('assets') or {}).values()] + links
    if tilejson:
        candidates = [{'href': tilejson, 'type': 'application/tilejson+json'}] + candidates
    for a in candidates:
        if cog.needs_account(a):
            reasons.append('This asset needs an account')
            continue
        href = a.get('href', '')
        if not services.public_url(href, resolve=False):
            continue
        typ, rel = a.get('type', ''), a.get('rel', '')
        if 'wmts' in (typ + ' ' + rel + ' ' + href).lower() and not all('{' + k + '}' in href for k in ('z', 'x', 'y')):
            try:
                t = services.wmts_preview(href, it)
                if t:
                    return dict(t, bbox=b, preview_path='own tiles')
            except (ValueError, requests.RequestException):
                pass
        if all('{' + k + '}' in href for k in ('z', 'x', 'y')):
            return dict(tiles=[href], bbox=b, minzoom=0, maxzoom=20, preview_path='own tiles')
        if 'tilejson' in typ or rel in ('tilejson', 'tiles') or href == tilejson:
            try:
                t = sources.stac_tiles(href)
                if t and t.get('tiles'):
                    return dict(t, bbox=t.get('bounds') or b, preview_path='own tiles')
            except (ValueError, requests.RequestException):
                pass
    def score(k):
        a = assets[k]
        return (0 if k.lower() in ('visual', 'rgb', 'image', 'true_color', 'preview') or 'visual' in a.get('roles', []) else 1,
                0 if 'cloud-optimized' in a.get('type', '') else 1)
    for name in sorted(assets, key=score):
        a = assets[name]
        if not ('tiff' in a.get('type', '').lower() or a.get('href', '').split('?')[0].lower().endswith(('.tif', '.tiff'))):
            continue
        try:
            cog.probe_asset(a)
            return dict(cog.register(s, it, name), access_note=access_note)
        except (ValueError, requests.RequestException) as e:
            reasons.append(str(e))
    for name, a in assets.items():
        if cog.needs_account(a):
            continue
        if (name in ('thumbnail', 'overview', 'rendered_preview') or set(a.get('roles', [])) & {'thumbnail', 'overview'}) and services.public_url(a.get('href'), resolve=False):
            if valid_bbox(b):
                return dict(image=a['href'], bbox=b, coordinates=[[b[0], b[3]], [b[2], b[3]], [b[2], b[1]], [b[0], b[1]]],
                            preview_path='thumbnail', minzoom=0, maxzoom=20, access_note=access_note)
    raise ValueError('; '.join(dict.fromkeys(reasons)) or 'No public tile, COG or thumbnail preview on this scene')
