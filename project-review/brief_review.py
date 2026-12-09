"""Bounded orchestration over already collected read-only snapshots."""
from concurrent.futures import ThreadPoolExecutor, as_completed
try:
    from .review_engine import Budget, build_status_matrix
except ImportError:  # direct script/test execution
    from review_engine import Budget, build_status_matrix


def brief_review(collectors, handoff, budget=None, unread_sources=None):
    """Run bounded independent collectors in parallel; collectors are callables."""
    if not isinstance(collectors, dict):
        raise TypeError("collectors must be a mapping of names to callables")
    if any(not isinstance(name, str) or not callable(collector) for name, collector in collectors.items()):
        raise TypeError("collectors must contain callable values keyed by strings")
    budget = budget or Budget()
    results = {"handoff": handoff, "issue": None, "local": None}
    unread = list(unread_sources or [])
    futures = {}
    with ThreadPoolExecutor(max_workers=max(1, len(collectors))) as pool:
        for name, collector in collectors.items():
            if budget.checkpoint() or not budget.allow("tool"):
                unread.append(name); continue
            futures[pool.submit(collector)] = name
        for future in as_completed(futures):
            name = futures[future]
            try:
                results[name] = future.result()
            except Exception as exc:
                results[name] = {"errors": [{"type": type(exc).__name__, "message": str(exc)[:200]}]}
                unread.append(name)
    issue_result = results.get("issue")
    if isinstance(issue_result, dict) and issue_result.get("errors"):
        unread.append("issue")
    matrix = build_status_matrix(handoff or {}, issue_result or {})
    if isinstance(issue_result, dict) and issue_result.get("errors"):
        matrix["unknown"].append("issue_snapshot_failed")
    partial = bool(unread) or budget.checkpoint() or "handoff_status_not_machine_readable" in matrix["unknown"]
    return {"snapshot": results, "status_matrix": matrix, "telemetry": budget.telemetry(),
            "partial": partial, "unread_sources": sorted(set(unread))}
