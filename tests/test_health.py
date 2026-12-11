"""Daily usage tally, the nightly update's outcome and the one-line health check (no network)."""
import datetime as dt
import json

import pytest

from yfinder import agent, config, health, usage

NOW = dt.datetime(2026, 12, 11, 18, 30, tzinfo=dt.timezone.utc)


@pytest.fixture
def tally(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, 'DIR', tmp_path / 'usage')
    return tmp_path / 'usage'


def test_tally_counts_and_costs_without_text(tally):
    usage.add('chat', 0.05)
    usage.add('chat', '0.07')
    usage.add('studies', None)
    d = usage.day()
    assert d == {'chat': 2, 'chat_usd': 0.12, 'studies': 1, 'studies_usd': 0.0}
    assert usage.total_usd(d) == 0.12
    assert list(tally.iterdir())[0].name == dt.date.today().isoformat() + '.json'


def test_tally_never_raises(tmp_path, monkeypatch):
    blocker = tmp_path / 'file'
    blocker.write_text('x')
    monkeypatch.setattr(usage, 'DIR', blocker / 'usage')  # cannot be created
    usage.add('chat', 0.1)
    assert usage.day() == {}


def test_a_finished_chat_turn_is_tallied(tally, monkeypatch):
    from yfinder.app import create_app

    def turn(s, text, model=None, web=True, **kw):
        yield {'type': 'done', 'cost_usd': 0.06}
    monkeypatch.setattr(agent, 'run_turn', turn)
    client = create_app().test_client()
    assert client.post('/api/chat', json={'message': 'Trees and heat'}).get_data(as_text=True)
    assert usage.day()['chat'] == 1 and usage.day()['chat_usd'] == 0.06


def test_daily_caps_are_modest():
    assert (config.DAILY_CAP, config.REFINE_DAILY_CAP, config.STUDIES_DAILY_CAP) == (200, 400, 50)


def test_a_time_limit_is_a_warning_and_real_errors_fail():
    assert health.harvest_outcome([], [], 1000, 990)['status'] == 'ok'
    assert health.harvest_outcome(['ogm', 'csw'], [], 1000, 990)['status'] == 'warning'
    assert health.harvest_outcome([], ['embedding failed: no key'], 1000, 990)['status'] == 'error'
    dropped = health.harvest_outcome([], [], 800, 1000)
    assert dropped['status'] == 'error' and 'fell from 1,000 to 800' in dropped['errors'][0]
    assert health.harvest_outcome([], [], 500, None)['status'] == 'ok'  # the first night has nothing to compare


def test_last_run_round_trip(tmp_path):
    health.write_last_run(tmp_path, health.harvest_outcome(['csw'], [], 42, None), now=NOW)
    d = health.read_last_run(tmp_path)
    assert d['status'] == 'warning' and d['cards'] == 42 and d['finished'].startswith('2026-12-11T18:30')
    assert health.read_last_run(tmp_path / 'missing') == {}


def facts(**over):
    f = {'service_active': True, 'service_since': NOW - dt.timedelta(days=2, hours=3), 'crash_restarts': 0,
         'mem_avail_mb': 6400, 'swap_used_mb': 0, 'swap_total_mb': 4096, 'disk_free_gb': 117,
         'last_run': {'status': 'ok', 'cards': 1439836, 'incomplete': [], 'errors': [],
                      'finished': (NOW - dt.timedelta(hours=14)).isoformat()},
         'errors_24h': 1, 'usage_today': {'chat': 3, 'chat_usd': 0.21}, 'usage_yesterday': {'chat': 9, 'chat_usd': 0.95},
         'caps': {'chat': 200, 'refine': 400, 'studies': 50}, 'shares': 1, 'votes': 0,
         'last_backup': (NOW - dt.timedelta(days=3)).isoformat() + ' harvest-2026-12-08'}
    f.update(over)
    return f


def test_summary_ok_line_has_the_essentials():
    level, line = health.summary(facts(), now=NOW)
    assert level == 'OK'
    for part in ('up 2d 3h', 'memory 6.2 GB free, swap 0.0/4.0 GB', 'disk 117 GB free', '1,439,836 cards',
                 'errors 24h 1', 'today 3/200 questions', '$0.21 (yesterday $0.95)', 'backup 3d 0h ago', '1 shared links, 0 votes'):
        assert part in line, part


@pytest.mark.parametrize('over, level, reason', [
    ({'service_active': False}, 'FAIL', 'web service is down'),
    ({'last_run': {}}, 'FAIL', 'no record of a nightly update'),
    ({'last_run': {'status': 'ok', 'cards': 1, 'finished': (NOW - dt.timedelta(hours=40)).isoformat()}}, 'FAIL', 'no nightly update for'),
    ({'last_run': {'status': 'error', 'errors': ['embedding failed'], 'finished': NOW.isoformat()}}, 'FAIL', 'embedding failed'),
    ({'unit_failed': 'the nightly update (exit-code, exit 1)'}, 'FAIL', 'nightly update (exit-code'),
    ({'usage_today': {'chat': 150, 'chat_usd': 12.5}}, 'WARN', 'model spending today is $12.50'),
    ({'usage_today': {'chat': 185}}, 'WARN', 'near the daily cap'),
    ({'disk_free_gb': 4}, 'WARN', 'disk is nearly full'),
    ({'mem_avail_mb': 300}, 'WARN', 'memory is low'),
    ({'crash_restarts': 7}, 'WARN', 'restarted 7 times'),
    ({'last_backup': ''}, 'WARN', 'no off-server backup recorded'),
    ({'last_backup': 'garbage'}, 'WARN', 'no off-server backup recorded'),
    ({'last_backup': (NOW - dt.timedelta(days=12)).isoformat() + ' harvest-2026-11-29'}, 'WARN', 'backup is 12 days old'),
    ({'last_run': {'status': 'warning', 'cards': 5, 'incomplete': ['ogm'], 'finished': NOW.isoformat()}}, 'OK', 'ogm resume next night'),
])
def test_summary_levels(over, level, reason):
    got, line = health.summary(facts(**over), now=NOW)
    assert got == level and reason in line


def test_missing_facts_show_as_unknown_not_failure():
    level, line = health.summary({'last_run': facts()['last_run']}, now=NOW)
    assert level == 'OK' and 'errors 24h ?' in line


def test_health_units_are_wired():
    root = config.ROOT / 'deploy'
    harvest = (root / 'yfinder-harvest.service').read_text(encoding='utf-8')
    assert 'ExecStopPost=+/opt/yfinder/venv/bin/python scripts/health.py --log --notify' in harvest
    assert 'scripts/health.py --log --notify' in (root / 'yfinder-health.service').read_text(encoding='utf-8')
    assert 'yfinder-health.timer' in (root / 'deploy.sh').read_text(encoding='utf-8')
    pack = (config.ROOT / 'scripts' / 'backup_pack.sh').read_text(encoding='utf-8')
    assert '/var/lib/yfinder/last_backup' in pack and 'backup_pack.sh' in (config.ROOT / 'scripts' / 'backup_harvest.ps1').read_text(encoding='utf-8')
    assert json.loads(json.dumps(health.harvest_outcome([], [], 1, 1)))  # plain JSON
