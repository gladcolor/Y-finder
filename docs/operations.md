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
| FAIL | the web service is down; a service failed; no nightly update finished in 36 hours; the nightly update hit a real error (the embedding step failed, some embedding batches failed and left cards without vectors, or the cards served fell below 90% of the night before) |
| WARN | under 700 MB of memory free; over 2 GB of swap in use; under 10 GB of disk free; over 20 errors in a day; estimated model spending over $10 in a day; questions at 90% of the daily cap; over 3 crash restarts; the last off-server backup is older than 10 days or missing; a source made no progress for 3 runs in a row ("csw stalled 3 runs") |
| OK | everything else. A refresh that has not finished yet is not a problem: it continues on the next nights (see below) and the line says how far it got and when it continues, for example "(ogm 61% of a weekly refresh, continues tonight)" or "(hub 30% of a monthly refresh, continues Monday)" |

A refresh that stopped says why when it was not the time limit: "metadata cap" (a portal family scanned its
per-run allowance; the cursors are saved), or the failure ("2 portals failed"). "hub recent changes stopped at its
time limit" means the nightly update since a date did not finish; the next night asks for the last three days again.
Embedding failures are listed under the nightly update's errors ("embedding: 2 batches failed, 1,024 cards without
vectors"): those cards are still found by keyword search, and the next night embeds them again.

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

## The nightly update

`yfinder-harvest.timer` starts `scripts/harvest.py --daily` at 03:00 (plus up to 30 minutes). Sources run one after
another, never two at once, at the usual polite request pace. The plan (`daily_plan()`), with the time each source
may take:

| Sources | Nights | Budget per source |
|---|---|---|
| Every source in full (Hub last) | the 1st of the month | 10 hours |
| ArcGIS Online, ArcGIS Hub, NASA CMR, HDX: changes of the last three days | every other night | 2 hours |
| AWS Open Data in full | every other night | 30 minutes |
| Learned dataset cards | every other night | 1 minute |
| Portal discovery | Saturdays | 45 minutes |
| STAC catalogs, OpenGeoMetadata libraries, NASA GIBS | Sundays | 2 hours |
| Approved Socrata, CKAN, CSW and Records portals | Sundays | 1 hour |
| Each refresh still unfinished (AWS aside), the one continued longest ago first | Monday to Saturday | 25 minutes; at most 1 hour for all of them (at least 5 minutes each) |

A full refresh ("sweep") that stops, at its time limit, at a metadata cap or with failed portals, continues where it
stopped on its next run: OpenGeoMetadata from the next repository (and inside a large one, from the record it
reached), STAC from the catalogs not done, portals from their saved cursors, ArcGIS, CMR and HDX from their saved
page cursors (AWS and GIBS are short: they read their list again and skip the cards already found). Its cards go to `harvest/<source>.jsonl.part`, which lasts until the refresh ends; after every run they
replace their older copies in `<source>.jsonl` and the cards not reached yet stay, so a stop never shrinks the
catalog. When the refresh ends, datasets it never found (deleted at the source) drop out, except cards a nightly
update since a date added meanwhile (`<source>.recent.ids`) and repositories or catalogs that failed this time.
Portal families never drop cards on their own. A refresh taken over from a state file written by the older code, or
whose `.part` file is missing (a restore from the backup leaves it out), drops nothing when it ends; the refresh after
it does.

`<source>.state.json` keeps the refresh's place and a `sweep` record: `started`, `kind` (nightly, weekly or monthly),
`runs`, `last_run`, `progress_at` (the last run that found cards or moved on), `stalled` (runs in a row without
progress), `cards` found so far and `status` of the last run (`done`, `time`, `cap`, `error`). The updates since a
date keep their own `<source>.recent.json` and `.recent.part`, so they never disturb a refresh under way.
`harvest/last_run.json` keeps one report per source for the health line.

To start a source's refresh again from the beginning, delete both `harvest/<source>.state.json` and
`harvest/<source>.jsonl.part` (the cards in `<source>.jsonl` stay). `scripts/harvest.py --sources ogm` continues an
unfinished refresh too; `--resume` does the same, and for a source with no refresh under way appends to its file.

## Memory and swap

The server has a 4 GB swap file (`/swapfile`, listed in `/etc/fstab`, `vm.swappiness=10` in
`/etc/sysctl.d/90-swappiness.conf`). It is a cushion for the nightly index rebuild and for both apps peaking at once; in
normal use it stays empty. Y-finder reads the 1.4 GB embedding matrix with memory mapping, so it does not hold a
second copy in memory.

The nightly embedding step streams: it reads the cards once, keeps the list of current cards in a temporary SQLite
table, sends at most three batches to the embedding service at a time, and writes the serving copy 8,192 rows at a time
straight into new files. Its own memory stays near 20 MB of Python objects plus SQLite's page caches (at most 64 MB
each for the vector store and the temporary table), whatever the number of cards; before, it held every card's
text, hash and extent and then every stored vector at once (about 220 MB of Python objects for 200,000 cards, so
well over 1 GB for the full catalog). The serving copy is a set of three files with a version in their names
(`vectors.<version>.npy`, `vector_ids.<version>.npy`, `vector_boxes.<version>.npy`); `vectors.json` names the current
set, and the web app switches to all three at once when it changes. The set before stays on disk until the next
night (a search that was opening it still finds it); older sets are deleted. The first update after this change
still finds the older unversioned `vectors.npy`, `vector_ids.npy` and `vector_boxes.npy`, serves them until the new
set is published, and deletes them the night after.

## Daily caps and spending

| Cap | Default | Setting in `/etc/yfinder.env` |
|---|---|---|
| Questions (chat turns) | 200 a day | `YFINDER_DAILY_CAP` |
| Question refinement | 400 a day | `YFINDER_REFINE_DAILY_CAP` |
| Similar studies | 50 a day | `YFINDER_STUDIES_DAILY_CAP` |

A day at every cap would cost about $30 in model calls (questions about 7 cents each, refinement about 4 cents,
similar studies about 2 cents); a typical day costs well under $1. Counts and
estimated costs are kept in `/var/lib/yfinder/usage/YYYY-MM-DD.json` (counts and dollars only, no text), so a
restart does not reset the caps. Besides the capped kinds (`chat`, `paid`, `refine`, `studies`) the file counts the
calls that run in the background or without a cap: `chat_stopped` (a question the browser left before the answer
finished; the steps already run were paid for), `explore` (reading the exploration findings), `watch` (scheduled
follow-ups), `handbook` (access handbooks), `embed` (cards embedded by the nightly update, at
`YFINDER_EMBED_PRICE` dollars per million tokens, default 0.02) and `query_embed` (search phrases embedded for
semantic search, added up and written every five minutes). The health line's spending adds every kind; its
question count and the cap warning count `chat` and `paid` only. The firm limit is the monthly budget on the OpenAI account (Settings, Limits): set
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
The nightly update then continues from the restored cards. The backup leaves out the `.part` files, so a refresh that
was under way continues from its saved place without dropping any card when it ends; the next refresh settles
deletions as usual.
