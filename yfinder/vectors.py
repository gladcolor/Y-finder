"""Semantic search over catalog cards.

Keyword search finds "land surface temperature" for "land surface temperature"; this finds it for "urban heat
islands" too. Every card (the core catalog and the harvested public catalogs) is embedded once with OpenAI's
text-embedding-3-small, cut to 256 dimensions and kept as 8-bit integers (about 180 MB for 700,000 cards). The
serving copy is unpacked to 32-bit floats (about 700 MB on disk, memory-mapped), so a search, which embeds the query
(cached) and multiplies it with every card, is one fast matrix product, not a conversion of every row. yfinder/catalog.py adds this semantic score to the keyword score; without vectors, or when
the embedding service fails, search is keywords only.

Files (RUNTIME_DIR, or YFINDER_VECTOR_DIR): `vectors.sqlite` keeps every card's vector with a hash of the text it
came from, so an update embeds only new or changed cards; the serving copy is a set of three files, rows sorted by id:
`vectors.<version>.npy` (float32), `vector_ids.<version>.npy` and `vector_boxes.<version>.npy`. An update writes a new
set in batches straight into the files (it never holds every row in memory), then names it in `vectors.json` in one
step; readers load the set that file names, all three together, and the set before it stays on disk until the next
update, so a reader that is just opening it still finds it. (`vectors.npy`, `vector_ids.npy` and `vector_boxes.npy`
without a version are the older layout; they are read until the first update writes a versioned set.)
"""
from __future__ import annotations

import atexit
from collections import OrderedDict, deque
import hashlib
import json
import math
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .catalog_index import sqlite3  # finds the SQLite library on Windows builds that keep it elsewhere
from .config import EMBED_USD_PER_M, RUNTIME_DIR

MODEL = "text-embedding-3-small"
DIMS = 256
CHUNK = 131072         # rows scored at a time
LOCAL_MAX_DEG = 6.0    # as in catalog_index: wider extents are not "local"
POINTER = "vectors.json"
EXPORT_ROWS = 8192     # rows written to the serving files at a time
TRIES = 6              # attempts per embedding batch before it is left for the next update
QUERY_TALLY_SECONDS = 300  # query embeddings are added to the daily tally at most this often


def vector_dir() -> Path:
    return Path(os.environ.get("YFINDER_VECTOR_DIR", RUNTIME_DIR))


def card_text(c: dict) -> str:
    """What a card is about, in one short paragraph: title, provider, keywords, the start of the description."""
    kw = c.get("keywords")
    kw = " ".join(kw) if isinstance(kw, list) else str(kw or "")
    parts = [str(c.get("title") or ""), str(c.get("provider") or ""), kw[:200], str(c.get("description") or "")[:400]]
    return re.sub(r"\s+", " ", ". ".join(p for p in parts if p)).strip()[:700]


def text_hash(text: str) -> str:
    return hashlib.sha1((MODEL + str(DIMS) + text).encode("utf-8")).hexdigest()[:16]


def embed_cost(tokens: float) -> float:
    return tokens * EMBED_USD_PER_M / 1e6


def estimate_tokens(chars: int) -> int:
    """About four characters a token; used when the embedding service does not report its count."""
    return math.ceil(chars / 4)


# ---------------------------------------------------------------------------- embedding
def _client():
    from openai import OpenAI
    from .config import openai_key
    return OpenAI(api_key=openai_key(), timeout=60, max_retries=4)


def embed(texts: list[str], client=None, spent: list | None = None) -> np.ndarray:
    """Unit vectors, float32, one row per text. spent, when given, receives the tokens the service reports."""
    client = client or _client()
    out = client.embeddings.create(model=MODEL, input=[t or " " for t in texts], dimensions=DIMS)
    if spent is not None:
        spent.append(int(getattr(getattr(out, "usage", None), "total_tokens", 0) or 0))
    v = np.array([d.embedding for d in sorted(out.data, key=lambda d: d.index)], dtype=np.float32)
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


def to_int8(v: np.ndarray) -> np.ndarray:
    return np.clip(np.round(v * 127), -127, 127).astype(np.int8)


_query_cache: OrderedDict[str, np.ndarray] = OrderedDict()
_query_lock = threading.Lock()
_query_spend = {"n": 0, "chars": 0, "at": time.monotonic()}


def _tally_queries(texts, force: bool = False) -> None:
    """Add embedded search phrases to the daily tally: a count and an estimated cost, never the phrases."""
    with _query_lock:
        _query_spend["n"] += len(texts)
        _query_spend["chars"] += sum(len(t) for t in texts)
        if not _query_spend["n"] or (not force and time.monotonic() - _query_spend["at"] < QUERY_TALLY_SECONDS):
            return
        n, chars = _query_spend["n"], _query_spend["chars"]
        _query_spend.update(n=0, chars=0, at=time.monotonic())
    from . import usage
    usage.add("query_embed", embed_cost(estimate_tokens(chars)), n=n)


atexit.register(lambda: _tally_queries([], force=True))


def query_vector(q: str, embedder=None) -> np.ndarray | None:
    """The query's unit vector, or None when embedding is not available (no key, no network, an API error)."""
    q = re.sub(r"\s+", " ", (q or "").strip().lower())[:500]
    if not q:
        return None
    with _query_lock:
        if q in _query_cache:
            _query_cache.move_to_end(q)
            return _query_cache[q]
    try:
        v = (embedder or embed)([q])[0]
    except Exception:  # search must keep working without the embedding service
        return None
    _tally_queries([q])
    with _query_lock:
        _query_cache[q] = v
        while len(_query_cache) > 2000:
            _query_cache.popitem(last=False)
    return v


def warm(queries, embedder=None) -> None:
    """Embed the queries not yet cached in one call, so searches run side by side do not each wait for the API."""
    todo = []
    with _query_lock:
        for q in queries:
            q = re.sub(r"\s+", " ", (q or "").strip().lower())[:500]
            if q and q not in _query_cache and q not in todo:
                todo.append(q)
    if not todo:
        return
    try:
        v = (embedder or embed)(todo)
    except Exception:  # each search falls back to its own call, or to keywords only
        return
    _tally_queries(todo)
    with _query_lock:
        for q, row in zip(todo, v):
            _query_cache[q] = row
        while len(_query_cache) > 2000:
            _query_cache.popitem(last=False)


# ---------------------------------------------------------------------------- the serving copy
_SET_FILE = re.compile(r"vector(?:s|_ids|_boxes)(?:\.([\w-]+))?\.npy")


def set_files(d: Path, version: str) -> tuple[Path, Path, Path]:
    """The matrix, ids and boxes of a published set; version '' is the older unversioned layout."""
    tag = "." + version if version else ""
    return d / f"vectors{tag}.npy", d / f"vector_ids{tag}.npy", d / f"vector_boxes{tag}.npy"


def published(d: Path) -> str | None:
    """The version vectors.json names: '' when there is none but the older unversioned files exist, else None."""
    try:
        return str(json.loads((Path(d) / POINTER).read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return "" if (Path(d) / "vectors.npy").exists() else None


def whole_set(M, ids, boxes) -> bool:
    """Whether three loaded files make one set: one row each per card, and the matrix as wide as DIMS."""
    return M.ndim == 2 and M.shape[1] == DIMS and len(ids) == len(M) and boxes.shape == (len(M), 4)


class Vectors:
    """The serving copy, loaded once and again whenever an update publishes a new set. Each search works on one
    snapshot (matrix, ids, boxes), so a reload in another thread never mixes two sets."""

    def __init__(self, directory=None):
        self.dir = Path(directory or vector_dir())
        self._stamp = None
        self._lock = threading.Lock()
        self._set = (None, None, None)

    @property
    def M(self):
        return self._set[0]

    @property
    def ids(self):
        return self._set[1]

    @property
    def boxes(self):
        return self._set[2]

    def _current(self):
        """(stamp, version) of what is published now: vectors.json, else the unversioned matrix, else None."""
        for name, versioned in ((POINTER, True), ("vectors.npy", False)):
            try:
                st = (self.dir / name).stat()
            except OSError:
                continue
            return (name, st.st_ino, st.st_mtime_ns, st.st_size), versioned
        return None, False

    def _load(self) -> bool:
        stamp, versioned = self._current()
        if stamp is None:
            self._set, self._stamp = (None, None, None), None
            return False
        if stamp != self._stamp:
            with self._lock:
                if stamp != self._stamp:
                    try:
                        version = published(self.dir) if versioned else ""
                        if version is None:
                            raise OSError("no published set")
                        m, i, b = set_files(self.dir, version)
                        M = np.load(m, mmap_mode="r")
                        ids = np.load(i, mmap_mode="r")
                        boxes = np.load(b, mmap_mode="r")
                        if not whole_set(M, ids, boxes):
                            raise ValueError("the matrix, ids and boxes do not belong together")
                    except (OSError, ValueError):
                        M = self._set[0]  # keep serving the set already loaded; the next search tries again
                        return M is not None and len(M) > 0
                    self._set, self._stamp = (M, ids, boxes), stamp
        M = self._set[0]
        return M is not None and len(M) > 0

    def __len__(self):
        return len(self._set[0]) if self._load() else 0

    @staticmethod
    def _scores(M, qv: np.ndarray, rows=None) -> np.ndarray:
        q = qv.astype(np.float32)
        if rows is not None:
            return np.asarray(M[rows], dtype=np.float32) @ q
        out = np.empty(len(M), dtype=np.float32)
        for i in range(0, len(M), CHUNK):  # chunks keep a cold start from reading the whole file at once
            out[i:i + CHUNK] = M[i:i + CHUNK] @ q
        return out

    def nearest(self, qv: np.ndarray, k: int = 200, bbox=None) -> list[tuple[str, float]]:
        """The k nearest cards: [(id, cosine)], best first. With a bbox, only cards whose extent lies across it and is
        under LOCAL_MAX_DEG wide (a town's own layers)."""
        if qv is None or not self._load():
            return []
        M, ids, b = self._set
        rows = None
        if bbox:
            w, s, e, n = (float(x) for x in bbox)
            mask = (b[:, 0] <= e) & (b[:, 2] >= w) & (b[:, 1] <= n) & (b[:, 3] >= s) & ((b[:, 2] - b[:, 0]) <= LOCAL_MAX_DEG)
            rows = np.flatnonzero(mask)
            if not len(rows):
                return []
        sc = self._scores(M, qv, rows)
        k = min(k, len(sc))
        top = np.argpartition(-sc, k - 1)[:k]
        top = top[np.argsort(-sc[top])]
        idx = rows[top] if rows is not None else top
        return [(ids[i].decode("utf-8"), float(sc[j])) for i, j in zip(idx, top)]

    def similarity(self, qv: np.ndarray, ids) -> dict[str, float]:
        """Cosine of the query with each given card that has a vector."""
        if qv is None or not self._load() or not ids:
            return {}
        M, have, _ = self._set
        keys = np.array([i.encode("utf-8") for i in ids], dtype=have.dtype)
        pos = np.searchsorted(have, keys)
        pos = np.clip(pos, 0, len(have) - 1)
        found = have[pos] == keys
        if not found.any():
            return {}
        rows = pos[found]
        sc = self._scores(M, qv, rows)
        return {k.decode("utf-8"): float(v) for k, v in zip(keys[found], sc)}


_shared = None


def shared() -> Vectors:
    global _shared
    if _shared is None or _shared.dir != vector_dir():
        _shared = Vectors()
    return _shared


# ---------------------------------------------------------------------------- building and updating
def _box(b):
    try:
        w, s, e, n = (float(x) for x in b)
        if -180 <= w <= e <= 180 and -90 <= s <= n <= 90:
            return w, s, e, n
    except (TypeError, ValueError):
        pass
    return None


def update(cards, directory=None, embedder=None, batch=512, workers=3, log=print) -> dict:
    """Embed the cards that are new or changed, drop the ones no longer given, and publish a new serving copy.

    cards: an iterable of card dicts (every card that should be searchable), read once as a stream: the update keeps
    the list of current cards in a temporary SQLite table, not in memory. A batch that still fails after TRIES
    attempts is left out and counted (failed_batches, without_vectors); its cards have no vector, or their old one,
    so the next update embeds them again. Returns counts, the tokens used and their estimated cost (also added to the
    daily tally as "embed")."""
    d = Path(directory or vector_dir())
    d.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(d / "vectors.sqlite")
    try:
        db.execute("CREATE TABLE IF NOT EXISTS vec(id TEXT PRIMARY KEY, h TEXT, v BLOB, w REAL, s REAL, e REAL, n REAL)")
        db.execute("CREATE TEMP TABLE cur(id TEXT PRIMARY KEY, h TEXT, w REAL, s REAL, e REAL, n REAL)")
        db.execute("PRAGMA cache_size=-65536")  # 64 MB page caches: bounded, and enough to keep the lookups quick
        db.execute("PRAGMA temp.cache_size=-65536")
        result = _embed_new(db, cards, embedder, batch, workers, log)
        # cards no longer given, and extents that changed while the text did not
        result["removed"] = db.execute("DELETE FROM vec WHERE id NOT IN (SELECT id FROM cur)").rowcount
        db.execute("""UPDATE vec SET w=(SELECT w FROM cur WHERE cur.id=vec.id), s=(SELECT s FROM cur WHERE cur.id=vec.id),
                      e=(SELECT e FROM cur WHERE cur.id=vec.id), n=(SELECT n FROM cur WHERE cur.id=vec.id)
                      WHERE id IN (SELECT c.id FROM cur c JOIN vec v ON v.id=c.id
                                   WHERE v.w IS NOT c.w OR v.s IS NOT c.s OR v.e IS NOT c.e OR v.n IS NOT c.n)""")
        db.commit()
        result["without_vectors"] = db.execute("SELECT count(*) FROM cur WHERE id NOT IN (SELECT id FROM vec)").fetchone()[0]
        result["served"] = export(db, d)
    finally:
        db.close()
    log(f"vectors: {result['cards']:,} cards, {result['embedded']:,} embedded, {result['removed']:,} removed, "
        f"{result['failed_batches']} batches failed, {result['without_vectors']:,} without a vector")
    if result["embedded"]:
        from . import usage
        usage.add("embed", result["cost_usd"])
    return result


def _embed_new(db, cards, embedder, batch, workers, log) -> dict:
    """Read the cards once: record each in the temporary table and embed the new or changed ones in batches, at most
    2 x workers batches in flight."""
    stats = dict(cards=0, embedded=0, failed_batches=0, failed_cards=0)
    spent, chars, client = [], [0], []
    t0 = time.time()

    def work(chunk):
        texts = [t for _, _, t, _ in chunk]
        for attempt in range(TRIES):
            try:
                return chunk, (embedder(texts) if embedder else embed(texts, client[0], spent))
            except Exception as e:  # rate limits and network errors: back off, then leave this batch for next time
                if attempt == TRIES - 1:
                    log(f"vectors: a batch failed: {str(e)[:200]}")
                    return chunk, None
                time.sleep(2 ** attempt * 3)

    def store(chunk, v):
        if v is None:
            stats["failed_batches"] += 1
            stats["failed_cards"] += len(chunk)
            return
        q = to_int8(v)
        db.executemany("INSERT OR REPLACE INTO vec VALUES(?,?,?,?,?,?,?)",
                       [(cid, h, q[j].tobytes(), *(box or (None,) * 4)) for j, (cid, h, _, box) in enumerate(chunk)])
        db.commit()
        chars[0] += sum(len(t) for _, _, t, _ in chunk)
        before = stats["embedded"]
        stats["embedded"] += len(chunk)
        if stats["embedded"] // (batch * 20) > before // (batch * 20):
            log(f"vectors: {stats['embedded']:,} embedded ({time.time() - t0:.0f} s)")

    flying: deque = deque()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        def submit(chunk):
            if embedder is None and not client:
                client.append(_client())  # no key: fails here, before anything is published
            flying.append(pool.submit(work, chunk))
            while len(flying) >= 2 * workers:
                store(*flying.popleft().result())

        chunk = []
        for c in cards:
            cid = c.get("id")
            if not cid:
                continue
            t = card_text(c)
            h = text_hash(t)
            box = _box(c.get("bbox"))
            if db.execute("INSERT OR IGNORE INTO cur VALUES(?,?,?,?,?,?)", (cid, h, *(box or (None,) * 4))).rowcount != 1:
                continue  # the same id again: the first card counts
            stats["cards"] += 1
            old = db.execute("SELECT h FROM vec WHERE id=?", (cid,)).fetchone()
            if old is None or old[0] != h:
                chunk.append((cid, h, t, box))
                if len(chunk) == batch:
                    submit(chunk)
                    chunk = []
        if chunk:
            submit(chunk)
        while flying:
            store(*flying.popleft().result())
    db.commit()
    tokens = sum(spent) if spent else estimate_tokens(chars[0])
    stats.update(tokens=tokens, cost_usd=round(embed_cost(tokens), 6))
    return stats


class _OutOfOrder(ValueError):
    pass


def export(db, d: Path) -> int:
    """Write the serving copy, rows sorted by id, into a new versioned set, then publish it (publish())."""
    n, width = db.execute("SELECT count(*), max(length(CAST(id AS BLOB))) FROM vec").fetchone()
    version = time.strftime("%Y%m%d-%H%M%S")
    while any(p.exists() for p in set_files(d, version)):
        version += "x"
    files = set_files(d, version)
    try:
        if not n:
            np.save(files[0], np.zeros((0, DIMS), dtype=np.float32))
            np.save(files[1], np.zeros(0, dtype="S1"))
            np.save(files[2], np.zeros((0, 4), dtype=np.float32))
        else:
            try:  # the primary key's order is byte order for text (SQLite compares UTF-8 with memcmp)
                _write_set(db, files, n, width, "SELECT id, v, w, s, e, n FROM vec ORDER BY id")
            except _OutOfOrder:
                _write_set(db, files, n, width, "SELECT id, v, w, s, e, n FROM vec ORDER BY CAST(id AS BLOB)")
    except BaseException:
        for p in files:
            try:
                p.unlink()
            except OSError:
                pass
        raise
    publish(d, version, n)
    return n


def _write_set(db, files, n, width, sql) -> None:
    """Stream the rows into the three files, EXPORT_ROWS at a time; ids must come in strictly increasing byte order,
    because readers find cards with a binary search."""
    M = np.lib.format.open_memmap(files[0], mode="w+", dtype=np.float32, shape=(n, DIMS))
    ids = np.lib.format.open_memmap(files[1], mode="w+", dtype=f"S{width}", shape=(n,))
    boxes = np.lib.format.open_memmap(files[2], mode="w+", dtype=np.float32, shape=(n, 4))
    try:
        rows_in, last = 0, b""
        cur = db.execute(sql)
        while True:
            rows = cur.fetchmany(EXPORT_ROWS)
            if not rows:
                break
            k = len(rows)
            keys = [r[0].encode("utf-8") for r in rows]
            if keys[0] <= last or any(a >= b for a, b in zip(keys, keys[1:])):
                raise _OutOfOrder("vector ids are not in byte order")
            last = keys[-1]
            ids[rows_in:rows_in + k] = keys
            M[rows_in:rows_in + k] = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.int8).reshape(k, DIMS).astype(np.float32) / 127.0
            boxes[rows_in:rows_in + k] = np.array([[np.nan if x is None else x for x in r[2:6]] for r in rows], dtype=np.float32)
            rows_in += k
        if rows_in != n:
            raise ValueError(f"exported {rows_in} of {n} vectors")
        for a in (M, ids, boxes):
            a.flush()
    finally:
        del M, ids, boxes


def publish(d: Path, version: str, n: int) -> None:
    """Name the new set in vectors.json in one step (readers switch to all three files at once), then remove the
    sets older than the one it replaced: that one stays, in case a reader is opening it right now."""
    previous = published(d)
    tmp = d / (POINTER + ".part")
    tmp.write_text(json.dumps({"version": version, "rows": n, "dims": DIMS,
                               "written": time.strftime("%Y-%m-%dT%H:%M:%S")}), encoding="utf-8")
    os.replace(tmp, d / POINTER)
    keep = {version, previous}
    for p in d.glob("vector*.npy"):
        m = _SET_FILE.fullmatch(p.name)
        if m and (m.group(1) or "") not in keep:
            try:
                p.unlink()
            except OSError:
                pass  # still open (Windows); the next update removes it


def all_cards(harvest_dir: Path | None = None):
    """Every searchable card: the core catalog, then each harvested source."""
    from . import catalog
    yield from catalog.load().items
    for p in sorted(Path(harvest_dir or RUNTIME_DIR / "harvest").glob("*.jsonl")):
        with p.open(encoding="utf-8") as f:
            for line in f:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue  # a torn last line while a harvest is writing
