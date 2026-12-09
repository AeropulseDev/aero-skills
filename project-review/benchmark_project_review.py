"""Offline aggregate benchmark for the project-review prototype."""
import json
import time
from pathlib import Path

from handoff_snapshot import parse_handoff_snapshot
from brief_review import brief_review
from review_engine import Budget, build_status_matrix

ROOT = Path(__file__).parent
FIXTURES = ROOT / "fixtures"


def run():
    handoff = parse_handoff_snapshot((FIXTURES / "handoff_old.yaml").read_text(encoding="utf-8"))
    issue = json.loads((FIXTURES / "issue_snapshot.json").read_text(encoding="utf-8"))
    budget = Budget()
    collector_calls = {"count": 0}

    def issue_collector():
        collector_calls["count"] += 1
        return issue

    def local_collector():
        collector_calls["count"] += 1
        return {"fixture": True}

    baseline_calls = {"count": 0}

    def baseline_collect(collector):
        baseline_calls["count"] += 1
        return collector()

    baseline_started = time.perf_counter()
    baseline_issue = baseline_collect(issue_collector)
    baseline_local = baseline_collect(local_collector)
    build_status_matrix(handoff, baseline_issue)
    baseline_elapsed_ms = round((time.perf_counter() - baseline_started) * 1000, 3)

    collector_calls["count"] = 0
    started = time.perf_counter()
    result = brief_review(
        {"issue": issue_collector, "local": local_collector},
        handoff,
        budget,
    )
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
    return {
        "historical_baseline": {"tool_calls": 62, "elapsed_seconds": 1607, "source": "handoff_2026-11-30e_harness_tooling_optimization.md"},
        "comparable_offline": {
            "baseline_sequential": {
                "synthetic_tool_budget_units": 2,
                "collector_calls": baseline_calls["count"],
                "elapsed_ms": baseline_elapsed_ms,
            },
            "after_parallel_brief_review": {
                "synthetic_tool_budget_units": result["telemetry"]["tool_calls"],
                "collector_calls": collector_calls["count"],
                "external_batches": result["telemetry"]["external_calls"],
                "elapsed_ms": elapsed_ms,
                "partial": result["partial"],
                "stale_claims": len(result["status_matrix"]["stale_claims"]),
            },
        },
        "method": "offline fixture; no network or server access",
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, sort_keys=True))
