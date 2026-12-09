"""Small local project registry resolver; no network or filesystem mutation."""
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ProjectConfig:
    project: str
    handoff_root: Path
    issue_repo: str | None = None
    default_comments: int = 5
    brain_sources: tuple = ("handoff", "manual", "issue", "map", "todo")


def load_project_registry(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = data.get("projects", data)
    if not isinstance(entries, dict):
        raise ValueError("registry must be an object or have projects object")
    result = {}
    for name, raw in entries.items():
        if not isinstance(name, str) or not name:
            raise ValueError("project names must be nonempty strings")
        if not isinstance(raw, dict):
            raise ValueError(f"invalid project {name}")
        root = raw.get("handoff_root")
        if not isinstance(root, str) or not root:
            raise ValueError(f"project {name} missing handoff_root")
        try:
            default_comments = int(raw.get("default_comments", 5))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"project {name} default_comments must be an integer") from exc
        if isinstance(raw.get("default_comments", 5), bool) or not 0 <= default_comments <= 20:
            raise ValueError(f"project {name} default_comments must be 0..20")
        brain_sources = raw.get("brain_sources", ("handoff", "manual", "issue", "map", "todo"))
        if isinstance(brain_sources, (str, bytes)):
            raise ValueError(f"project {name} brain_sources must be a sequence")
        try:
            brain_sources = tuple(brain_sources)
        except TypeError as exc:
            raise ValueError(f"project {name} brain_sources must be a sequence") from exc
        if not all(isinstance(source, str) and source for source in brain_sources):
            raise ValueError(f"project {name} brain_sources must contain nonempty strings")
        result[name] = ProjectConfig(project=name, handoff_root=Path(root),
            issue_repo=raw.get("issue_repo"), default_comments=default_comments,
            brain_sources=brain_sources)
    return result


def resolve_project(name, registry):
    try: return registry[name]
    except KeyError as exc: raise KeyError(f"unknown project: {name}") from exc
