"""Server health in one line, and the outcome of the nightly catalog update.

scripts/harvest.py --daily writes harvest/last_run.json through harvest_outcome() and write_last_run(): a source
that stops at its time limit is a warning (it resumes the next night); a failed embedding step or a large drop in
the number of cards served is an error, and only an error makes the nightly service fail.
scripts/health.py gathers the facts on the server and prints summary(): OK, WARN or FAIL plus one line.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

LAST_RUN = 'last_run.json'
DROP_LIMIT = 0.9          # fewer than 90% of the previous night's cards is an error
STALE_HOURS = 36          # no finished nightly update for this long is a failure
SPEND_WARN_USD = 10.0     # estimated model spending in one day
DISK_WARN_GB = 10
MEMORY_WARN_MB = 700
SWAP_WARN_MB = 2048
ERRORS_WARN = 20
CRASH_WARN = 3
BACKUP_WARN_DAYS = 10     # the backup runs weekly from Huan's PC (scripts/backup_harvest.ps1)


def harvest_outcome(incomplete, errors, cards, previous_cards) -> dict:
    errs = list(errors)
    if previous_cards and cards is not None and cards < DROP_LIMIT * previous_cards:
        errs.append(f'cards served fell from {previous_cards:,} to {cards:,}')
    status = 'error' if errs else 'warning' if incomplete else 'ok'
    return {'status': status, 'incomplete': list(incomplete), 'errors': errs, 'cards': cards}


def read_last_run(directory) -> dict:
    try:
        d = json.loads((Path(directory) / LAST_RUN).read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_last_run(directory, outcome: dict, now: dt.datetime | None = None) -> dict:
    d = {**outcome, 'finished': (now or dt.datetime.now().astimezone()).isoformat(timespec='seconds')}
    target = Path(directory) / LAST_RUN
    tmp = target.with_suffix('.part')
    tmp.write_text(json.dumps(d, indent=1), encoding='utf-8')
    tmp.replace(target)
    return d


def _age(since: dt.datetime, now: dt.datetime) -> str:
    s = max(0, int((now - since).total_seconds()))
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    return f'{d}d {h}h' if d else f'{h}h {m}m'


def _usd(v) -> str:
    return f'${float(v or 0):.2f}'


def summary(f: dict, now: dt.datetime | None = None) -> tuple[str, str]:
    """(level, line) from the facts scripts/health.py gathers. Missing facts are shown as '?' and never fail."""
    now = now or dt.datetime.now().astimezone()
    fail, warn, parts = [], [], []

    if f.get('service_active') is False:
        fail.append('the web service is down')
        parts.append('service DOWN')
    elif f.get('service_since'):
        parts.append(f"up {_age(f['service_since'], now)}, {f.get('crash_restarts', 0)} crash restarts")
    if (f.get('crash_restarts') or 0) > CRASH_WARN:
        warn.append(f"the web service restarted {f['crash_restarts']} times after crashes")
    if f.get('unit_failed'):
        fail.append(f"{f['unit_failed']} failed")

    mem, swap_used, swap_total = f.get('mem_avail_mb'), f.get('swap_used_mb'), f.get('swap_total_mb')
    if mem is not None:
        parts.append(f'memory {mem / 1024:.1f} GB free, swap {(swap_used or 0) / 1024:.1f}/{(swap_total or 0) / 1024:.1f} GB')
        if mem < MEMORY_WARN_MB:
            warn.append('memory is low')
        if (swap_used or 0) > SWAP_WARN_MB:
            warn.append('swap is in heavy use')
    disk = f.get('disk_free_gb')
    if disk is not None:
        parts.append(f'disk {disk:.0f} GB free')
        if disk < DISK_WARN_GB:
            warn.append('disk is nearly full')

    run = f.get('last_run') or {}
    finished = None
    try:
        finished = dt.datetime.fromisoformat(run['finished'])
    except (KeyError, TypeError, ValueError):
        pass
    if not finished:
        fail.append('no record of a nightly update')
        parts.append('update ?')
    else:
        cards = run.get('cards')
        text = f"update {finished.strftime('%b %d %H:%M')} {run.get('status', '?')}" + (f', {cards:,} cards' if isinstance(cards, int) else '')
        if run.get('incomplete'):
            text += f" ({', '.join(run['incomplete'])} resume next night)"
        parts.append(text)
        if (now - finished).total_seconds() > STALE_HOURS * 3600:
            fail.append(f'no nightly update for {_age(finished, now)}')
        if run.get('status') == 'error':
            fail.append('nightly update: ' + '; '.join(run.get('errors') or ['error']))

    errors = f.get('errors_24h')
    parts.append(f"errors 24h {errors if errors is not None else '?'}")
    if errors is not None and errors > ERRORS_WARN:
        warn.append(f'{errors} errors in the last day')

    u, caps = f.get('usage_today') or {}, f.get('caps') or {}
    questions = int(u.get('chat', 0)) + int(u.get('paid', 0))
    spend = sum(float(v) for k, v in u.items() if k.endswith('_usd'))
    yesterday = sum(float(v) for k, v in (f.get('usage_yesterday') or {}).items() if k.endswith('_usd'))
    parts.append(f"today {questions}/{caps.get('chat', '?')} questions, {u.get('refine', 0)}/{caps.get('refine', '?')} refine, "
                 f"{u.get('studies', 0)}/{caps.get('studies', '?')} studies, {_usd(spend)} (yesterday {_usd(yesterday)})")
    if spend > SPEND_WARN_USD:
        warn.append(f'model spending today is {_usd(spend)}')
    if caps.get('chat') and questions >= 0.9 * caps['chat']:
        warn.append('questions are near the daily cap')
    backup = f.get('last_backup')
    if backup is not None:  # scripts/backup_harvest.ps1 records each weekly upload on the server
        try:
            when = dt.datetime.fromisoformat(backup.split()[0])
            parts.append(f'backup {_age(when, now)} ago')
            if (now - when).days > BACKUP_WARN_DAYS:
                warn.append(f'the last off-server backup is {(now - when).days} days old')
        except (IndexError, ValueError):
            parts.append('backup none')
            warn.append('no off-server backup recorded')
    if f.get('shares') is not None or f.get('votes') is not None:
        parts.append(f"{f.get('shares', '?')} shared links, {f.get('votes', '?')} votes")

    level = 'FAIL' if fail else 'WARN' if warn else 'OK'
    reasons = fail + warn
    line = f"Y-finder {now.strftime('%Y-%m-%d %H:%M')} {level}" + (f" ({'; '.join(reasons)})" if reasons else '') + ' | ' + ' | '.join(parts)
    return level, line
