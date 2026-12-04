"""Live, restartable refinement audit. Uses the app's client and never reads key files itself."""
import argparse
import concurrent.futures as cf
import json
import os
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault('YFINDER_PREVIEWS', '0')
os.environ.setdefault('YFINDER_EXPLORE', '0')
os.environ.setdefault('YFINDER_JANITOR', '0')
from yfinder import agent, models, refine
from yfinder.session import Session

CANDIDATES = [
    'Does green space make people healthier?',
    'Why does flooding affect some places more than others in Bangladesh?',
    'Are clinics too far from people in Kenya?',
    'How is forest loss changing the Amazon?',
    'Does public transport help people find jobs in London?',
    'Does drought reduce crop yields in India?',
]
OUT = ROOT / 'runtime' / 'refine_check'


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf-8', newline='\n')


def run_check(key, s, q, direction, draft):
    path = OUT / (key + '.json')
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    events = []
    try:
        for ev in refine.run(s, q, direction, draft):
            events.append(ev)
    except Exception as e:
        events.append(dict(type='error', message=f'{type(e).__name__}: {e}'))
    record = dict(key=key, question=q, direction=direction, events=events)
    save(path, record)
    end = next((e for e in events if e['type'] == 'done'), {})
    print(key, end.get('elapsed'), end.get('cost_usd'), [e.get('readiness') for e in events if e['type'] == 'refine_check'], flush=True)
    return record


def report(records):
    import statistics
    ends = [e for r in records for e in r['events'] if e['type'] == 'done']
    times = [e['elapsed'] for e in ends]; costs = [e['cost_usd'] for e in ends]
    lines = ['# Live refinement results', '',
             'Generated with the app client and the read-only 600,880-card live index. Final model streams: `runtime/refine_check/reviewed/`. Earlier prompt rounds remain in `runtime/refine_check/` and `runtime/refine_check/final/` for comparison.', '',
             '## Advisor review and decisions', '',
             'Six candidates were each tested in fit, focused, specific and method directions. Two full prior searches (Connecticut canopy/heat and Dhaka individual hospital admissions) were refined in fit and specific directions. All versions and checks are below.', '',
             'The first prompt let incidental search results redirect clinic access toward forest-proximate populations. The revised prompt preserves the original population and outcome, adds relevant catalog leads with dates and detail, asks for distinct substantive comparisons, and names travel modes. A further review found walking-only data used for motorized journeys, mortality for prevalence, canopy height or street-tree inventories for canopy cover, GDP for employment rates, and incidental population mentions for population counts. Deterministic relevance gates now reject those substitutions, including county totals for a gridded-population need. Regression tests pin the observed errors. The final streams were rechecked after these rule fixes without another model call.', '',
             'Ready is deliberately conservative: all indispensable measures need good area, time and detail checks. Unknown metadata stays partial, even when fit.assess has an overall good label from its known dimensions. Found counts include relevant partial or unknown fits, but those do not establish readiness. Expanding a need exposes all fit dimensions and access.', '',
             'Selected welcome examples:', '',
             '- Does green space make people healthier? It teaches the distinction between a broad health claim and a measurable area-level association; some focused versions have complete checks.',
             '- Why does flooding affect some places more than others in Bangladesh? Event-specific exposure and vulnerability comparisons are useful; missing detail remains visible.',
             '- Are clinics too far from people in Kenya? It supports travel-mode and population-weighted access questions, and makes incomplete population metadata explicit.',
             '- How is forest loss changing the Amazon? It offers temporal, driver and fire comparisons in South America, with honest gaps for unsupported baseline measures.', '',
             'London transport/employment was rejected because local employment and travel-time measures were weak; national economic series are not neighborhood employment data. India drought/yield was rejected because the drought and crop-specific records rarely align in period and district detail. The four retained examples cover health, hazards, service access and forest change across North America, Africa, South Asia and South America.', '',
             'Strong sample: the ready Cook County tract comparison of tree canopy and estimated adult obesity in 2022 narrows the outcome, uses a shared unit and avoids a causal claim. The full search kept the area, period and unit and retained a checked source.', '',
             'Weak sample: comparing London neighborhood employment near Underground stations still lacks a reliable local employment measure. It is retained in the audit as partial/gaps, not offered as a preferred starter. Another limitation is a generic Bangladesh vulnerability measure: a full search must inspect which vulnerability indicators the source actually contains.', '',
             '## Timing and cost', '']
    if times:
        lines += [f'{len(times)} final model calls: {min(times):.1f}–{max(times):.1f} seconds, median {statistics.median(times):.1f}; '
                  f'${min(costs):.4f}–${max(costs):.4f} each, mean ${statistics.mean(costs):.4f}, total ${sum(costs):.4f}. '
                  'Costs use the app list-price estimate. Rechecks add no model cost. Individual timing and cost appear under every case.', '']
    for p in sorted(OUT.glob('followthrough-*.json')):
        r = json.loads(p.read_text(encoding='utf-8'))
        lines += [f"Full-search follow-through: {r['question']} Checks: `{r['checks']}`. Retained: `{', '.join(r['retained'])}`.", '']
    lines += ['## Practical limits', '',
              'Catalog checks verify metadata and measure relevance, not row-level variable availability or licensing completion. A source may be a collection whose relevant band or year needs a full search. Unknown geocodes remain unknown; there is no invented study box. Missing metadata can keep a usable question partial. Old browser cards remain searchable after session expiry, but the expired server hint is ignored. Suggestions are advisory and observational comparisons do not establish causation.', '']
    for r in records:
        lines += ['## ' + r['key'], '', r['question'] + ' (' + r['direction'] + ')', '']
        events = r['events']; c = next((e for e in events if e['type'] == 'refine_candidates'), {})
        done = next((e for e in events if e['type'] == 'done'), {})
        lines += [f"{done.get('elapsed', '?')} s; ${done.get('cost_usd', 0):.5f}; {done.get('model', '?')}", '']
        for i, v in enumerate(c.get('versions', [])):
            ck = next((e for e in events if e['type'] == 'refine_check' and e['i'] == i), {})
            lines += [f"- **{ck.get('readiness', 'unchecked')}**: {v['question']}", f"  - {v['change']}. {v['why']}"]
            for n in ck.get('needs', []):
                b = n.get('best')
                lines.append(f"  - {n['measure']}: " + (f"{b['title']} (`{b['ref']}`); {b['fit']['overall']}; {b['access']['label']}; found={n['found']}" if b else n.get('note', 'not found')))
        for ev in events:
            if ev['type'] == 'error': lines.append('Error: ' + ev['message'])
        lines.append('')
    (ROOT / 'docs' / 'refine_results.md').write_text('\n'.join(lines), encoding='utf-8', newline='\n')


def followthrough():
    from yfinder import session, fit
    from yfinder.app import create_app
    from yfinder.geo import coverage_fraction
    client = create_app().test_client()
    ready = []
    for p in sorted(OUT.glob('draft-*.json')):
        data = json.loads(p.read_text(encoding='utf-8'))
        candidates = next((e for e in data['events'] if e['type'] == 'refine_candidates'), None)
        if not candidates:
            continue
        checks = {e['i']: e for e in data['events'] if e['type'] == 'refine_check'}
        for i, c in checks.items():
            if c['readiness'] == 'ready':
                ready.append((data, candidates, checks, i))
    for no, (data, r, checks, i) in enumerate(ready[:2]):
        path = OUT / f'followthrough-{no}.json'
        if path.exists(): continue
        s = session.get(None)
        refine.remember(s, dict(id=r['id'], question=data['question'], direction=data['direction'],
                                versions=r['versions'], checks=checks))
        v = r['versions'][i]
        response = client.post('/api/chat', json=dict(sid=s.sid, message=v['question'], refine=dict(id=r['id'], i=i)))
        events = [json.loads(line[6:]) for line in response.data.decode('utf-8').splitlines() if line.startswith('data: ')]
        refs = {n['best']['ref'] for n in checks[i]['needs'] if n['found']}
        kept = sorted(refs & {p['ref'] for p in s.picks})
        proposed = checks[i]['scope']
        years = all(str(s.scope.get(k) or '')[:4] == str(proposed.get(k) or '')[:4] for k in ('time_start','time_end'))
        unit = fit.unit_rank(s.scope.get('unit_of_analysis')) == fit.unit_rank(proposed.get('unit_of_analysis'))
        bbox = proposed.get('bbox'); final_box = s.scope.get('bbox')
        area = bool(bbox and final_box and coverage_fraction(bbox, final_box) > .95 and coverage_fraction(final_box, bbox) > .95)
        result = dict(question=v['question'], proposed=proposed, retained=kept, scope=s.scope,
                      checks=dict(years=years, unit=unit, area=area, source=bool(kept)), events=events)
        save(path, result)
        print('followthrough', no, result['checks'], flush=True)
    if len(ready) < 2:
        raise ValueError('Fewer than two ready versions for the full-search checks.')


def main():
    global OUT
    ap = argparse.ArgumentParser(); ap.add_argument('--drafts-only', action='store_true'); ap.add_argument('--report-only', action='store_true')
    ap.add_argument('--round', default='', help='subfolder for a new prompt round')
    ap.add_argument('--followthrough-only', action='store_true')
    ap.add_argument('--recheck-only', action='store_true', help='refresh deterministic checks without another model call')
    ap.add_argument('--seconds', type=int, default=1200, help='hard wall-clock limit for this live audit')
    args = ap.parse_args()
    if args.round:
        OUT = OUT / args.round
    OUT.mkdir(parents=True, exist_ok=True)
    import threading
    def expired():
        print('Live audit reached its time limit; saved files can be resumed.', flush=True)
        os._exit(2)
    timer = threading.Timer(args.seconds, expired); timer.daemon = True; timer.start()
    if args.followthrough_only:
        followthrough(); return
    if args.recheck_only:
        def recheck(p):
            record = json.loads(p.read_text(encoding='utf-8'))
            cand = next((e for e in record['events'] if e['type'] == 'refine_candidates'), None)
            if not cand: return
            checks = []
            s = Session(uuid.uuid4().hex)
            if record['key'].startswith('after-'):
                name = record['key'].split('-')[1]
                saved = OUT / f'context-{name}.json'
                if saved.exists():
                    agent.restore(s, json.loads(saved.read_text(encoding='utf-8'))['state'])
            for i, v in enumerate(cand['versions']):
                checks.append(dict(type='refine_check', id=cand['id'], i=i,
                                   **refine.check_version(s, v, time.monotonic() + refine.CHECK_SECONDS)))
            record['events'] = [cand] + checks + [e for e in record['events'] if e['type'] in ('done', 'error')]
            save(p, record)
        with cf.ThreadPoolExecutor(3) as pool:
            list(pool.map(recheck, sorted(OUT.glob('draft-*.json')) + sorted(OUT.glob('after-*.json'))))
        args.report_only = True
    if not args.report_only:
        jobs = [(f'draft-{i}-{d}', Session(uuid.uuid4().hex), q, d, True)
                for i, q in enumerate(CANDIDATES) for d in ('fit', 'focused', 'specific', 'method')]
        with cf.ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda x: run_check(*x), jobs))
        if not args.drafts_only:
            for name, q in [('rich', 'How does tree canopy relate to summer surface temperature in Connecticut census tracts in 2020?'),
                            ('gap', 'Did green space reduce individual hospital admissions in Dhaka neighborhoods in 2020?')]:
                p = OUT / f'context-{name}.json'
                s = Session(uuid.uuid4().hex)
                if p.exists():
                    data = json.loads(p.read_text(encoding='utf-8')); agent.restore(s, data['state'])
                else:
                    ev = list(agent.run_turn(s, q, model=models.current())); save(p, dict(events=ev, state=s.public()))
                for d in ('fit', 'specific'):
                    run_check(f'after-{name}-{d}', s, s.graph['question'] if s.graph else q, d, False)
    records = [json.loads(p.read_text(encoding='utf-8')) for p in sorted(OUT.glob('draft-*.json'))]
    records += [json.loads(p.read_text(encoding='utf-8')) for p in sorted(OUT.glob('after-*.json'))]
    report(records)


if __name__ == '__main__':
    main()
