"""Reproduce the three live refine web checks using the application's own key loader."""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.update(YFINDER_CATALOG_INDEX=r'F:\OneDrive_Emory\OneDrive - Emory\Research_doc\Y-finder\runtime\live\catalog_index.sqlite',
                  YFINDER_VECTOR_DIR=r'F:\OneDrive_Emory\OneDrive - Emory\Research_doc\Y-finder\runtime\live',
                  YFINDER_REFINE_WEB='1', YFINDER_WEB_SEARCH='openai', YFINDER_JANITOR='0', YFINDER_LOG_TURNS='0')
from yfinder import refine
from yfinder.session import Session

out = ROOT / 'runtime' / 'refine_web_live'
out.mkdir(parents=True, exist_ok=True)
for name, question in [('atlanta', 'Do heat waves hurt older people more in poor neighborhoods of Atlanta?'),
                       ('kenya', 'Are clinics too far from people in Kenya?'),
                       ('green', 'Does green space make people healthier?')]:
    started = time.monotonic()
    events = []
    for e in refine.run(Session('live-web-' + name), question, direction='fit', draft=True):
        events.append(dict(at=round(time.monotonic() - started, 3), event=e))
        print(name, events[-1]['at'], e['type'], e.get('i', ''), e.get('note', ''), flush=True)
    (out / (name + '.json')).write_text(json.dumps(dict(question=question, events=events), ensure_ascii=False, indent=2), encoding='utf-8')
    print(name, 'saved', events[-1]['event']['cost_usd'], flush=True)
