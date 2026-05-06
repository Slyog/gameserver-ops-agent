from __future__ import annotations

import json
from typing import Any

from .artifact_index import artifact_entries_from_files, index_file_path
from .server import GENERATED_ROOT


QUERY_FIELDS = [
    "artifact",
    "started_at",
    "status",
    "classification",
    "runtime_ended_in",
    "duration_seconds",
]


def query_runs(
    profile_id: str,
    status: str | None = None,
    classification: str | None = None,
    ended_in: str | None = None,
    limit: int | None = None,
) -> str:
    entries = _entries(profile_id)
    matches = [
        entry
        for entry in entries
        if _matches(entry, status=status, classification=classification, ended_in=ended_in)
    ]
    if limit is not None:
        matches = matches[:limit]

    if not matches:
        return f"[query-runs] profile={profile_id} -> no matching plan runs"

    lines = ["PLAN RUNS", "---------", _header()]
    lines.extend(_row(entry) for entry in matches)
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


def _matches(
    entry: dict[str, object],
    status: str | None,
    classification: str | None,
    ended_in: str | None,
) -> bool:
    if status is not None and _value(entry, "status") != status:
        return False
    if classification is not None and _value(entry, "classification") != classification:
        return False
    if ended_in is not None and _value(entry, "runtime_ended_in") != ended_in:
        return False
    return True


def _header() -> str:
    return " | ".join(QUERY_FIELDS)


def _row(entry: dict[str, object]) -> str:
    return " | ".join(_value(entry, field) for field in QUERY_FIELDS)


def _value(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return "null"
    return str(value)
