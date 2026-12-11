# Running Y-finder on a small server

Y-finder shares one small VPS (8 GB memory, no GPU) with another app. These notes cover what keeps it running
without daily attention: the health line, alerts, swap, daily caps, and the weekly off-server backup with its
restore steps.

## The health line

`scripts/health.py` prints one line: OK, WARN or FAIL, the reasons, then the facts.

```
Y-finder 2026-12-11 18:40 OK | up 2d 3h, 0 crash restarts | memory 6.2 GB free, swap 0.0/4.0 GB | disk 117 GB free |
update Dec 11 04:31 ok, 1,439,836 cards | errors 24h 1 | today 3/200 questions, 0/400 refine, 0/50 studies, $0.21
(yesterday $0.95) | backup 3d 0h ago | 1 shared links, 0 votes
```

Run it by hand on the server:

```bash
cd /opt/yfinder && venv/bin/python scripts/health.py      # prints the line
tail -n 20 /var/lib/yfinder/health.log                     # the line every 6 hours and after each nightly update
```

| Level | When |
|---|---|
| FAIL | the web service is down; a service failed; no nightly update finished in 36 hours; the nightly update hit a real error (the embedding step failed, or the cards served fell below 90% of the night before) |
| WARN | under 700 MB of memory free; over 2 GB of swap in use; under 10 GB of disk free; over 20 errors in a day; estimated model spending over $10 in a day; questions at 90% of the daily cap; over 3 crash restarts; the last off-server backup is older than 10 days or missing |
| OK | everything else. A source that stops at its time limit is not a problem: it resumes the next night and shows as "(source resume next night)" |

`yfinder-health.timer` runs the check every 6 hours (00:40, 06:40, 12:40, 18:40 server time) and the nightly update
runs it when it ends (`ExecStopPost` in `deploy/yfinder-harvest.service`). Both append to `health.log`.

## Alerts on a phone

When the level is WARN or FAIL, the check sends the line to [ntfy](https://ntfy.sh), a free push service. Only the
health line is sent: no questions, no names, no keys. The topic name lives in `/etc/yfinder.env` as
`YFINDER_NTFY_TOPIC`; it is a long random name and is not in this repository. To receive alerts, install the ntfy app
(Android or iOS) and subscribe to that topic, or open `https://ntfy.sh/<topic>` in a browser.

```bash
cd /opt/yfinder && set -a && . /etc/yfinder.env && set +a && venv/bin/python scripts/health.py --test-notify
```

Without the topic the check still runs and logs; it just sends nothing.

## Memory and swap

The server has a 4 GB swap file (`/swapfile`, listed in `/etc/fstab`, `vm.swappiness=10` in
`/etc/sysctl.d/90-swappiness.conf`). It is a cushion for the nightly index rebuild and for both apps peaking at once; in
normal use it stays empty. Y-finder reads the 1.4 GB embedding matrix with memory mapping, so it does not hold a
second copy in memory.

## Daily caps and spending

| Cap | Default | Setting in `/etc/yfinder.env` |
|---|---|---|
| Questions (chat turns) | 200 a day | `YFINDER_DAILY_CAP` |
| Question refinement | 400 a day | `YFINDER_REFINE_DAILY_CAP` |
| Similar studies | 50 a day | `YFINDER_STUDIES_DAILY_CAP` |

A day at every cap would cost about $30 in model calls (questions about 7 cents each, refinement about 4 cents,
similar studies about 2 cents); a typical day costs well under $1. Counts and
estimated costs are kept in `/var/lib/yfinder/usage/YYYY-MM-DD.json` (counts and dollars only, no text), so a
restart does not reset the caps. The firm limit is the monthly budget on the OpenAI account (Settings, Limits): set
it there, with an email alert at half of it.

## Weekly off-server backup

The harvested catalog cards (`/var/lib/yfinder/harvest`, about 1.4 GB, 280 MB packed) took weeks of polite crawling
to collect, so they are copied off the server every week, together with the small `shares` and `feedback` folders.
The search index and the embeddings are left out: they are rebuilt from the cards in about an hour for about $3.

- `scripts/backup_harvest.ps1` runs on Huan's PC as the Windows task "Y-finder harvest backup" (Sundays 12:00; if the
  PC was off it runs at the next start, with three retries an hour apart).
- It asks the server to pack the folders at low priority (`scripts/backup_pack.sh`; it waits if the nightly update is
  running), copies the archive over ssh, checks its SHA-256, and uploads it as a release of the private repository
  `gladcolor/yfinder-data`. The newest four releases are kept.
- It then records the upload in `/var/lib/yfinder/last_backup`, which the health line reports.
- Log on the PC: `%LOCALAPPDATA%\yfinder-backup\backup.log`. Run it by hand with
  `powershell -File scripts\backup_harvest.ps1`.

## Restoring the catalog

On a new or wiped server, after `bash deploy/deploy.sh --setup` and restoring `/etc/yfinder.env`:

```bash
# on the PC: download the newest backup
gh release download --repo gladcolor/yfinder-data --pattern '*.tar.gz' --dir restore
scp restore/yfinder-harvest-*.tar.gz root@<server>:/var/tmp/

# on the server
systemctl stop yfinder-harvest.timer
tar -C /var/lib/yfinder -xzf /var/tmp/yfinder-harvest-*.tar.gz
chown -R yfinder:yfinder /var/lib/yfinder
cd /opt/yfinder
sudo -u yfinder env $(grep -v '^#' /etc/yfinder.env | xargs) YFINDER_RUNTIME_DIR=/var/lib/yfinder \
  venv/bin/python scripts/harvest.py --build-index      # keyword index, a few minutes
sudo -u yfinder env $(grep -v '^#' /etc/yfinder.env | xargs) YFINDER_RUNTIME_DIR=/var/lib/yfinder \
  venv/bin/python scripts/harvest.py --embed            # embeddings for every card, about an hour and $3
systemctl restart yfinder && systemctl start yfinder-harvest.timer
venv/bin/python scripts/health.py
```

The site answers questions as soon as the keyword index exists; semantic matching joins once the embeddings finish.
The nightly update then continues from the restored cards.
