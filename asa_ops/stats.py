from __future__ import annotations

import json
from typing import Any

from .artifact_index import artifact_entries_from_files, index_file_path
from .server import GENERATED_ROOT


CLASSIFICATIONS = [
    "became_ready",
    "completed_without_transitions",
    "completed",
    "health_check_failed",
    "runtime_stopped",
    "failed_after_ready",
    "failed",
]

RUNTIME_END_STATES = [
    "READY",
    "NOT_READY",
    "STOPPED",
    "STARTING",
    "UNKNOWN",
    "NO_LOGS",
]


def runtime_statistics(profile_id: str) -> str:
    entries = _entries(profile_id)
    if not entries:
        return f"[stats] profile={profile_id} -> no persisted plan artifacts found"

    total_runs = len(entries)
    successful_runs = sum(1 for entry in entries if _value(entry, "status") == "success")
    failed_runs = sum(1 for entry in entries if _value(entry, "status") == "failed")
    success_rate = (successful_runs / total_runs) * 100

    classification_counts = {classification: 0 for classification in CLASSIFICATIONS}
    runtime_end_counts = {state: 0 for state in RUNTIME_END_STATES}
    durations = []

    for entry in entries:
        classification = _value(entry, "classification")
        if classification in classification_counts:
            classification_counts[classification] += 1

        runtime_ended_in = _value(entry, "runtime_ended_in", default="UNKNOWN")
        if runtime_ended_in not in runtime_end_counts:
            runtime_ended_in = "UNKNOWN"
        runtime_end_counts[runtime_ended_in] += 1

        durations.append(_duration(entry))

    latest = entries[0]
    lines = [
        "RUNTIME STATISTICS",
        "------------------",
        f"profile: {profile_id}",
        "",
        "RUN COUNTS",
        "----------",
        f"total_runs: {total_runs}",
        f"successful_runs: {successful_runs}",
        f"failed_runs: {failed_runs}",
        f"success_rate_percent: {_format_percent(success_rate)}",
        "",
        "CLASSIFICATIONS",
        "---------------",
    ]
    lines.extend(f"{classification}: {classification_counts[classification]}" for classification in CLASSIFICATIONS)
    lines.extend(
        [
            "",
            "RUNTIME END STATES",
            "------------------",
        ]
    )
    lines.extend(f"{state}: {runtime_end_counts[state]}" for state in RUNTIME_END_STATES)
    lines.extend(
        [
            "",
            "DURATIONS",
            "---------",
            f"average_duration_seconds: {_format_duration(sum(durations) / total_runs)}",
            f"shortest_duration_seconds: {_format_duration(min(durations))}",
            f"longest_duration_seconds: {_format_duration(max(durations))}",
            "",
            "LATEST",
            "------",
            f"artifact: {_value(latest, 'artifact')}",
            f"status: {_value(latest, 'status')}",
            f"classification: {_value(latest, 'classification')}",
        ]
    )
    return "\n".join(lines)


def _entries(profile_id: str) -> list[dict[str, object]]:
    index_path = index_file_path(profile_id, GENERATED_ROOT)
    if index_path.exists():
        data = json.loads(index_path.read_text(encoding="utf-8"))
        artifacts = data.get("artifacts")
        if isinstance(artifacts, list):
            return [entry for entry in artifacts if isinstance(entry, dict)]
        return []
    return artifact_entries_from_files(profile_id, GENERATED_ROOT)


def _duration(entry: dict[str, object]) -> float:
    value = entry.get("duration_seconds")
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return 0.0
    return 0.0


def _value(data: dict[str, Any], key: str, default: str = "UNKNOWN") -> str:
    value = data.get(key)
    if value is None:
        return default
    return str(value)


def _format_percent(value: float) -> str:
    return f"{value:.2f}"


def _format_duration(value: float) -> str:
    return str(round(value, 3))
