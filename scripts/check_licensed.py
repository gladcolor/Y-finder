"""Check licensed-card files before they go into yfinder/data/licensed.json (rules: docs/licensed-cards.md).

Usage: python scripts/check_licensed.py FILE [FILE...]
Each file is {"cards": [...]}. Checks every field of the card format, unique ids starting lic:, access class,
https links, dates, description length, no price figures, no duplicate url or near-identical title and provider
among the files and the existing catalog, and no blocked domain in provenance.from.
Exit code 1 and a list when anything is wrong; warnings alone do not fail.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from yfinder import licensed  # noqa: E402


def check_files(paths, catalog_path=None):
    cards, errors = [], []
    for p in paths:
        try:
            raw = json.loads(Path(p).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            errors.append(f"{p}: cannot read as JSON ({e})")
            continue
        if not isinstance(raw, dict) or not isinstance(raw.get("cards"), list):
            errors.append(f"{p}: must be an object {{\"cards\": [...]}}")
            continue
        cards += raw["cards"]
    e, w = licensed.validate(cards, licensed.existing_cards(catalog_path))
    return len(cards), errors + e, w


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    n, errors, warnings = check_files(argv)
    for w in warnings:
        print("warning:", w)
    for e in errors:
        print("ERROR:", e)
    print(f"{n} cards, {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
