"""Automatic family selection: Terra for conversation and writing, Luna for web search.

Once a day each family selects the highest gpt-<major>.<minor>-<family> the key can use.
A one-line call with reasoning and a tool must succeed before switching; failures keep the
previous model. Choices persist independently in model.json and model_luna.json.

YFINDER_MODEL pins Terra; YFINDER_SEARCH_MODEL pins Luna. YFINDER_MODEL_CHECK=0
skips lookups and uses the family fallback, unless pinned.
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
_luna_cache = {"model": None, "checked": 0.0}
_luna_busy = False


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


def _family_state(family):
    if family not in ("terra", "luna"):
        raise ValueError("Unknown model family")
    return STATE if family == "terra" else STATE.with_name("model_luna.json")


def _family_cache(family):
    _family_state(family)
    return _cache if family == "terra" else _luna_cache


def _fallback(family):
    return FALLBACK if family == "terra" else "gpt-6-luna"


def _load(family: str = "terra") -> dict | None:
    try:
        d = json.loads(_family_state(family).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(d, dict) and isinstance(d.get("model"), str) and _pattern(family).fullmatch(d["model"]):
        return d
    return None


def _save(d: dict, family: str = "terra") -> None:
    state = _family_state(family)
    try:
        state.parent.mkdir(parents=True, exist_ok=True)
        tmp = state.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        tmp.replace(state)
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


def refresh(now: float | None = None, family: str = "terra") -> str:
    """Look up the newest model of the family and adopt it if it answers. Returns the model in use afterwards."""
    now = time.time() if now is None else now
    cache = _family_cache(family)
    known = cache["model"] or (_load(family) or {}).get("model") or _fallback(family)
    key = openai_key()
    if not key:
        return known
    seen = newest(_list(key), family)
    chosen, tried = known, None
    if seen and seen != known:
        tried = seen
        if _works(seen, key):
            chosen = seen
    with _lock:
        cache.update(model=chosen, checked=now)
    _save({"model": chosen, "checked": now, "newest_seen": seen,
           "rejected": tried if tried and chosen != tried else None}, family)
    return chosen


def _refresh_in_background(family: str = "terra") -> None:
    global _busy, _luna_busy
    try:
        refresh(family=family)
    except Exception:  # a failed lookup must not break a turn
        with _lock:
            _family_cache(family)["checked"] = time.time() - EVERY + RETRY
    finally:
        with _lock:
            if family == "terra":
                _busy = False
            else:
                _luna_busy = False


def current(family: str = "terra") -> str:
    """Never blocks: independent daily family lookups run in the background."""
    global _busy, _luna_busy
    cache = _family_cache(family)
    pin = PINNED if family == "terra" else os.environ.get("YFINDER_SEARCH_MODEL", "")
    if pin:
        return pin
    fallback = _fallback(family)
    if not CHECK:
        return fallback
    with _lock:
        if cache["model"] is None:
            d = _load(family)
            if d:
                cache.update(model=d["model"], checked=float(d.get("checked") or 0))
        busy = _busy if family == "terra" else _luna_busy
        if time.time() - cache["checked"] > EVERY and not busy:
            if family == "terra":
                _busy = True
            else:
                _luna_busy = True
            cache["checked"] = time.time()
            threading.Thread(target=lambda: _refresh_in_background(family), daemon=True).start()
        return cache["model"] or fallback
