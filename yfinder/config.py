"""Runtime settings. Everything can be overridden with environment variables."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "yfinder" / "data"
STATIC_DIR = ROOT / "static"
RUNTIME_DIR = Path(os.environ.get("YFINDER_RUNTIME_DIR", ROOT / "runtime"))

# Models Y-finder knows (reasoning effort, notes from docs/model_tests.md, Nov 2026). Users do not choose one: the
# chat always uses the newest Terra model the key can use (yfinder/models.py); scripts may still name one.
MODELS = [
    {"id": "gpt-6.1-terra", "name": "GPT-6.1 Terra", "effort": "low", "note": "Default: steady tool use and good judgment"},
    {"id": "gpt-6.1-sol", "name": "GPT-6.1 Sol", "effort": "low", "note": "Faster, similar quality"},
    {"id": "gpt-6-luna", "name": "GPT-6 Luna", "effort": "low", "note": "Fastest and cheapest"},
]
MODEL_IDS = {m["id"] for m in MODELS}
DEFAULT_MODEL = os.environ.get("YFINDER_DEFAULT_MODEL", MODELS[0]["id"])

MAX_STEPS = int(os.environ.get("YFINDER_MAX_STEPS", "14"))          # model calls per user turn
MAX_OUTPUT_TOKENS = int(os.environ.get("YFINDER_MAX_OUTPUT_TOKENS", "6000"))
RATE_PER_HOUR = int(os.environ.get("YFINDER_RATE_PER_HOUR", "40"))  # chat turns per IP per hour
DAILY_CAP = int(os.environ.get("YFINDER_DAILY_CAP", "200"))         # chat turns per day, all users (about $14 at most)
REFINE_RATE_PER_HOUR = int(os.environ.get('YFINDER_REFINE_RATE_PER_HOUR', '80'))
REFINE_DAILY_CAP = int(os.environ.get('YFINDER_REFINE_DAILY_CAP', '400'))
STUDIES_RATE_PER_HOUR = int(os.environ.get('YFINDER_STUDIES_RATE_PER_HOUR', '10'))
STUDIES_DAILY_CAP = int(os.environ.get('YFINDER_STUDIES_DAILY_CAP', '50'))
SHARE_DAYS = int(os.environ.get('YFINDER_SHARE_DAYS', '90'))
SHARE_MAX_BYTES = int(os.environ.get('YFINDER_SHARE_MAX_BYTES', str(200 * 1024 * 1024)))
SHARE_RATE_PER_HOUR = int(os.environ.get('YFINDER_SHARE_RATE_PER_HOUR', '10'))
SHARE_DAILY_CAP = int(os.environ.get('YFINDER_SHARE_DAILY_CAP', '100'))
ACCESS_CODE = os.environ.get("YFINDER_ACCESS_CODE", "")             # optional shared code; empty = open
LOG_TURNS = os.environ.get("YFINDER_LOG_TURNS", "0") == "1"         # write turn logs to runtime/logs
PUBLIC_BASE = os.environ.get("YFINDER_PUBLIC_BASE", "")             # e.g. https://app.researcharchitect.ai/y-finder/
UPLOAD_MAX_BYTES = 12 * 1024 * 1024
USER_AGENT = "Y-finder/0.1 (geospatial data guide; +https://github.com/gladcolor/Y-finder)"

# OpenAI list prices in US dollars per million tokens (standard tier, November 2026). They only give the estimated
# cost shown under each answer. Override: YFINDER_PRICES='{"gpt-6.1-terra": {"input": 1, "cached": 0.05, "output": 5}}'
LIST_PRICES = {
    "gpt-6.1-terra": {"input": 1.00, "cached": 0.05, "output": 5.00},
    "gpt-6.1-sol": {"input": 2.00, "cached": 0.10, "output": 10.00},
    "gpt-6-luna": {"input": 0.10, "cached": 0.01, "output": 0.50},
}


def price_overrides(raw: str | None, base: dict) -> dict:
    """The list prices with YFINDER_PRICES applied. A partial entry keeps the other prices of that model; anything
    that is not a number (or is negative) is ignored, so a bad value can never break a turn."""
    out = {m: dict(p) for m, p in base.items()}
    try:
        over = json.loads(raw or "{}")
    except ValueError:
        return out
    if not isinstance(over, dict):
        return out
    for m, p in over.items():
        if isinstance(p, dict):
            good = {k: float(v) for k, v in p.items()
                    if k in ("input", "cached", "output") and isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0}
            out[m] = {"input": 0.0, "cached": 0.0, "output": 0.0, **out.get(m, {}), **good}
    return out


PRICES = price_overrides(os.environ.get("YFINDER_PRICES"), LIST_PRICES)


def price_for(model: str) -> dict | None:
    """List prices of a model. A newer model of a known family (say gpt-6.2-terra) is priced like the newest one we
    have prices for until YFINDER_PRICES or this list names it; the cost under an answer is an estimate anyway."""
    if model in PRICES:
        return PRICES[model]
    fam = re.fullmatch(r"gpt-[\d.]+-([a-z]+)", model or "")
    same = sorted((m for m in PRICES if fam and m.endswith("-" + fam[1])),
                  key=lambda m: [int(x) for x in re.findall(r"\d+", m)])
    return PRICES[same[-1]] if same else None


# Published built-in web search fee: $10 / 1,000 calls, plus tokens at model rates.
# https://developers.openai.com/api/docs/pricing (verified 2026-12-04)
WEB_SEARCH_CALL_USD = 10.0 / 1000
# text-embedding-3-small (yfinder/vectors.py): $0.02 per million input tokens (list price, December 2026).
EMBED_USD_PER_M = float(os.environ.get("YFINDER_EMBED_PRICE", "0.02"))


def token_cost(usage: dict, model: str) -> float | None:
    """Unrounded token cost, so multiple small search calls accumulate honestly."""
    p = price_for(model)
    if not p:
        return None
    cached = int(usage.get("cached") or 0)
    fresh = max(0, int(usage.get("input") or 0) - cached)
    return (fresh * p["input"] + cached * p["cached"] + int(usage.get("output") or 0) * p["output"]) / 1e6


def turn_cost(usage: dict, model: str) -> float | None:
    """Estimated cost of one turn in US dollars at list prices; None for a model without a price."""
    tokens = token_cost(usage, model)
    if tokens is None:
        return None
    # side_cost_usd: searches run on another model, priced already; web_search_calls: built-in searches in this usage
    return round(tokens + float(usage.get("side_cost_usd") or 0) + int(usage.get("web_search_calls") or 0) * WEB_SEARCH_CALL_USD, 4)

_KEY_RE = re.compile(r"sk-[A-Za-z0-9_\-]{20,}")


def openalex_key() -> str | None:
    """OpenAlex needs a free API key since February 2026 (without one the daily budget is tiny). From the
    environment (OPENALEX_API_KEY) or a local, git-ignored OpenAlex_key.txt; never logged or shown."""
    env = os.environ.get("OPENALEX_API_KEY")
    if env:
        return env.strip()
    p = ROOT / "OpenAlex_key.txt"
    if p.exists():
        return p.read_text(encoding="utf-8").strip() or None
    return None


def openai_key() -> str | None:
    """Return the OpenAI key from the environment or a local, git-ignored key file."""
    env = os.environ.get("OPENAI_API_KEY")
    if env:
        return env.strip()
    candidates = [os.environ.get("YFINDER_KEY_FILE"), ROOT / "OpenAI_key.txt", ROOT / "secrets" / "openai.txt"]
    for c in candidates:
        if not c:
            continue
        p = Path(c)
        if p.is_file():
            m = _KEY_RE.search(p.read_text(encoding="utf-8", errors="ignore"))
            if m:
                return m.group(0)
    return None
