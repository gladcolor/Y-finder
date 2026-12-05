"""Small capped compressed conversation copies. Tokens are stored only as hashes."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from collections import defaultdict, deque

from .config import RUNTIME_DIR, SHARE_DAYS, SHARE_MAX_BYTES, SHARE_RATE_PER_HOUR, SHARE_DAILY_CAP
from .projects import validate

SHARE_DIR = RUNTIME_DIR / 'shares'
MAX_REQUEST = 1024 * 1024
MAX_STORED = 300 * 1024
ID = re.compile(r'[A-Za-z0-9_-]{22,64}')
_lock = threading.RLock()
_rate = defaultdict(deque)
_day = {}


class ShareError(Exception):
    def __init__(self, message, status):
        self.message, self.status = message, status


def _path(ident):
    if not ID.fullmatch(ident):
        raise ShareError('This link is gone or has expired.', 404)
    return SHARE_DIR / (ident + '.json.gz')


def _read(ident):
    path = _path(ident)
    try:
        if time.time() - path.stat().st_mtime > SHARE_DAYS * 86400:
            raise ShareError('This link is gone or has expired.', 404)
        with gzip.open(path, 'rb') as f:
            raw = f.read(MAX_REQUEST + 1)
        if len(raw) > MAX_REQUEST:
            raise ValueError()
        return json.loads(raw), path
    except (OSError, ValueError):
        raise ShareError('This link is gone or has expired.', 404) from None


def _authorized(record, token):
    return bool(token) and hmac.compare_digest(record['token_hash'], hashlib.sha256(token.encode()).hexdigest())


def _limit(ip):
    now = time.time()
    today = time.strftime('%Y-%m-%d')
    if _day.get('date') != today:
        _day.update(date=today, n=0)
    for addr in list(_rate):
        while _rate[addr] and now - _rate[addr][0] >= 3600:
            _rate[addr].popleft()
        if not _rate[addr]:
            del _rate[addr]
    if _day['n'] >= SHARE_DAILY_CAP or len(_rate[ip]) >= SHARE_RATE_PER_HOUR:
        raise ShareError('The share limit has been reached. Please try later.', 429)
    _rate[ip].append(now)
    _day['n'] += 1


def sweep(now=None):
    now = time.time() if now is None else now
    count = 0
    with _lock:
        if SHARE_DIR.exists():
            for path in SHARE_DIR.glob('*.json.gz'):
                if now - path.stat().st_mtime > SHARE_DAYS * 86400:
                    path.unlink(missing_ok=True)
                    count += 1
    return count


def save(project, ip, ident=None, token=''):
    project = validate(project)
    with _lock:
        if ident:
            old, path = _read(ident)
            if not _authorized(old, token):
                raise ShareError('This link cannot be changed with that delete token.', 403)
            token_hash = old['token_hash']
        else:
            ident, token = secrets.token_urlsafe(18), secrets.token_urlsafe(32)
            path = _path(ident)
            token_hash = hashlib.sha256(token.encode()).hexdigest()
        expires = time.time() + SHARE_DAYS * 86400
        raw = json.dumps({'project': project, 'token_hash': token_hash}, ensure_ascii=False, allow_nan=False).encode()
        if len(raw) > MAX_REQUEST:
            raise ShareError('This conversation is too large to share.', 413)
        compressed = gzip.compress(raw, mtime=0)
        if len(compressed) > MAX_STORED:
            raise ShareError('This conversation is too large to share.', 413)
        sweep()
        SHARE_DIR.mkdir(parents=True, exist_ok=True)
        total = sum(p.stat().st_size for p in SHARE_DIR.glob('*') if p.is_file())
        if total - (path.stat().st_size if path.exists() else 0) + len(compressed) > SHARE_MAX_BYTES:
            raise ShareError('The share store is full. Save to a file instead.', 507)
        _limit(ip)
        temp = path.with_suffix('.part')
        try:
            temp.write_bytes(compressed)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        return {'id': ident, 'delete_token': token, 'expires': dt.datetime.fromtimestamp(expires, dt.timezone.utc).isoformat()}


def get(ident):
    with _lock:
        return _read(ident)[0]['project']


def delete(ident, token):
    with _lock:
        record, path = _read(ident)
        if not _authorized(record, token):
            raise ShareError('This link cannot be deleted with that delete token.', 403)
        path.unlink()
