"""Refreshes that take more than one run: continuing where they stopped, settling safely, reporting honestly."""
import datetime as dt
import importlib.util
import io
import json
from pathlib import Path
import zipfile

import pytest

from yfinder import harvest_sources as hs, health


def card(cid, title='Card'):
    return dict(id=cid, kind='dataset', title=title, provider='P', description='', source='Test', keywords=[],
                url='https://example.com/' + cid.replace(':', '/'), access_class='open', services=[])


def write(path, ids, title='Old'):
    path.write_text(''.join(json.dumps(card(i, title)) + '\n' for i in ids), encoding='utf-8')


def ids(path):
    return [json.loads(line)['id'] for line in path.read_text(encoding='utf-8').splitlines()]


def plain(monkeypatch):
    """Records are already cards."""
    monkeypatch.setattr(hs.h, 'normalize', lambda source, record, **kw: dict(record))


# ------------------------------------------------------------------------------------------------ OpenGeoMetadata
REPOS = {'A': ['a1', 'a2', 'a3'], 'B': ['b1', 'b2', 'b3'], 'C': ['c1']}


@pytest.fixture
def ogm(tmp_path, monkeypatch):
    """A fake OpenGeoMetadata: three repositories; records the archives opened and the records read."""
    seen = {'archives': [], 'records': [], 'stop_at': None}

    def get(self, url, params=None, **kw):
        return [{'name': n, 'default_branch': 'main'} for n in REPOS], {}

    def archive(job, org, repo, branch):
        seen['archives'].append(repo)
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, 'w') as z:
            for rid in REPOS[repo]:
                z.writestr(f'{repo}/{rid}.json', json.dumps({'id': rid, 'dct_title_s': 'New ' + rid}))
        return zipfile.ZipFile(io.BytesIO(blob.getvalue()))

    def normalize(source, record, **kw):
        if record['id'] == seen['stop_at']:
            raise TimeoutError('Source stopped at configured time limit')
        seen['records'].append(record['id'])
        return card(f"ogm:{kw['repo']}/{record['id']}", record['dct_title_s'])
    monkeypatch.setattr(hs.Harvester, 'get', get)
    monkeypatch.setattr(hs, 'archive', archive)
    monkeypatch.setattr(hs.h, 'normalize', normalize)
    monkeypatch.setattr(hs, 'OGM_SAVE_EVERY', 1)
    return seen


def test_a_stopped_library_refresh_continues_where_it_stopped(tmp_path, ogm):
    """The server's OpenGeoMetadata refresh restarted at the first repository every week; it must continue."""
    main = tmp_path / 'ogm.jsonl'
    write(main, ['ogm:A/a1', 'ogm:A/a2', 'ogm:A/a3', 'ogm:B/b1', 'ogm:B/b2', 'ogm:B/b3', 'ogm:C/c1', 'ogm:C/gone'])
    ogm['stop_at'] = 'b3'
    first = hs.Harvester('ogm', tmp_path).run()
    state = json.loads((tmp_path / 'ogm.state.json').read_text(encoding='utf-8'))
    assert first['status'] == 'time' and first['kind'] in ('weekly', 'monthly') and first['cards'] == 5
    assert state['repos_done'] == ['A'] and (state['repo_at']['name'], state['repo_at']['entry']) == ('B', 2)
    assert first['position'] == '1 of 3 repositories' and state['sweep']['runs'] == 1
    assert sorted(ids(main)) == sorted(['ogm:A/a1', 'ogm:A/a2', 'ogm:A/a3', 'ogm:B/b1', 'ogm:B/b2', 'ogm:B/b3',
                                        'ogm:C/c1', 'ogm:C/gone'])  # nothing lost while it is unfinished
    assert {json.loads(l)['id']: json.loads(l)['title'] for l in main.read_text(encoding='utf-8').splitlines()}['ogm:A/a1'] == 'New a1'

    ogm.update(stop_at=None, archives=[], records=[])
    second = hs.Harvester('ogm', tmp_path).run()
    assert ogm['archives'] == ['B', 'C'] and ogm['records'] == ['b3', 'c1']  # neither A nor b1, b2 again
    assert second['status'] == 'done' and second['runs'] == 2 and second['share'] == 1.0
    assert sorted(ids(main)) == ['ogm:A/a1', 'ogm:A/a2', 'ogm:A/a3', 'ogm:B/b1', 'ogm:B/b2', 'ogm:B/b3', 'ogm:C/c1']
    assert not (tmp_path / 'ogm.jsonl.part').exists()  # finished: the deleted record dropped out

    ogm.update(archives=[], records=[])
    hs.Harvester('ogm', tmp_path).run()  # the next refresh starts again from the first repository
    assert ogm['archives'] == ['A', 'B', 'C']


def test_a_repository_that_changed_meanwhile_is_read_again_from_its_start(tmp_path, ogm, monkeypatch):
    """Skipping the entries read before is safe only in the same archive: a new commit can reorder them."""
    write(tmp_path / 'ogm.jsonl', ['ogm:B/b1'])
    ogm['stop_at'] = 'b3'
    hs.Harvester('ogm', tmp_path).run()
    monkeypatch.setitem(REPOS, 'B', ['b0', 'b1', 'b2', 'b3'])
    ogm.update(stop_at=None, records=[])
    assert hs.Harvester('ogm', tmp_path).run()['status'] == 'done'
    assert ogm['records'] == ['b0', 'b1', 'b2', 'b3', 'c1'] and 'ogm:B/b0' in ids(tmp_path / 'ogm.jsonl')


def test_a_state_left_by_the_older_code_is_continued_without_losing_cards(tmp_path, ogm):
    """First deploy: ogm.state.json says complete false with repos_done, and there is no part file."""
    main = tmp_path / 'ogm.jsonl'
    write(main, ['ogm:A/a1', 'ogm:A/a2', 'ogm:A/a3', 'ogm:B/b1', 'ogm:C/gone'])
    (tmp_path / 'ogm.state.json').write_text(json.dumps(
        {'complete': False, 'repos_done': ['A'], 'counts': {'seen': 3, 'kept': 3}, 'notes': [], 'seconds': 7200.0}),
        encoding='utf-8')
    report = hs.Harvester('ogm', tmp_path).run()
    assert ogm['archives'] == ['B', 'C'] and report['status'] == 'done'
    # The cards of A were found by the older runs and are only in ogm.jsonl: they stay, and so does every card
    # this adopted refresh did not see (it cannot tell them from deleted ones); the next full refresh settles them.
    assert sorted(ids(main)) == ['ogm:A/a1', 'ogm:A/a2', 'ogm:A/a3', 'ogm:B/b1', 'ogm:B/b2', 'ogm:B/b3', 'ogm:C/c1',
                                 'ogm:C/gone']
    # A source that also takes updates since a date may have left such a state from one of them: start afresh.
    (tmp_path / 'hub.state.json').write_text(json.dumps({'complete': False, 'after': 'cursor'}), encoding='utf-8')
    job = hs.Harvester('hub', tmp_path)
    job.out.close()
    assert job.mode == 'sweep' and 'after' not in job.state and job.state['sweep']['runs'] == 0


def test_a_killed_run_is_merged_once_and_its_torn_line_dropped(tmp_path, monkeypatch):
    plain(monkeypatch)
    main = tmp_path / 'stac.jsonl'
    write(main, ['stac:1', 'stac:old'])
    emits = {'now': ['stac:1', 'stac:2']}

    def harvest(job):
        for cid in emits['now']:
            job.emit(card(cid, 'New'))
        if emits.get('stop'):
            raise TimeoutError('Source stopped at configured time limit')
    monkeypatch.setattr(hs, 'harvest_stac', harvest)
    emits['stop'] = True
    hs.Harvester('stac', tmp_path).run()
    with (tmp_path / 'stac.jsonl.part').open('a', encoding='utf-8') as f:  # a run killed mid-write
        f.write(json.dumps(card('stac:3', 'New')) + '\n{"id": "stac:4", "ti')
    emits.update(now=['stac:5'], stop=False)
    report = hs.Harvester('stac', tmp_path).run()
    assert report['status'] == 'done' and sorted(ids(main)) == ['stac:1', 'stac:2', 'stac:3', 'stac:5']


def test_a_finished_refresh_keeps_recent_updates_and_parts_that_failed(tmp_path, monkeypatch):
    """Deleted datasets drop out when a refresh ends, but not the cards an update since a date added meanwhile
    (the refresh had passed them) nor those of a part of the source that failed this time."""
    plain(monkeypatch)
    main = tmp_path / 'hdx.jsonl'
    write(main, ['hdx:0', 'hdx:1', 'hdx:2', 'hdx:3'])
    plan = {}

    def harvest(job):
        for cid in plan['emit']:
            job.emit(card(cid, 'New'))
        for prefix in plan.get('protect', ()):
            job.protect(prefix)
        if plan.get('stop'):
            raise TimeoutError('Source stopped at configured time limit')
    monkeypatch.setattr(hs, 'harvest_hdx', harvest)
    plan.update(emit=['hdx:0'], stop=True)
    assert hs.Harvester('hdx', tmp_path).run()['status'] == 'time'
    plan.update(emit=['hdx:new'], stop=False)
    recent = hs.Harvester('hdx', tmp_path, since=1_800_000_000).run()
    assert recent['mode'] == 'recent' and recent['status'] == 'done' and 'hdx:new' in ids(main)
    assert json.loads((tmp_path / 'hdx.state.json').read_text(encoding='utf-8'))['sweep']['runs'] == 1  # untouched
    plan.update(emit=['hdx:1'], protect=['hdx:3'])
    assert hs.Harvester('hdx', tmp_path).run()['status'] == 'done'
    assert sorted(ids(main)) == ['hdx:0', 'hdx:1', 'hdx:3', 'hdx:new']  # hdx:2 is gone at the source


def test_a_refresh_that_never_moves_is_reported_stalled(tmp_path, monkeypatch):
    plain(monkeypatch)
    write(tmp_path / 'stac.jsonl', ['stac:1'])

    def stuck(job):
        raise TimeoutError('Source stopped at configured time limit')
    monkeypatch.setattr(hs, 'harvest_stac', stuck)
    reports = [hs.Harvester('stac', tmp_path).run() for _ in range(3)]
    assert [r['stalled'] for r in reports] == [1, 2, 3] and ids(tmp_path / 'stac.jsonl') == ['stac:1']
    run = health.harvest_outcome(reports[-1:], [], 100, 100)
    run['finished'] = dt.datetime.now().astimezone().isoformat()
    level, line = health.summary({'last_run': run})
    assert level == 'WARN' and 'stac stalled 3 runs' in line


# ------------------------------------------------------------------------------------------------ portals
def portals(tmp_path, n):
    from yfinder import portal_discovery as pd
    rows = [pd.portal('ckan', f'https://data{i}.example.org') for i in range(n)]
    for p in rows:
        p['status'] = 'approved'
    pd.atomic_json(tmp_path / 'portals.json', dict(portals={p['id']: p for p in rows}))
    return rows


def test_portal_runs_tell_the_time_limit_a_metadata_cap_and_failures_apart(tmp_path, monkeypatch):
    from yfinder import portal_sources as ps
    plain(monkeypatch)
    dead, live = portals(tmp_path, 2)
    calls = {'stop': False}

    def page(job, p, cursor=0, size=100):
        if calls['stop']:
            raise TimeoutError('Source stopped at configured time limit')
        if p['id'] == dead['id']:
            raise ValueError('HTTP 500')
        return [card(f'ckan:{cursor}')], cursor + 1
    monkeypatch.setattr(ps, 'page', page)
    monkeypatch.setattr(ps, 'PER_PORTAL', 1)
    first = hs.Harvester('ckan', tmp_path, seconds=10).run()
    assert first['status'] == 'error' and first['note'] == '1 portal failed, 1 stopped at the metadata cap'
    hs.Harvester('ckan', tmp_path, seconds=10).run()
    third = hs.Harvester('ckan', tmp_path, seconds=10).run()  # the dead portal is left out after three failures
    assert third['status'] == 'cap' and third['note'] == '1 portal stopped at the metadata cap'
    progress = json.loads((tmp_path / 'ckan.progress.json').read_text(encoding='utf-8'))['portals']
    assert progress[dead['id']]['skipped'] and progress[live['id']]['cursor'] == 3
    calls['stop'] = True
    assert hs.Harvester('ckan', tmp_path, seconds=10).run()['status'] == 'time'
    assert sorted(ids(tmp_path / 'ckan.jsonl')) == ['ckan:0', 'ckan:1', 'ckan:2']


def test_health_line_says_how_far_each_unfinished_refresh_got():
    run = health.harvest_outcome([
        {'source': 'ogm', 'mode': 'sweep', 'status': 'time', 'kind': 'weekly', 'share': 0.61, 'stalled': 0},
        {'source': 'csw', 'mode': 'sweep', 'status': 'error', 'note': '2 portals failed', 'kind': 'weekly',
         'share': 0.4, 'stalled': 1},
        {'source': 'aws', 'mode': 'sweep', 'status': 'done', 'kind': 'nightly', 'share': 1.0, 'stalled': 0},
        {'source': 'gibs', 'mode': 'sweep', 'status': 'limit', 'stalled': 0}], [], 1000, 1000)
    assert run['status'] == 'warning' and run['incomplete'] == ['ogm', 'csw']
    run['finished'] = dt.datetime.now().astimezone().isoformat()
    level, line = health.summary({'last_run': run})
    assert level == 'OK'
    assert '(ogm 61% of a weekly refresh, continues tonight; csw 40% of a weekly refresh, 2 portals failed, continues tonight)' in line


# ------------------------------------------------------------------------------------------------ the nightly plan
def cli():
    spec = importlib.util.spec_from_file_location('harvest_cli', Path(__file__).resolve().parent.parent / 'scripts' / 'harvest.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_unfinished_refreshes_continue_on_the_other_nights_with_a_small_budget(tmp_path):
    c = cli()

    def state(source, **kw):
        (tmp_path / (source + '.state.json')).write_text(json.dumps(kw), encoding='utf-8')
    state('ogm', complete=False, sweep={'last_run': '2027-01-04T04:00:00'})
    state('csw', complete=False, sweep={'last_run': '2027-01-03T05:00:00'})
    state('aws', complete=False, sweep={'last_run': '2027-01-05T04:00:00'})  # every night anyway
    state('stac', complete=True, sweep={'last_run': '2027-01-03T03:00:00'})
    state('hub', complete=False, after='cursor')  # an older since-date state: not a refresh under way
    wednesday = c.daily_plan(dt.date(2027, 1, 6), tmp_path)
    assert wednesday[-1] == (('csw', 'ogm'), None, c.CONTINUE_EACH)  # the one continued longest ago first
    assert c.CONTINUE_EACH <= 1800 and not any('stac' in g for g, *_ in wednesday)
    sunday = c.daily_plan(dt.date(2027, 1, 3), tmp_path)
    assert sunday[-2:] == [(c.WEEKLY, None, 7200), (c.PORTALS, None, 3600)]  # nothing added to the longest night
    state('hub', complete=False, sweep={'last_run': '2027-01-01T13:00:00'})  # the monthly refresh, unfinished
    saturday = dt.date(2027, 1, 2)
    assert (c.next_run('ogm', saturday, tmp_path), c.next_run('hub', saturday, tmp_path)) == ('tonight', 'Monday')
    report = {'source': 'hub', 'mode': 'sweep', 'status': 'time', 'kind': 'monthly', 'share': 0.3, 'next': 'Monday'}
    assert health.describe(report) == 'hub 30% of a monthly refresh, continues Monday'
    for source in hs.SWEEPS:
        state(source, complete=False, sweep={})
    crowded = c.daily_plan(dt.date(2027, 1, 6), tmp_path)[-1]
    assert len(crowded[0]) == len(hs.SWEEPS) - 1 and crowded[2] * len(crowded[0]) <= c.CONTINUE_TOTAL
    assert c.daily_plan(dt.date(2027, 2, 1), tmp_path) == [(c.ALL, None, 36000)]


def test_failed_embedding_batches_are_an_error_for_the_night():
    c = cli()
    assert c.embedding_errors({'failed_batches': 0, 'without_vectors': 0}) == []
    assert '2 batches failed, 1,024 cards without vectors' in c.embedding_errors({'failed_batches': 2, 'without_vectors': 1024})[0]
    run = health.harvest_outcome([], c.embedding_errors({'failed_batches': 1, 'without_vectors': 5}), 10, 10)
    assert run['status'] == 'error'
