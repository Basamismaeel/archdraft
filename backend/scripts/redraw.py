"""Redraw saved runs in the current diagram style, without calling the LLM.

Updates every run in ./data and the public demo's frontend/public/demo/runs.json. Each run's
diagrams are regenerated from its stored C4 model, so the runs stay the real Gemini output; only
the drawing changes. Opening a run in the website does the same for that one run.

    python scripts/redraw.py
"""

import json
import sys
from pathlib import Path

from archdraft import service, storage

DEMO_RUNS = Path(__file__).resolve().parents[2] / "frontend" / "public" / "demo" / "runs.json"


def main() -> int:
    changed = 0
    for path in sorted(storage.data_dir().glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if service.redraw(data):
            storage.save(path.stem, data)
            changed += 1
            print(f"redrew {path.stem}")
    print(f"{changed} saved run(s) redrawn in {storage.data_dir()}")

    if DEMO_RUNS.is_file():
        runs = json.loads(DEMO_RUNS.read_text(encoding="utf-8"))
        redrawn = [service.redraw(run) for run in runs]
        if any(redrawn):
            DEMO_RUNS.write_text(json.dumps(runs, ensure_ascii=False), encoding="utf-8")
        print(f"{sum(redrawn)} demo run(s) redrawn in {DEMO_RUNS}")

    failed = [
        f"{run.get('id')}:{view['id']}"
        for path in storage.data_dir().glob("*.json")
        for run in [json.loads(path.read_text(encoding="utf-8"))]
        for view in run.get("views", [])
        if run.get("model") and view.get("error")
    ]
    if failed:
        print("Some diagrams could not be drawn: " + ", ".join(failed), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
