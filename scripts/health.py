"""Y-finder's health in one line (run on the server; see docs/operations.md).

    python scripts/health.py                  # print OK, WARN or FAIL and one line
    python scripts/health.py --log --notify   # also append the line to RUNTIME_DIR/health.log and, unless OK,
                                              # send it to the phone (yfinder-health.timer every 6 hours, and
                                              # after every nightly update)
    python scripts/health.py --test-notify    # send a test alert

Alerts go to https://ntfy.sh/<YFINDER_NTFY_TOPIC> (a long random topic kept in /etc/yfinder.env); without a topic
nothing is sent. An alert holds only the status line: no questions, addresses or keys.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from yfinder import config, health, usage  # noqa: E402

LOG_LINES = 400


def _run(*cmd) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _meminfo() -> dict:
    try:
        rows = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines() if ':' in line)
        kb = lambda k: int(rows[k].split()[0])  # noqa: E731
        return {'mem_avail_mb': kb('MemAvailable') // 1024, 'swap_total_mb': kb('SwapTotal') // 1024,
                'swap_used_mb': (kb('SwapTotal') - kb('SwapFree')) // 1024}
    except (OSError, KeyError, ValueError):
        return {}


def facts() -> dict:
    f = {}
    out = _run('systemctl', 'show', 'yfinder', '-p', 'ActiveState', '-p', 'ActiveEnterTimestamp', '-p', 'NRestarts')
    if out:
        kv = dict(line.split('=', 1) for line in out.splitlines() if '=' in line)
        f['service_active'] = kv.get('ActiveState') == 'active'
        f['crash_restarts'] = int(kv.get('NRestarts') or 0)
        try:  # e.g. "Wed 2026-12-09 06:19:53 CET"
            f['service_since'] = dt.datetime.strptime(' '.join(kv['ActiveEnterTimestamp'].split()[1:3]), '%Y-%m-%d %H:%M:%S').astimezone()
        except (KeyError, ValueError):
            pass
    f.update(_meminfo())
    try:
        f['disk_free_gb'] = shutil.disk_usage(config.RUNTIME_DIR).free / 1e9
    except OSError:
        pass
    f['last_run'] = health.read_last_run(config.RUNTIME_DIR / 'harvest')
    log = _run('journalctl', '-u', 'yfinder', '--since', '-24h', '--no-pager', '-o', 'cat')
    f['errors_24h'] = log.count('Traceback (most recent call last)') if log is not None else None
    f['usage_today'] = usage.day()
    f['usage_yesterday'] = usage.day((dt.date.today() - dt.timedelta(days=1)).isoformat())
    f['caps'] = {'chat': config.DAILY_CAP, 'refine': config.REFINE_DAILY_CAP, 'studies': config.STUDIES_DAILY_CAP}
    marker = config.RUNTIME_DIR / 'last_backup'  # written by scripts/backup_pack.sh after each weekly upload
    try:
        f['last_backup'] = marker.read_text(encoding='utf-8').strip()
    except OSError:
        f['last_backup'] = ''
    shares = config.RUNTIME_DIR / 'shares'
    f['shares'] = len(list(shares.glob('*.json.gz'))) if shares.exists() else 0
    votes = config.RUNTIME_DIR / 'feedback' / 'feedback.jsonl'
    f['votes'] = sum(1 for _ in votes.open(encoding='utf-8')) if votes.exists() else 0
    return f


def notify(text: str, urgent: bool = False) -> bool:
    topic = os.environ.get('YFINDER_NTFY_TOPIC', '').strip()
    if not topic:
        print('No YFINDER_NTFY_TOPIC: alert not sent.', file=sys.stderr)
        return False
    import requests
    try:
        r = requests.post('https://ntfy.sh/' + topic, data=text.encode('utf-8'), timeout=20,
                          headers={'Title': 'Y-finder', 'Priority': 'high' if urgent else 'default',
                                   'Tags': 'warning', 'User-Agent': config.USER_AGENT})
        return r.ok
    except requests.RequestException as e:
        print('Alert not sent: ' + str(e)[:200], file=sys.stderr)
        return False


def _append_log(line: str) -> None:
    p = config.RUNTIME_DIR / 'health.log'
    lines = (p.read_text(encoding='utf-8').splitlines() if p.exists() else [])[-(LOG_LINES - 1):] + [line]
    p.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    try:  # written by root after the nightly update; keep it owned like the rest of the runtime folder
        st = config.RUNTIME_DIR.stat()
        os.chown(p, st.st_uid, st.st_gid)
    except (AttributeError, OSError):
        pass


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--log', action='store_true')
    p.add_argument('--notify', action='store_true')
    p.add_argument('--test-notify', action='store_true')
    a = p.parse_args()
    if a.test_notify:
        return 0 if notify('Test alert: Y-finder alerts reach this phone.') else 1
    f = facts()
    # ExecStopPost of the nightly service: systemd says how the run ended
    result = os.environ.get('SERVICE_RESULT')
    if result and result != 'success':
        f['unit_failed'] = f"the nightly update ({result}, exit {os.environ.get('EXIT_STATUS', '?')})"
    level, line = health.summary(f)
    print(line)
    if a.log:
        _append_log(line)
    if a.notify and level != 'OK':
        notify(line, urgent=level == 'FAIL')
    return 0


if __name__ == '__main__':
    sys.exit(main())
