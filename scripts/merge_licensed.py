"""Put the cards of yfinder/data/licensed.json into yfinder/data/catalog.json without a full rebuild.

Every lic: card in the catalog is dropped and the current ones are added (after the curated cards, as a full build
does); all other cards stay as they were, and the counts in meta are updated. The cards are validated first
(scripts/check_licensed.py rules); nothing is written when they fail.

Usage: python scripts/merge_licensed.py [--licensed FILE] [--catalog FILE] [--dry-run]
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from yfinder import licensed  # noqa: E402
from yfinder.config import DATA_DIR  # noqa: E402


def merge_files(licensed_path: Path, catalog_path: Path, dry_run: bool = False) -> tuple[int, int, list[str]]:
    """Returns (cards now in the catalog, lic: cards that were there before, errors). Writes unless dry_run or errors."""
    raw = json.loads(Path(licensed_path).read_text(encoding="utf-8")).get("cards") or []
    text = Path(catalog_path).read_text(encoding="utf-8")
    catalog = json.loads(text)
    errors, _warnings = licensed.validate(raw, catalog["items"])
    before = sum(str(i.get("id", "")).startswith("lic:") for i in catalog["items"])
    if errors:
        return len(raw), before, errors
    merged = licensed.merge(catalog, licensed.load_cards(licensed_path))
    if not dry_run:
        out = json.dumps(merged, ensure_ascii=False, separators=(",", ":"))  # the way build_catalog.py writes it
        with open(catalog_path, "w", encoding="utf-8", newline="") as f:
            f.write(out)
    return len(raw), before, []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--licensed", default=str(licensed.LICENSED_FILE))
    ap.add_argument("--catalog", default=str(DATA_DIR / "catalog.json"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    n, before, errors = merge_files(Path(a.licensed), Path(a.catalog), a.dry_run)
    if errors:
        print(f"{len(errors)} problem(s); the catalog was not changed:")
        for e in errors:
            print("  -", e)
        sys.exit(1)
    print(f"licensed cards in the catalog: {before} -> {n}" + (" (dry run, nothing written)" if a.dry_run else ""))


if __name__ == "__main__":
    main()
