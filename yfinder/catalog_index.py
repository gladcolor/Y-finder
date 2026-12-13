"""Bounded, disk-backed search. Building uses an atomic replacement for live readers."""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit
try:
    import sqlite3
except ImportError:
    # QGIS-bundled Python keeps sqlite3.dll beside QGIS, outside Python's DLLs.
    import sys
    if os.name != 'nt':
        raise
    _dll_dir = Path(sys.base_prefix).parents[1] / 'bin'
    if not (_dll_dir / 'sqlite3.dll').exists():
        raise
    _dll_handle = os.add_dll_directory(str(_dll_dir))
    import sqlite3

from .config import RUNTIME_DIR


def index_path():
    return Path(os.environ.get('YFINDER_CATALOG_INDEX', RUNTIME_DIR / 'catalog_index.sqlite'))


def dedup_keys(c):
    norm = lambda s: ''.join(ch for ch in unicodedata.normalize('NFKC', str(s or '')).casefold() if ch.isalnum())
    link = urlsplit(str(c.get('url') or ''))
    normalized_url = urlunsplit((link.scheme.lower(), link.netloc.lower(), link.path.rstrip('/'), link.query, ''))
    return normalized_url, norm(c.get('title')) + '|' + norm(c.get('provider'))


# A local layer is one whose extent is smaller than this many degrees across; wider extents (states, countries,
# the globe) are found by the plain text search anyway.
LOCAL_MAX_DEG = 6.0


def _box(b):
    """A valid [w, s, e, n] box, or None."""
    try:
        w, s, e, n = (float(x) for x in b)
    except (TypeError, ValueError):
        return None
    if not (-180 <= w <= e <= 180 and -90 <= s <= n <= 90):
        return None
    return w, s, e, n


def build_index(paths, target=None, access_overlay=None):
    from .catalog import tokens
    from .arcgis_access import Overlay, OVERLAY
    paths = list(paths)
    overlay = Overlay([access_overlay] if access_overlay is not None else [Path(p).parent / OVERLAY for p in paths])
    target = Path(target or index_path())
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix('.building.sqlite')
    if tmp.exists():
        tmp.unlink()
    db = sqlite3.connect(tmp)
    counts = {}
    try:
        db.executescript('''CREATE TABLE cards(id TEXT PRIMARY KEY, kind TEXT, access TEXT, source TEXT, payload TEXT);
            CREATE INDEX filters ON cards(source,access,kind);
            CREATE INDEX source_browse ON cards(source,id);
            CREATE INDEX access_browse ON cards(access,source,id);
            CREATE TABLE catalog_sources(source TEXT PRIMARY KEY, n INTEGER);
            CREATE VIRTUAL TABLE search USING fts5(title, keywords, description, provider, source, tokenize='unicode61');
            CREATE VIRTUAL TABLE boxes USING rtree(id, w, e, s, n);''')
        for path in paths:
            with open(path, encoding='utf-8') as f:
                for line in f:
                    try:
                        c = json.loads(line)
                    except ValueError:
                        continue  # a half-written last line while a harvest is still writing
                    c = overlay.apply(c)
                    old = db.execute('SELECT rowid FROM cards WHERE id=?', (c['id'],)).fetchone()
                    if old:
                        db.execute('DELETE FROM search WHERE rowid=?', old)
                        db.execute('DELETE FROM boxes WHERE id=?', old)
                        db.execute('DELETE FROM cards WHERE rowid=?', old)
                    row = db.execute('INSERT INTO cards VALUES(?,?,?,?,?)', (c['id'], c.get('kind', 'dataset'), c.get('access_class', 'unknown'), c.get('source', ''), json.dumps(c, ensure_ascii=False))).lastrowid
                    db.execute('INSERT INTO search(rowid,title,keywords,description,provider,source) VALUES(?,?,?,?,?,?)',
                               (row, *(' '.join(tokens(str(c.get(k, '')))) for k in ('title', 'keywords', 'description', 'provider', 'source'))))
                    box = _box(c.get('bbox'))
                    if box:
                        db.execute('INSERT INTO boxes VALUES(?,?,?,?,?)', (row, box[0], box[2], box[1], box[3]))
        db.execute("INSERT INTO search(search) VALUES('optimize')")
        counts = dict(db.execute('SELECT source, count(*) FROM cards GROUP BY source'))
        db.executemany('INSERT INTO catalog_sources VALUES(?,?)', counts.items())
        db.commit()
    finally:
        db.close()
    os.replace(tmp, target)
    return {'total': sum(counts.values()), 'sources': counts}


_values_cache = {}


def warm():
    """Read the kinds and access classes of the current index file (a 2 to 3 s scan on the server, once per file)."""
    ix = Index()
    return ix.values('kind'), ix.values('access')


class Index:
    def __init__(self, path=None):
        self.path = Path(path or index_path())

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)
        try:
            yield db
        finally:
            db.close()

    def search(self, terms, kind='any', access='any', source='any', limit=100, bbox=None, offset=0):
        """Cards matching the terms, best first. With a bbox (the study area), the best local matches inside it
        come first, then the best matches anywhere. Offset pages through a browse (no terms)."""
        if not self.path.exists():
            return []
        box = _box(bbox) if bbox else None
        if box and terms:
            local = self._search(terms, kind, access, source, limit, box)
            ids = {c.get('id') for c in local}
            return local + [c for c in self._search(terms, kind, access, source, limit) if c.get('id') not in ids]
        return self._search(terms, kind, access, source, limit, offset=offset)

    def values(self, field):
        """The kinds or access classes in the index, read once per index file. A filter for a value the harvest
        never produces (tools, methods, Yale access) then returns at once instead of scanning every card."""
        if field not in ('kind', 'access') or not self.path.exists():
            return set()
        key = (str(self.path), self.path.stat().st_mtime, field)
        if key not in _values_cache:
            if len(_values_cache) > 16:
                _values_cache.clear()
            with self.connect() as db:
                _values_cache[key] = {r[0] for r in db.execute('SELECT DISTINCT ' + field + ' FROM cards')}
        return _values_cache[key]

    def may_hold(self, kind='any', access='any', source='any'):
        """Whether any harvested card can pass these filters: the index holds that kind and access class and a source
        of that name. Harvested cards are all datasets, so a method or tool search need not look at them (or at
        their vectors) at all."""
        if not self.path.exists():
            return False
        for field, value in (('kind', kind), ('access', access)):
            if value != 'any' and value not in self.values(field):
                return False
        return source == 'any' or any(source.lower() in name.lower() for name in self.counts())

    def _search(self, terms, kind='any', access='any', source='any', limit=100, box=None, offset=0):
        for field, value in (('kind', kind), ('access', access)):
            if value != 'any' and value not in self.values(field):
                return []
        clauses, args = [], []
        if terms:
            clauses.append('search MATCH ?')
            args.append(' OR '.join('"' + str(t).replace('"', '""') + '"' for t in list(terms)[:50]))
            clauses.append('rank MATCH ?')
            args.append('bm25(3,2,1,1,1)')
        for field, value in (('kind', kind), ('access', access)):
            if value != 'any':
                clauses.append('c.' + field + '=?')
                args.append(value)
        if source != 'any':
            names = [name for name in self.counts() if source.lower() in name.lower()]
            if not names:
                return []
            clauses.append('c.source IN (' + ','.join('?' for _ in names) + ')')
            args.extend(names)
        match = ' JOIN search ON search.rowid=c.rowid' if terms else ''
        if box:
            try:
                with self.connect() as db:
                    db.execute('SELECT 1 FROM boxes LIMIT 1')
            except sqlite3.OperationalError:  # an index built before extents were indexed
                return []
            match += ' JOIN boxes b ON b.id=c.rowid'
            clauses += ['b.w<=?', 'b.e>=?', 'b.s<=?', 'b.n>=?', 'b.e-b.w<=?']
            args += [box[2], box[0], box[3], box[1], LOCAL_MAX_DEG]
        order = 'rank' if terms else 'c.source,c.id'
        sql = 'SELECT c.payload FROM cards c' + match + (' WHERE ' + ' AND '.join(clauses) if clauses else '') + ' ORDER BY ' + order + ' LIMIT ? OFFSET ?'
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute(sql, (*args, min(max(1, limit), 600), max(0, int(offset or 0))))]

    def get_many(self, ids):
        """Cards by id (any order); ids not in the index are left out."""
        ids = list(dict.fromkeys(ids))
        if not ids or not self.path.exists():
            return []
        out = []
        with self.connect() as db:
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                out += [json.loads(r[0]) for r in db.execute(
                    'SELECT payload FROM cards WHERE id IN (' + ','.join('?' * len(part)) + ')', part)]
        return out

    def get(self, cid):
        if not self.path.exists():
            return None
        with self.connect() as db:
            row = db.execute('SELECT payload FROM cards WHERE id=?', (cid,)).fetchone()
        return json.loads(row[0]) if row else None

    def counts(self):
        if not self.path.exists():
            return {}
        with self.connect() as db:
            try:
                return dict(db.execute('SELECT source,n FROM catalog_sources'))
            except sqlite3.OperationalError:  # indexes built by the initial schema
                return dict(db.execute('SELECT source,count(*) FROM cards GROUP BY source'))
