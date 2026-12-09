"""Bounded status matrix and telemetry for brief-review."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import monotonic

_DEFAULTS = dict(max_model_steps=12, max_tool_calls=20, max_external_batches=3,
                 max_retries_per_external_call=1, max_llm_retries_per_step=1,
                 early_checkpoint=90)


@dataclass
class Budget:
    max_model_steps: int = 12
    max_tool_calls: int = 20
    max_external_batches: int = 3
    max_retries_per_external_call: int = 1
    max_llm_retries_per_step: int = 1
    early_checkpoint: float = 90
    started: float = field(default_factory=monotonic)
    model_steps: int = 0
    tool_calls: int = 0
    external_calls: int = 0
    retries: int = 0

    def allow(self, kind="tool", retry=False):
        if retry and kind != "external":
            raise ValueError("retry is only valid for external calls")
        if retry and self.retries >= self.max_retries_per_external_call: return False
        limits = {"model": (self.model_steps, self.max_model_steps), "tool": (self.tool_calls, self.max_tool_calls), "external": (self.external_calls, self.max_external_batches)}
        if kind not in limits: raise ValueError("kind must be model/tool/external")
        used, limit = limits[kind]
        if used >= limit: return False
        if kind == "model": self.model_steps += 1
        elif kind == "tool": self.tool_calls += 1
        else: self.external_calls += 1
        if retry: self.retries += 1
        return True

    def telemetry(self):
        elapsed = monotonic() - self.started
        remaining = {"model_steps": max(0, self.max_model_steps - self.model_steps),
                     "tool_calls": max(0, self.max_tool_calls - self.tool_calls),
                     "external_batches": max(0, self.max_external_batches - self.external_calls),
                     "wall_time": max(0, self.early_checkpoint - elapsed)}
        return {"elapsed": round(elapsed, 3), "model_steps": self.model_steps, "tool_calls": self.tool_calls,
                "external_calls": self.external_calls, "retries": self.retries, "budget_remaining": remaining}

    def checkpoint(self):
        t = self.telemetry()
        return t["elapsed"] >= self.early_checkpoint or not all(t["budget_remaining"].values())


def _timestamp(value):
    if not value: return datetime.min.replace(tzinfo=timezone.utc)
    try: return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError: return datetime.min.replace(tzinfo=timezone.utc)


def build_status_matrix(handoff, issue):
    """Merge only supplied snapshots; no history or network access is performed."""
    status = dict(handoff.get("status") or {})
    matrix = {"done": [], "pending": [], "blockers": list(handoff.get("blockers") or []),
              "stale_claims": [], "unknown": list(handoff.get("unknown") or []), "next_actions": list(handoff.get("next_actions") or [])}
    for key, value in status.items():
        if value == "done": matrix["done"].append(key)
        elif value == "pending": matrix["pending"].append(key)
        elif value == "blocked": matrix["blockers"].append(key)
        else: matrix["unknown"].append(key)
    comments = (issue or {}).get("comments", []) if isinstance(issue or {}, dict) else []
    if not isinstance(comments, list):
        comments = []
    for comment in comments:
        if not isinstance(comment, dict):
            continue
        body = str(comment.get("body") or "").lower()
        for key, old in status.items():
            if old not in {"pending", "blocked"} or key.lower() not in body: continue
            if "done" in body or "complete" in body or "готов" in body:
                if _timestamp(comment.get("date")) > _timestamp(handoff.get("as_of")):
                    matrix["stale_claims"].append({"field": key, "evidence": f"issue:comment@{comment.get('date')}", "message": f"STALE: handoff утверждает {old}; issue comment подтверждает done."})
                    if key in matrix["pending"]: matrix["pending"].remove(key)
                    if key in matrix["blockers"]: matrix["blockers"].remove(key)
                    matrix["done"].append(key)
    return matrix
