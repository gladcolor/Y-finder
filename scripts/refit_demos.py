"""Recompute the overall fit label in the recorded demos (static/demos/*.json), offline.

The area, time and detail labels stay as recorded, except one recorded as "unknown" that the current rules settle from
the dataset's own metadata, title or description (yfinder/clues.py); the rule in yfinder/fit.py (overall()) decides the overall label from them and the demo's scope at that point of the
recording; for "Fits, needs a check" (overall "likely") its reason says what to check, worded from the dataset's own
metadata (the pick's; for a refinement check's best source, the same dataset's pick in the recording or its curated
card). One old time wording, "Covers 2022 of your 2022 window", is replaced with the dates behind it when the label
stays the same. Every other byte of a recording stays the same (the files are one compact JSON line).

A recording keeps only part of a harvested card; with YFINDER_CATALOG_INDEX set, the full card is read from that index
(needed only to settle more labels, not for --check).

Usage: python scripts/refit_demos.py [--check]
--check only reports what would change and exits 1 if any recording is out of date.
"""
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from yfinder import fit  # noqa: E402
from yfinder.config import DATA_DIR  # noqa: E402
from yfinder.geo import parse_resolution_m  # noqa: E402

DEMOS = ROOT / "static" / "demos"
KEEP = {"refine_student", "yale_streams", "yale_familyforest"}  # their answers say which details were unknown
CURATED: dict = {}  # catalog id -> card (yfinder/data/catalog.json), read once by main()


def _dump(d) -> str:
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))


def _meta(owner: dict, known: dict | None = None) -> dict:
    """The dataset's metadata, for the wording of what to check: its own, the same dataset's pick in this recording,
    or its curated card; else its title and what the recorded detail reason tells."""
    meta = owner.get("meta") if isinstance(owner.get("meta"), dict) else None
    if meta is None:
        meta = (known or {}).get(owner.get("ref")) or CURATED.get(owner.get("ref"))
    if meta is not None:
        return meta
    res = ((owner.get("fit") or {}).get("resolution") or {}).get("reason") or ""
    title = {"title": owner["title"]} if owner.get("title") else {}
    if "data; set a needed resolution" in res:  # a cell size was listed but not comparable
        return {"res_m": parse_resolution_m(res.split(" data;")[0]) or 1, **title}
    if res.startswith("Point or site records"):
        return {"unit": "site", **title}
    return title


def _card(owner: dict, known: dict | None) -> dict:
    """The card to judge with: ours, the harvested one from a local index, or what the recording kept of it."""
    ref = str(owner.get("ref") or "")
    if ref in CURATED:
        return CURATED[ref]
    index = os.environ.get("YFINDER_CATALOG_INDEX")
    if index and Path(index).exists():
        import sqlite3
        item = re.search(r"arcgis\.com/home/item\.html\?id=([0-9a-f]{32})", ref)
        with sqlite3.connect(index) as db:
            for i in [ref] + ([f"hub:{item[1]}", f"agol:{item[1]}"] if item else []):
                row = db.execute("select payload from cards where id = ?", (i,)).fetchone()
                if row:
                    return json.loads(row[0])
    kept = {k: owner[k] for k in ("title", "time", "t0", "t1", "unit", "bbox", "url", "data_type") if owner.get(k)}
    if owner.get("resolution"):
        kept["res_m"] = parse_resolution_m(owner["resolution"])
    return {**kept, **_meta(owner, known)}


def refit(f: dict, scope, owner: dict, changes: Counter, known: dict | None = None, settle: bool = True) -> None:
    if not isinstance(f, dict) or not all(isinstance(f.get(k), dict) for k in fit.DIMS):
        return
    t = f["time"]
    if re.fullmatch(r"Covers (.+) of your \1 window", t.get("reason") or "") and isinstance(scope, dict):
        new = fit.check_time(owner, scope)
        if new["label"] == t.get("label") and new["reason"] != t["reason"]:
            t["reason"] = new["reason"]
            changes["dates spelled out"] += 1
    meta = _meta(owner, known)
    if settle and isinstance(scope, dict) and any(f[k].get("label") == "unknown" for k in fit.DIMS):
        card = _card(owner, known)
        if owner.get("data_type") == "table":
            card = {"data_type": "table", **card}
        now = fit.assess({**card, "title": card.get("title") or owner.get("title")}, scope)
        for k in fit.DIMS:
            if f[k].get("label") == "unknown" and now[k]["label"] != "unknown":
                f[k] = {**{x: v for x, v in f[k].items() if x == "hint"}, **now[k]}
                changes[f"{k} settled"] += 1
            elif f[k].get("label") == "unknown" and now[k].get("check"):
                f[k] = now[k]
    before = f.get("overall")
    label, reason = fit.overall(f, scope if isinstance(scope, dict) else {}, meta)
    if label != before:
        changes[f"{before} -> {label}"] += 1
    elif reason != f.get("overall_reason", ""):
        changes["reason reworded"] += 1
    f["overall"] = label
    if reason:
        f["overall_reason"] = reason
    else:
        f.pop("overall_reason", None)


def refit_needs(needs, scope, changes: Counter, known: dict, settle: bool = True) -> None:
    for n in needs or []:
        best = (n or {}).get("best")
        if isinstance(best, dict):
            refit(best.get("fit"), scope, best, changes, known, settle)


def refit_demo(d: dict, changes: Counter) -> None:
    settle = d.get("id") not in KEEP
    known = {p.get("ref"): p["meta"] for st in d.get("steps") or [] for e in st.get("events") or []
             if e.get("type") == "recommendations" for p in e.get("picks") or [] if isinstance(p.get("meta"), dict)}
    scope = None
    for st in d.get("steps") or []:
        for e in st.get("events") or []:
            kind = e.get("type")
            if kind == "scope":
                scope = e.get("scope")
            elif kind == "recommendations":
                for p in e.get("picks") or []:
                    refit(p.get("fit"), scope, p, changes, known, settle)
            elif kind == "refine_check":
                refit_needs(e.get("needs"), e.get("scope"), changes, known, settle)
    final = d.get("final_state") or {}
    for p in final.get("picks") or []:
        refit(p.get("fit"), final.get("scope"), p, changes, known, settle)
    for r in (final.get("refines") or {}).values():
        for c in ((r or {}).get("checks") or {}).values():
            refit_needs((c or {}).get("needs"), (c or {}).get("scope"), changes, known, settle)


def main(check: bool = False) -> int:
    if not CURATED and (DATA_DIR / "catalog.json").exists():
        CURATED.update((it["id"], it) for it in json.loads((DATA_DIR / "catalog.json").read_text(encoding="utf-8"))["items"])
    total, stale = Counter(), []
    for path in sorted(DEMOS.glob("*.json")):
        if path.name == "index.json":
            continue
        text = path.read_text(encoding="utf-8")
        d = json.loads(text)
        tail = text[len(text.rstrip("\n")):]
        if _dump(d) + tail != text:
            print(f"skipped {path.name}: not in the compact one-line format, so it cannot be rewritten byte for byte")
            continue
        changes = Counter()
        refit_demo(d, changes)
        out = _dump(d) + tail
        if out != text:
            stale.append(path.name)
            if not check:
                path.write_text(out, encoding="utf-8", newline="")
            print(f"{path.name}: " + ", ".join(f"{k} x{v}" for k, v in sorted(changes.items())))
        total.update(changes)
    print(("would change " if check else "changed ") + f"{len(stale)} recordings; " +
          (", ".join(f"{k} x{v}" for k, v in sorted(total.items())) or "no labels changed"))
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv[1:]))
