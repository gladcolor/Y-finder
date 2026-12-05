"""Three normal/paid comparisons using the app clients and configured live index."""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.update(YFINDER_CATALOG_INDEX=r"F:\OneDrive_Emory\OneDrive - Emory\Research_doc\Y-finder\runtime\live\catalog_index.sqlite",
                  YFINDER_VECTOR_DIR=r"F:\OneDrive_Emory\OneDrive - Emory\Research_doc\Y-finder\runtime\live",
                  YFINDER_PREVIEWS="0", YFINDER_BROWSER="0", YFINDER_JANITOR="0")
from yfinder import agent
from yfinder.session import Session

QUESTIONS = [
    "How did foot traffic in downtown New Haven recover after COVID, from 2019 to 2023?",
    "Where do the snowbirds visiting Arizona come from?",
    "How does time spent away from home relate to obesity across US counties, 2019 to 2022?",
]

def main():
    out = ROOT / 'runtime' / 'paid_checks'
    out.mkdir(parents=True, exist_ok=True)
    for i, question in enumerate(QUESTIONS):
        s = Session('paid-live-' + str(i))
        result = {'question': question, 'turns': []}
        for mode, message in [(None, question), ('paid', 'Search paid and licensed data for this question')]:
            start = time.monotonic()
            events = list(agent.run_turn(s, message, mode=mode))
            done = next((e for e in reversed(events) if e['type'] == 'done'), {})
            result['turns'].append(dict(mode=mode or 'normal', done=done, seconds=round(time.monotonic()-start, 1),
                events=events, tools=s.last_tool_log, graph=s.graph, scope=s.scope, picks=s.picks))
            (out / f'{i+1}.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
            print(json.dumps(dict(question=i+1, mode=mode or 'normal', elapsed=done.get('elapsed'), cost=done.get('cost_usd'),
                errors=[e for e in events if e['type']=='error'], paid=[dict(title=p['title'], url=p['url'], access=p['access']) for p in s.picks if p.get('access_class') in ('paid','yale','request')])), flush=True)

if __name__ == '__main__':
    main()
