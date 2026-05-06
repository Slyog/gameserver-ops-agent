from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .profile import ServerProfile
from .server import (
    GENERATED_ROOT,
    _health_signal,
    _is_process_alive,
    _read_process_pid,
    events_file_path,
    process_file_path,
    start_server,
    stop_server,
)


def recover(profile: ServerProfile) -> str:
    contract_artifact = _latest_contract(profile)
    if contract_artifact is None:
        result = _result(
            profile=profile,
            contract_id=None,
            executed_action="none",
            verification_result="recovery_skipped",
            health_after="UNKNOWN",
            process_running_after=False,
            success=False,
            reason="no recovery contract found",
        )
        _append_recovery_event(profile, "recovery_skipped", result)
        _write_recovery(profile, result)
        return _render(profile.id, result)

    contract = _contract_payload(contract_artifact)
    contract_id = _value(contract_artifact, "contract_id")
    allowed_action = _value(contract, "allowed_action")

    if contract.get("eligible") is not True:
        result = _result(
            profile=profile,
            contract_id=contract_id,
            executed_action="none",
            verification_result="recovery_not_allowed",
            health_after="UNKNOWN",
            process_running_after=False,
            success=False,
            reason="latest contract not eligible",
        )
        _append_recovery_event(profile, "recovery_skipped", result)
        _write_recovery(profile, result)
        return _render(profile.id, result)

    if allowed_action != "restart_once":
        result = _result(
            profile=profile,
            contract_id=contract_id,
            executed_action="none",
            verification_result="recovery_skipped",
            health_after="UNKNOWN",
            process_running_after=False,
            success=False,
            reason="latest contract action is not supported",
        )
        _append_recovery_event(profile, "recovery_skipped", result)
        _write_recovery(profile, result)
        return _render(profile.id, result)

    result = _execute_restart_once(profile, contract_id)
    _write_recovery(profile, result)
    return _render(profile.id, result)


def _execute_restart_once(profile: ServerProfile, contract_id: str) -> dict[str, object]:
    started = _result(
        profile=profile,
        contract_id=contract_id,
        executed_action="restart_once",
        verification_result="recovery_started",
        health_after="UNKNOWN",
        process_running_after=False,
        success=False,
        reason="restart_once recovery started",
    )
    _append_recovery_event(profile, "recovery_started", started)

    try:
        stop_server(profile)
        start_server(profile)
    except Exception:
        health_after, process_running_after = _verification_state(profile)
        result = _result(
            profile=profile,
            contract_id=contract_id,
            executed_action="restart_once",
            verification_result="recovery_failed",
            health_after=health_after,
            process_running_after=process_running_after,
            success=False,
            reason="restart_once action failed before READY verification",
        )
        _append_recovery_event(profile, "recovery_failed", result)
        return result

    health_after, process_running_after = _verification_state(profile)
    if health_after == "READY" and process_running_after:
        result = _result(
            profile=profile,
            contract_id=contract_id,
            executed_action="restart_once",
            verification_result="recovery_succeeded",
            health_after=health_after,
            process_running_after=process_running_after,
            success=True,
            reason="runtime returned to READY state",
        )
        _append_recovery_event(profile, "recovery_verified", result)
        return result

    result = _result(
        profile=profile,
        contract_id=contract_id,
        executed_action="restart_once",
        verification_result="recovery_failed",
        health_after=health_after,
        process_running_after=process_running_after,
        success=False,
        reason="runtime failed READY verification",
    )
    _append_recovery_event(profile, "recovery_failed", result)
    return result


def _verification_state(profile: ServerProfile) -> tuple[str, bool]:
    process_running = _tracked_process_running(profile)
    signal = _health_signal(profile)
    if signal == "READY" and process_running:
        return "READY", process_running
    if signal == "READY":
        return "STOPPED", process_running
    if signal == "NO_LOGS":
        return "NO_LOGS", process_running
    if signal == "STARTING":
        return "STARTING", process_running
    return "NOT_READY", process_running


def _tracked_process_running(profile: ServerProfile) -> bool:
    process_path = process_file_path(profile, GENERATED_ROOT)
    if not process_path.exists():
        return False
    pid = _read_process_pid(process_path)
    return _is_process_alive(pid)


def _latest_contract(profile: ServerProfile) -> dict[str, object] | None:
    contracts_dir = GENERATED_ROOT / profile.id / "recovery-contracts"
    if not contracts_dir.exists():
        return None
    paths = sorted(contracts_dir.glob("*.json"), key=lambda path: path.name, reverse=True)
    if not paths:
        return None
    return json.loads(paths[0].read_text(encoding="utf-8"))


def _contract_payload(contract_artifact: dict[str, object]) -> dict[str, object]:
    contract = contract_artifact.get("contract")
    if isinstance(contract, dict):
        return contract
    return {}


def _result(
    profile: ServerProfile,
    contract_id: str | None,
    executed_action: str,
    verification_result: str,
    health_after: str,
    process_running_after: bool,
    success: bool,
    reason: str,
) -> dict[str, object]:
    timestamp = _now_timestamp()
    return {
        "recovery_id": f"{profile.id}-{_timestamp_for_filename(timestamp)}",
        "timestamp": timestamp,
        "contract_id": contract_id,
        "executed_action": executed_action,
        "verification_result": verification_result,
        "health_after": health_after,
        "process_running_after": process_running_after,
        "success": success,
        "reason": reason,
    }


def _write_recovery(profile: ServerProfile, result: dict[str, object]) -> Path:
    recoveries_dir = GENERATED_ROOT / profile.id / "recoveries"
    recoveries_dir.mkdir(parents=True, exist_ok=True)
    stem = _timestamp_for_filename(str(result["timestamp"]))
    path = recoveries_dir / f"{stem}.json"
    suffix = 1
    while path.exists():
        path = recoveries_dir / f"{stem}-{suffix}.json"
        suffix += 1
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    _write_recovery_index(profile)
    return path


def _write_recovery_index(profile: ServerProfile) -> Path:
    recoveries_dir = GENERATED_ROOT / profile.id / "recoveries"
    recoveries_dir.mkdir(parents=True, exist_ok=True)
    artifacts = []
    for path in _recovery_artifact_paths(recoveries_dir):
        data = json.loads(path.read_text(encoding="utf-8"))
        artifacts.append(_index_entry(path.name, data))
    index = {
        "profile": profile.id,
        "generated_at": _now_timestamp(),
        "artifacts": artifacts,
    }
    index_path = recoveries_dir / "index.json"
    index_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    return index_path


def _recovery_artifact_paths(recoveries_dir: Path) -> list[Path]:
    paths = [path for path in recoveries_dir.glob("*.json") if path.name != "index.json"]
    return sorted(paths, key=lambda path: path.name, reverse=True)


def _index_entry(artifact: str, data: dict[str, object]) -> dict[str, object]:
    return {
        "artifact": artifact,
        "timestamp": data.get("timestamp"),
        "executed_action": data.get("executed_action"),
        "verification_result": data.get("verification_result"),
        "success": data.get("success"),
        "contract_id": data.get("contract_id"),
        "reason": data.get("reason"),
        "health_after": data.get("health_after"),
        "recovery_id": data.get("recovery_id"),
    }


def _append_recovery_event(profile: ServerProfile, event_name: str, result: dict[str, object]) -> None:
    events_path = events_file_path(profile, GENERATED_ROOT)
    events_path.parent.mkdir(parents=True, exist_ok=True)
    event = {
        "event": event_name,
        "profile": profile.id,
        "timestamp": _now_timestamp(),
        "recovery_id": result["recovery_id"],
        "contract_id": result["contract_id"],
        "verification_result": result["verification_result"],
    }
    with events_path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event, separators=(",", ":")) + "\n")


def _render(profile_id: str, result: dict[str, object]) -> str:
    lines = [
        "[recover]",
        f"profile={profile_id}",
    ]
    if result["executed_action"] != "none":
        lines.append(f"action={result['executed_action']}")
    lines.extend(
        [
            f"verification={result['verification_result']}",
            f"reason={result['reason']}",
        ]
    )
    return "\n".join(lines)


def _value(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return "UNKNOWN"
    return str(value)


def _now_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _timestamp_for_filename(value: str) -> str:
    return value.replace(":", "-")
