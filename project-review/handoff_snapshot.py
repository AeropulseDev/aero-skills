"""Parse the intentionally small JSON status block from a Markdown handoff.

A handoff can contain a fenced ``handoff-status`` JSON object. No general YAML
parser is involved: invalid or missing blocks remain unknown, never inferred.
"""
import json
import re
from datetime import datetime

_FENCE = re.compile(r"^```(?:handoff-status|yaml|json)\s*\n(.*?)^```\s*$", re.M | re.S)


def _scalar(value):
    value = value.strip()
    if value in {"", "null", "~"}: return None
    if value.lower() in {"true", "false"}: return value.lower() == "true"
    if value.startswith("[") or value.startswith("{"):
        try: return json.loads(value)
        except json.JSONDecodeError: pass
    if (len(value) >= 2 and value[0] == value[-1] and value[0] in "'\""):
        return value[1:-1]
    return value


def _simple_yaml(block):
    """Parse the constrained handoff YAML subset (maps, lists, scalars)."""
    lines = [(len(line) - len(line.lstrip()), line.strip()) for line in block.splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    root = {}
    stack = [(-1, root)]
    for index, (indent, line) in enumerate(lines):
        while stack[-1][0] >= indent: stack.pop()
        parent = stack[-1][1]
        if line.startswith("- "):
            if not isinstance(parent, list): raise ValueError("invalid list indentation")
            parent.append(_scalar(line[2:])); continue
        if ":" not in line: raise ValueError("expected key: value")
        key, raw = line.split(":", 1); key = key.strip(); raw = raw.strip()
        if not raw:
            # Look ahead to select map or list.
            nxt = lines[index + 1][1] if index + 1 < len(lines) and lines[index + 1][0] > indent else ""
            value = [] if nxt.startswith("- ") else {}
        else: value = _scalar(raw)
        if not isinstance(parent, dict): raise ValueError("mapping under list unsupported")
        parent[key] = value
        if isinstance(value, (dict, list)): stack.append((indent, value))
    return root


def parse_handoff_snapshot(text, source="handoff:unknown", project="unknown", as_of=None):
    """Parse structured status, or return an explicitly unknown document snapshot.

    Ordinary human handoffs are intentionally not interpreted as structured
    claims: without a machine block, their statuses remain unknown.
    """
    matches = _FENCE.findall(text)
    if not matches:
        heading = next((line.lstrip("# ").strip() for line in text.splitlines() if line.startswith("# ")), "Handoff")
        return {
            "project": project,
            "as_of": as_of,
            "source_of_truth": [source],
            "status": {},
            "blockers": [],
            "next_actions": [],
            "stale_claims": [],
            "unknown": ["handoff_status_not_machine_readable"],
            "title": heading,
        }
    if len(matches) != 1:
        raise ValueError("expected at most one handoff-status JSON block")
    block = matches[0]
    try:
        data = json.loads(block)
    except json.JSONDecodeError:
        try:
            data = _simple_yaml(block)
        except ValueError as exc:
            raise ValueError("invalid handoff-status JSON/YAML") from exc
    if not isinstance(data, dict):
        raise ValueError("handoff-status must be an object")
    if not isinstance(data.get("project"), str) or not data["project"]:
        raise ValueError("project must be a nonempty string")
    try:
        raw_as_of = data["as_of"]
        if not isinstance(raw_as_of, str):
            raise ValueError("as_of must be an ISO timestamp with timezone")
        timestamp = datetime.fromisoformat(raw_as_of.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            raise ValueError("as_of must contain a timezone")
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise ValueError("as_of must be an ISO timestamp with timezone") from exc
    if not isinstance(data.get("status"), dict) or not all(
        isinstance(k, str) and isinstance(v, str) and v in {"done", "pending", "blocked", "unknown"}
        for k, v in data["status"].items()
    ):
        raise ValueError("status must map names to done/pending/blocked/unknown")
    if not isinstance(data.get("source_of_truth"), list) or not all(
        isinstance(source, str) and source for source in data["source_of_truth"]
    ):
        raise ValueError("source_of_truth must be a list of source references")
    for key in ("blockers", "next_actions", "stale_claims"):
        if key in data and not isinstance(data[key], list):
            raise ValueError(f"{key} must be a list")
    return data
