"""Disk-backed card inventory diffs and rolling seven-day news, under the harvest lock."""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import time

from .catalog_index import sqlite3
from .config import RUNTIME_DIR
from .portal_discovery import atomic_json, load_registry

DIRECTORY = RUNTIME_DIR / 'harvest'
WEEK = 7 * 86400


def aggregate(events, now):
    result = dict(updated=now)
    for label, seconds in (('day', 86400), ('week', WEEK)):
        cards = defaultdict(lambda: dict(new=0, removed=0))
        portals = dict(found=[], approved=[], rejected=[])
        for ev in events:
            if not now - seconds < ev['at'] <= now:
                continue
            for source, counts in ev.get('cards', {}).items():
                for key in ('new', 'removed'):
                    cards[source][key] += counts[key]
            for key in portals:
                portals[key].extend(ev.get('portals', {}).get(key, []))
        # One portal can transition several times during a week; show each decision once.
        for key in portals:
            portals[key] = list({p['id']: p for p in portals[key]}.values())
        result[label] = dict(cards=dict(cards), portals=portals, new_cards=sum(c['new'] for c in cards.values()),
                             removed_cards=sum(c['removed'] for c in cards.values()), new_portals=len(portals['found']))
    return result


def read_news(directory=None, now=None):
    path = Path(directory if directory is not None else DIRECTORY) / 'whats_new.json'
    now = time.time() if now is None else now
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
        return aggregate(saved.get('events', []), now)
    except (OSError, ValueError, TypeError, KeyError):
        return aggregate([], now)


def record_run(directory, now=None, baseline=False):
    """Compare IDs on disk, not attempted fetches. Interrupted refreshes never invent removals."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    now = time.time() if now is None else now
    event = dict(at=now, cards={}, portals=dict(found=[], approved=[], rejected=[]))
    with closing(sqlite3.connect(directory / 'news.sqlite')) as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS inventory(source TEXT, id TEXT, PRIMARY KEY(source,id));
            CREATE TABLE IF NOT EXISTS portal_state(id TEXT PRIMARY KEY, status TEXT, reason TEXT);
            CREATE TABLE IF NOT EXISTS events(at REAL, payload TEXT);''')
        with db:
            db.execute('CREATE TEMP TABLE current(source TEXT, id TEXT, PRIMARY KEY(source,id))')
            for path in sorted(directory.glob('*.jsonl')):
                with path.open(encoding='utf-8') as f:
                    for line in f:
                        try:
                            c = json.loads(line)
                            db.execute('INSERT OR IGNORE INTO current VALUES(?,?)', (path.stem, c['id']))
                        except (ValueError, KeyError, TypeError):
                            continue
            added = dict(db.execute('SELECT source,count(*) FROM (SELECT * FROM current EXCEPT SELECT * FROM inventory) GROUP BY source'))
            removed = dict(db.execute('SELECT source,count(*) FROM (SELECT * FROM inventory EXCEPT SELECT * FROM current) GROUP BY source'))
            event['cards'] = {s: dict(new=added.get(s, 0), removed=removed.get(s, 0)) for s in added.keys() | removed.keys()}
            for p in load_registry(directory)['portals'].values():
                old = db.execute('SELECT status,reason FROM portal_state WHERE id=?', (p['id'],)).fetchone()
                row = {k: p.get(k) for k in ('id', 'family', 'title', 'url', 'status', 'reason')}
                if old is None:
                    event['portals']['found'].append(row)
                if p['status'] in ('approved', 'rejected') and (old is None or old != (p['status'], p.get('reason'))):
                    event['portals'][p['status']].append(row)
                db.execute('INSERT OR REPLACE INTO portal_state VALUES(?,?,?)', (p['id'], p['status'], p.get('reason')))
            db.execute('DELETE FROM inventory')
            db.execute('INSERT INTO inventory SELECT * FROM current')
            if not baseline:
                db.execute('INSERT INTO events VALUES(?,?)', (now, json.dumps(event)))
            db.execute('DELETE FROM events WHERE at<=?', (now - WEEK,))
            events = [json.loads(row[0]) for row in db.execute('SELECT payload FROM events ORDER BY at')]
    result = aggregate(events, now)
    atomic_json(directory / 'whats_new.json', dict(result, events=events))
    return result
