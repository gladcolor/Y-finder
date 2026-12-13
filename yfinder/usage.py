"""A small daily tally of model requests and their estimated cost, for the health check and the daily caps.

One JSON file per day in RUNTIME_DIR/usage, e.g. {"chat": 12, "chat_usd": 0.71, "studies": 2, "studies_usd": 0.04}.
Only counts and amounts: no questions, addresses or session ids.

Kinds: chat and paid (finished chat turns), chat_stopped (a turn the browser left before it finished: the steps
already run were paid for), refine, studies, explore (background reading of the findings), watch (scheduled
follow-ups), handbook (access handbooks written on request), embed (catalog cards embedded by the nightly update) and
query_embed (search phrases embedded for semantic search, added up and written every few minutes). The daily caps
count chat, paid, refine and studies only; the spending figure adds every kind.
Visit counts are kinds too, with no cost: ev_landing, ev_example_opened and the other steps POST /api/event accepts
(app.EVENT_NAMES). They are daily totals only.
The web app, the nightly update and the scheduled follow-ups all write here, so writes take a file lock (Linux).
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
import threading
import time
from pathlib import Path

from .config import RUNTIME_DIR, turn_cost

DIR = Path(os.environ.get('YFINDER_USAGE_DIR') or RUNTIME_DIR / 'usage')  # tests point this at a temporary folder
_lock = threading.Lock()


def _path(day: str | None = None):
    return DIR / f"{day or time.strftime('%Y-%m-%d')}.json"


def day(date: str | None = None) -> dict:
    """The tally for a date (YYYY-MM-DD, default today); {} when there is none."""
    try:
        d = json.loads(_path(date).read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


@contextmanager
def _locked():
    """One writer at a time, across threads and (on the server) across processes."""
    with _lock:
        try:
            import fcntl
        except ImportError:  # Windows: tests and local runs, one process
            yield
            return
        with open(DIR.with_name(DIR.name + '.lock'), 'a') as f:  # beside the folder: it holds only the day files
            fcntl.flock(f, fcntl.LOCK_EX)
            yield


def add(kind: str, cost_usd=0.0, n: int = 1) -> None:
    """Count n requests of this kind and add their estimated cost. Never raises."""
    try:
        cost = float(cost_usd or 0)
    except (TypeError, ValueError):
        cost = 0.0
    try:
        n = max(0, int(n))
    except (TypeError, ValueError):
        n = 1
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        with _locked():
            d = day()
            d[kind] = int(d.get(kind, 0)) + n
            d[kind + '_usd'] = round(float(d.get(kind + '_usd', 0)) + cost, 4)
            target = _path()
            tmp = target.with_suffix('.part')
            tmp.write_text(json.dumps(d, sort_keys=True), encoding='utf-8')
            tmp.replace(target)
    except Exception:
        pass


def response_cost(response, model: str) -> float:
    """Estimated cost of one Responses API call from the tokens it reports; 0 when they are unknown."""
    u = getattr(response, 'usage', None)
    if u is None:
        return 0.0
    try:
        tokens = {'input': int(getattr(u, 'input_tokens', 0) or 0), 'output': int(getattr(u, 'output_tokens', 0) or 0),
                  'cached': int(getattr(getattr(u, 'input_tokens_details', None), 'cached_tokens', 0) or 0)}
        return float(turn_cost(tokens, model) or 0)
    except (TypeError, ValueError):
        return 0.0


def add_response(kind: str, response, model: str) -> None:
    """Tally one model call made outside a counted request (background exploration, for example)."""
    add(kind, response_cost(response, model))


def total_usd(d: dict) -> float:
    return round(sum(float(v) for k, v in d.items() if k.endswith('_usd')), 4)
