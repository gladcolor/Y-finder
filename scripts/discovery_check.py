"""Bounded, metadata-only discovery exercise; no index embedding or model calls.

Run with the configured Python: scripts/discovery_check.py --seconds 240 --probes 24.
Runtime output stays under RUNTIME_DIR/harvest; the normal harvest lock is held.
"""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from yfinder.config import RUNTIME_DIR
from yfinder.harvest_sources import Harvester
from yfinder import portal_discovery as pd, portal_sources as ps
from yfinder.catalog_news import record_run
from harvest import lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=int, default=2700)
    parser.add_argument('--probes', type=int, default=300)
    parser.add_argument('--harvest-seconds', type=int, default=2700)
    args = parser.parse_args()
    directory = RUNTIME_DIR / 'harvest'
    held = lock(directory)  # noqa: F841
    if not (directory / 'news.sqlite').exists():
        record_run(directory, baseline=True)
    from yfinder import harvest_sources as hs
    hs.harvest_discovery = lambda job: pd.discover(job, max_probes=args.probes)
    discovery = Harvester('discovery', directory, seconds=args.seconds)
    discovery.run()
    families = {}
    for family in ps.FAMILIES:
        job = Harvester(family, directory, limit=ps.PER_FAMILY, seconds=args.harvest_seconds)
        job.run()
        families[family] = dict(cards=len(job.seen), counts=dict(job.counts), notes=job.notes, complete=job.state.get('complete'))
    news = record_run(directory)
    registry = pd.load_registry(directory)
    result = dict(at=time.time(), registries=registry['registries'], counts=dict(discovery.counts),
                  portals=[p for p in registry['portals'].values() if p['last_checked']],
                  families=families, week=news['week'])
    pd.atomic_json(directory / 'discovery-check.json', result)
    print(json.dumps(dict(counts=result['counts'], families=families), indent=2), flush=True)


if __name__ == '__main__':
    main()
