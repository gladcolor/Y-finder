"""Where a hybrid search spends its time (run on the server like scripts/search_check.py).

  python scripts/search_timing.py [--cache DIR]   # --cache: query embeddings from search_benchmark's cache folder
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from yfinder import catalog, vectors  # noqa: E402

QUERIES = ("noise from airports", "coastal erosion", "noise from airports")

ap = argparse.ArgumentParser()
ap.add_argument("--cache", help="folder of search_benchmark.py's query-embedding cache (new texts are embedded once)")
args = ap.parse_args()
if args.cache:
    from search_benchmark import QueryCache  # noqa: E402
    QueryCache(args.cache).warm(list(QUERIES))

v = vectors.shared()
t = time.time(); n = len(v); print(f"load {n:,} vectors: {1000 * (time.time() - t):.0f} ms")
cat = catalog.load()
for q in QUERIES:
    t = time.time(); qv = vectors.query_vector(q); t_embed = time.time() - t
    t = time.time(); v.nearest(qv, k=150); t_near = time.time() - t
    t = time.time(); v.nearest(qv, k=80, bbox=[-73.0, 41.2, -72.8, 41.4]); t_local = time.time() - t
    t = time.time(); v.similarity(qv, [it["id"] for it in cat.items]); t_sim = time.time() - t
    catalog.SEMANTIC = False
    t = time.time(); cat.search(q, limit=8); t_kw = time.time() - t
    catalog.SEMANTIC = True
    t = time.time(); cat.search(q, limit=8); t_all = time.time() - t
    print(f"{q}: embed {1000 * t_embed:.0f} | nearest {1000 * t_near:.0f} | local {1000 * t_local:.0f} | core sim "
          f"{1000 * t_sim:.0f} | keyword search {1000 * t_kw:.0f} | hybrid search {1000 * t_all:.0f} ms")
