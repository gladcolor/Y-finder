"""Harvest metadata only. --resume continues checkpoints; omit it to refresh sources.

--since-days N asks ArcGIS, NASA CMR and HDX only for records changed in the last N days and merges them in.
--daily is the server's nightly upkeep (deploy/yfinder-harvest.timer); see daily_plan().
Only one harvest runs at a time (a lock file in the harvest folder); a second one exits at once."""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from yfinder.config import RUNTIME_DIR
from yfinder.harvest_sources import Harvester
from yfinder.catalog_index import build_index


ALL = ('stac', 'agol', 'cmr', 'hdx', 'ogm', 'aws', 'hub')  # Hub last: it takes hours


def daily_plan(day: dt.date) -> list[tuple[tuple[str, ...], int | None, int]]:
    """(sources, since_days, seconds per source) for one night. The 1st of the month refreshes everything in full,
    which is also when datasets deleted at the source drop out. Other nights fetch the last three days of changes
    from the sources that can list them, refresh AWS in full, and on Sundays STAC and the university libraries."""
    if day.day == 1:
        return [(ALL, None, 36000)]
    plan = [(('agol', 'cmr', 'hdx', 'hub'), 3, 7200), (('aws',), None, 1800)]
    if day.weekday() == 6:
        plan.append((('stac', 'ogm'), None, 7200))
    return plan


def lock(directory: Path):
    """One harvest at a time: two writers would interleave the same source file. Linux only (the server)."""
    try:
        import fcntl
    except ImportError:
        return None
    directory.mkdir(parents=True, exist_ok=True)
    f = open(directory / '.lock', 'w')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print('Another harvest is running; nothing to do.', flush=True)
        sys.exit(0)
    return f


def run(directory, sources, resume=False, limit=None, seconds=3600, since_days=None, capture=False):
    failed = []
    since = time.time() - since_days * 86400 if since_days else None
    for source in sources:
        job = Harvester(source, directory, resume, limit, seconds, since=since)
        job.state['capture_fixture'] = capture
        job.run()
        if not job.state.get('complete') and not limit:
            failed.append(source)
    return failed


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sources', default='')
    p.add_argument('--limit', type=int)
    p.add_argument('--resume', action='store_true')
    p.add_argument('--build-index', action='store_true')
    p.add_argument('--source-seconds', type=int, default=3600)
    p.add_argument('--since-days', type=int)
    p.add_argument('--daily', action='store_true')
    p.add_argument('--capture-fixtures', action='store_true', help=argparse.SUPPRESS)
    a = p.parse_args()
    directory = RUNTIME_DIR / 'harvest'
    sources = [s for s in a.sources.split(',') if s]
    for source in sources:
        if source not in ALL + ('srccoop',):
            p.error('Unknown source: ' + source)
    held = lock(directory)  # noqa: F841 (released when the process ends)
    failed = []
    if a.daily:
        for group, since_days, seconds in daily_plan(dt.date.today()):
            print(f'{dt.datetime.now():%Y-%m-%d %H:%M} {",".join(group)}' + (f' (last {since_days} days)' if since_days else ' (full)'), flush=True)
            failed += run(directory, group, seconds=seconds, since_days=since_days)
        a.build_index = True
    else:
        failed = run(directory, sources, a.resume, a.limit, a.source_seconds, a.since_days, a.capture_fixtures)
    if a.build_index:
        print(build_index(sorted(directory.glob('*.jsonl'))), flush=True)
    if not a.sources and not a.build_index and not a.daily:
        p.error('Specify --sources, --daily or --build-index')
    if failed:
        print('Incomplete sources (check state/logs; resume to continue): ' + ', '.join(failed), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
