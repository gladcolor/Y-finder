"""Semantic search over catalog cards.

Keyword search finds "land surface temperature" for "land surface temperature"; this finds it for "urban heat
islands" too. Every card (the core catalog and the harvested public catalogs) is embedded once with OpenAI's
text-embedding-3-small, cut to 256 dimensions and kept as 8-bit integers (about 180 MB for 700,000 cards). The
serving copy is unpacked to 32-bit floats (about 700 MB on disk, memory-mapped), so a search, which embeds the query
(cached) and multiplies it with every card, is one fast matrix product, not a conversion of every row. yfinder/catalog.py adds this semantic score to the keyword score; without vectors, or when
the embedding service fails, search is keywords only.

Files (RUNTIME_DIR, or YFINDER_VECTOR_DIR): `vectors.sqlite` keeps every card's vector with a hash of the text it
came from, so an update embeds only new or changed cards (this is the file to back up); `vectors.npy` (float32),
`vector_ids.npy` and `vector_boxes.npy` are the serving copy, rows sorted by id, rebuilt after each update and replaced
in one step.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .config import RUNTIME_DIR

MODEL = "text-embedding-3-small"
DIMS = 256
CHUNK = 131072         # rows scored at a time
LOCAL_MAX_DEG = 6.0    # as in catalog_index: wider extents are not "local"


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


# ---------------------------------------------------------------------------- embedding
def _client():
    from openai import OpenAI
    from .config import openai_key
    return OpenAI(api_key=openai_key(), timeout=60, max_retries=4)


def embed(texts: list[str], client=None) -> np.ndarray:
    """Unit vectors, float32, one row per text."""
    client = client or _client()
    out = client.embeddings.create(model=MODEL, input=[t or " " for t in texts], dimensions=DIMS)
    v = np.array([d.embedding for d in sorted(out.data, key=lambda d: d.index)], dtype=np.float32)
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


def to_int8(v: np.ndarray) -> np.ndarray:
    return np.clip(np.round(v * 127), -127, 127).astype(np.int8)


_query_cache: OrderedDict[str, np.ndarray] = OrderedDict()
_query_lock = threading.Lock()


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
    with _query_lock:
        for q, row in zip(todo, v):
            _query_cache[q] = row
        while len(_query_cache) > 2000:
            _query_cache.popitem(last=False)


# ---------------------------------------------------------------------------- the serving copy
class Vectors:
    """The serving copy, loaded once and again whenever an update replaces it."""

    def __init__(self, directory=None):
        self.dir = Path(directory or vector_dir())
        self._stamp = None
        self._lock = threading.Lock()
        self.M = self.ids = self.boxes = None

    def _load(self) -> bool:
        p = self.dir / "vectors.npy"
        if not p.exists():
            self.M = None
            return False
        stamp = p.stat().st_mtime_ns
        if stamp != self._stamp:
            with self._lock:
                if stamp != self._stamp:
                    self.M = np.load(p, mmap_mode="r")
                    self.ids = np.load(self.dir / "vector_ids.npy")
                    self.boxes = np.load(self.dir / "vector_boxes.npy")
                    self._stamp = stamp
        return self.M is not None and len(self.M) > 0

    def __len__(self):
        return len(self.M) if self._load() else 0

    def _scores(self, qv: np.ndarray, rows=None) -> np.ndarray:
        q = qv.astype(np.float32)
        if rows is not None:
            return np.asarray(self.M[rows], dtype=np.float32) @ q
        out = np.empty(len(self.M), dtype=np.float32)
        for i in range(0, len(self.M), CHUNK):  # chunks keep a cold start from reading the whole file at once
            out[i:i + CHUNK] = self.M[i:i + CHUNK] @ q
        return out

    def nearest(self, qv: np.ndarray, k: int = 200, bbox=None) -> list[tuple[str, float]]:
        """The k nearest cards: [(id, cosine)], best first. With a bbox, only cards whose extent lies across it and is
        under LOCAL_MAX_DEG wide (a town's own layers)."""
        if qv is None or not self._load():
            return []
        rows = None
        if bbox:
            w, s, e, n = (float(x) for x in bbox)
            b = self.boxes
            mask = (b[:, 0] <= e) & (b[:, 2] >= w) & (b[:, 1] <= n) & (b[:, 3] >= s) & ((b[:, 2] - b[:, 0]) <= LOCAL_MAX_DEG)
            rows = np.flatnonzero(mask)
            if not len(rows):
                return []
        sc = self._scores(qv, rows)
        k = min(k, len(sc))
        top = np.argpartition(-sc, k - 1)[:k]
        top = top[np.argsort(-sc[top])]
        idx = rows[top] if rows is not None else top
        return [(self.ids[i].decode("utf-8"), float(sc[j])) for i, j in zip(idx, top)]

    def similarity(self, qv: np.ndarray, ids) -> dict[str, float]:
        """Cosine of the query with each given card that has a vector."""
        if qv is None or not self._load() or not ids:
            return {}
        keys = np.array([i.encode("utf-8") for i in ids], dtype=self.ids.dtype)
        pos = np.searchsorted(self.ids, keys)
        pos = np.clip(pos, 0, len(self.ids) - 1)
        found = self.ids[pos] == keys
        if not found.any():
            return {}
        rows = pos[found]
        sc = self._scores(qv, rows)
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
    """Embed the cards that are new or changed, drop the ones no longer given, and rebuild the serving copy.

    cards: an iterable of card dicts (every card that should be searchable). Returns counts."""
    d = Path(directory or vector_dir())
    d.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(d / "vectors.sqlite")
    db.execute("CREATE TABLE IF NOT EXISTS vec(id TEXT PRIMARY KEY, h TEXT, v BLOB, w REAL, s REAL, e REAL, n REAL)")
    have = dict(db.execute("SELECT id, h FROM vec"))
    todo, keep, boxes = [], set(), {}
    for c in cards:
        cid = c.get("id")
        if not cid or cid in keep:
            continue
        keep.add(cid)
        t = card_text(c)
        h = text_hash(t)
        box = _box(c.get("bbox"))
        boxes[cid] = box
        if have.get(cid) != h:
            todo.append((cid, h, t, box))
    gone = [cid for cid in have if cid not in keep]
    for i in range(0, len(gone), 900):
        db.executemany("DELETE FROM vec WHERE id=?", [(x,) for x in gone[i:i + 900]])
    db.commit()
    log(f"vectors: {len(keep):,} cards, {len(todo):,} to embed, {len(gone):,} removed")
    embedder = embedder or (lambda texts, _c=_client(): embed(texts, _c)) if todo else embedder
    done, t0 = 0, time.time()

    def work(chunk):
        for attempt in range(6):
            try:
                return chunk, embedder([t for _, _, t, _ in chunk])
            except Exception as e:  # rate limits and network errors: back off, then give up on this batch
                if attempt == 5:
                    log(f"vectors: a batch failed: {str(e)[:200]}")
                    return chunk, None
                time.sleep(2 ** attempt * 3)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for chunk, v in pool.map(work, (todo[i:i + batch] for i in range(0, len(todo), batch))):
            if v is None:
                continue
            q = to_int8(v)
            db.executemany("INSERT OR REPLACE INTO vec VALUES(?,?,?,?,?,?,?)",
                           [(cid, h, q[j].tobytes(), *(box or (None,) * 4)) for j, (cid, h, _, box) in enumerate(chunk)])
            db.commit()
            done += len(chunk)
            if done % (batch * 20) < batch:
                log(f"vectors: {done:,} of {len(todo):,} embedded ({time.time() - t0:.0f} s)")
    # boxes can change without the text changing
    db.executemany("UPDATE vec SET w=?, s=?, e=?, n=? WHERE id=?", [(*(b or (None,) * 4), cid) for cid, b in boxes.items()])
    db.commit()
    n = export(db, d)
    db.close()
    return {"cards": len(keep), "embedded": done, "removed": len(gone), "served": n}


def export(db, d: Path) -> int:
    """Write the serving copy, rows sorted by id, and swap it in."""
    rows = db.execute("SELECT id, v, w, s, e, n FROM vec ORDER BY id").fetchall()
    n = len(rows)
    ids = np.array([r[0].encode("utf-8") for r in rows], dtype=f"S{max([len(r[0].encode('utf-8')) for r in rows] or [1])}")
    order = np.argsort(ids, kind="stable")  # SQLite's text order and byte order can differ
    M = np.lib.format.open_memmap(d / "vectors.tmp.npy", mode="w+", dtype=np.float32, shape=(n, DIMS))
    boxes = np.full((n, 4), np.nan, dtype=np.float32)
    for out_row, i in enumerate(order):
        r = rows[i]
        M[out_row] = np.frombuffer(r[1], dtype=np.int8).astype(np.float32) / 127.0
        if r[2] is not None:
            boxes[out_row] = r[2:6]
    M.flush()
    del M
    np.save(d / "vector_ids.tmp.npy", ids[order])
    np.save(d / "vector_boxes.tmp.npy", boxes)
    # ids and boxes first, the matrix last: a reader reloads when the matrix changes
    os.replace(d / "vector_ids.tmp.npy", d / "vector_ids.npy")
    os.replace(d / "vector_boxes.tmp.npy", d / "vector_boxes.npy")
    os.replace(d / "vectors.tmp.npy", d / "vectors.npy")
    return n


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
