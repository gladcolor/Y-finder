"""Compare keyword-only and hybrid (keyword + semantic) catalog search for a list of queries.

Usage (on the server, where the index, the vectors and the key are):
  systemd-run --wait --pipe -q -p User=yfinder -p EnvironmentFile=/etc/yfinder.env \
    -p Environment=YFINDER_RUNTIME_DIR=/var/lib/yfinder -p WorkingDirectory=/opt/yfinder \
    /opt/yfinder/venv/bin/python scripts/search_check.py [query ...]
Use it after changing COS_FLOOR, COS_FULL, SEM_SCALE or LEX_MIN in yfinder/catalog.py.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from yfinder import catalog, vectors  # noqa: E402

QUERIES = sys.argv[1:] or [
    "urban heat islands", "how green are neighborhoods", "people walking in the city", "air pollution exposure",
    "homes at risk of flooding", "crop yield and drought", "where do mosquitoes breed", "noise from airports",
    "income inequality between towns", "coastal erosion", "sidewalk vending permits", "wildfire smoke asthma"]


def main():
    cat = catalog.load()
    print(f"vectors: {len(vectors.shared()):,} cards")
    for q in QUERIES:
        print(f"\n== {q}")
        for sem in (False, True):
            catalog.SEMANTIC = sem
            t = time.time()
            res = cat.search(q, limit=6)
            ms = 1000 * (time.time() - t)
            label = "hybrid " if sem else "keyword"
            print(f"  {label} {ms:5.0f} ms: " + " | ".join(f"{r['title'][:34]} [{r['id'].split(':')[0]}]" for r in res))


if __name__ == "__main__":
    main()
