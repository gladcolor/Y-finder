"""Explicit, billable acceptance check. Uses config's key loader without inspecting credentials."""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.update(YFINDER_PREVIEWS='0', YFINDER_BROWSER='0', YFINDER_EXPLORE='0',
                  YFINDER_JANITOR='0', YFINDER_WARM='0', YFINDER_MODEL_CHECK='0')
from yfinder.app import create_app
from yfinder import studies


def main():
    out = ROOT / 'runtime' / 'studies-live'
    out.mkdir(parents=True, exist_ok=True)
    client = create_app().test_client()
    for name in ('mobility_health', 'yale_trees', 'beijing_olympics'):
        sid = client.post('/api/demo/' + name + '/load').get_json()['sid']
        started = time.monotonic()
        response = client.post('/api/studies', json=dict(sid=sid), buffered=False)
        result = None
        for chunk in response.response:
            for line in chunk.decode().splitlines():
                if not line.startswith('data: '):
                    continue
                event = json.loads(line[6:])
                if event['type'] == 'status':
                    print(name + ': ' + event['text'], flush=True)
                if event['type'] == 'studies':
                    result = event['result']
                if event['type'] == 'error':
                    print(name + ': endpoint error', flush=True)
        response.close()
        if result is None:
            raise RuntimeError('No study result for ' + name)
        result['wall_seconds'] = round(time.monotonic() - started, 1)
        result['data_claims'] = [dict(title=c['title'], name=d['name'],
            supported=studies.normalized(d['name']) in studies.normalized(c['abstract']))
            for c in result['studies'] for d in c['data']]
        (out / (name + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(dict(question=name, seconds=result['wall_seconds'], cost=result['cost_usd'],
            counts=result['counts'], studies=len(result['studies']), claims=len(result['data_claims']),
            supported=sum(d['supported'] for d in result['data_claims']), warnings=result['warnings'])), flush=True)


if __name__ == '__main__':
    main()
