"""Run the requested live comparison, one provider per process, using the app's key loader.

python scripts/compare_luna_web.py openai
python scripts/compare_luna_web.py luna
Evidence is saved after every turn. No credentials are copied or printed.
"""
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
provider = sys.argv[1]
if provider not in ("openai", "luna"):
    raise SystemExit("Choose openai or luna")
live = Path(r"F:\OneDrive_Emory\OneDrive - Emory\Research_doc\Y-finder\runtime\live")
os.environ.update(YFINDER_WEB_SEARCH=provider, YFINDER_CATALOG_INDEX=str(live / "catalog_index.sqlite"),
    YFINDER_VECTOR_DIR=str(live), YFINDER_RUNTIME_DIR=str(ROOT / "runtime" / ("comparison_" + provider)),
    YFINDER_PREVIEWS="0", YFINDER_BROWSER="0", YFINDER_EXPLORE="0", YFINDER_JANITOR="0", YFINDER_LOG_TURNS="1")

from yfinder import agent, models, session  # noqa: E402

questions = [
    "Where can I get street tree inventory data for New Haven, Connecticut?",
    "Is there open data on heat-related emergency department visits by county in Georgia?",
    "Find historical flood extent maps for Bangladesh in 2022.",
]
model = models.refresh(family="terra")
search_model = models.refresh(family="luna") if provider == "luna" else model
print(json.dumps({"provider": provider, "model": model, "search_model": search_model}), flush=True)
out = ROOT / "docs" / ("luna-web-" + provider + ".json")
rows = []
for i, question in enumerate(questions):
    s = session.get(None)
    started = time.monotonic()
    events = []
    for ev in agent.run_turn(s, question, model=model, web=True):
        events.append(ev)
        if ev["type"] == "tool" and ev.get("state") in ("done", "error"):
            print(json.dumps({"case": i + 1, "tool": ev.get("name"), "state": ev.get("state"),
                              "summary": ev.get("summary")}, ensure_ascii=True), flush=True)
    rows.append({"question": question, "provider": provider, "model": model, "search_model": search_model,
        "wall_seconds": round(time.monotonic() - started, 2), "sources": sorted(s.citations),
        "picks": [{k: p.get(k) for k in ("ref", "title", "url", "verified", "fit", "limitations")} for p in s.picks],
        "answer": "".join(e.get("delta", "") for e in events if e["type"] == "text"),
        "done": next((e for e in reversed(events) if e["type"] == "done"), None),
        "errors": [e for e in events if e["type"] == "error"], "tools": s.last_tool_log,
        "events": events})
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False, default=str), encoding="utf-8", newline="\n")
    print(json.dumps({"case": i + 1, "seconds": rows[-1]["wall_seconds"], "done": rows[-1]["done"],
        "sources": len(s.citations), "picks": len(s.picks)}, ensure_ascii=True), flush=True)
    session.reset(s.sid)
