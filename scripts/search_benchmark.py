"""Judged search benchmark: do the catalog's first results answer real questions?

docs/search_benchmark.json holds about 60 questions (local US, international, historical, non-English, method-only and
broad topics). Each lists its needs as rules (an id, a source, title or URL patterns; any rule of a need satisfies it),
the results that must not rank high, and a one-line reason for every judgment. This script runs them through
yfinder/catalog.py and prints, per group and overall:
  hit@5   share of questions with a relevant result in the first five
  rel@10  relevant results in the first ten (mean); a repeat of an earlier result does not count again
  dup@10  share of the first ten that repeat an earlier result: the same dataset under another title or URL
  ver@10  share of the first ten that are another version (year, v2) of an earlier result's product
  needs   for questions with several needs, the share of needs met in the first ten
  avoid   questions with a must-not result in the first five

Query embeddings are cached (--cache, default runtime/bench_cache): only new query texts are embedded, so a rerun makes
no API calls. The search itself reads the index and vectors named by YFINDER_CATALOG_INDEX and YFINDER_VECTOR_DIR.

Usage:
  python scripts/search_benchmark.py [--only id,id] [--show 10] [--save run.json] [--md] [--timing]
  python scripts/search_benchmark.py --demos --save demos.json   # every search_catalog query in static/demos, top 10
  python scripts/search_benchmark.py --diff before.json after.json [--titles]
  python scripts/search_benchmark.py --rejudge run.json [--save run.json]  # judge saved results again, no searches
  python scripts/search_benchmark.py --set PLACE_NEAR=0.5 ...     # try another value of a catalog.py constant
"""
import argparse
import base64
import glob
import json
import os
import re
import statistics
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("YFINDER_USAGE_DIR", str(ROOT / "runtime" / "bench_usage"))  # no tallies in the app's usage

import numpy as np  # noqa: E402

from yfinder import catalog, vectors  # noqa: E402
from yfinder.config import EMBED_USD_PER_M, RUNTIME_DIR  # noqa: E402

BENCH = ROOT / "docs" / "search_benchmark.json"
GROUPS = ["local_us", "international", "historical", "non_english", "method", "broad"]


# ---------------------------------------------------------------------------- query embeddings, cached on disk
def norm_query(q: str) -> str:
    """The text vectors.query_vector embeds."""
    return re.sub(r"\s+", " ", (q or "").strip().lower())[:500]


class QueryCache:
    """{normalized query: float32 unit vector} in one JSON file; new texts are embedded in one call."""

    def __init__(self, directory):
        self.path = Path(directory) / "query_vectors.json"
        self.vecs = {}
        if self.path.exists():
            for k, b in json.loads(self.path.read_text(encoding="utf-8")).items():
                self.vecs[k] = np.frombuffer(base64.b64decode(b), dtype=np.float32)
        self.embedded, self.tokens = 0, 0

    def warm(self, queries, embed=True):
        todo = sorted({norm_query(q) for q in queries if norm_query(q)} - set(self.vecs))
        if todo and embed:
            spent = []
            for i in range(0, len(todo), 200):
                part = todo[i:i + 200]
                for k, v in zip(part, vectors.embed(part, spent=spent)):
                    self.vecs[k] = np.asarray(v, dtype=np.float32)
            self.embedded, self.tokens = len(todo), sum(spent)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({k: base64.b64encode(v.tobytes()).decode() for k, v in self.vecs.items()}),
                                 encoding="utf-8")
        with vectors._query_lock:  # the search finds them where query_vector keeps its own cache
            for q in queries:
                k = norm_query(q)
                if k in self.vecs:
                    vectors._query_cache[k] = self.vecs[k]
        missing = [q for q in queries if norm_query(q) and norm_query(q) not in self.vecs]
        return missing

    def cost(self):
        return self.tokens * EMBED_USD_PER_M / 1e6


# ---------------------------------------------------------------------------- judging
def _get(card, key):
    v = card.get(key)
    if isinstance(v, list):
        v = " ".join(map(str, v))
    return str(v or "")


def in_scope(card: dict, scope: dict | None) -> bool:
    """A layer of the study area: its extent crosses the scope's box and is not much wider (a state layer for a city,
    a national one for a country, not the globe); without an extent, its region names the study place."""
    box, b = (scope or {}).get("bbox"), card.get("bbox")
    if box and isinstance(b, list) and len(b) == 4 and all(isinstance(x, (int, float)) for x in b):
        crosses = b[0] <= box[2] and b[2] >= box[0] and b[1] <= box[3] and b[3] >= box[1]
        return crosses and (b[2] - b[0]) <= max(6.0, 3 * (box[2] - box[0]))
    words = [w for w in re.findall(r"\w{4,}", (card.get("region") or "").lower())]
    return bool(words) and any(w in (scope or {}).get("extent_name", "").lower() for w in words)


def matches(rule: dict, card: dict, scope: dict | None = None) -> bool:
    """Every key of the rule must hold: id (exact), id_re, title, url, source, provider, region, text (regexes,
    case-insensitive; text searches title and description), in_scope (true: a layer of the study area)."""
    for key, pat in rule.items():
        if key == "in_scope":
            if in_scope(card, scope) != bool(pat):
                return False
        elif key == "id":
            if card.get("id") != pat:
                return False
        elif key == "id_re":
            if not re.search(pat, card.get("id") or "", re.I):
                return False
        elif key == "text":
            if not re.search(pat, _get(card, "title") + " " + _get(card, "description"), re.I):
                return False
        elif key in ("title", "url", "source", "provider", "region"):
            if not re.search(pat, _get(card, key), re.I):
                return False
        elif key not in ("why",):
            raise ValueError(f"unknown rule key {key!r}")
    return True


def any_rule(rules, card, scope=None) -> bool:
    return any(matches(r, card, scope) for r in rules)


def _alnum(s):
    return "".join(ch for ch in unicodedata.normalize("NFKC", str(s or "")).casefold() if ch.isalnum())


VERSION_BITS = re.compile(r"\b(?:v(?:ersion)?\s*\d+(?:[._-]\d+)*[a-z]?|(?:1[6-9]|20)\d\d|deprecated)\b")


def product_key(card):
    """Provider plus the title without years and version numbers: what makes two cards versions of one product
    (independent of catalog.series_key, so the benchmark does not grade the code with its own rule)."""
    title = VERSION_BITS.sub(" ", (card.get("title") or "").lower().replace("_", " "))
    return _alnum(card.get("provider")) + "|" + " ".join(re.findall(r"[^\W_]+", title))


def _iou(a, b):
    try:
        w, s, e, n = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    except (TypeError, IndexError):
        return 0.0
    if w >= e or s >= n:
        return 0.0
    inter = (e - w) * (n - s)
    area = lambda x: max(1e-12, (x[2] - x[0]) * (x[3] - x[1]))
    return inter / (area(a) + area(b) - inter)


def same_dataset(a, b, same_groups=()) -> bool:
    """One dataset under two cards: the same link, or the same title from the same provider, place or extent, or a
    pair the benchmark names as one dataset."""
    ua, ub = (_alnum(re.sub(r"^https?://(www\.)?", "", x.get("url") or "")) for x in (a, b))
    if ua and ua == ub:
        return True
    if _alnum(a.get("title")) == _alnum(b.get("title")) and _alnum(a.get("title")):
        if _alnum(a.get("provider")) == _alnum(b.get("provider")):
            return True
        ra, rb = _alnum(a.get("region")), _alnum(b.get("region"))
        if ra and ra == rb:
            return True
        if a.get("bbox") and b.get("bbox") and _iou(a["bbox"], b["bbox"]) > 0.8:
            return True
    return any(any_rule(g, a) and any_rule(g, b) for g in same_groups)


def judge(entry, results, cat):
    """Marks and metrics for one question's results (cards as search returns them). A result meets a need when it, or
    one of the versions grouped under it, matches one of the need's rules."""
    needs, scope = entry.get("needs", []), entry.get("scope")
    full = [dict(r, **(cat.get(r["id"]) or {})) for r in results]  # whole card (untruncated text), plus versions
    marks, met, first = [], set(), None
    for i, c in enumerate(full):
        group = [c] + [dict(cat.get(v["id"]) or {}, **v) for v in c.get("versions") or [] if v.get("id")]
        bad = any_rule(entry.get("avoid", []), c, scope)
        hit = set() if bad else {j for j, n in enumerate(needs) if any(any_rule(n["any"], g, scope) for g in group)}
        dup = any(same_dataset(c, full[j], entry.get("same", [])) for j in range(i))
        ver = not dup and any(product_key(c) == product_key(full[j]) for j in range(i))
        if hit and first is None:
            first = i + 1
        if i < 10:
            met |= hit
        marks.append({"needs": sorted(hit), "avoid": bad, "dup": dup, "ver": ver})
    top10 = marks[:10]
    n10 = max(1, len(top10))
    return {
        "hit5": any(m["needs"] for m in marks[:5]),
        "rel10": sum(bool(m["needs"]) and not m["dup"] for m in top10),
        "dup10": sum(m["dup"] for m in top10) / n10,
        "ver10": sum(m["ver"] for m in top10) / n10,
        "needs": (len(met), len(needs)),
        "avoid": any(m["avoid"] for m in marks[:5]),
        "first": first,
        "marks": marks,
    }


def summarize(rows):
    multi = [r for r in rows if r["needs"][1] > 1]
    return {
        "n": len(rows),
        "hit5": sum(r["hit5"] for r in rows) / max(1, len(rows)),
        "rel10": sum(r["rel10"] for r in rows) / max(1, len(rows)),
        "dup10": sum(r["dup10"] for r in rows) / max(1, len(rows)),
        "ver10": sum(r["ver10"] for r in rows) / max(1, len(rows)),
        "needs": (sum(r["needs"][0] / r["needs"][1] for r in multi) / len(multi)) if multi else None,
        "n_multi": len(multi),
        "avoid": sum(r["avoid"] for r in rows),
        "mrr": sum(1 / r["first"] for r in rows if r["first"]) / max(1, len(rows)),
    }


def table(summary_by_group, md=False):
    head = ["group", "n", "hit@5", "rel@10", "dup@10", "ver@10", "needs", "avoid", "MRR"]
    lines = []
    for g, s in summary_by_group.items():
        needs = f"{s['needs']:.0%} ({s['n_multi']})" if s["needs"] is not None else "-"
        lines.append([g, str(s["n"]), f"{s['hit5']:.0%}", f"{s['rel10']:.2f}", f"{s['dup10']:.1%}",
                      f"{s['ver10']:.1%}", needs, str(s["avoid"]), f"{s['mrr']:.2f}"])
    if md:
        out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        out += ["| " + " | ".join(l) + " |" for l in lines]
        return "\n".join(out)
    w = [max(len(h), *(len(l[i]) for l in lines)) for i, h in enumerate(head)]
    out = ["  ".join(h.ljust(w[i]) for i, h in enumerate(head))]
    out += ["  ".join(c.ljust(w[i]) for i, c in enumerate(l)) for l in lines]
    return "\n".join(out)


# ---------------------------------------------------------------------------- running searches
def search(cat, query, scope=None, kind="any", access="any", source="any", limit=10):
    t = time.perf_counter()
    res = cat.search(query, kind=kind, access=access, limit=limit, scope=scope or None, source=source)
    return res, time.perf_counter() - t


def compact(res):
    out = []
    for r in res:
        c = {"id": r["id"], "title": (r.get("title") or "")[:90], "source": r.get("source"), "score": r.get("score")}
        if r.get("versions"):
            c["versions"] = [v.get("id") for v in r["versions"]]
        out.append(c)
    return out


def bench_entries(args):
    data = json.loads(BENCH.read_text(encoding="utf-8"))
    return [e for e in data["queries"] if not args.only or e["id"] in args.only.split(",")]


def run_bench(args, cat, cache):
    entries = bench_entries(args)
    missing = cache.warm([e["query"] for e in entries], embed=not args.offline)
    if missing:
        print(f"no cached embedding for {len(missing)} queries (keywords only): {missing[:5]}")
    if args.timing:  # one untimed pass so the index and vectors are read from memory, not disk
        for e in entries:
            search(cat, e["query"], e.get("scope"), **e.get("filters", {}))
    found = {}
    for e in entries:
        found[e["id"]] = search(cat, e["query"], e.get("scope"), **e.get("filters", {}))
    return report(args, cat, entries, found)


def rejudge(args, cat):
    """Judge a saved run again (after a change to the judgments): no searches."""
    run = json.loads(Path(args.rejudge).read_text(encoding="utf-8"))
    entries = [e for e in bench_entries(args) if e["id"] in run["queries"]]
    found = {}
    for e in entries:
        q = run["queries"][e["id"]]
        res = [dict(r, versions=[{"id": v} for v in r.get("versions", [])]) for r in q["top"]]  # judge reads the card
        found[e["id"]] = (res, q.get("sec", 0.0))
    out = report(args, cat, entries, found)
    out["timing"] = run.get("timing", out["timing"])
    return out


def report(args, cat, entries, found):
    rows, saved, times = [], {}, []
    for e in entries:
        res, sec = found[e["id"]]
        times.append(sec)
        j = judge(e, res, cat)
        j.update(id=e["id"], group=e["group"])
        rows.append(j)
        saved[e["id"]] = {"query": e["query"], "top": compact(res), "hit5": j["hit5"], "rel10": j["rel10"],
                          "needs": j["needs"], "dup10": j["dup10"], "ver10": j["ver10"], "avoid": j["avoid"],
                          "first": j["first"], "sec": round(sec, 3)}
        if args.show:
            n_met, n_all = j["needs"]
            print(f"\n== {e['id']} [{e['group']}] {e['query']!r}  hit@5={'Y' if j['hit5'] else 'n'} rel@10={j['rel10']} "
                  f"needs={n_met}/{n_all}{' AVOID' if j['avoid'] else ''}  {1000 * sec:.0f} ms")
            for i, (r, m) in enumerate(zip(res[:args.show], j["marks"])):
                flag = ("R" + "".join(map(str, m["needs"])) if m["needs"] else "") + ("X" if m["avoid"] else "") + \
                       ("D" if m["dup"] else "") + ("V" if m["ver"] else "")
                vers = f" +{len(r['versions'])} versions" if r.get("versions") else ""
                print(f"  {i + 1:2d} {flag:5s} {r.get('score', 0):6.2f} {r['id'][:58]:58s} {(r.get('title') or '')[:70]} "
                      f"[{(r.get('source') or '')[:22]}]{vers}")
    by_group = {g: summarize([r for r in rows if r["group"] == g]) for g in GROUPS if any(r["group"] == g for r in rows)}
    by_group["all"] = summarize(rows)
    print()
    print(table(by_group, md=args.md))
    if not args.show:
        print()
        for r in rows:
            n_met, n_all = r["needs"]
            print(f"  {r['id']:28s} hit@5={'Y' if r['hit5'] else 'n'} rel@10={r['rel10']:2d} first={r['first'] or '-'!s:3s} "
                  f"needs={n_met}/{n_all} dup={r['dup10']:.0%} ver={r['ver10']:.0%}{' AVOID' if r['avoid'] else ''}")
    tsum = {"median_ms": round(1000 * statistics.median(times), 1), "mean_ms": round(1000 * statistics.mean(times), 1),
            "p90_ms": round(1000 * sorted(times)[int(0.9 * (len(times) - 1))], 1)}
    print(f"\nsearch time over {len(times)} queries{' (warm)' if args.timing else ''}: median {tsum['median_ms']} ms, "
          f"mean {tsum['mean_ms']} ms, p90 {tsum['p90_ms']} ms")
    return {"summary": by_group, "queries": saved, "timing": tsum}


# ---------------------------------------------------------------------------- the demos' own searches
def demo_searches():
    """Every search_catalog call recorded in static/demos, with the scope it ran under and, for newer recordings,
    its filters: [(demo, query, scope, filters)], unique by (query, scope, filters)."""
    out, seen = [], set()
    for p in sorted(glob.glob(str(ROOT / "static" / "demos" / "*.json"))):
        if p.endswith("index.json"):
            continue
        d = json.loads(Path(p).read_text(encoding="utf-8"))
        scope = {}
        for st in d.get("steps", []):
            calls = [t for t in st.get("tool_calls") or [] if t.get("name") == "search_catalog"]
            for ev in st.get("events", []):
                if ev.get("type") == "scope" and isinstance(ev.get("scope"), dict):
                    scope = ev["scope"]
                if ev.get("type") != "tool" or ev.get("name") != "search_catalog" or ev.get("state") != "done":
                    continue
                m = re.match(r"(\d+) matches for '(.*)'$", ev.get("summary") or "", re.S)
                if not m:
                    continue
                q = m.group(2)
                filters = {}
                for t in calls:
                    a = t.get("args") or {}
                    if a.get("query") == q:
                        filters = {k: a[k] for k in ("kind", "access", "source") if a.get(k) and a[k] != "any"}
                        break
                key = (q, json.dumps(scope, sort_keys=True), json.dumps(filters, sort_keys=True))
                if key in seen:
                    continue
                seen.add(key)
                out.append((Path(p).stem, q, dict(scope), filters))
    return out


def run_demos(args, cat, cache):
    calls = demo_searches()
    missing = cache.warm([q for _, q, _, _ in calls], embed=not args.offline)
    if missing:
        print(f"no cached embedding for {len(missing)} queries (keywords only)")
    saved, times = {}, []
    for demo, q, scope, filters in calls:
        res, sec = search(cat, q, scope, **filters)
        times.append(sec)
        key = f"{demo} | {q} | {json.dumps(filters, sort_keys=True)} | {json.dumps(scope.get('bbox'))}"
        saved[key] = {"demo": demo, "query": q, "filters": filters, "top": compact(res), "sec": round(sec, 3)}
    print(f"{len(calls)} demo searches, median {1000 * statistics.median(times):.0f} ms")
    return {"queries": saved}


def diff(a_path, b_path, titles=False):
    a = json.loads(Path(a_path).read_text(encoding="utf-8"))["queries"]
    b = json.loads(Path(b_path).read_text(encoding="utf-8"))["queries"]
    changed = 0
    for k in a:
        if k not in b:
            continue
        ia, ib = [r["id"] for r in a[k]["top"]], [r["id"] for r in b[k]["top"]]
        if set(ia) == set(ib):
            continue
        changed += 1
        name = {r["id"]: f"{r['title'][:60]} [{r['source']}]" for r in a[k]["top"] + b[k]["top"]}
        under = {v: n + 1 for n, r in enumerate(b[k]["top"]) for v in r.get("versions", [])}  # grouped, not lost
        print(f"\n== {k}")
        for i in ia:
            if i not in ib:
                note = f"  (now a version under #{under[i]})" if i in under else ""
                print(f"  - {ia.index(i) + 1:2d} {i}" + (f"  {name[i]}" if titles else "") + note)
        for i in ib:
            if i not in ia:
                print(f"  + {ib.index(i) + 1:2d} {i}" + (f"  {name[i]}" if titles else ""))
    print(f"\n{changed} of {sum(k in b for k in a)} searches changed their top-10 set")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", default=str(RUNTIME_DIR / "bench_cache"), help="folder of the query-embedding cache")
    ap.add_argument("--only", help="comma-separated question ids")
    ap.add_argument("--show", type=int, default=0, help="print the first N results of each question, marked")
    ap.add_argument("--save", help="write the results (top 10 per question) to this JSON file")
    ap.add_argument("--md", action="store_true", help="print the summary as a Markdown table")
    ap.add_argument("--timing", action="store_true", help="time each search after an untimed warm-up pass")
    ap.add_argument("--offline", action="store_true", help="never call the embedding service; uncached = keywords only")
    ap.add_argument("--demos", action="store_true", help="run every search_catalog query recorded in static/demos")
    ap.add_argument("--diff", nargs=2, metavar=("BEFORE", "AFTER"), help="compare two saved runs")
    ap.add_argument("--rejudge", metavar="RUN", help="judge a saved run again, without searching")
    ap.add_argument("--titles", action="store_true", help="with --diff, print titles")
    ap.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                    help="try another value of a yfinder/catalog.py constant, e.g. --set PLACE_NEAR=0.5")
    args = ap.parse_args()
    if args.diff:
        return diff(*args.diff, titles=args.titles)
    for pair in args.set:
        name, value = pair.split("=", 1)
        old = getattr(catalog, name)  # only existing constants
        setattr(catalog, name, type(old)(value))
        print(f"catalog.{name} = {getattr(catalog, name)} (was {old})")
    cat = catalog.load()
    if args.rejudge:
        out = rejudge(args, cat)
        if args.save:
            Path(args.save).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
        return
    print(f"index: {os.environ.get('YFINDER_CATALOG_INDEX', '(default)')}, vectors: {len(vectors.shared()):,}")
    cache = QueryCache(args.cache)
    out = run_demos(args, cat, cache) if args.demos else run_bench(args, cat, cache)
    if cache.embedded:
        print(f"embedded {cache.embedded} new query texts: {cache.tokens} tokens, ${cache.cost():.6f}")
    if args.save:
        Path(args.save).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
