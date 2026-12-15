"""Verification of recommended datasets: is a pick's ref something a tool returned in this conversation (a catalog
card, a live search result, a page a web search found), and does its link open. Also the sources list for answers
written with function-tool web search. Used by the recommend_data handler (agent_tools.py) and the loop (agent.py).
"""
from __future__ import annotations

import re
import threading

from . import catalog as catalog_mod
from . import licensed, sources
from .session import Session


_MD_LINK = re.compile(r"\[([^\]\n]{1,200})\]\((https?://[^)\s]+)\)")
_BARE = re.compile(r"(?<![(\[])https?://[^\s)\]>\"']+")


def text_citations(s: Session, text: str) -> list[dict]:
    """Sources list for answers written with function-tool search: links in the text that a search returned."""
    found = {norm_url(c): c for c in getattr(s, "citations", set())}
    titles = getattr(s, "web_titles", {})
    out, seen = [], set()
    for label, url in _MD_LINK.findall(text or "") + [("", u) for u in _BARE.findall(text or "")]:
        url = url.rstrip(".,;")
        n = norm_url(url)
        if n in seen or n not in found:
            continue
        seen.add(n)
        out.append({"url": url, "title": titles.get(found[n]) or label or url})
    return out[:10]


def norm_url(u: str) -> str:
    """Normalize a URL for matching: no scheme, lower-case host, no tracking query, no fragment or trailing slash."""
    u = (u or "").strip().rstrip(".,;)?")
    u = re.sub(r"#.*$", "", u)
    u = re.sub(r"[?&]utm_[^=&]+=[^&]*", "", u)
    u = re.sub(r"^https?://(www\.)?", "", u, flags=re.I)
    host, _, path = u.partition("/")
    return host.lower() + "/" + path.rstrip("/?")


def _resolve(s: Session, ref: str, title: str) -> tuple[dict | None, str]:
    cat = catalog_mod.load()
    ref = (ref or "").strip()
    it = cat.get(ref)
    if it:
        return it, "catalog"
    if ref in s.seen:
        return s.seen[ref], "search"
    if ref in s.stac_items:  # the model passed a scene id; the dataset is its collection
        coll = cat.get(s.stac_items[ref].get("catalog_ref") or "pc:" + s.stac_items[ref]["collection"])
        if coll:
            return coll, "search"
    n = norm_url(ref)
    for k, v in s.seen.items():  # model used the url of a catalog card or result
        if v and (norm_url(v.get("url", "")) == n or norm_url(v.get("ref", "")) == n):
            return v, "search" if v.get("ref") else "catalog"
    cites = getattr(s, "citations", set())
    if n in {norm_url(c) for c in cites} or n.split("?")[0] in {norm_url(c).split("?")[0] for c in cites}:
        return None, "web"
    return None, "unverified"


_link_evidence = threading.local()


def _link_dead(url: str) -> bool:
    """True only when a link clearly does not open: no such host, refused connection, broken TLS, 404 or 410.
    Sites that block scripts (403, 405, 429), redirect, or answer slowly count as working. Redirects are not followed."""
    import requests
    from urllib.parse import urlparse
    _link_evidence.positive = False
    if licensed.blocked(url):  # a vendor site that does not allow automated reading: never requested, never "dead"
        return False
    try:
        host = urlparse(url).hostname
    except ValueError:
        return True
    if not host or not sources._public_host(host):
        return True
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (Y-finder link check)"}, timeout=(5, 8), stream=True, allow_redirects=False)
        code = r.status_code
        _link_evidence.positive = 200 <= code < 300
        r.close()
        return code in (404, 410)
    except requests.Timeout:
        return False
    except requests.RequestException:
        return True


def _check_web_links(picks: list[dict], kinds: tuple = ("web",)) -> list[str]:
    """Links found by web search are opened once; the dead ones are marked unverified so they never count as data.
    A link that answered 2xx is marked link_checked, so the found-card writer reuses the answer instead of asking again."""
    import concurrent.futures as cf
    import os
    web = [p for p in picks if p["verified"] in kinds and str(p.get("url") or "").startswith(("http://", "https://"))]
    if not web or os.environ.get("YFINDER_LINKCHECK", "1") == "0":
        return []
    def check(p):
        _link_evidence.positive = False
        dead = _link_dead(p['url'])
        p['link_checked'] = not dead and _link_evidence.positive
        return dead
    with cf.ThreadPoolExecutor(min(8, len(web))) as ex:
        dead = [p for p, d in zip(web, ex.map(check, web)) if d]
    for p in dead:
        p["verified"] = "unverified"
        p["link_dead"] = True
    return [p["ref"] for p in dead]


_link_slots = threading.BoundedSemaphore(4)
_link_workers = set()
_link_workers_lock = threading.Lock()


def wait_link_checks():
    """Drain background checks for deterministic shutdown/testing, never on the request path."""
    with _link_workers_lock:
        workers = list(_link_workers)
    for worker in workers:
        worker.join()


def _start_link_checks(picks, catalog):
    """After the answer: open the links of live-search picks (web links were opened already), then write found cards."""
    if not picks or not _link_slots.acquire(blocking=False):
        return
    def work():
        try:
            _check_web_links([p for p in picks if "link_checked" not in p], kinds=("search",))
            from . import found
            found.learn(picks, catalog)
        except Exception:
            pass  # best-effort metadata learning must not interrupt an answer
        finally:
            _link_slots.release()
            with _link_workers_lock:
                _link_workers.discard(threading.current_thread())
    worker = threading.Thread(target=work, name='dataset-links', daemon=True)
    with _link_workers_lock:
        _link_workers.add(worker)
    worker.start()
