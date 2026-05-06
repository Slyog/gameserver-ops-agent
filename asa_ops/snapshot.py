from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .ops_report import ops_summary
from .profile import ServerProfile
from .server import GENERATED_ROOT, events_file_path


def create_snapshot(profile: ServerProfile) -> str:
    snapshot = _snapshot(profile)
    path = _write_snapshot(profile, snapshot)
    _write_snapshot_index(profile)
    return "\n".join(
        [
            "[snapshot]",
            f"profile={profile.id}",
            f"snapshot_id={snapshot['metadata']['snapshot_id']}",
            f"current_state={snapshot['current_runtime']['current_state']}",
            f"trend_summary={snapshot['recent_history']['trend_summary']}",
            f"recommended_next_step={snapshot['next_step']['recommended_next_step']}",
        ]
    )


def _snapshot(profile: ServerProfile) -> dict[str, object]:
    timestamp = _now_timestamp()
    snapshot_id = f"{profile.id}-{_timestamp_for_filename(timestamp)}"
    summary = ops_summary(profile)
    transitions = _recent_transitions(profile)
    latest_transition = transitions[-1] if transitions else None
    return {
        "metadata": {
            "snapshot_id": snapshot_id,
            "timestamp": timestamp,
            "profile": profile.id,
        },
        "current_runtime": _section(summary, "current"),
        "watch": _section(summary, "watch"),
        "recovery_contract": _section(summary, "recovery_contract"),
        "latest_recovery": _section(summary, "latest_recovery"),
        "recent_history": _section(summary, "recent_history"),
        "transitions": {
            "recent_transition_count": len(transitions),
            "latest_transition": latest_transition if latest_transition is not None else "UNKNOWN",
        },
        "next_step": _section(summary, "next_step"),
    }


def _write_snapshot(profile: ServerProfile, snapshot: dict[str, object]) -> Path:
    snapshots_dir = GENERATED_ROOT / profile.id / "snapshots"
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    metadata = _section(snapshot, "metadata")
    stem = _timestamp_for_filename(_value(metadata, "timestamp"))
    path = snapshots_dir / f"{stem}.json"
    suffix = 1
    while path.exists():
        path = snapshots_dir / f"{stem}-{suffix}.json"
        suffix += 1
    path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    return path


def _write_snapshot_index(profile: ServerProfile) -> Path:
    snapshots_dir = GENERATED_ROOT / profile.id / "snapshots"
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    artifacts = []
    for path in _snapshot_paths(snapshots_dir):
        data = json.loads(path.read_text(encoding="utf-8"))
        metadata = _section(data, "metadata")
        current = _section(data, "current_runtime")
        history = _section(data, "recent_history")
        next_step = _section(data, "next_step")
        artifacts.append(
            {
                "artifact": path.name,
                "snapshot_id": _value(metadata, "snapshot_id"),
                "timestamp": _value(metadata, "timestamp"),
                "current_state": _value(current, "current_state"),
                "trend_summary": _value(history, "trend_summary"),
                "recommended_next_step": _value(next_step, "recommended_next_step"),
            }
        )
    index = {
        "profile": profile.id,
        "generated_at": _now_timestamp(),
        "artifacts": artifacts,
    }
    index_path = snapshots_dir / "index.json"
    index_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    return index_path


def _snapshot_paths(snapshots_dir: Path) -> list[Path]:
    paths = [path for path in snapshots_dir.glob("*.json") if path.name != "index.json"]
    return sorted(paths, key=lambda path: path.name, reverse=True)


def _recent_transitions(profile: ServerProfile) -> list[dict[str, object]]:
    path = events_file_path(profile, GENERATED_ROOT)
    if not path.exists():
        return []
    transitions = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        event = json.loads(raw_line)
        if event.get("event") == "health_transition":
            transitions.append(event)
    return transitions[-10:]


def _section(data: dict[str, object], key: str) -> dict[str, object]:
    value = data.get(key)
    if isinstance(value, dict):
        return value
    return {}


def _value(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return "UNKNOWN"
    return str(value)


def _now_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _timestamp_for_filename(value: str) -> str:
    return value.replace(":", "-")
