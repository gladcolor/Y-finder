"""Harvest metadata only. --resume continues checkpoints; omit it to refresh sources."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from yfinder.config import RUNTIME_DIR
from yfinder.harvest_sources import Harvester
from yfinder.catalog_index import build_index


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sources', default='')
    p.add_argument('--limit', type=int)
    p.add_argument('--resume', action='store_true')
    p.add_argument('--build-index', action='store_true')
    p.add_argument('--source-seconds', type=int, default=3600)
    p.add_argument('--capture-fixtures', action='store_true', help=argparse.SUPPRESS)
    a = p.parse_args()
    directory = RUNTIME_DIR / 'harvest'
    failed = []
    for source in filter(None, a.sources.split(',')):
        if source not in ('stac', 'agol', 'hub', 'cmr', 'hdx', 'ogm', 'aws', 'srccoop'):
            p.error('Unknown source: ' + source)
        job = Harvester(source, directory, a.resume, a.limit, a.source_seconds)
        job.state['capture_fixture'] = a.capture_fixtures
        job.run()
        if not job.state.get('complete') and not a.limit:
            failed.append(source)
    if a.build_index:
        print(build_index(sorted(directory.glob('*.jsonl'))), flush=True)
    if not a.sources and not a.build_index:
        p.error('Specify --sources or --build-index')
    if failed:
        print('Incomplete sources (check state/logs; resume to continue): ' + ', '.join(failed), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
