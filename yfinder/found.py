"""Remember accepted public dataset metadata only, never a session or recommendation payload."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from urllib.parse import urljoin

import requests

from . import harvest as h
from . import licensed
from .config import RUNTIME_DIR

DIRECTORY = RUNTIME_DIR / 'harvest'
MAX_CARDS = 10000
MAX_BYTES = 20 * 1024 * 1024
_lock = threading.RLock()


def link_ok(url):
    """A positive public HTTP response, with public-host checks on every redirect; no body download."""
    for _ in range(6):
        if not h.url(url) or licensed.blocked(url):  # blocked vendor sites are never requested (not "ok" either)
            return False
        try:
            with requests.get(url, headers={'User-Agent': 'Y-finder metadata link check'}, timeout=(4, 6),
                              stream=True, allow_redirects=False) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get('Location', ''))
                    continue
                return 200 <= response.status_code < 300
        except requests.RequestException:
            return False
    return False


def learn(picks, catalog):
    if os.environ.get('YFINDER_LINKCHECK', '1') == '0':
        return
    for pick in picks:
        meta = pick.get('meta') or {}
        if pick.get('verified') not in ('search', 'web') or pick.get('link_dead'):
            continue
        if catalog.get(pick.get('ref') or '') or (meta.get('id') and catalog.get(meta['id'])):
            continue
        # File I/O or an unavailable source must not interrupt the user's recommendation.
        try:
            if pick.get('link_checked') is True:
                remember(meta, checked=True)
        except (OSError, ValueError, TypeError):
            continue


@contextmanager
def storage_lock(directory):
    """Threads and independent web workers serialize with the same advisory lock."""
    directory.mkdir(parents=True, exist_ok=True)
    with _lock, (directory / '.found.lock').open('a+b') as f:
        if os.name == 'nt':
            import msvcrt
            f.seek(0, 2)
            if not f.tell():
                f.write(b'0')
                f.flush()
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == 'nt':
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def candidate(meta):
    """Strict allowlist; the caller supplies dataset metadata, never the pick's why/factors/scope."""
    link = h.url(meta.get('url'))
    title = h.text(meta.get('title'), 300)
    if not link or not title:
        return None
    u = urlsplit(link)
    # Only public dataset identifier parameters may survive. Unknown queries may contain user text or tokens.
    params = parse_qsl(u.query, keep_blank_values=True)
    if any(k.lower() not in {'id', 'dataset', 'collection', 'doi', 'asset'} or len(v) > 300 for k, v in params):
        return None
    link = urlunsplit((u.scheme.lower(), u.netloc.lower(), u.path.rstrip('/'), urlencode(sorted(params)), ''))
    c = dict(id='found:' + hashlib.sha256(link.encode()).hexdigest()[:24], kind='dataset', source='Found on the web',
             title=title, provider=h.text(meta.get('provider'), 200), url=link,
             services=h.service_links(meta.get('services') if isinstance(meta.get('services'), list) else []),
             bbox=h.bbox(meta.get('bbox')), t0=None, t1=None,
             access='Check source terms', access_class='unknown')
    # Service queries are also request data. Keep only query-free public endpoints.
    c['services'] = [s for s in c['services'] if not urlsplit(s['url']).query]
    for k in ('t0', 't1'):
        value = meta.get(k)
        if isinstance(value, int) and not isinstance(value, bool) and 1000 <= value <= 3000:
            c[k] = value
    return c


def remember(meta, *, checked, directory=None):
    if checked is not True:
        return False
    c = candidate(meta)
    if not c:
        return False
    directory = Path(directory) if directory is not None else DIRECTORY
    path = directory / 'found.jsonl'
    with storage_lock(directory):
        rows = []
        if path.exists():
            with path.open(encoding='utf-8') as f:
                for line in f:
                    try:
                        row = json.loads(line)
                        if row.get('id') == c['id']:
                            return False
                        rows.append(line if line.endswith('\n') else line + '\n')
                    except ValueError:
                        continue  # recover a torn line
        rows.append(json.dumps(c, ensure_ascii=False) + '\n')
        rows = rows[-MAX_CARDS:]
        sizes = [len(row.encode('utf-8')) for row in rows]
        size = sum(sizes)
        start = 0
        while size > MAX_BYTES and start < len(rows):
            size -= sizes[start]
            start += 1
        fd, tmp = tempfile.mkstemp(prefix='found-', suffix='.tmp', dir=directory)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as out:
                out.writelines(rows[start:])
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, path)
        finally:
            Path(tmp).unlink(missing_ok=True)
    return True


def harvest_found(directory):
    """Atomic writers make found.jsonl a stable index input; never refresh/truncate it in Harvester."""
    directory = Path(directory)
    with storage_lock(directory):
        path = directory / 'found.jsonl'
        if not path.exists():
            path.write_text('', encoding='utf-8', newline='\n')
