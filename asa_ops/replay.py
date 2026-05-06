from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .artifact_index import latest_artifact_from_index
from .server import GENERATED_ROOT


def replay_profile(profile_id: str) -> str:
    profile_root = GENERATED_ROOT / profile_id
    events_path = profile_root / "events.jsonl"
    plan_runs_dir = profile_root / "plan-runs"
    latest_artifact = latest_artifact_from_index(profile_id, GENERATED_ROOT)
    if latest_artifact is None:
        latest_artifact = _latest_plan_artifact(plan_runs_dir)

    if not events_path.exists() and latest_artifact is None:
        return f"[replay] profile={profile_id} -> no persisted runtime history found"

    if latest_artifact is None:
        return "\n".join(
            [
                "PROFILE REPLAY",
                "--------------",
                f"profile: {profile_id}",
                "latest_plan: none",
            ]
        )

    return render_plan_artifact(latest_artifact)


def replay_plan(artifact_path: str | Path) -> str:
    return render_plan_artifact(Path(artifact_path))


def render_plan_artifact(artifact_path: Path) -> str:
    data = json.loads(artifact_path.read_text(encoding="utf-8"))
    lines = [
        "PLAN REPLAY",
        "-----------",
        f"profile: {_value(data, 'profile')}",
        f"artifact: {artifact_path}",
        "",
        "METADATA",
        "--------",
        f"started_at: {_value(data, 'started_at')}",
        f"completed_at: {_value(data, 'completed_at')}",
        f"duration_seconds: {_value(data, 'duration_seconds')}",
        "",
        "STEPS",
        "-----",
    ]

    steps = data.get("steps")
    if isinstance(steps, list) and steps:
        for step in steps:
            if isinstance(step, dict):
                lines.append(f"{_value(step, 'name')}: {_value(step, 'status').upper()}")
    else:
        lines.append("none")

    lines.extend(["", "TRANSITIONS", "-----------"])
    transitions = data.get("observed_transitions")
    if isinstance(transitions, list) and transitions:
        for transition in transitions:
            if isinstance(transition, dict):
                lines.append(f"{_value(transition, 'from')} -> {_value(transition, 'to')}")
                lines.append(f"reason: {_value(transition, 'reason')}")
    else:
        lines.append("none")

    lines.extend(["", "RUNTIME SUMMARY", "---------------"])
    runtime_summary = _dict_value(data, "runtime_summary")
    lines.extend(
        [
            f"ended_in: {_value(runtime_summary, 'ended_in')}",
            f"transition_count: {_value(runtime_summary, 'transition_count')}",
            f"became_ready: {_bool_value(runtime_summary, 'became_ready')}",
        ]
    )

    lines.extend(["", "FAILURE SUMMARY", "---------------"])
    failure_summary = _dict_value(data, "failure_summary")
    lines.extend(
        [
            f"failed: {_bool_value(failure_summary, 'failed')}",
            f"failed_step: {_value(failure_summary, 'failed_step')}",
            f"reason: {_value(failure_summary, 'reason')}",
            f"runtime_ended_in: {_value(failure_summary, 'runtime_ended_in')}",
        ]
    )

    lines.extend(["", "OUTCOME", "-------"])
    outcome = _dict_value(data, "outcome")
    lines.extend(
        [
            f"status: {_value(outcome, 'status')}",
            f"classification: {_value(outcome, 'classification')}",
            f"explanation: {_value(outcome, 'explanation')}",
        ]
    )
    return "\n".join(lines)


def _latest_plan_artifact(plan_runs_dir: Path) -> Path | None:
    if not plan_runs_dir.exists():
        return None
    artifacts = sorted(plan_runs_dir.glob("*.json"), key=_artifact_sort_key)
    if not artifacts:
        return None
    return artifacts[-1]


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


def _value(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return "null"
    return str(value)


def _bool_value(data: dict[str, Any], key: str) -> str:
    return str(data.get(key) is True).lower()
