"""Harvest metadata only. A refresh that stops (time limit, metadata cap, errors) continues where it stopped on the
next run of that source; --resume does the same, and for a source with no refresh under way appends to its file.

--since-days N asks ArcGIS, NASA CMR and HDX only for records changed in the last N days and merges them in.
--daily is the server's nightly upkeep (deploy/yfinder-harvest.timer); see daily_plan(). It ends by rebuilding the
search index and embedding the new or changed cards (--embed; yfinder/vectors.py, needs the OpenAI key).
Only one harvest runs at a time (a lock file in the harvest folder); a second one exits at once. Embedding has its own
lock, so --embed alone can run beside a long harvest."""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from yfinder.config import RUNTIME_DIR
from yfinder.harvest_sources import Harvester, pending
from yfinder.catalog_index import build_index


ALL = ('discovery', 'stac', 'agol', 'cmr', 'hdx', 'ogm', 'aws', 'gibs', 'socrata', 'ckan', 'csw', 'records', 'found', 'hub')  # Hub last
WEEKLY = ('stac', 'ogm', 'gibs')
PORTALS = ('socrata', 'ckan', 'csw', 'records')
# Unfinished refreshes continue on the other nights: CONTINUE_TOTAL seconds a night shared among them, at most
# CONTINUE_EACH and at least CONTINUE_LEAST for one source. One source at a time, at the usual request pace.
CONTINUE_TOTAL, CONTINUE_EACH, CONTINUE_LEAST = 3600, 1500, 300


def daily_plan(day: dt.date, directory: Path | None = None) -> list[tuple[tuple[str, ...], int | None, int]]:
    """(sources, since_days, seconds per source) for one night. The 1st of the month refreshes everything in full.
    Other nights fetch the last three days of changes from the sources that can list them, refresh AWS, index learned
    cards, discover portals on Saturdays, and start (or continue) the weekly refresh of STAC, GIBS, university
    libraries and approved portals on Sundays. Given the harvest folder, Monday to Saturday also continue each refresh
    that is still unfinished (harvest_sources.pending, AWS aside: it runs every night anyway) with a small budget, so
    it finishes within the week. A refresh drops datasets deleted at the source when it finishes."""
    if day.day == 1:
        return [(ALL, None, 36000)]
    plan = [(('agol', 'cmr', 'hdx', 'hub'), 3, 7200), (('aws',), None, 1800), (('found',), None, 60)]
    if day.weekday() == 5:
        plan.append((('discovery',), None, 2700))
    if day.weekday() == 6:  # the longest night already
        plan.append((WEEKLY, None, 7200))
        plan.append((PORTALS, None, 3600))
        return plan
    behind = tuple(s for s in pending(directory) if s != 'aws') if directory else ()
    if behind:
        plan.append((behind, None, max(CONTINUE_LEAST, min(CONTINUE_EACH, CONTINUE_TOTAL // len(behind)))))
    return plan


def lock(directory: Path, name: str = '.lock'):
    """One harvest at a time: two writers would interleave the same source file. Linux only (the server)."""
    try:
        import fcntl
    except ImportError:
        return None
    directory.mkdir(parents=True, exist_ok=True)
    f = open(directory / name, 'w')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print('Another harvest is running; nothing to do.', flush=True)
        sys.exit(0)
    return f


def next_run(source, day: dt.date, directory: Path) -> str:
    """When an unfinished refresh of source continues after the night of day: 'tonight' (the next night) or the
    weekday of the first night that runs it in full, for the health line."""
    for ahead in range(1, 8):
        night = day + dt.timedelta(days=ahead)
        if any(source in group and since is None for group, since, _ in daily_plan(night, directory)):
            return 'tonight' if ahead == 1 else night.strftime('%A')
    return 'later'


def run(directory, sources, resume=False, limit=None, seconds=3600, since_days=None, capture=False):
    """Harvest the sources one after another; one report per source (Harvester.run)."""
    reports = []
    since = time.time() - since_days * 86400 if since_days else None
    for source in sources:
        if source == 'found':
            from yfinder.found import harvest_found
            harvest_found(directory)
            continue
        job = Harvester(source, directory, resume, limit, seconds, since=since)
        job.state['capture_fixture'] = capture
        reports.append(job.run())
    return reports


def embedding_errors(result) -> list[str]:
    """Batches the embedding service refused even after retries are an error for the night: those cards are found by
    keywords only until the next update embeds them (it does: they are still new or changed)."""
    if not isinstance(result, dict) or not (result.get('failed_batches') or result.get('without_vectors')):
        return []
    return [f"embedding: {result.get('failed_batches', 0)} batches failed, {result.get('without_vectors', 0):,} cards "
            "without vectors (keyword search still finds them; retried next night)"]


def unfinished_text(r) -> str:
    why = {'time': 'time limit', 'cap': 'metadata cap', 'limit': 'record limit'}.get(r.get('status'), r.get('note') or 'errors')
    return f"{r['source']}{' (recent changes)' if r.get('mode') == 'recent' else ''}: {why}"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sources', default='')
    p.add_argument('--limit', type=int)
    p.add_argument('--resume', action='store_true')
    p.add_argument('--build-index', action='store_true')
    p.add_argument('--source-seconds', type=int, default=3600)
    p.add_argument('--since-days', type=int)
    p.add_argument('--daily', action='store_true')
    p.add_argument('--refresh-arcgis-access', action='store_true', help='refresh the ArcGIS access overlay from public metadata')
    p.add_argument('--embed', action='store_true', help='embed new or changed cards for semantic search')
    p.add_argument('--capture-fixtures', action='store_true', help=argparse.SUPPRESS)
    a = p.parse_args()
    directory = RUNTIME_DIR / 'harvest'
    sources = [s for s in a.sources.split(',') if s]
    for source in sources:
        if source not in ALL + ('srccoop',):
            p.error('Unknown source: ' + source)
    embed_only = a.embed and not (sources or a.daily or a.build_index or a.refresh_arcgis_access)
    held = lock(directory, '.vectors.lock' if embed_only else '.lock')  # noqa: F841 (released when the process ends)
    if not embed_only and not (directory / 'news.sqlite').exists():
        from yfinder.catalog_news import record_run
        record_run(directory, baseline=True)  # pre-existing catalog cards are not today's additions
    reports = []
    if a.daily:
        today = dt.date.today()
        for group, since_days, seconds in daily_plan(today, directory):
            print(f'{dt.datetime.now():%Y-%m-%d %H:%M} {",".join(group)}' + (f' (last {since_days} days)' if since_days else f' (full, {seconds} s each)'), flush=True)
            reports += run(directory, group, seconds=seconds, since_days=since_days)
        for r in reports:
            if r.get('mode') == 'sweep' and r.get('status') not in ('done', 'limit'):
                r['next'] = next_run(r['source'], today, directory)
        a.build_index = True
    else:
        reports = run(directory, sources, a.resume, a.limit, a.source_seconds, a.since_days, a.capture_fixtures)
    if a.daily or a.refresh_arcgis_access:
        from yfinder.arcgis_access import refresh
        access = refresh(directory, force=a.refresh_arcgis_access)
        print('ArcGIS access: ' + str(access), flush=True)
        if access['status'] == 'kept':
            reports.append({'source': 'arcgis-access', 'mode': 'refresh', 'status': 'error', 'note': 'kept the previous labels'})
    failed = [r for r in reports if r.get('status') not in ('done', 'limit')]
    if a.build_index:
        print(build_index(sorted(directory.glob('*.jsonl'))), flush=True)
    if not embed_only:
        from yfinder.catalog_news import record_run
        news = record_run(directory)
        print(f"This week: {news['week']['new_cards']:,} new cards; {news['week']['new_portals']} new portals", flush=True)
    errors, served = [], None
    if a.embed or a.daily:
        from yfinder import vectors
        held_vectors = held if embed_only else lock(directory, '.vectors.lock')  # noqa: F841
        try:
            result = vectors.update(vectors.all_cards(directory))
            print(result, flush=True)
            served = result.get('served') if isinstance(result, dict) else None
            errors += embedding_errors(result)
        except Exception as e:  # no key or the service is down: keyword search still works
            print('Embedding failed: ' + str(e)[:300], file=sys.stderr, flush=True)
            errors.append('embedding failed: ' + str(e)[:120])
    if not a.sources and not a.build_index and not a.daily and not a.embed and not a.refresh_arcgis_access:
        p.error('Specify --sources, --daily, --build-index, --refresh-arcgis-access or --embed')
    if a.daily:
        # A refresh that stops (time limit, metadata cap, failed portals) keeps its older cards and continues the
        # next night: a warning, shown on the health line (a WARN once a source makes no progress for three runs in
        # a row). Only real errors fail the nightly service (and so reach the phone; scripts/health.py).
        from yfinder import health
        outcome = health.harvest_outcome(reports, errors, served, health.read_last_run(directory).get('cards'))
        health.write_last_run(directory, outcome)
        errors = outcome['errors']
    if failed:
        print('Unfinished (they continue on the next run): ' + '; '.join(unfinished_text(r) for r in failed), file=sys.stderr)
    if errors:
        print('Errors: ' + '; '.join(errors), file=sys.stderr)
    return 1 if errors or (failed and not a.daily) else 0


if __name__ == '__main__':
    sys.exit(main())
