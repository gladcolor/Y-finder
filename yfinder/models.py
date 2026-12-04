"""Which OpenAI model answers. Users do not choose: Y-finder always uses the newest model of one family (Terra).

Once a day the server lists the models its key can use and picks the highest ``gpt-<major>.<minor>-terra``. It switches
to a newer one only after a one-line test call (with reasoning and a tool, as a consult uses them) succeeds, and keeps
the model it has when anything fails. The choice is kept in ``RUNTIME_DIR/model.json`` so restarts need no lookup.

YFINDER_MODEL pins one model; YFINDER_MODEL_CHECK=0 turns the lookup off (tests), which leaves the fallback.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

import requests

from .config import RUNTIME_DIR, openai_key

FAMILY = os.environ.get("YFINDER_MODEL_FAMILY", "terra")
FALLBACK = os.environ.get("YFINDER_MODEL_FALLBACK", "gpt-6.1-terra")
PINNED = os.environ.get("YFINDER_MODEL") or os.environ.get("YFINDER_DEFAULT_MODEL") or ""
CHECK = os.environ.get("YFINDER_MODEL_CHECK", "1") == "1"
EVERY = 24 * 3600            # look for a newer model once a day
RETRY = 3600                 # after a failed lookup, try again in an hour
API = "https://api.openai.com/v1"
STATE = RUNTIME_DIR / "model.json"

_lock = threading.Lock()
_cache = {"model": None, "checked": 0.0}
_busy = False


def _pattern(family: str = FAMILY):
    return re.compile(rf"gpt-(\d+)(?:\.(\d+))?-{re.escape(family)}")


def newest(ids, family: str = FAMILY) -> str | None:
    """The highest gpt-<major>.<minor>-<family> in ids. Variants (``-healthcare``, dated snapshots) do not count."""
    pat, best = _pattern(family), None
    for i in ids or []:
        m = pat.fullmatch(i) if isinstance(i, str) else None
        if m:
            v = (int(m[1]), int(m[2] or 0))
            if best is None or v > best[0]:
                best = (v, i)
    return best[1] if best else None


def _load() -> dict | None:
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(d, dict) and isinstance(d.get("model"), str) and _pattern().fullmatch(d["model"]):
        return d
    return None


def _save(d: dict) -> None:
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        tmp.replace(STATE)
    except OSError:
        pass


def _headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _list(key: str) -> list[str]:
    r = requests.get(f"{API}/models", headers=_headers(key), timeout=20)
    r.raise_for_status()
    return [m.get("id") for m in (r.json().get("data") or []) if isinstance(m, dict)]


def _works(model: str, key: str) -> bool:
    """A one-line call with reasoning and a function tool, the way a consult calls the model."""
    tool = {"type": "function", "name": "noop", "description": "Does nothing.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}
    try:
        r = requests.post(f"{API}/responses", headers=_headers(key), timeout=90,
                          json={"model": model, "input": "Reply with the word OK.", "tools": [tool],
                                "reasoning": {"effort": "low"}, "max_output_tokens": 64})
    except requests.RequestException:
        return False
    return r.status_code == 200


def refresh(now: float | None = None) -> str:
    """Look up the newest model of the family and adopt it if it answers. Returns the model in use afterwards."""
    now = time.time() if now is None else now
    known = _cache["model"] or (_load() or {}).get("model") or FALLBACK
    key = openai_key()
    if not key:
        return known
    seen = newest(_list(key))
    chosen, tried = known, None
    if seen and seen != known:
        tried = seen
        if _works(seen, key):
            chosen = seen
    with _lock:
        _cache.update(model=chosen, checked=now)
    _save({"model": chosen, "checked": now, "newest_seen": seen,
           "rejected": tried if tried and chosen != tried else None})
    return chosen


def _refresh_in_background() -> None:
    global _busy
    try:
        refresh()
    except Exception:  # noqa: BLE001 - a failed lookup must never break a consult; try again in an hour
        with _lock:
            _cache["checked"] = time.time() - EVERY + RETRY
    finally:
        _busy = False


def current() -> str:
    """The model to use now. Never blocks: a due lookup runs in the background and the next turn gets its result."""
    global _busy
    if PINNED:
        return PINNED
    if not CHECK:
        return FALLBACK
    with _lock:
        if _cache["model"] is None:
            d = _load()
            if d:
                _cache.update(model=d["model"], checked=float(d.get("checked") or 0))
        if time.time() - _cache["checked"] > EVERY and not _busy:
            _busy = True
            _cache["checked"] = time.time()  # one lookup at a time, also across quick successive turns
            threading.Thread(target=_refresh_in_background, daemon=True).start()
        return _cache["model"] or FALLBACK
