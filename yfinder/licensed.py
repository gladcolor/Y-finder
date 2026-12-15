"""Cards for paid, licensed and restricted datasets (source "Licensed", ids "lic:...").

They are metadata only. This module holds what is shared by the build, the merge, the validator and the
search: the domains that are never requested, the cap on how many appear among open results, the loader that turns
yfinder/data/licensed.json into catalog items, and the validation rules (docs/licensed-cards.md).
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from .config import DATA_DIR
from .geo import fold, region_bbox

SOURCE = "Licensed"
LICENSED_FILE = DATA_DIR / "licensed.json"

# Vendor and marketplace sites whose robots rules or terms forbid automated reading (or that refused us). A licensed
# card may still LINK to them (a link for people), but no code of ours may request them: not a link check, a preview,
# a page read by the assistant, a download or a service call. This is the only list; every fetch path asks blocked().
NO_FETCH_DOMAINS = (
    "datarade.ai", "costar.com", "placer.ai", "aws.amazon.com", "advanresearch.com", "veraset.com", "cuebiq.com",
    "spectus.ai", "azira.com", "inrix.com", "data-axle.com", "capellaspace.com", "umbra.space", "app.snowflake.com",
)

# Among results of a search with access "any", at most this many licensed cards, and none above the best open card.
# With an access filter (paid, yale, request) they rank like any other card.
MAX_ANY = 2
# And only when the card really answers the question: it must score at least this share of the best open card. Below it
# the match is a stray word (a port-traffic product for a flood question).
MIN_ANY = 0.7


def blocked(url) -> bool:
    """True when the URL is on (or under) a domain in NO_FETCH_DOMAINS. A value that is not a URL is not blocked."""
    try:
        host = (urlsplit(str(url or "").strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return any(host == d or host.endswith("." + d) for d in NO_FETCH_DOMAINS)


class NotFetched(Exception):
    """Raised instead of a request to a domain in NO_FETCH_DOMAINS. It is a requests exception too (see install_guard),
    so every caller that handles a failed request handles this one."""


def install_guard() -> None:
    """Make every request made through the requests library (link checks, previews, downloads, services, the build
    scripts) refuse a blocked domain, whoever sends it and at every redirect hop. Called when yfinder is imported."""
    import requests
    from requests.adapters import HTTPAdapter
    if getattr(HTTPAdapter.send, "_yf_guard", False):
        return
    error = type("NotFetchedError", (NotFetched, requests.exceptions.RequestException), {})
    send = HTTPAdapter.send

    def guarded(self, request, *a, **kw):
        if blocked(request.url):
            raise error("Not requested: this domain does not allow automated reading (yfinder/licensed.py NO_FETCH_DOMAINS)")
        return send(self, request, *a, **kw)
    guarded._yf_guard = True
    HTTPAdapter.send = guarded


def is_licensed(item) -> bool:
    return bool(item) and (item.get("source") == SOURCE or str(item.get("id") or "").startswith("lic:"))


# --------------------------------------------------------------------------- ranking
def cap_any(out: list) -> list:
    """out: (score, item, fit) sorted best first. Keep at most MAX_ANY licensed cards, only those that
    score at least MIN_ANY of the best open card, and put each below that card."""
    best_open = next((s for s, it, _ in out if not is_licensed(it)), None)
    keep, n = [], 0
    for s, it, f in out:
        if is_licensed(it):
            if best_open is not None and s < MIN_ANY * best_open:
                continue
            n += 1
            if n > MAX_ANY:
                continue
            if best_open is not None and s >= best_open:
                s = best_open * 0.999
        keep.append((s, it, f))
    keep.sort(key=lambda x: -x[0])
    return keep


def settle_any(result: list[dict]) -> list[dict]:
    """The finished list of card dicts: at most MAX_ANY licensed, and none ahead of the first open card."""
    lic = [c for c in result if is_licensed(c)]
    if not lic:
        return result
    drop = {id(c) for c in lic[MAX_ANY:]}
    rest = [c for c in result if id(c) not in drop]
    first_open = next((i for i, c in enumerate(rest) if not is_licensed(c)), None)
    if first_open:
        head = rest[:first_open]
        rest = rest[first_open:first_open + 1] + head + rest[first_open + 1:]
    return rest


# --------------------------------------------------------------------------- loading
# Regions the licensed cards name that geo.REGION_BBOX (made for the curated cards) does not know. Generous boxes, as
# there. Kept here so the curated cards' boxes do not change.
EXTRA_REGION_BBOX = {
    "canada": [-141.0, 41.6, -52.0, 83.2],
    "us and canada": [-180.0, 17.5, -50.0, 84.0],
    "europe": [-25.0, 34.0, 45.0, 72.0],
    "united kingdom": [-8.7, 49.8, 1.8, 60.9],
    "great britain": [-6.4, 49.8, 1.8, 58.7],
    "england and wales": [-5.8, 49.9, 1.8, 55.9],
    "us cities": [-180.0, 17.5, -64.5, 72.0],
    "us states": [-180.0, 17.5, -64.5, 72.0],
    "us (national highway system)": [-180.0, 17.5, -64.5, 72.0],
    # vendors that state near-worldwide coverage
    "over 200 markets": [-180.0, -90.0, 180.0, 90.0],
    "200+ countries": [-180.0, -90.0, 180.0, 90.0],
    "more than 170 countries and territories": [-180.0, -90.0, 180.0, 90.0],
    "global (government agencies worldwide)": [-180.0, -90.0, 180.0, 90.0],
}


def box_for(region):
    return region_bbox(region) or (EXTRA_REGION_BBOX.get(fold(region).strip()) if region else None)


def load_cards(path: Path | None = None) -> list[dict]:
    """The cards of licensed.json as catalog items: source, a box from the region (as for curated cards)."""
    raw = json.loads(Path(path or LICENSED_FILE).read_text(encoding="utf-8"))
    out = []
    for c in raw.get("cards") or []:
        c = dict(c)
        c["source"] = SOURCE
        c.setdefault("kind", "dataset")
        c.setdefault("bbox", box_for(c.get("region")))
        c["res_source"] = "curated" if c.get("res_m") else None
        out.append(c)
    return out


def merge(catalog: dict, cards: list[dict]) -> dict:
    """Replace every lic: card of a catalog.json dict by `cards` (catalog items), after the last curated card (where a
    full build puts them), and fix the counts. Everything else stays as it was."""
    items = catalog["items"]
    old = [i for i in items if str(i.get("id", "")).startswith("lic:")]
    rest = [i for i in items if not str(i.get("id", "")).startswith("lic:")]
    at = max((n for n, i in enumerate(rest) if i.get("source") == "Curated"), default=-1) + 1
    catalog["items"] = rest[:at] + list(cards) + rest[at:]
    meta = catalog.get("meta")
    if isinstance(meta, dict):
        counts = meta.get("counts")
        if isinstance(counts, dict):
            if cards:
                counts["licensed"] = len(cards)
            else:
                counts.pop("licensed", None)
            if isinstance(counts.get("total"), int):
                counts["total"] += len(cards) - len(old)
    return catalog


# --------------------------------------------------------------------------- validation
ACCESS = ("paid", "request", "yale")
TYPES = ("Table", "Vector", "Raster imagery", "SAR imagery", "Microdata", "API")
METHODS = ("public page read", "search results and third-party pages")
FIELDS = ("id", "kind", "title", "provider", "distributor", "description", "keywords", "access", "access_class", "url",
          "region", "time", "t0", "t1", "unit", "res_m", "type", "license", "license_url", "pricing_url", "sample_url",
          "yale_note", "checked_on", "provenance")
NULLABLE = {"distributor", "region", "time", "t0", "t1", "unit", "res_m", "license_url", "pricing_url", "sample_url",
            "yale_note"}
URL_FIELDS = ("url", "license_url", "pricing_url", "sample_url")
ID_RE = re.compile(r"lic:[a-z0-9_]+")
MAX_DESCRIPTION, MAX_ACCESS = 350, 250

_CODE = r"(?:USD|EUR|GBP|CAD|AUD|JPY|CNY|RMB|CHF|INR)"
_NUM = r"\d[\d,.]*"
PRICE = re.compile(
    rf"[$€£¥]\s*{_NUM}"                                   # $500, € 1,200
    rf"|{_NUM}\s*[$€£¥]"                                   # 500$
    rf"|\b(?:US|C|A)\$"                                    # US$, C$
    rf"|\b{_CODE}\s*{_NUM}|{_NUM}\s*{_CODE}\b"             # USD 500, 500 EUR
    rf"|{_NUM}\s*(?:k|m|thousand|million)?\s*(?:dollars?|euros?|pounds?|cents?)\b"
    rf"|{_NUM}\s*(?:k)?\s*(?:/|\bper\s+|\ba\s+)(?:month|year|yr|mo|annum|user|seat|licen[sc]e|query|record|row|scene|km2?|sq\s?km)\b"
    rf"|\b(?:month|year|annual|yearly|monthly)(?:ly)?\s+(?:fee|price|cost|subscription)s?\s+(?:of|is|starts?|from)\s+{_NUM}"
    rf"|{_NUM}\s*%\s*(?:off|discount)|\bdiscount\w*\s+(?:of\s+)?{_NUM}",
    re.I)


def price_figures(text: str) -> list[str]:
    return [m.group(0).strip() for m in PRICE.finditer(text or "")]


def _strings(x, path=""):
    if isinstance(x, str):
        yield path, x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from _strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(x, (list, tuple)):
        for n, v in enumerate(x):
            yield from _strings(v, f"{path}[{n}]")


def _date(v) -> dt.date | None:
    if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return None
    try:
        return dt.date.fromisoformat(v)
    except ValueError:
        return None


def _https(v) -> bool:
    try:
        u = urlsplit(v)
    except ValueError:
        return False
    return isinstance(v, str) and u.scheme == "https" and bool(u.hostname) and "." in u.hostname and not any(c.isspace() for c in v)


def _url_key(u: str) -> str:
    u = re.sub(r"[?#].*$", "", (u or "").strip().lower())
    return re.sub(r"^https?://(www\.)?", "", u).rstrip("/")


def _title_key(c: dict) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", fold(f"{c.get('provider') or ''} {c.get('title') or ''}")))


def similar(a: str, b: str) -> bool:
    if a == b:
        return True
    if abs(len(a) - len(b)) > 0.1 * max(len(a), len(b)):
        return False
    m = difflib.SequenceMatcher(None, a, b)
    return m.real_quick_ratio() >= 0.92 and m.quick_ratio() >= 0.92 and m.ratio() >= 0.92


def check_card(c, where: str) -> tuple[list[str], list[str]]:
    errs, warns = [], []
    if not isinstance(c, dict):
        return [f"{where}: not an object"], warns
    name = f"{where} ({c.get('id')})" if isinstance(c.get("id"), str) else where
    bad = lambda msg: errs.append(f"{name}: {msg}")
    for k in FIELDS:
        if k not in c:
            bad(f"missing field '{k}'")
    for k in c:
        if k not in FIELDS:
            bad(f"unknown field '{k}'")
    s = lambda k: c.get(k) if isinstance(c.get(k), str) and c.get(k).strip() else None
    for k in ("id", "title", "provider", "description", "keywords", "access", "url", "license", "checked_on"):
        if k in c and not s(k):
            bad(f"'{k}' must be a non-empty string")
    for k in NULLABLE:
        if k in c and c[k] is not None and k != "res_m" and not s(k):
            bad(f"'{k}' must be a non-empty string or null")
    if isinstance(c.get("id"), str) and not ID_RE.fullmatch(c["id"]):
        bad("id must start with 'lic:' and then use only a-z, 0-9 and _")
    if c.get("kind") != "dataset":
        bad("kind must be 'dataset'")
    if c.get("access_class") not in ACCESS:
        bad(f"access_class must be one of {', '.join(ACCESS)}")
    if c.get("access_class") == "yale" and not s("yale_note"):
        bad("a yale card needs yale_note")
    if c.get("access_class") in ("paid", "request") and c.get("yale_note"):
        bad("yale_note is only for access_class 'yale'")
    if c.get("type") not in TYPES:
        bad(f"type must be one of {', '.join(TYPES)}")
    r = c.get("res_m")
    if r is not None and (isinstance(r, bool) or not isinstance(r, (int, float)) or r <= 0):
        bad("res_m must be a positive number or null")
    for k in URL_FIELDS:
        if c.get(k) is not None and not _https(c.get(k)):
            bad(f"'{k}' must be an https URL" + (" (or null)" if k != "url" else ""))
    for k in ("t0", "t1"):
        if c.get(k) is not None and _date(c.get(k)) is None:
            bad(f"'{k}' must be a date YYYY-MM-DD or null")
    if "checked_on" in c and s("checked_on") and _date(c["checked_on"]) is None:
        bad("checked_on must be a date YYYY-MM-DD")
    if _date(c.get("t0")) and _date(c.get("t1")) and _date(c["t0"]) > _date(c["t1"]):
        bad("t0 is after t1")
    if isinstance(c.get("description"), str) and len(c["description"]) > MAX_DESCRIPTION:
        bad(f"description is {len(c['description'])} characters (at most {MAX_DESCRIPTION})")
    if isinstance(c.get("access"), str) and len(c["access"]) > MAX_ACCESS:
        bad(f"access is {len(c['access'])} characters (at most {MAX_ACCESS})")
    if isinstance(c.get("keywords"), str):
        n = len(c["keywords"].split())
        if not 10 <= n <= 30:
            warns.append(f"{name}: {n} keywords (the spec asks for 10 to 30)")
    pv = c.get("provenance")
    if not isinstance(pv, dict) or set(pv) != {"method", "from"}:
        bad("provenance must be {'method': ..., 'from': [...]}")
    else:
        if pv["method"] not in METHODS:
            bad(f"provenance.method must be one of: {'; '.join(METHODS)}")
        if not isinstance(pv["from"], list) or not pv["from"] or not all(_https(u) for u in pv["from"]):
            bad("provenance.from must be a non-empty list of https URLs")
        else:
            # A page that was read must not be on the blocked list. Cards built from search results may cite
            # where a snippet came from, because nothing was fetched from that site.
            if pv["method"] == "public page read":
                for u in pv["from"]:
                    if blocked(u):
                        bad(f"provenance.from names a domain that must not be fetched: {u}")
    for path, text in _strings({k: v for k, v in c.items()}):
        figs = price_figures(text)
        if figs:
            bad(f"price figure in '{path}': {figs[0]!r} (cards never show prices; use pricing_url)")
    if isinstance(c.get("region"), str) and box_for(c["region"]) is None:
        warns.append(f"{name}: region '{c['region']}' has no map box, so the card cannot be placed against a study area")
    return errs, warns


def existing_cards(catalog_path: Path | None = None) -> list[dict]:
    p = Path(catalog_path or DATA_DIR / "catalog.json")
    return json.loads(p.read_text(encoding="utf-8")).get("items", []) if p.exists() else []


def validate(cards: list, existing: list[dict] | None = None) -> tuple[list[str], list[str]]:
    """Errors and warnings for a list of cards. `existing`: the catalog's items (lic: cards among them are ignored,
    because the merge replaces them)."""
    errs, warns = [], []
    base = [i for i in (existing or []) if not str(i.get("id", "")).startswith("lic:")]
    ids = {i.get("id") for i in base}
    urls = {_url_key(i.get("url")): i.get("id") for i in base if i.get("url")}
    keys = [(k, i.get("id")) for k, i in ((_title_key(i), i) for i in base) if k]
    seen_ids, seen_urls, seen_titles = {}, {}, []
    for n, c in enumerate(cards):
        where = f"card {n + 1}"
        e, w = check_card(c, where)
        errs += e
        warns += w
        if not isinstance(c, dict):
            continue
        cid, name = c.get("id"), f"{where} ({c.get('id')})"
        if isinstance(cid, str):
            if cid in seen_ids:
                errs.append(f"{name}: id already used by card {seen_ids[cid]}")
            elif cid in ids:
                errs.append(f"{name}: id already exists in the catalog")
            seen_ids.setdefault(cid, n + 1)
        for field in ("url",):
            u = _url_key(c.get(field)) if isinstance(c.get(field), str) else ""
            if u:
                if u in seen_urls:
                    first = cards[seen_urls[u] - 1]
                    same = isinstance(first, dict) and str(first.get("provider", "")).strip().lower() == str(c.get("provider", "")).strip().lower()
                    # several products of one vendor often share its product page
                    (warns if same else errs).append(f"{name}: url duplicates card {seen_urls[u]}")
                elif u in urls:
                    errs.append(f"{name}: url duplicates catalog card {urls[u]}")
                seen_urls.setdefault(u, n + 1)
        tk = _title_key(c)
        if tk:
            dup = next((m + 1 for m, k in seen_titles if similar(k, tk)), None)
            if dup:
                # identical is a duplicate; almost identical is often a sibling product (NLSY79 and NLSY97)
                exact = any(k == tk for m, k in seen_titles if m + 1 == dup)
                (errs if exact else warns).append(f"{name}: title and provider are almost the same as card {dup}")
            else:
                other = next((i for k, i in keys if similar(k, tk)), None)
                if other:
                    errs.append(f"{name}: title and provider are almost the same as catalog card {other}")
            seen_titles.append((n, tk))
    return errs, warns
