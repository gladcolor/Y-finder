"""Semantic search: building and updating the vectors, the nearest cards, and the hybrid catalog search."""
import json
import re

import numpy as np
import pytest

from yfinder import vectors
from yfinder.catalog import Catalog
from yfinder.catalog_index import build_index, Index

# A toy embedder: words that mean the same thing share a dimension, so "heat island" lands next to
# "land surface temperature" without sharing a word. Real runs use OpenAI's text-embedding-3-small.
CONCEPT = {"heat": 0, "thermal": 0, "temperature": 0, "hot": 0, "island": 0, "islands": 0,
           "green": 1, "greenness": 1, "vegetation": 1, "ndvi": 1, "flood": 2, "inundation": 2, "water": 2}


def fake_embed(texts, client=None):
    out = np.zeros((len(texts), vectors.DIMS), dtype=np.float32)
    for i, t in enumerate(texts):
        for w in re.findall(r"[a-z]+", t.lower()):
            out[i, CONCEPT.get(w, 10 + hash(w) % 200)] += 1.0
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


def card(cid, title, **kw):
    return dict(id=cid, kind="dataset", title=title, provider="P", description="", source=kw.pop("source", "STAC: T"),
                url=f"https://example.com/{cid}", access_class="open", **kw)


@pytest.fixture
def vec_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("YFINDER_VECTOR_DIR", str(tmp_path / "vec"))
    monkeypatch.setattr(vectors, "embed", fake_embed)
    vectors._query_cache.clear()
    return tmp_path / "vec"


def test_update_embeds_only_new_or_changed_cards_and_drops_removed_ones(vec_dir):
    calls = []

    def counting(texts, client=None):
        calls.append(len(texts))
        return fake_embed(texts)
    cards = [card("a:1", "Land surface temperature"), card("a:2", "Vegetation index")]
    counts = lambda r: {k: r[k] for k in ("cards", "embedded", "removed", "served", "failed_batches", "without_vectors")}
    r = vectors.update(cards, vec_dir, embedder=counting, log=lambda *_: None)
    assert counts(r) == {"cards": 2, "embedded": 2, "removed": 0, "served": 2, "failed_batches": 0, "without_vectors": 0}
    assert sum(calls) == 2
    r = vectors.update(cards + [card("a:3", "Flood inundation")], vec_dir, embedder=counting, log=lambda *_: None)
    assert r["embedded"] == 1 and sum(calls) == 3  # only the new card
    r = vectors.update([card("a:1", "Land surface temperature, daily"), card("a:3", "Flood inundation")], vec_dir,
                       embedder=counting, log=lambda *_: None)
    assert counts(r) == {"cards": 2, "embedded": 1, "removed": 1, "served": 2, "failed_batches": 0, "without_vectors": 0}
    v = vectors.Vectors(vec_dir)
    assert len(v) == 2 and [i.decode() for i in v.ids] == ["a:1", "a:3"]


def test_nearest_finds_meaning_and_local_cards(vec_dir):
    cards = [card("a:lst", "Land surface temperature", bbox=[-73, 41, -72, 42]),
             card("a:lst-world", "Global thermal map", bbox=[-180, -90, 180, 90]),
             card("a:ndvi", "Vegetation index", bbox=[-73, 41, -72, 42])]
    vectors.update(cards, vec_dir, embedder=fake_embed, log=lambda *_: None)
    v = vectors.Vectors(vec_dir)
    qv = vectors.query_vector("urban heat islands")
    near = v.nearest(qv, k=3)
    assert near[0][0] in ("a:lst", "a:lst-world") and near[-1][0] == "a:ndvi"
    local = [cid for cid, _ in v.nearest(qv, k=3, bbox=[-72.9, 41.2, -72.8, 41.3])]
    assert local[0] == "a:lst" and "a:lst-world" not in local  # world-wide extents are not "local"
    assert set(v.similarity(qv, ["a:ndvi", "missing"])) == {"a:ndvi"}


def test_hybrid_search_finds_a_card_that_shares_no_word_with_the_query(vec_dir, tmp_path, monkeypatch):
    harvested = [card("stac:lst", "Land surface temperature, Landsat", bbox=[-73, 41, -72, 42]),
                 card("stac:other", "Urban zoning districts")]
    p = tmp_path / "cards.jsonl"
    p.write_text("\n".join(map(json.dumps, harvested)), encoding="utf-8")
    db = tmp_path / "index.sqlite"
    build_index([p], db)
    monkeypatch.setenv("YFINDER_CATALOG_INDEX", str(db))
    core = [card("cur:green", "Greenness of the city", source="Curated")]
    vectors.update(core + harvested, vec_dir, embedder=fake_embed, log=lambda *_: None)
    ids = [c["id"] for c in Catalog(core).search("heat island", limit=5)]
    assert "stac:lst" in ids  # no shared word: found by meaning
    assert [c["id"] for c in Catalog(core).search("vegetation", limit=5)][0] == "cur:green"


def test_failed_embedding_batches_are_counted_and_retried_next_time(vec_dir, monkeypatch):
    monkeypatch.setattr(vectors.time, "sleep", lambda s: None)

    def flaky(texts, client=None):
        if any("Flood" in t for t in texts):
            raise ConnectionError("rate limited")
        return fake_embed(texts)
    cards = [card("a:1", "Land surface temperature"), card("a:2", "Flood inundation"), card("a:3", "Vegetation index")]
    r = vectors.update(cards, vec_dir, embedder=flaky, batch=1, log=lambda *_: None)
    assert (r["failed_batches"], r["failed_cards"], r["without_vectors"], r["embedded"], r["served"]) == (1, 1, 1, 2, 2)
    r = vectors.update(cards, vec_dir, embedder=fake_embed, batch=1, log=lambda *_: None)
    assert (r["failed_batches"], r["without_vectors"], r["embedded"], r["served"]) == (0, 0, 1, 3)  # only the missed one


def test_the_serving_copy_is_written_in_batches_and_published_as_one_set(vec_dir, monkeypatch):
    monkeypatch.setattr(vectors, "EXPORT_ROWS", 2)
    names = ["a:é", "a:1", "a:10", "a:2", "b:x"]
    vectors.update([card(n, f"Card {n}", bbox=[i, 0, i + 1, 1]) for i, n in enumerate(names)], vec_dir, embedder=fake_embed, log=lambda *_: None)
    pointer = json.loads((vec_dir / "vectors.json").read_text(encoding="utf-8"))
    m, i, b = vectors.set_files(vec_dir, pointer["version"])
    ids = [x.decode() for x in np.load(i)]
    assert ids == sorted(names, key=lambda s: s.encode()) and pointer["rows"] == 5  # byte order, for binary search
    assert np.load(b)[ids.index("a:2")].tolist() == [3, 0, 4, 1] and np.load(m).shape == (5, vectors.DIMS)
    assert not (vec_dir / "vectors.npy").exists()
    reader = vectors.Vectors(vec_dir)
    assert len(reader) == 5
    vectors.update([card("a:1", "Card a:1"), card("c:new", "New card")], vec_dir, embedder=fake_embed, log=lambda *_: None)
    assert len(reader) == 2 and [x.decode() for x in reader.ids] == ["a:1", "c:new"]  # switched, all three at once
    assert m.exists() and i.exists()  # the set before stays for a reader that is opening it right now
    del reader
    import gc
    gc.collect()
    vectors.update([card("a:1", "Card a:1")], vec_dir, embedder=fake_embed, log=lambda *_: None)
    assert not m.exists() and len(list(vec_dir.glob("vectors.*.npy"))) == 2  # only the newest two sets remain


def test_a_reader_never_mixes_two_sets(vec_dir):
    vectors.update([card("a:1", "Land surface temperature"), card("a:2", "Vegetation index")], vec_dir, embedder=fake_embed, log=lambda *_: None)
    reader = vectors.Vectors(vec_dir)
    assert len(reader) == 2
    m, i, b = vectors.set_files(vec_dir, "broken")
    np.save(m, np.zeros((2, vectors.DIMS), dtype=np.float32))
    np.save(i, np.array([b"a:1"]))  # a set whose ids file is short (a half-copied restore, say)
    np.save(b, np.zeros((2, 4), dtype=np.float32))
    (vec_dir / "vectors.json").write_text(json.dumps({"version": "broken"}), encoding="utf-8")
    assert len(reader) == 2 and len(reader.ids) == 2  # keeps serving the whole set it has
    assert [cid for cid, _ in reader.nearest(vectors.query_vector("heat"), k=2)][0] == "a:1"


def test_the_older_unversioned_files_are_served_until_the_first_update(vec_dir):
    def served():
        v = vectors.Vectors(vec_dir)
        return [x.decode() for x in v.ids] if len(v) else []
    vec_dir.mkdir(parents=True)
    np.save(vec_dir / "vectors.npy", fake_embed(["heat"]))
    np.save(vec_dir / "vector_ids.npy", np.array([b"old:1"]))
    np.save(vec_dir / "vector_boxes.npy", np.full((1, 4), np.nan, dtype=np.float32))
    assert served() == ["old:1"]
    vectors.update([card("a:1", "Vegetation index")], vec_dir, embedder=fake_embed, log=lambda *_: None)
    assert served() == ["a:1"] and (vec_dir / "vectors.npy").exists()
    vectors.update([card("a:1", "Vegetation index")], vec_dir, embedder=fake_embed, log=lambda *_: None)
    assert not (vec_dir / "vectors.npy").exists()  # removed once a versioned set has replaced it


def test_rows_out_of_byte_order_are_refused(vec_dir, tmp_path):
    vectors.update([card("a:1", "One"), card("a:2", "Two")], vec_dir, embedder=fake_embed, log=lambda *_: None)
    from yfinder.catalog_index import sqlite3
    db = sqlite3.connect(vec_dir / "vectors.sqlite")
    files = vectors.set_files(tmp_path, "test")
    with pytest.raises(vectors._OutOfOrder):
        vectors._write_set(db, files, 2, 3, "SELECT id, v, w, s, e, n FROM vec ORDER BY id DESC")
    db.close()


def test_embedding_spending_is_tallied_without_text(vec_dir, tmp_path, monkeypatch):
    from yfinder import usage
    monkeypatch.setattr(usage, "DIR", tmp_path / "usage")
    monkeypatch.setattr(vectors, "EMBED_USD_PER_M", 1000.0)  # the real price rounds a tiny test to zero
    vectors._query_spend.update(n=0, chars=0)
    r = vectors.update([card("a:1", "Land surface temperature")], vec_dir, embedder=fake_embed, log=lambda *_: None)
    assert r["tokens"] > 0 and r["cost_usd"] > 0
    day = usage.day()
    assert day["embed"] == 1 and day["embed_usd"] == round(r["cost_usd"], 4)
    vectors.query_vector("secret flood question")
    vectors.query_vector("secret flood question")  # cached: no second call, no second count
    vectors._tally_queries([], force=True)
    day = usage.day()
    assert day["query_embed"] == 1 and "secret" not in json.dumps(day)


def test_vector_scans_run_only_when_they_can_find_something(vec_dir, tmp_path, monkeypatch):
    harvested = [card("stac:lst", "Land surface temperature, Landsat", bbox=[-73, 41, -72, 42])]
    p = tmp_path / "cards.jsonl"
    p.write_text("\n".join(map(json.dumps, harvested)), encoding="utf-8")
    db = tmp_path / "index.sqlite"
    build_index([p], db)
    monkeypatch.setenv("YFINDER_CATALOG_INDEX", str(db))
    core = [card("cur:green", "Greenness of the city", source="Curated"),
            dict(card("cur:method", "Heat island mapping method", source="Curated"), kind="method")]
    vectors.update(core + harvested, vec_dir, embedder=fake_embed, log=lambda *_: None)
    scans = []
    real = vectors.Vectors.nearest
    monkeypatch.setattr(vectors.Vectors, "nearest", lambda self, qv, k=200, bbox=None: scans.append(bbox) or real(self, qv, k, bbox))
    assert "stac:lst" in [c["id"] for c in Catalog(core).search("heat island", limit=5)] and scans == [None]
    scans.clear()
    Catalog(core).search("heat island", limit=5, scope={"bbox": [-72.9, 41.2, -72.8, 41.3]})
    assert scans == [None, [-72.9, 41.2, -72.8, 41.3]]  # worldwide, then inside the study area
    scans.clear()
    assert [c["id"] for c in Catalog(core).search("heat island", kind="method", limit=5)] == ["cur:method"]
    assert scans == []  # no harvested card is a method: their vectors are not scanned
    assert Index(db).may_hold("dataset", "open", "STAC") and not Index(db).may_hold(source="Hub")
    assert not Index(tmp_path / "missing.sqlite").may_hold()


def test_search_falls_back_to_keywords_when_embedding_fails(vec_dir, monkeypatch):
    core = [card("cur:flood", "Flood hazard zones", source="Curated")]
    vectors.update(core, vec_dir, embedder=fake_embed, log=lambda *_: None)

    def down(texts, client=None):
        raise ConnectionError("no network")
    monkeypatch.setattr(vectors, "embed", down)
    vectors._query_cache.clear()
    assert [c["id"] for c in Catalog(core).search("flood hazard")] == ["cur:flood"]
