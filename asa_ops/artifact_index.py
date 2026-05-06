from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .server import GENERATED_ROOT


def rebuild_index(profile_id: str, generated_root: Path | None = None) -> Path:
    root = GENERATED_ROOT if generated_root is None else generated_root
    plan_runs_dir = root / profile_id / "plan-runs"
    plan_runs_dir.mkdir(parents=True, exist_ok=True)
    artifacts = [_artifact_entry(path) for path in _artifact_paths(plan_runs_dir)]
    index = {
        "profile": profile_id,
        "generated_at": _now_timestamp(),
        "artifacts": artifacts,
    }
    index_path = index_file_path(profile_id, root)
    index_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    return index_path


def index_file_path(profile_id: str, generated_root: Path | None = None) -> Path:
    root = GENERATED_ROOT if generated_root is None else generated_root
    return root / profile_id / "plan-runs" / "index.json"


def latest_artifact_from_index(profile_id: str, generated_root: Path | None = None) -> Path | None:
    root = GENERATED_ROOT if generated_root is None else generated_root
    index_path = root / profile_id / "plan-runs" / "index.json"
    if not index_path.exists():
        return None
    data = json.loads(index_path.read_text(encoding="utf-8"))
    artifacts = data.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        return None
    first = artifacts[0]
    if not isinstance(first, dict):
        return None
    artifact = first.get("artifact")
    if not isinstance(artifact, str) or not artifact:
        return None
    return index_path.parent / artifact


def artifact_entries_from_files(profile_id: str, generated_root: Path | None = None) -> list[dict[str, object]]:
    root = GENERATED_ROOT if generated_root is None else generated_root
    plan_runs_dir = root / profile_id / "plan-runs"
    if not plan_runs_dir.exists():
        return []
    return [_artifact_entry(path) for path in _artifact_paths(plan_runs_dir)]


def _artifact_paths(plan_runs_dir: Path) -> list[Path]:
    paths = [path for path in plan_runs_dir.glob("*.json") if path.name != "index.json"]
    return sorted(paths, key=_artifact_sort_key, reverse=True)


def _artifact_entry(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    runtime_summary = _dict_value(data, "runtime_summary")
    failure_summary = _dict_value(data, "failure_summary")
    outcome = _dict_value(data, "outcome")
    return {
        "artifact": path.name,
        "started_at": _value(data, "started_at"),
        "completed_at": _value(data, "completed_at"),
        "duration_seconds": data.get("duration_seconds"),
        "status": _value(outcome, "status"),
        "classification": _value(outcome, "classification"),
        "runtime_ended_in": _value(failure_summary, "runtime_ended_in", _value(runtime_summary, "ended_in")),
    }


def _artifact_sort_key(path: Path) -> tuple[datetime, str]:
    stem = path.stem
    for pattern in ("%Y-%m-%dT%H-%M-%S.%fZ", "%Y%m%dT%H%M%S.%fZ"):
        try:
            return datetime.strptime(stem, pattern).replace(tzinfo=timezone.utc), path.name
        except ValueError:
            continue
    return datetime.min.replace(tzinfo=timezone.utc), path.name


def _dict_value(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    if isinstance(value, dict):
        return value
    return {}


def _value(data: dict[str, Any], key: str, default: str | None = None) -> str | None:
    value = data.get(key)
    if value is None:
        return default
    return str(value)


def _now_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
