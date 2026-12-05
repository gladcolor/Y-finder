"""Anonymous ArcGIS access evidence and an atomic, bounded repair snapshot."""
from __future__ import annotations

from collections import Counter
import datetime as dt
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit, urlunsplit

import requests

from .config import USER_AGENT

OVERLAY = 'arcgis_access.json'
ROOT = 'https://www.arcgis.com/sharing/rest/'
TYPES = '(type:"Feature Service" OR type:"Map Service" OR type:"Image Service" OR type:"Vector Tile Service")'
KEYWORDS = ('Requires Subscription', 'Requires Credits')
TEXT = {
    'request': 'ArcGIS subscriber content: needs an ArcGIS organizational account (many universities have one).',
    'paid': 'ArcGIS premium content: needs an ArcGIS organizational account and uses credits.',
}


def labels(item):
    """Read explicit markers, including Python-list fragments in real metadata."""
    props = item.get('properties')
    props = props if isinstance(props, dict) else {}
    found = set()
    for values in (item.get('typeKeywords'), props.get('typeKeywords')):
        if isinstance(values, str):
            values = values.split(',')
        for value in values if isinstance(values, list) else []:
            if not isinstance(value, str):
                continue
            m = re.fullmatch(r'''[\s\[\],]*(?:u)?['"]?(Requires Subscription|Requires Credits)['"]?[\s\[\],]*''', value, re.I)
            if m:
                found.add(m.group(1).casefold())
    evidence = [k for k in KEYWORDS if k.casefold() in found]
    if not evidence:
        return {}
    cls = 'paid' if KEYWORDS[1] in evidence else 'request'
    return dict(access_class=cls, access=TEXT[cls], access_evidence=evidence)


def blocked_reason(card):
    evidence = labels(card)
    cls = evidence.get('access_class') or card.get('access_class')
    arcgis = (str(card.get('id', '')).startswith(('agol:', 'hub:'))
              or card.get('source') in ('ArcGIS Online', 'ArcGIS Hub')
              or card.get('access_evidence') or evidence)
    if arcgis and cls in TEXT:
        return TEXT[cls] + ' Open the source to use it with your account.'
    return ''


def service_key(value):
    """Ignore presentation/query differences. Keep sublayer boundaries intact."""
    if not isinstance(value, str):
        return ''
    u = urlsplit(value)
    if u.scheme not in ('https', 'http') or not u.hostname:
        return ''
    return urlunsplit(('https', u.netloc.lower(), u.path.rstrip('/').lower(), '', ''))


class Overlay:
    def __init__(self, paths=()):
        self.ids, self.urls = {}, {}
        for path in dict.fromkeys(map(Path, paths)):
            if not path.exists():
                continue
            data = json.loads(path.read_text(encoding='utf-8'))
            for row in data['items']:
                label = labels({'typeKeywords': row['access_evidence']})
                if not label:
                    raise ValueError('ArcGIS access overlay has no access evidence')
                label['access_checked_at'] = row.get('checked_at') or data['checked_at']
                self._merge(self.ids, row['id'], label)
                if key := service_key(row.get('service_url')):
                    self._merge(self.urls, key, label)

    @staticmethod
    def _merge(mapping, key, label):
        if key not in mapping or label['access_class'] == 'paid':
            mapping[key] = label

    def apply(self, card):
        if not (str(card.get('id', '')).startswith(('agol:', 'hub:'))
                or card.get('source') in ('ArcGIS Online', 'ArcGIS Hub')):
            return card
        cid = str(card.get('id', '')).split(':', 1)[-1]
        candidates = [self.ids.get(cid), self.ids.get(cid.split('_')[0])]
        urls = [card.get('service_url')] + [s.get('url') for s in card.get('services', []) if isinstance(s, dict)]
        for url in urls:
            key = service_key(url)
            candidates.append(self.urls.get(key))
            if re.search(r'/(?:featureserver|mapserver|imageserver)/\d+$', key):
                candidates.append(self.urls.get(key.rsplit('/', 1)[0]))
        candidates = [c for c in candidates if c]
        if candidates:
            label = max(candidates, key=lambda c: c['access_class'] == 'paid')
            if card.get('access_class') != 'paid' or label['access_class'] == 'paid':
                card = dict(card, **label)
        return card


def refresh(directory, *, get=None, today=None, force=False, max_requests=100, pause=0.35):
    """Refresh weekly or bootstrap. Incomplete searches retain the previous file.

    Hub accepts all owners, so search public items of all four service types.
    Record the smaller AGOL scope too. Split modified dates at the search ceiling.
    """
    today = today or dt.datetime.now(dt.timezone.utc).date()
    directory = Path(directory)
    path = directory / OVERLAY
    try:
        old = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        age = (today - dt.date.fromisoformat(old['checked_at'])).days if old else 7
    except (ValueError, KeyError):
        age = 7
    if not force and 0 <= age < 7:
        return {'status': 'current'}
    requests_used = 0
    def fetch(endpoint, params):
        nonlocal requests_used
        if requests_used >= max_requests:
            raise ValueError('ArcGIS access refresh reached its request limit')
        if requests_used:
            time.sleep(max(0, pause))
        requests_used += 1
        if get:
            data = get(ROOT + endpoint, params)
        else:
            response = requests.get(ROOT + endpoint, params=params, headers={'User-Agent': USER_AGENT}, timeout=30)
            response.raise_for_status()
            data = response.json()
        if not isinstance(data, dict) or data.get('error'):
            raise ValueError('ArcGIS access metadata is unavailable')
        return data
    tmp = None
    try:
        portal = fetch('portals/self', {'f': 'json'})
        groups = fetch('community/groups', {'f': 'json', 'q': portal['livingAtlasGroupQuery'], 'num': 100})
        gid = next(g['id'] for g in groups['results'] if re.fullmatch('[a-f0-9]{32}', g.get('id', '')))
        agol_scope = f'(contentstatus:public_authoritative OR group:{gid}) AND {TYPES}'
        query = 'access:public AND ' + TYPES + ' AND (' + ' OR '.join('typekeywords:"' + k + '"' for k in KEYWORDS) + ')'
        items, totals = {}, []
        pending = [(0, int(time.time() * 1000))]
        while pending:
            lo, hi = pending.pop()
            start, seen, expected = 1, set(), None
            while True:
                q = query + f' AND modified:[{lo} TO {hi}]'
                data = fetch('search', dict(f='json', q=q, num=100, start=start, sortField='id', sortOrder='asc'))
                total = data['total']
                if total >= 10000:
                    if hi <= lo:
                        raise ValueError('ArcGIS access search cannot be fully paged')
                    mid = (lo + hi) // 2
                    pending.extend([(lo, mid), (mid + 1, hi)])
                    break
                if expected is not None and total != expected:
                    raise ValueError('ArcGIS access search changed during refresh')
                expected = total
                for raw in data['results']:
                    label = labels(raw)
                    if not label or not re.fullmatch('[a-f0-9]{32}', raw.get('id', '')):
                        raise ValueError('ArcGIS access search returned incomplete evidence')
                    seen.add(raw['id'])
                    items[raw['id']] = dict(id=raw['id'], title=raw.get('title'), service_url=raw.get('url'),
                                             checked_at=today.isoformat(), **label)
                next_start = data['nextStart']
                if next_start == -1:
                    if len(seen) != expected:
                        raise ValueError('ArcGIS access search returned a partial page')
                    totals.append(total)
                    break
                if next_start <= start or not data['results']:
                    raise ValueError('ArcGIS access search did not advance')
                start = next_start
        classes = dict(Counter(r['access_class'] for r in items.values()))
        snapshot = dict(checked_at=today.isoformat(), query=query, agol_scope=agol_scope,
                        requests=requests_used, total=sum(totals), classes=classes,
                        items=[items[cid] for cid in sorted(items)])
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', dir=directory,
                                         prefix='.arcgis-access-', suffix='.tmp', delete=False) as f:
            tmp = Path(f.name)
            json.dump(snapshot, f, ensure_ascii=False, indent=2)
            f.write('\n')
        os.replace(tmp, path)
        return dict(status='updated', total=len(items), classes=classes, requests=requests_used)
    except (requests.RequestException, ValueError, KeyError, TypeError, StopIteration, OSError) as e:
        return dict(status='kept', requests=requests_used, note='ArcGIS access refresh failed. Kept the previous overlay. ' + str(e)[:200])
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
