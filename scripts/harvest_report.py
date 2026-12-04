"""Reproduce the catalog's before/after comparison without model calls."""
from __future__ import annotations

import json
import os
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from yfinder.catalog import load
from yfinder.catalog_index import Index, index_path
from yfinder.config import DATA_DIR, RUNTIME_DIR


def main():
    directory = RUNTIME_DIR / 'harvest'
    target = index_path()
    cat = load()
    cases = json.loads((DATA_DIR / 'demo_cases.json').read_text(encoding='utf-8'))['cases']
    queries = ['street tree canopy New Haven', 'PM2.5 low-cost sensors', 'wildfire smoke asthma',
               'Sentinel-2', 'flood hazard', 'parcels zoning Connecticut']
    for case in cases:
        message = next((step['message'] for step in case.get('steps', []) if step.get('type') == 'turn'), None)
        if message and message not in queries:
            queries.append(message)
        if len(queries) == 20:
            break
    os.environ['YFINDER_CATALOG_INDEX'] = str(directory / 'nonexistent-baseline.sqlite')
    before = [cat.search(q, limit=10) for q in queries]
    os.environ['YFINDER_CATALOG_INDEX'] = str(target)
    after, timings = [], []
    for q in queries:
        start = time.perf_counter()
        after.append(cat.search(q, limit=10))
        timings.append((time.perf_counter() - start) * 1000)
    browse_timings = {}
    for source in ('STAC', 'ArcGIS Online', 'ArcGIS Hub', 'NASA Earthdata', 'HDX', 'OpenGeoMetadata', 'AWS Open Data'):
        start = time.perf_counter()
        cat.browse(source, limit=150)
        browse_timings[source] = round((time.perf_counter() - start) * 1000, 2)
    lines = ['# Public catalog harvest report', '', f'Generated {time.strftime("%Y-%m-%d %H:%M:%S %Z")}. Metadata only; no dataset downloads, sign-ins, deployment or model calls.', '',
             f'Existing catalog: {len(cat.items):,} cards. Index: `{target.name}`, {target.stat().st_size:,} bytes ({target.stat().st_size / 1024**2:.1f} MiB).', '',
             f'20-query wall time: mean {statistics.mean(timings):.1f} ms; median {statistics.median(timings):.1f} ms; maximum {max(timings):.1f} ms. Includes original BM25, disk search, duplicate collapse and reranking. These are local timings, not a VPS benchmark.', '',
             '| Source | Stored | Run status | Seen / kept during run | Dropped / other counters | Seconds |', '|---|---:|---|---|---|---:|']
    details = []
    total = 0
    for path in sorted(directory.glob('*.state.json')):
        state = json.loads(path.read_text(encoding='utf-8'))
        source = path.name.split('.')[0]
        data = directory / (source + '.jsonl')
        count, samples, known = 0, [], dict(bbox=0, t0=0, res_m=0, service_url=0)
        if data.exists():
            with data.open(encoding='utf-8') as f:
                for line in f:
                    c = json.loads(line)
                    count += 1
                    for k in known:
                        known[k] += bool(c.get(k))
                    if len(samples) < 2:
                        samples.append(c)
        total += count
        counters = state.get('counts', {})
        other = {k: v for k, v in counters.items() if k not in ('seen', 'kept')}
        elapsed = round(state.get('seconds', 0) + state.get('initial_serial_seconds', 0) + state.get('prior_attempt_seconds', 0), 2)
        status = 'Complete' if state.get('complete') else 'Partial; checkpoint saved'
        if source == 'srccoop':
            status = 'Skipped; no listing API found'
        elif state.get('complete') and (counters.get('repository_skipped') or counters.get('stac_node_error')):
            status = 'Finished with omissions'
        lines.append(f'| {source} | {count:,} | {status} | {counters.get("seen", 0):,} / {counters.get("kept", 0):,} | {other} | {elapsed} |')
        details += ['', f'## {source}', '', f'Metadata completeness (cards): {known}.', '', 'Notes / skipped catalogs and repositories:']
        notes = state.get('notes', [])
        details += ['- ' + str(note) for note in notes] if notes else ['- None.']
        details += ['', 'Sample normalized cards:', '', '```json', json.dumps(samples, ensure_ascii=False, indent=2), '```']
    lines += ['', f'Total harvested cards stored: {total:,}. JSONL files retain source records; search collapses repeated URLs or normalized title/provider pairs and favors existing cards.', '',
              'Source-only browsing (first 150 cards, milliseconds): ' + json.dumps(browse_timings) + '.', '',
              '## Reproduction and limits', '',
              'Implementation files: `scripts/harvest.py` (CLI), `yfinder/harvest.py` (normalizers), `yfinder/harvest_sources.py` (HTTP, pagination and checkpoints), `yfinder/catalog_index.py` (FTS5 storage), and `scripts/harvest_report.py` (comparison/report). Integrations update `yfinder/catalog.py`, `yfinder/app.py`, `yfinder/agent.py` and `static/app.js`. Fixtures and regression tests are in `tests/fixtures/harvest/` and `tests/test_harvest.py`; the mutation runner and conftest add the unsafe-URL fault.', '',
              '`python scripts/harvest.py --sources stac,agol,hub,cmr,hdx,ogm,aws,srccoop` refreshes sources. Add `--resume` to replay interrupted pages and continue checkpoints. Each source stops at 3,600 seconds by default. Static STAC traversal is limited to depth 10 and 150 seconds per catalog, follows child/data/next metadata links and never item links. Archives are capped at 100 MiB compressed and OGM JSON at 750 MiB expanded per repository; individual metadata records at 2 MiB.', '',
              '`python scripts/harvest.py --build-index` atomically builds the optional SQLite FTS5 index. `YFINDER_CATALOG_INDEX` overrides its path. `python scripts/harvest_report.py` regenerates this report and comparison JSON.', '',
              'HDX country groups are retained as region labels; missing explicit geometry stays unknown rather than assuming country-wide coverage. ArcGIS modification times are not treated as dataset temporal coverage. Restricted library holdings require the holding institution, not Yale access. STAC license metadata alone does not verify that assets are anonymously downloadable. CMR latest eligible versions are selected by natural version ordering per short name, after paging. Source Cooperative is skipped if no usable public listing API is found.', '',
              'This comparison records retrieval changes, not an independently judged relevance score. Large harvested catalogs can add irrelevant lexical matches; scope labels use only published metadata. Counts are records, not globally unique datasets. Seen counts are normalization attempts; Planetary Computer exclusions and transport/repository errors are separate counters. Metadata refreshes retain original cards on failure. Stored counts exclude discarded versions; counters may include replayed pages during resumption. CMR granule counts are explicitly requested, and information-only links do not establish online data access. Unsupported resolution units remain unknown rather than being guessed.', '']
    lines += details
    indexed_total = sum(Index().counts().values())
    if total != indexed_total:
        raise RuntimeError(f'Index has {indexed_total} cards but JSONL files contain {total}; rebuild before reporting')
    validation_path = directory / 'validation.json'
    if validation_path.exists():
        lines += ['', '## Validation', '', '```json', validation_path.read_text(encoding='utf-8'), '```']
    lines += ['', '## Before / after: top ten for 20 queries', '']
    comparison = []
    esc = lambda s: str(s).replace('|', '\\|').replace('\n', ' ')
    for i, (query, b, a) in enumerate(zip(queries, before, after)):
        comparison.append(dict(query=query, before=b, after=a, elapsed_ms=timings[i]))
        lines += [f'### {i + 1}. {query}', '', f'After: {timings[i]:.1f} ms.', '', '| Rank | Before | After |', '|---:|---|---|']
        for rank in range(10):
            def label(items):
                return esc(f"{items[rank]['title']} (`{items[rank]['id']}`)") if rank < len(items) else ''
            lines.append(f'| {rank + 1} | {label(b)} | {label(a)} |')
        lines.append('')
    (directory / 'comparison.json').write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding='utf-8')
    (directory / 'REPORT.md').write_text('\n'.join(lines), encoding='utf-8')
    print(f'{total:,} harvested records; mean {statistics.mean(timings):.1f}ms, max {max(timings):.1f}ms; {directory / "REPORT.md"}')


if __name__ == '__main__':
    main()
