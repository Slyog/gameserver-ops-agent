from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .server import GENERATED_ROOT, events_file_path


def recovery_history(
    profile_id: str,
    success: bool | None = None,
    verification_result: str | None = None,
    limit: int | None = None,
) -> str:
    entries = _entries(profile_id)
    matches = [
        entry
        for entry in entries
        if _matches(entry, success=success, verification_result=verification_result)
    ]
    if limit is not None:
        matches = matches[:limit]
    if not matches:
        return f"[recovery-history] profile={profile_id} -> no matching recovery executions found"

    lines = ["[recovery-history]"]
    for entry in matches:
        lines.extend(
            [
                _value(entry, "timestamp"),
                f"action={_value(entry, 'executed_action')}",
                f"verification={_value(entry, 'verification_result')}",
                f"success={_value(entry, 'success')}",
                f"contract_id={_value(entry, 'contract_id')}",
                f"health_after={_value(entry, 'health_after')}",
                f"reason={_value(entry, 'reason')}",
            ]
        )
    return "\n".join(lines)


def replay_recovery(recovery_artifact: str | Path) -> str:
    artifact_path = Path(recovery_artifact)
    recovery = json.loads(artifact_path.read_text(encoding="utf-8"))
    profile_id = artifact_path.parent.parent.name
    contract = _contract_artifact(profile_id, _value(recovery, "contract_id"))
    events = _recovery_events(profile_id, _value(recovery, "recovery_id"))

    lines = [
        "[replay-recovery]",
        f"recovery_id={_value(recovery, 'recovery_id')}",
        f"contract_id={_value(recovery, 'contract_id')}",
        f"action={_value(recovery, 'executed_action')}",
        "",
        "contract:",
        f"allowed_action={_contract_value(contract, 'allowed_action')}",
        f"eligible={_contract_value(contract, 'eligible')}",
        f"verification_required={_contract_value(contract, 'verification_required')}",
        "",
        "events:",
    ]
    if events:
        lines.extend(f"- {_value(event, 'event')}" for event in events)
    else:
        lines.append("- none")
    lines.extend(
        [
            "",
            f"verification_result={_value(recovery, 'verification_result')}",
            f"health_after={_value(recovery, 'health_after')}",
            f"process_running_after={_value(recovery, 'process_running_after')}",
            f"success={_value(recovery, 'success')}",
            f"reason={_value(recovery, 'reason')}",
        ]
    )
    return "\n".join(lines)


def _entries(profile_id: str) -> list[dict[str, object]]:
    recoveries_dir = GENERATED_ROOT / profile_id / "recoveries"
    index_path = recoveries_dir / "index.json"
    if index_path.exists():
        data = json.loads(index_path.read_text(encoding="utf-8"))
        artifacts = data.get("artifacts")
        if isinstance(artifacts, list):
            return [entry for entry in artifacts if isinstance(entry, dict)]
        return []
    if not recoveries_dir.exists():
        return []
    return [_entry_from_artifact(path) for path in _recovery_paths(recoveries_dir)]


def _entry_from_artifact(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "artifact": path.name,
        "timestamp": data.get("timestamp"),
        "executed_action": data.get("executed_action"),
        "verification_result": data.get("verification_result"),
        "success": data.get("success"),
        "contract_id": data.get("contract_id"),
        "reason": data.get("reason"),
        "health_after": data.get("health_after"),
        "recovery_id": data.get("recovery_id"),
    }


def _recovery_paths(recoveries_dir: Path) -> list[Path]:
    paths = [path for path in recoveries_dir.glob("*.json") if path.name != "index.json"]
    return sorted(paths, key=lambda path: path.name, reverse=True)


def _matches(entry: dict[str, object], success: bool | None, verification_result: str | None) -> bool:
    if success is not None and entry.get("success") is not success:
        return False
    if verification_result is not None and _value(entry, "verification_result") != verification_result:
        return False
    return True


def _contract_artifact(profile_id: str, contract_id: str) -> dict[str, object]:
    contracts_dir = GENERATED_ROOT / profile_id / "recovery-contracts"
    if not contracts_dir.exists():
        return {}
    for path in sorted(contracts_dir.glob("*.json"), key=lambda item: item.name, reverse=True):
        data = json.loads(path.read_text(encoding="utf-8"))
        if _value(data, "contract_id") == contract_id:
            return data
    return {}


def _contract_value(contract_artifact: dict[str, object], key: str) -> str:
    contract = contract_artifact.get("contract")
    if isinstance(contract, dict):
        return _value(contract, key)
    return "UNKNOWN"


def _recovery_events(profile_id: str, recovery_id: str) -> list[dict[str, object]]:
    events_path = events_file_path(_ProfileRef(profile_id), GENERATED_ROOT)
    if not events_path.exists():
        return []
    events = []
    for raw_line in events_path.read_text(encoding="utf-8").splitlines():
        event = json.loads(raw_line)
        if _value(event, "recovery_id") == recovery_id:
            events.append(event)
    return events


def _value(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return "UNKNOWN"
    return str(value)


class _ProfileRef:
    def __init__(self, profile_id: str):
        self.id = profile_id
