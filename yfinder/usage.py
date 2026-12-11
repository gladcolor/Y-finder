"""A small daily tally of finished requests and their estimated model cost, for the health check and the daily caps.

One JSON file per day in RUNTIME_DIR/usage, e.g. {"chat": 12, "chat_usd": 0.71, "studies": 2, "studies_usd": 0.04}.
Only counts and amounts: no questions, addresses or session ids.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from .config import RUNTIME_DIR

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


def add(kind: str, cost_usd=0.0) -> None:
    """Count one finished request of this kind and add its estimated cost. Never raises."""
    try:
        cost = float(cost_usd or 0)
    except (TypeError, ValueError):
        cost = 0.0
    try:
        with _lock:
            DIR.mkdir(parents=True, exist_ok=True)
            d = day()
            d[kind] = int(d.get(kind, 0)) + 1
            d[kind + '_usd'] = round(float(d.get(kind + '_usd', 0)) + cost, 4)
            target = _path()
            tmp = target.with_suffix('.part')
            tmp.write_text(json.dumps(d, sort_keys=True), encoding='utf-8')
            tmp.replace(target)
    except Exception:
        pass


def total_usd(d: dict) -> float:
    return round(sum(float(v) for k, v in d.items() if k.endswith('_usd')), 4)
