from __future__ import annotations

import json
from typing import Any

from .artifact_index import artifact_entries_from_files, index_file_path
from .server import GENERATED_ROOT


def runtime_trends(profile_id: str) -> str:
    entries = _entries(profile_id)
    if not entries:
        return "no persisted runtime history found"

    latest_5 = entries[:5]
    latest_10 = entries[:10]
    previous_5 = entries[5:10]
    latest = entries[0]

    failed_latest_5 = _failed_count(latest_5)
    failed_previous_5 = _failed_count(previous_5)

    lines = [
        "RUNTIME TRENDS",
        "--------------",
        f"profile: {profile_id}",
        "",
        "LATEST",
        "------",
        f"status: {_value(latest, 'status')}",
        f"classification: {_value(latest, 'classification')}",
        f"runtime_end_state: {_runtime_end_state(latest)}",
        "",
        "STREAKS",
        "-------",
        f"consecutive_successes: {_leading_count(entries, 'success')}",
        f"consecutive_failures: {_leading_count(entries, 'failed')}",
        "",
        "RECENT SUCCESS RATES",
        "--------------------",
        f"success_rate_last_5: {_format_rate(_success_rate(latest_5))}",
        f"success_rate_last_10: {_format_rate(_success_rate(latest_10))}",
        "",
        "HEALTH FAILURES",
        "---------------",
        f"health_check_failures_last_5: {_health_check_failures(latest_5)}",
        f"health_check_failures_last_10: {_health_check_failures(latest_10)}",
        "",
        "TREND SIGNALS",
        "-------------",
        f"failures_increasing: {_bool(failed_latest_5 > failed_previous_5)}",
        f"failures_decreasing: {_bool(failed_latest_5 < failed_previous_5)}",
        f"stable_success_pattern: {_bool(len(latest_5) == 5 and _success_count(latest_5) == 5)}",
        f"unstable_runtime_pattern: {_bool(len({_runtime_end_state(entry) for entry in latest_5}) > 2)}",
    ]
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


def _leading_count(entries: list[dict[str, object]], status: str) -> int:
    count = 0
    for entry in entries:
        if _value(entry, "status") != status:
            break
        count += 1
    return count


def _success_rate(entries: list[dict[str, object]]) -> float:
    if not entries:
        return 0.0
    return (_success_count(entries) / len(entries)) * 100


def _success_count(entries: list[dict[str, object]]) -> int:
    return sum(1 for entry in entries if _value(entry, "status") == "success")


def _failed_count(entries: list[dict[str, object]]) -> int:
    return sum(1 for entry in entries if _value(entry, "status") == "failed")


def _health_check_failures(entries: list[dict[str, object]]) -> int:
    return sum(1 for entry in entries if _value(entry, "classification") == "health_check_failed")


def _runtime_end_state(entry: dict[str, object]) -> str:
    return _value(entry, "runtime_ended_in")


def _value(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return "UNKNOWN"
    return str(value)


def _format_rate(value: float) -> str:
    return f"{value:.1f}"


def _bool(value: bool) -> str:
    return str(value).lower()
