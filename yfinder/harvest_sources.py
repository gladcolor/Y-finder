"""Public metadata transports and source pagination; never follows STAC item links."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import io
from email.utils import parsedate_to_datetime
import json
import os
from pathlib import Path
import re
import time
import threading
from urllib.parse import urljoin, urlparse
import zipfile

import requests

from .config import USER_AGENT
from . import harvest as h


# Sources whose APIs can list only the records changed since a date.
SINCE_SOURCES = ('agol', 'hub', 'cmr', 'hdx')
# Sources refreshed in full ("a sweep"). A sweep that stops (time limit, metadata cap, errors) continues from its
# saved place on the next run, over as many nights as it takes; see Harvester. Discovery has its own rotation.
SWEEPS = ('stac', 'agol', 'cmr', 'hdx', 'ogm', 'aws', 'gibs', 'socrata', 'ckan', 'csw', 'records', 'hub')
NOTES_KEPT = 100
# What a source has reached, for telling a run that moved on from one that did not (stalls).
POSITION = ('repos_done', 'repo_at', 'catalogs_done', 'tasks', 'after', 'offset', 'units')


class MetadataCap(Exception):
    """A per-run metadata cap stopped the source; the place it reached is saved for the next run."""


class SourceErrors(Exception):
    """Parts of the source failed this run (for example two portals); they are tried again on the next run."""


def stop_status(e: BaseException) -> tuple[str, str]:
    """(status, short reason) of a run that ended with e: 'time' (the time limit), 'cap' (a metadata cap), 'limit'
    (a requested record limit) or 'error' (failures, tried again on the next run). No URLs, no record text."""
    if isinstance(e, TimeoutError):
        return 'time', ''
    if isinstance(e, MetadataCap):
        return 'cap', h.text(str(e), 80)
    if isinstance(e, InterruptedError):
        return 'limit', ''
    return 'error', h.text(str(e), 80) if isinstance(e, SourceErrors) else type(e).__name__


def iso(epoch):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(epoch))


def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def read_state(path) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def unfinished(source, state) -> bool:
    """Whether a saved state is a sweep still under way. A state written before sweeps were recorded counts too (its
    place is kept), except for the sources that also take updates since a date: those may be one of them."""
    if source not in SWEEPS or not state or state.get('complete'):
        return False
    return 'sweep' in state or source not in SINCE_SOURCES


def pending(directory) -> list[str]:
    """Sources whose sweep is unfinished, the one continued longest ago first."""
    rows = []
    for source in SWEEPS:
        state = read_state(Path(directory) / (source + '.state.json'))
        if unfinished(source, state):
            rows.append(((state.get('sweep') or {}).get('last_run') or '', source))
    return [source for _, source in sorted(rows)]


def count_lines(path) -> int:
    try:
        with open(path, 'rb') as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def _repair(path) -> set:
    """Ids of the whole lines of a JSONL file. A torn last line (a killed process) is cut off, and a missing final
    newline is added, so the next card appended starts on its own line."""
    ids = set()
    with open(path, 'rb+') as f:
        end = 0
        for line in f:
            try:
                ids.add(json.loads(line)['id'])
                end = f.tell()
            except (ValueError, KeyError):
                break
        f.truncate(end)
        if end:
            f.seek(end - 1)
            if f.read(1) != b'\n':
                f.write(b'\n')
    return ids


class Harvester:
    """One run of one source.

    A refresh is a sweep through the whole source. It writes the cards it finds to <source>.jsonl.part, which lasts
    until the sweep ends, and its place (repositories done, page cursors) and bookkeeping to <source>.state.json
    ("sweep": started, runs, last progress, runs without progress, cards so far). After every run the cards it found
    replace their older copies in <source>.jsonl; the cards it has not reached yet stay, so a stop never shrinks the
    catalog. The next run continues the same sweep. When a sweep ends, cards it never saw (datasets deleted at the
    source) drop out, except cards an update since a date added meanwhile and parts of the source that failed.
    An update since a date (ArcGIS, NASA CMR, HDX) keeps its own pair of files (<source>.recent.json and .recent.part),
    so it never disturbs a sweep under way; it merges what it finds and is not continued.
    resume=True continues an unfinished sweep the same way; for a source with no sweep under way it appends to the
    source's file directly (the older way to continue a stopped harvest)."""

    def __init__(self, source, directory, resume=False, limit=None, seconds=3600, since=None):
        self.source, self.directory, self.limit = source, Path(directory), limit
        # since (epoch seconds): an update that asks only for records changed after it (ArcGIS, NASA CMR, HDX) and
        # merges them into the source's file; the other sources ignore it and are refreshed in full.
        self.since = since if source in SINCE_SOURCES else None
        self.directory.mkdir(parents=True, exist_ok=True)
        self.service_health = {}
        if source in ('socrata', 'ckan', 'csw', 'records'):
            health_path = self.directory / 'service-health.json'
            if health_path.exists():
                self.service_health = json.loads(health_path.read_text(encoding='utf-8'))
        self.path = self.directory / (source + '.jsonl')
        recent = self.since is not None
        self.state_path = self.directory / (source + ('.recent.json' if recent else '.state.json'))
        part = self.directory / (source + ('.recent.part' if recent else '.jsonl.part'))
        saved = read_state(self.state_path)
        self.seen, self.merged_from, self.stored, appending = set(), 0, None, False
        if recent:
            self.mode, self.state = 'recent', {'stalled': saved.get('stalled', 0)}
        elif unfinished(source, saved):
            self.mode, self.state = 'sweep', saved
            sweep = saved.get('sweep')
            if not sweep:  # written before sweeps were recorded: keep its place, but the cards of its earlier runs
                sweep = self._new_sweep(no_drop=True, adopted=True)  # are only in the source file: drop nothing
            if part.exists():
                self.seen = _repair(part)
                self.merged_from = min(int(sweep.get('merged', 0)), part.stat().st_size)
                appending = True
            else:  # the part file is gone (a restore from the backup leaves it out): the same, drop nothing
                sweep.update(no_drop=True, merged=0)
            self.state['sweep'] = sweep
        elif resume:
            self.mode, self.state = 'resume', saved
            if self.path.exists():
                self.seen = _repair(self.path)  # a torn final line after a killed process
            appending = True
        else:
            self.mode = 'sweep' if source in SWEEPS else 'refresh'
            self.state = {}
            if saved.get('complete') and (saved.get('sweep') or {}).get('finished'):
                self.state['last_complete'] = saved['sweep']['finished']
            if self.mode == 'sweep':
                self.state['sweep'] = self._new_sweep()
        self.counts = Counter(self.state.get('counts', {}))
        self.notes = self.state.get('notes', [])
        self.resume = self.mode == 'resume'
        self.write_path = self.path if self.resume else part
        self.out = self.write_path.open('a' if appending else 'w', encoding='utf-8', newline='\n')
        self.started = time.monotonic()
        self.elapsed_before = float(self.state.get('seconds', 0))  # a sweep's seconds add up over its runs
        self.deadline = self.started + seconds
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': USER_AGENT})
        self._local = threading.local()
        self._sessions = []
        self._http_lock = threading.Lock()
        self._emit_lock = threading.RLock()
        self._last_request = 0.0
        self._cooldowns = {}
        self.calls = 0

    def check(self):
        if time.monotonic() > self.deadline:
            raise TimeoutError('Source stopped at configured time limit')
        if self.limit and len(self.seen) >= self.limit:
            raise InterruptedError('Requested record limit reached')

    def get(self, url, params=None, headers=None, cap=32 * 1024 * 1024, binary=False):
        if not hasattr(self._local, 'session'):
            self._local.session = requests.Session()
            self._local.session.headers.update({'User-Agent': USER_AGENT})
            self._sessions.append(self._local.session)
        attempts = getattr(self, 'request_attempts', 3)
        for attempt in range(attempts):
            self.check()
            try:
                current = url
                for _ in range(6):
                    if not h.url(current):
                        raise ValueError('Unsafe request URL')
                    path = urlparse(current).path.lower()
                    if not binary and re.search(r'\.(?:tiff?|zip|parquet|csv|nc|hdf5?|h5|gpkg|shp|las|laz|jp2|jpe?g|png|bin)$', path):
                        raise ValueError('Dataset asset URL is not catalog metadata')
                    host = urlparse(current).hostname
                    while True:
                        self.check()
                        with self._http_lock:
                            pause = self._cooldowns.get(host, 0) - time.monotonic()
                            if pause <= 0:
                                time.sleep(max(0, 0.15 - (time.monotonic() - self._last_request)))
                                self._last_request = time.monotonic()
                                self.calls += 1
                                break
                        if pause > self.deadline - time.monotonic():
                            raise ValueError('Host rate limit exceeds remaining source budget')
                        time.sleep(min(pause, 1))
                    r = self._local.session.get(current, params=params, headers=headers, timeout=getattr(self, 'request_timeout', (8, 25)), stream=True, allow_redirects=False)
                    if r.is_redirect:
                        location = urljoin(current, r.headers['Location'])
                        r.close()
                        current, params = location, None
                        continue
                    if r.status_code in (429, 500, 502, 503, 504):
                        retry = r.headers.get('Retry-After', '').strip()
                        try:
                            wait = float(retry) if retry.isdigit() else parsedate_to_datetime(retry).timestamp() - time.time()
                        except (TypeError, ValueError, OverflowError):
                            wait = 0
                        wait = max(2 ** attempt, wait)
                        with self._http_lock:
                            self._cooldowns[host] = max(self._cooldowns.get(host, 0), time.monotonic() + wait)
                        r.close()
                        if wait > self.deadline - time.monotonic():
                            raise ValueError('Host rate limit exceeds remaining source budget')
                        raise requests.RequestException(f'HTTP {r.status_code}; retry after {wait:.1f}s')
                    try:
                        r.raise_for_status()
                    except requests.RequestException:
                        r.close()
                        raise
                    media = r.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
                    if not binary and 'json' not in media and media not in ('', 'text/plain', 'application/octet-stream', 'binary/octet-stream'):
                        r.close()
                        raise ValueError('Response is not catalog metadata: ' + media)
                    data = bytearray()
                    with r:
                        for chunk in r.iter_content(65536):
                            self.check()
                            data.extend(chunk)
                            if len(data) > cap:
                                raise ValueError(f'Response exceeds {cap} byte cap')
                    return (bytes(data) if binary else json.loads(data)), dict(r.headers)
                raise ValueError('Too many redirects')
            except (requests.RequestException, ValueError) as e:
                if attempt == attempts - 1 or isinstance(e, ValueError):
                    raise
                time.sleep(2 ** attempt)

    # ------------------------------------------------------------------ sweeps
    def _new_sweep(self, **kw):
        """A sweep's bookkeeping. kind says how often the source is refreshed in full: aws every night, the sources
        that also take updates since a date on the 1st of the month, the rest every week (and on the 1st)."""
        kind = 'nightly' if self.source == 'aws' else 'monthly' if self.source in SINCE_SOURCES or time.localtime().tm_mday == 1 else 'weekly'
        self._recent_ids_path().unlink(missing_ok=True)
        return dict(started=_now(), kind=kind, runs=0, stalled=0, merged=0, base=count_lines(self.path), **kw)

    def _recent_ids_path(self):
        return self.directory / (self.source + '.recent.ids')

    def protect(self, prefix):
        """Cards whose id starts with prefix outlive the end of this sweep even if it did not find them: a part of
        the source (a repository, a catalog) failed or was cut short this time. '' protects every card."""
        sweep = self.state.get('sweep')
        if sweep is not None:
            with self._emit_lock:
                if prefix not in sweep.setdefault('keep_prefixes', []):
                    sweep['keep_prefixes'].append(prefix)

    def _position(self):
        pos = {k: self.state.get(k) for k in POSITION}
        portals = (self.state.get('portal_progress') or {}).get('portals') or {}
        pos['portals'] = {k: (v.get('cursor'), v.get('done')) for k, v in portals.items()}
        return json.dumps(pos, sort_keys=True, default=str)

    def _share(self):
        """How far the sweep has come, 0 to 1: cards found so far against the cards the source had when it began, or
        units done (repositories, catalogs, portals) when the earlier cards are not in the part file."""
        sweep = self.state.get('sweep') or {}
        units = self.state.get('units')
        by_units = units[0] / units[1] if isinstance(units, list) and len(units) == 2 and units[1] else None
        if sweep.get('adopted') or not sweep.get('base'):
            return round(by_units, 2) if by_units is not None else None
        return round(min(0.99, len(self.seen) / sweep['base']), 2)

    def _position_text(self):
        units, s = self.state.get('units'), self.state
        names = {'ogm': 'repositories', 'stac': 'catalogs'}
        if isinstance(units, list) and len(units) == 2:
            return f'{units[0]} of {units[1]} {names.get(self.source, "portals")}'
        if s.get('tasks'):
            return f"{len(s['tasks'])} date ranges left"
        if s.get('offset'):
            return f"record {s['offset']:,}"
        return 'page cursor saved' if s.get('after') else ''

    def _merge(self, part, start):
        """This run's cards (part from byte start on) replace their older copies in the source file; the rest stay."""
        fresh, kept, total = set(), 0, 0
        merged = self.directory / (self.source + '.jsonl.merge')
        with merged.open('w', encoding='utf-8', newline='\n') as out:
            with part.open('rb') as f:
                f.seek(start)
                for raw in f:
                    line = raw.decode('utf-8', 'replace')
                    try:
                        fresh.add(json.loads(line)['id'])
                    except (ValueError, KeyError):
                        continue  # a torn last line
                    out.write(line if line.endswith('\n') else line + '\n')
                    total += 1
            if self.path.exists():
                with self.path.open(encoding='utf-8') as f:
                    for line in f:
                        try:
                            cid = json.loads(line)['id']
                        except (ValueError, KeyError):
                            continue
                        if cid not in fresh:
                            out.write(line if line.endswith('\n') else line + '\n')
                            kept += 1
                            total += 1
        os.replace(merged, self.path)
        self.stored = total
        return fresh, kept

    def _may_drop(self) -> bool:
        """Whether the end of this run's sweep may drop cards it never found. Not for a sweep taken over from a state
        the older code wrote, nor one whose part file was lost (its earlier cards are only in the source file), nor
        for portal families (their cursors span many runs; deletions there are never inferred)."""
        sweep = self.state.get('sweep') or {}
        return not getattr(self, 'preserve_portal_cards', False) and not sweep.get('no_drop')

    def _kept_ids(self) -> set:
        """The cards a sweep keeps when it ends: those it found, and those updates since a date added meanwhile."""
        keep = set(self.seen)
        try:
            keep.update(line.strip() for line in self._recent_ids_path().read_text(encoding='utf-8').splitlines())
        except OSError:
            pass
        return keep

    def _drop_unseen(self):
        """The end of a sweep: cards it never found (datasets deleted at the source) leave the source file, except
        those an update since a date added meanwhile and those under protected prefixes."""
        keep = self._kept_ids()
        prefixes = tuple((self.state.get('sweep') or {}).get('keep_prefixes') or ())
        tmp = self.directory / (self.source + '.jsonl.merge')
        dropped, total = 0, 0
        with tmp.open('w', encoding='utf-8', newline='\n') as out, self.path.open(encoding='utf-8') as f:
            for line in f:
                try:
                    cid = json.loads(line)['id']
                except (ValueError, KeyError):
                    continue
                if cid in keep or (prefixes and cid.startswith(prefixes)):
                    out.write(line if line.endswith('\n') else line + '\n')
                    total += 1
                else:
                    dropped += 1
        os.replace(tmp, self.path)
        self.stored = total
        return dropped

    def _settle(self):
        part = self.write_path
        if self.resume or not part.exists():
            return
        done = bool(self.state.get('complete'))
        sweep = self.state.get('sweep') if self.mode == 'sweep' else None
        # A sweep finished in its first run, with nothing protected: its file is the whole source.
        first = sweep is None or (not sweep.get('runs') and not self.merged_from and not sweep.get('keep_prefixes')
                                  and not self._recent_ids_path().exists())
        if done and not self.since and self._may_drop() and first:
            os.replace(part, self.path)
            self.stored = len(self.seen)
            self._recent_ids_path().unlink(missing_ok=True)
            self.save()
            return
        fresh, kept = self._merge(part, self.merged_from)
        if sweep is not None:
            sweep['merged'] = part.stat().st_size
        if done and sweep is not None:
            if self._may_drop():
                dropped = self._drop_unseen()
                if dropped:
                    self.notes.append(f'Refresh finished: {dropped:,} cards no longer listed at the source were dropped')
            part.unlink(missing_ok=True)
            self._recent_ids_path().unlink(missing_ok=True)
        elif sweep is None:
            part.unlink(missing_ok=True)
        if self.mode == 'recent' and fresh and unfinished(self.source, read_state(self.directory / (self.source + '.state.json'))):
            with self._recent_ids_path().open('a', encoding='utf-8', newline='\n') as f:  # a sweep is under way:
                f.write(''.join(cid + '\n' for cid in fresh))  # it must not drop these when it ends
        if not done and sweep is not None:
            self.notes.append(f'Stopped early: {len(self.seen):,} cards found so far in this refresh; it continues on the next run')
        elif kept and self.mode == 'refresh' and not done:
            self.notes.append(f'Stopped early: kept {kept:,} cards from the previous harvest')
        self.save()

    def save(self, **kw):
        with self._emit_lock:
            self._save(**kw)

    def _save(self, **kw):
        if not self.out.closed:
            self.out.flush()
        self.state.update(kw)
        del self.notes[:-NOTES_KEPT]
        self.state.update(counts=dict(self.counts), notes=self.notes, calls=self.calls,
                          seconds=round(self.elapsed_before + time.monotonic() - self.started, 2),
                          stored=self.stored if self.stored is not None else len(self.seen))
        self.state['run_seconds'] = round(time.monotonic() - self.started, 2)
        tmp = self.state_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding='utf-8', newline='\n')
        for attempt in range(8):
            try:
                tmp.replace(self.state_path)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(0.1 * (attempt + 1))

    def emit(self, record, **ctx):
        with self._emit_lock:
            self._emit(record, **ctx)

    def increment(self, key):
        with self._emit_lock:
            self.counts[key] += 1

    def _emit(self, record, **ctx):
        self.check()
        self.counts['seen'] += 1
        try:
            c = h.normalize(self.source, record, **ctx)
        except (TypeError, ValueError, KeyError, AttributeError, IndexError):
            self.counts['malformed_metadata'] += 1
            return
        if not c:
            self.counts['ineligible_or_missing_safe_url_extent'] += 1
            return
        if self.source in ('socrata', 'ckan', 'csw', 'records'):
            from .portal_sources import usable_services
            c['services'] = usable_services(c['services'], self.service_health)
        if c['id'] in self.seen:
            self.counts['duplicate_id'] += 1
            return
        fixture = Path(__file__).resolve().parent.parent / 'tests' / 'fixtures' / 'harvest' / (self.source + '.json')
        # Fixtures are captured only when explicitly requested by a developer.
        if self.state.get('capture_fixture') and not fixture.exists():
            fixture.parent.mkdir(parents=True, exist_ok=True)
            fixture.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        self.seen.add(c['id'])
        self.out.write(json.dumps(c, ensure_ascii=False) + '\n')
        self.counts['kept'] += 1
        if self.counts['kept'] % 1000 == 0:
            print(f'{self.source}: {len(self.seen):,} kept', flush=True)
        if self.limit and len(self.seen) >= self.limit:
            raise InterruptedError('Requested record limit reached')

    def run(self) -> dict:
        """Harvest until done or stopped; returns a report (report()): status 'done', 'time' (the time limit),
        'cap' (a metadata cap), 'error' (failures; they are tried again), or 'limit' (a requested record limit)."""
        if self.state.get('complete'):
            self.out.close()
            self.session.close()
            for session in self._sessions:
                session.close()
            return self.report('done')
        before, kept_before = self._position(), self.counts['kept']
        status, reason = 'done', ''
        try:
            globals()['harvest_' + self.source](self)
            self.save(complete=True)
        except (Exception, KeyboardInterrupt) as e:
            status, reason = stop_status(e)
            self.notes.append(f'{type(e).__name__}: {h.text(str(e))}')
            self.save(complete=False)
        finally:
            self.save()
            self.out.close()
            self._settle()
            if self.source in ('socrata', 'ckan', 'csw', 'records'):
                from .portal_sources import commit_progress
                commit_progress(self)
            if self.source == 'cmr':
                try:
                    self.counts['older_versions'] += h.latest_cmr(self.path)
                    self.stored = count_lines(self.path)
                except (OSError, ValueError) as e:
                    self.notes.append(f'CMR version compaction failed: {h.text(str(e))}')
                    self.state['complete'] = False
                    status, reason = 'error', 'version compaction failed'
                self.save()
            self.session.close()
            for session in self._sessions:
                session.close()
        progressed = self.counts['kept'] > kept_before or self._position() != before
        if self.mode == 'sweep':
            sweep = self.state['sweep']
            sweep['runs'] = sweep.get('runs', 0) + 1
            sweep['last_run'] = _now()
            if progressed:
                sweep['progress_at'] = sweep['last_run']
            sweep['stalled'] = 0 if status == 'done' or progressed else sweep.get('stalled', 0) + 1
            sweep['status'] = status
            sweep['cards'] = len(self.seen)
            if status == 'done':
                sweep['finished'] = sweep['last_run']
        else:
            self.state['stalled'] = 0 if status == 'done' or progressed else self.state.get('stalled', 0) + 1
        self.save()
        report = self.report(status, reason)
        print(f'{self.source}: {self.state["stored"]:,} stored; {dict(self.counts)}; {self.notes[-1:]}; {self.state["seconds"]}s; {report}', flush=True)
        return report

    def report(self, status, reason=''):
        """What the nightly record (harvest/last_run.json) and the health line need: no URLs, no record text."""
        r = {'source': self.source, 'mode': self.mode, 'status': status}
        if reason:
            r['note'] = reason
        if self.mode == 'sweep':
            sweep = self.state.get('sweep') or {}
            r.update(kind=sweep.get('kind'), started=str(sweep.get('started', ''))[:10], runs=sweep.get('runs', 0),
                     stalled=sweep.get('stalled', 0), cards=len(self.seen),
                     share=1.0 if status == 'done' else self._share(), position=self._position_text())
        else:
            r['stalled'] = self.state.get('stalled', 0)
        return r


def harvest_stac(job):
    catalogs, _ = job.get('https://stacindex.org/api/catalogs')
    current = json.loads((Path(__file__).parent / 'data' / 'catalog.json').read_text(encoding='utf-8'))
    pc = {c['id'][3:] for c in current['items'] if c['id'].startswith('pc:')}
    done = set(job.state.get('catalogs_done', []))
    slugs = {entry['slug'] for entry in catalogs}
    job.save(units=[len(done & slugs), len(slugs)])
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(_stac_catalog, job, entry, pc): entry['slug']
                   for entry in catalogs if entry['slug'] not in done}
        for future in as_completed(futures):
            slug = futures[future]
            try:
                future.result()
            except (InterruptedError, TimeoutError):
                for waiting in futures:
                    waiting.cancel()
                job.save(catalogs_done=sorted(done))
                raise
            except (ValueError, TypeError, KeyError, AttributeError) as e:
                job.notes.append(f'{slug}: malformed catalog: {h.text(str(e), 150)}')
                job.increment('malformed_catalog')
                job.protect(f'stac:{slug}/')
            done.add(slug)
            job.save(catalogs_done=sorted(done), units=[len(done & slugs), len(slugs)])
            print(f'stac: finished {slug}, {len(job.seen)} total', flush=True)


def _stac_catalog(job, entry, pc):
    slug, root = entry['slug'], entry['url']
    start = time.monotonic()
    queue, visited = [(root, 0)], set()
    ctx = dict(catalog_slug=slug, catalog_title=entry['title'], root=root)
    while queue:
        job.check()
        if time.monotonic() - start > 150:
            job.notes.append(f'{slug}: 150 second catalog traversal limit; remaining nodes {len(queue)}')
            job.protect(f'stac:{slug}/')  # cut short: its cards not reached this time stay
            break
        link, depth = queue.pop(0)
        if link in visited or depth > 10:
            continue
        visited.add(link)
        try:
            d, _ = job.get(link)
        except (requests.RequestException, ValueError) as e:
            job.increment('stac_node_error')
            job.notes.append(f'{slug}: {h.text(str(e), 150)}')
            job.protect(f'stac:{slug}/')
            continue
        collections = d.get('collections', [])
        if d.get('type') == 'Collection':
            collections = [d]
        for c in collections:
            if c.get('id') in pc:
                job.increment('already_planetary_computer')
            else:
                c['links'] = [dict(l, href=urljoin(link, l.get('href', ''))) for l in c.get('links', [])]
                job.emit(c, **ctx, document_url=link)
        if d.get('type') != 'Collection':
            for l in d.get('links', []):
                if l.get('rel') in ('child', 'next', 'data') and l.get('href'):
                    queue.append((urljoin(link, l['href']), depth + (l['rel'] != 'next')))
            if link == root and entry.get('isApi') and not collections and not any(l.get('rel') == 'data' for l in d.get('links', [])):
                queue.append((root.rstrip('/') + '/collections', depth + 1))


def harvest_agol(job):
    _arcgis(job, False)


def harvest_hub(job):
    _arcgis(job, True)


def living_atlas_group(job):
    try:
        portal, _ = job.get('https://www.arcgis.com/sharing/rest/portals/self', {'f': 'json'})
        query = portal.get('livingAtlasGroupQuery')
        if query:
            groups, _ = job.get('https://www.arcgis.com/sharing/rest/community/groups', {'f': 'json', 'q': query, 'num': 100})
            for group in groups.get('results', []):
                gid = group.get('id', '')
                if re.fullmatch('[a-f0-9]{32}', gid):
                    job.state['living_atlas_group'] = gid
                    return gid
    except (requests.RequestException, ValueError):
        pass
    # Verified public LAW Search group, 2026-12-04; use portal discovery when possible.
    gid = '47dd57c9a59d458c86d3d6b978560088'
    job.notes.append('Living Atlas group discovery failed; using verified LAW Search group ' + gid)
    job.state['living_atlas_group'] = gid
    return gid


def _arcgis(job, hub):
    with ThreadPoolExecutor(max_workers=4) as pool:
        _arcgis_pages(job, hub, pool)


def _arcgis_pages(job, hub, pool):
    endpoint = 'https://hub.arcgis.com/api/search/v1/collections/dataset/items' if hub else 'https://www.arcgis.com/sharing/rest/search'
    upper = int(time.time() * 1000)
    bases = [''] if hub else [f'({status}) AND type:"{typ}"' for status in ('contentstatus:public_authoritative', 'group:' + living_atlas_group(job)) for typ in ('Feature Service', 'Map Service', 'Image Service', 'Vector Tile Service')]
    lower = int(job.since * 1000) if getattr(job, 'since', None) else 0
    tasks = job.state.get('tasks', [[b, lower, upper, 1] for b in bases])
    while tasks:
        job.save(tasks=tasks)
        base, lo, hi, offset = tasks[0]
        q = (base + ' AND ' if base else '') + f'modified:[{lo} TO {hi}] AND access:public'
        params = {'filter': f'modified >= {lo} AND modified <= {hi} AND access = \'public\'', 'limit': 100, 'startindex': offset} if hub else {'f': 'json', 'q': q, 'num': 100, 'start': offset, 'sortField': 'modified', 'sortOrder': 'asc'}
        d, _ = job.get(endpoint, params)
        if d.get('error'):
            raise ValueError(str(d['error']))
        total = d.get('numberMatched', 0) if hub else d.get('total', 0)
        if total >= 10000:
            if hi <= lo:
                job.notes.append(f'Unsplittable modified millisecond {lo}: >=10,000 records')
                if hasattr(job, 'protect'):
                    job.protect('')  # records skipped: this sweep cannot tell deleted datasets apart
                tasks.pop(0)
                continue
            mid = (lo + hi) // 2
            tasks[:1] = [[base, lo, mid, 1], [base, mid + 1, hi, 1]]
            job.counts['date_partitions'] += 1
            continue
        records = d.get('features' if hub else 'results', [])
        for record in records:
            job.emit(record)
        if records and offset + len(records) <= total:
            tasks[0][3] += len(records)
            job.save(tasks=tasks)
            if hub:
                # The Records endpoint caps pages at 100. Fetch a bounded batch,
                # then emit and checkpoint in page order so a restart can replay safely.
                starts = list(range(tasks[0][3], total + 1, 100))[:4]
                pages = [(start, pool.submit(job.get, endpoint, dict(params, startindex=start))) for start in starts]
                for start, future in pages:
                    page, _ = future.result()
                    batch = page.get('features', [])
                    if not batch:
                        raise ValueError('Hub returned an empty page before numberMatched')
                    for record in batch:
                        job.emit(record)
                    tasks[0][3] = start + len(batch)
                    if tasks[0][3] > total:
                        tasks.pop(0)
                        job.save(tasks=tasks)
                        break
                    job.save(tasks=tasks)
        else:
            tasks.pop(0)
        job.save(tasks=tasks)


def harvest_cmr(job):
    # Page every version; latest eligible versions are selected on disk afterwards.
    after = job.state.get('after')
    while True:
        job.save(after=after)
        d, headers = job.get('https://cmr.earthdata.nasa.gov/search/collections.umm_json',
                             {'page_size': 500, 'sort_key[]': 'entry_title', 'include_granule_counts': 'true',
                              **({'updated_since': iso(job.since)} if getattr(job, 'since', None) else {})},
                             {'CMR-Search-After': json.dumps(json.loads(after), ensure_ascii=True)} if after else {})
        if d.get('errors'):
            raise ValueError(str(d['errors']))
        records = d.get('items', [])
        for r in records:
            job.emit(r)
        nxt = next((v for k, v in headers.items() if k.lower() == 'cmr-search-after'), None)
        if not records or not nxt or nxt == after:
            break
        after = nxt
        job.save(after=after)


def harvest_hdx(job):
    offset = job.state.get('offset', 0)
    while True:
        job.save(offset=offset)
        d, _ = job.get('https://data.humdata.org/api/3/action/package_search', {'rows': 100, 'start': offset, 'sort': 'id asc',
                       **({'fq': f'metadata_modified:[{iso(job.since)} TO NOW]'} if getattr(job, 'since', None) else {})})
        if not d.get('success'):
            raise ValueError('CKAN package_search failed')
        records = d['result']['results']
        for r in records:
            job.emit(r)
        offset += len(records)
        job.save(offset=offset)
        if not records or offset >= d['result']['count']:
            break


def harvest_gibs(job):
    blob, _ = job.get(h.GIBS_CAPABILITIES, binary=True)
    for record in h.parse_gibs_capabilities(blob):
        job.check()
        job.emit(record)


def archive(job, org, repo, branch):
    blob, _ = job.get(f'https://codeload.github.com/{org}/{repo}/zip/refs/heads/{branch}', cap=100 * 1024 * 1024, binary=True)
    return zipfile.ZipFile(io.BytesIO(blob))


OGM_SAVE_EVERY = 500  # records between saved places inside a repository


def harvest_ogm(job):
    # The org API is one inventory request; repository contents use codeload archives.
    repos, _ = job.get('https://api.github.com/orgs/OpenGeoMetadata/repos', {'per_page': 100})
    done = set(job.state.get('repos_done', []))
    names = {repo['name'] for repo in repos}
    job.save(units=[len(done & names), len(names)])
    for repo in repos:
        name = repo['name']
        if name in done:
            continue
        try:
            with archive(job, 'OpenGeoMetadata', name, repo['default_branch']) as z:
                entries = z.infolist()
                # A run that stopped inside this repository saved how many entries it had read: skip them (their
                # cards are in the part file already), so a large repository is finished over several short runs.
                # Only in the same archive (commit, entry count): after a new commit it is read again from the start.
                mark = dict(name=name, commit=z.comment.decode('utf-8', 'replace')[:64], count=len(entries))
                at = job.state.get('repo_at') or {}
                skip = int(at.get('entry', 0)) if all(at.get(k) == v for k, v in mark.items()) else 0
                expanded, saved = 0, skip
                for i, entry in enumerate(entries):
                    job.check()
                    if not entry.filename.endswith('.json') or entry.file_size > 2 * 1024 * 1024:
                        continue
                    expanded += entry.file_size
                    if expanded > 750 * 1024 * 1024:
                        job.notes.append(f'{name}: expanded JSON exceeds 750 MiB cap')
                        job.protect(f'ogm:{name}/')
                        break
                    if i < skip:
                        continue
                    try:
                        record = json.loads(z.read(entry))
                        if isinstance(record, dict) and ('dct_title_s' in record or 'dc_title_s' in record):
                            job.emit(record, repo=name)
                    except (ValueError, UnicodeError):
                        job.counts['invalid_json'] += 1
                    if i + 1 - saved >= OGM_SAVE_EVERY:
                        saved = i + 1
                        job.save(repo_at={**mark, 'entry': saved})
        except (requests.RequestException, ValueError, zipfile.BadZipFile) as e:
            job.counts['repository_skipped'] += 1
            job.notes.append(f'{name}: {h.text(str(e), 200)}')
            job.protect(f'ogm:{name}/')  # not read this time: its cards stay until a sweep reads it
        done.add(name)
        job.save(repos_done=sorted(done), repo_at=None, units=[len(done & names), len(names)])
        print(f'ogm: finished {name}, {len(job.seen)} total', flush=True)


def harvest_aws(job):
    import yaml
    with archive(job, 'awslabs', 'open-data-registry', 'main') as z:
        for entry in z.infolist():
            if '/datasets/' in entry.filename and entry.filename.endswith(('.yaml', '.yml')) and entry.file_size < 2 * 1024 * 1024:
                r = yaml.safe_load(z.read(entry))
                if isinstance(r, dict):
                    r['_slug'] = Path(entry.filename).stem
                    job.emit(r, slug=r['_slug'])


def harvest_srccoop(job):
    # Only use a real public JSON listing, never guess a repository inventory by crawling pages.
    for route in ('https://source.coop/api/v1/repositories', 'https://source.coop/api/repositories'):
        try:
            d, _ = job.get(route)
            if isinstance(d, (dict, list)):
                job.notes.append(f'{route}: JSON returned but no documented listing/pagination contract; skipped')
        except (requests.RequestException, ValueError):
            continue
    job.notes.append('Source Cooperative skipped: no usable public listing API found')


def harvest_discovery(job):
    from .portal_discovery import discover
    discover(job)


def harvest_socrata(job):
    from .portal_sources import harvest_portals
    harvest_portals(job)


harvest_ckan = harvest_csw = harvest_records = harvest_socrata
