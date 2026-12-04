"""Semantic search: building and updating the vectors, the nearest cards, and the hybrid catalog search."""
import json
import re

import numpy as np
import pytest

from yfinder import vectors
from yfinder.catalog import Catalog
from yfinder.catalog_index import build_index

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
    r = vectors.update(cards, vec_dir, embedder=counting, log=lambda *_: None)
    assert r == {"cards": 2, "embedded": 2, "removed": 0, "served": 2} and sum(calls) == 2
    r = vectors.update(cards + [card("a:3", "Flood inundation")], vec_dir, embedder=counting, log=lambda *_: None)
    assert r["embedded"] == 1 and sum(calls) == 3  # only the new card
    r = vectors.update([card("a:1", "Land surface temperature, daily"), card("a:3", "Flood inundation")], vec_dir,
                       embedder=counting, log=lambda *_: None)
    assert r == {"cards": 2, "embedded": 1, "removed": 1, "served": 2}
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


def test_search_falls_back_to_keywords_when_embedding_fails(vec_dir, monkeypatch):
    core = [card("cur:flood", "Flood hazard zones", source="Curated")]
    vectors.update(core, vec_dir, embedder=fake_embed, log=lambda *_: None)

    def down(texts, client=None):
        raise ConnectionError("no network")
    monkeypatch.setattr(vectors, "embed", down)
    vectors._query_cache.clear()
    assert [c["id"] for c in Catalog(core).search("flood hazard")] == ["cur:flood"]
