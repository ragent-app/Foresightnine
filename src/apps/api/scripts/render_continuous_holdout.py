"""Re-render frozen snapshots without fetching data, running research or changing observed outcomes."""
import json
import sys
from pathlib import Path

from app.research_continuous import ContinuousResearchSnapshot, render_continuous_snapshot_markdown


def render(fixture: dict) -> dict:
    for case in fixture["cases"]:
        snapshot = ContinuousResearchSnapshot.model_validate(case["history"]["latest_snapshot"])
        baseline = ContinuousResearchSnapshot.model_validate(case["initial_snapshot"])
        assert snapshot.comparison_baseline_id == baseline.snapshot_id
        refs = {sid for c in snapshot.candidates for sid in c.fact_bundle.source_ids}
        excerpts = {s["source_id"]: s["text"] for s in case["sources"] if s["source_id"] in refs
                    and s["permissions"]["export"] and s["permissions"]["display"] and not s["is_simulated"]}
        case["report_markdown"] = render_continuous_snapshot_markdown(
            snapshot, baseline=baseline, source_excerpts=dict(sorted(excerpts.items())))
    return fixture


if __name__ == "__main__":
    print(json.dumps(render(json.loads(Path(sys.argv[1]).read_text())), ensure_ascii=False))
