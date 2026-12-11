#!/usr/bin/env bash
# Server side of the weekly off-server backup (scripts/backup_harvest.ps1 calls it over ssh; docs/operations.md).
#   bash backup_pack.sh pack YYYY-MM-DD   pack harvest/, shares/ and feedback/ into /var/tmp (low priority), check it and print
#                                         four lines: archive path, sha256, size in bytes, cards in the last nightly update
#   bash backup_pack.sh done YYYY-MM-DD TAG
#                                         record a finished upload (scripts/health.py warns when it gets old) and
#                                         remove the archive
set -euo pipefail
action=${1:?pack or done}
day=${2:?date}
[[ $day =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { echo "bad date: $day" >&2; exit 2; }
out=/var/tmp/yfinder-harvest-$day.tar.gz
case $action in
  pack)
    if systemctl is-active --quiet yfinder-harvest; then echo "the nightly update is running; try again later" >&2; exit 3; fi
    # the harvested cards, plus the small folders people create (shared links and votes); the search index and the
    # embeddings are rebuilt from the cards (docs/operations.md), so they stay out of the archive
    parts=(harvest)
    for d in shares feedback; do [[ -d /var/lib/yfinder/$d ]] && parts+=("$d"); done
    nice -n 19 ionice -c3 tar -C /var/lib/yfinder --exclude='*.lock' --exclude='*.part' -cf - "${parts[@]}" | nice -n 19 gzip -6 > "$out"
    gzip -t "$out"
    echo "$out"
    sha256sum "$out" | cut -d' ' -f1
    stat -c %s "$out"
    grep -o '"cards": *[0-9]*' /var/lib/yfinder/harvest/last_run.json 2>/dev/null | grep -o '[0-9]*$' || echo unknown
    ;;
  done)
    tag=${3:?release tag}
    [[ $tag =~ ^[A-Za-z0-9._-]+$ ]] || { echo "bad tag: $tag" >&2; exit 2; }
    echo "$(date -Is) $tag" > /var/lib/yfinder/last_backup
    rm -f "$out"
    ;;
  *) echo "unknown action: $action" >&2; exit 2 ;;
esac
