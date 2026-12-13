"""Recompute the overall fit label in the recorded demos (static/demos/*.json), offline.

Only "overall" and "overall_reason" change: the stored area, time and detail labels stay as recorded, and the rule
in yfinder/fit.py (overall()) decides the overall label from them and the demo's scope at that point of the
recording. Every other byte of a recording stays the same (the files are one compact JSON line).

Usage: python scripts/refit_demos.py [--check]
--check only reports what would change and exits 1 if any recording is out of date.
"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from yfinder import fit  # noqa: E402

DEMOS = ROOT / "static" / "demos"


def _dump(d) -> str:
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))


def _meta(owner: dict) -> dict:
    """What the dataset's metadata said about its detail, for the wording of a likely fit."""
    meta = owner.get("meta") if isinstance(owner.get("meta"), dict) else None
    if meta is not None:
        return meta
    res = ((owner.get("fit") or {}).get("resolution") or {}).get("reason") or ""
    if "data; set a needed resolution" in res:  # a cell size was listed but not comparable
        return {"res_m": 1}
    if res.startswith("Point or site records"):
        return {"unit": "site"}
    return {}


def refit(f: dict, scope, owner: dict, changes: Counter) -> None:
    if not isinstance(f, dict) or not all(isinstance(f.get(k), dict) for k in fit.DIMS):
        return
    before = f.get("overall")
    label, reason = fit.overall(f, scope if isinstance(scope, dict) else {}, _meta(owner))
    if label != before:
        changes[f"{before} -> {label}"] += 1
    f["overall"] = label
    if reason:
        f["overall_reason"] = reason
    else:
        f.pop("overall_reason", None)


def refit_needs(needs, scope, changes: Counter) -> None:
    for n in needs or []:
        best = (n or {}).get("best")
        if isinstance(best, dict):
            refit(best.get("fit"), scope, best, changes)


def refit_demo(d: dict, changes: Counter) -> None:
    scope = None
    for st in d.get("steps") or []:
        for e in st.get("events") or []:
            kind = e.get("type")
            if kind == "scope":
                scope = e.get("scope")
            elif kind == "recommendations":
                for p in e.get("picks") or []:
                    refit(p.get("fit"), scope, p, changes)
            elif kind == "refine_check":
                refit_needs(e.get("needs"), e.get("scope"), changes)
    final = d.get("final_state") or {}
    for p in final.get("picks") or []:
        refit(p.get("fit"), final.get("scope"), p, changes)
    for r in (final.get("refines") or {}).values():
        for c in ((r or {}).get("checks") or {}).values():
            refit_needs((c or {}).get("needs"), (c or {}).get("scope"), changes)


def main(check: bool = False) -> int:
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
