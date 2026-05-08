from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .server import GENERATED_ROOT


DEMO_TIMESTAMPS = {
    "server_started": "2026-05-07T10:00:00Z",
    "server_ready": "2026-05-07T10:00:10Z",
    "ready_transition": "2026-05-07T10:00:12Z",
    "server_stopped": "2026-05-07T10:04:00Z",
    "stopped_transition": "2026-05-07T10:04:02Z",
    "watch": "2026-05-07T10:04:05Z",
    "contract": "2026-05-07T10:04:08Z",
    "recovery_started": "2026-05-07T10:04:12Z",
    "recovery_verified": "2026-05-07T10:04:22Z",
    "final_health": "2026-05-07T10:04:24Z",
    "snapshot": "2026-05-07T10:04:30Z",
}


def demo_seed(profile_id: str) -> str:
    profile_root = GENERATED_ROOT / profile_id
    profile_root.mkdir(parents=True, exist_ok=True)

    contract_id = f"{profile_id}-demo-contract"
    recovery_id = f"{profile_id}-demo-recovery"

    _append_events(profile_id, profile_root, contract_id, recovery_id)
    _write_json(profile_root / "health-state.json", {"state": "READY"})
    watch_path = _write_watch(profile_id, profile_root)
    contract_path = _write_contract(profile_id, profile_root, contract_id, watch_path)
    recovery_path = _write_recovery(profile_id, profile_root, contract_id, recovery_id)
    snapshot_path = _write_snapshot(profile_id, profile_root, contract_id, recovery_id)
    _write_recovery_index(profile_id, profile_root)
    _write_snapshot_index(profile_id, profile_root)

    return "\n".join(
        [
            "[demo-seed]",
            f"profile={profile_id}",
            f"events={profile_root / 'events.jsonl'}",
            f"health_state={profile_root / 'health-state.json'}",
            f"watch_observation={watch_path}",
            f"recovery_contract={contract_path}",
            f"recovery_artifact={recovery_path}",
            f"snapshot={snapshot_path}",
        ]
    )


def _append_events(profile_id: str, profile_root: Path, contract_id: str, recovery_id: str) -> None:
    events_path = profile_root / "events.jsonl"
    events = [
        {
            "event": "server_started",
            "profile": profile_id,
            "timestamp": DEMO_TIMESTAMPS["server_started"],
        },
        {
            "event": "server_ready",
            "profile": profile_id,
            "timestamp": DEMO_TIMESTAMPS["server_ready"],
        },
        {
            "event": "health_transition",
            "profile": profile_id,
            "timestamp": DEMO_TIMESTAMPS["ready_transition"],
            "from": "UNKNOWN",
            "to": "READY",
            "reason": "demo_ready",
        },
        {
            "event": "server_stopped",
            "profile": profile_id,
            "timestamp": DEMO_TIMESTAMPS["server_stopped"],
            "reason": "demo_crash_like_stop",
        },
        {
            "event": "health_transition",
            "profile": profile_id,
            "timestamp": DEMO_TIMESTAMPS["stopped_transition"],
            "from": "READY",
            "to": "STOPPED",
            "reason": "demo_process_missing",
        },
        {
            "event": "recovery_started",
            "profile": profile_id,
            "timestamp": DEMO_TIMESTAMPS["recovery_started"],
            "recovery_id": recovery_id,
            "contract_id": contract_id,
            "verification_result": "recovery_started",
        },
        {
            "event": "recovery_verified",
            "profile": profile_id,
            "timestamp": DEMO_TIMESTAMPS["recovery_verified"],
            "recovery_id": recovery_id,
            "contract_id": contract_id,
            "verification_result": "recovery_succeeded",
        },
        {
            "event": "health_transition",
            "profile": profile_id,
            "timestamp": DEMO_TIMESTAMPS["final_health"],
            "from": "STOPPED",
            "to": "READY",
            "reason": "demo_recovery_verified",
        },
        {
            "event": "snapshot_created",
            "profile": profile_id,
            "timestamp": DEMO_TIMESTAMPS["snapshot"],
        },
    ]
    with events_path.open("a", encoding="utf-8") as file:
        for event in events:
            file.write(json.dumps(event, separators=(",", ":")) + "\n")


def _write_watch(profile_id: str, profile_root: Path) -> Path:
    return _write_artifact(
        profile_root / "watch-observations",
        DEMO_TIMESTAMPS["watch"],
        {
            "timestamp": DEMO_TIMESTAMPS["watch"],
            "profile": profile_id,
            "observed_state": "stopped",
            "recommendation": "restart_candidate",
            "reason": "demo runtime stopped after previously READY state",
            "process_running": False,
            "current_health": "STOPPED",
            "recent_transition_count": 2,
            "recent_classifications": ["runtime_stopped"],
            "recent_failures": 1,
        },
    )


def _write_contract(profile_id: str, profile_root: Path, contract_id: str, watch_path: Path) -> Path:
    return _write_artifact(
        profile_root / "recovery-contracts",
        DEMO_TIMESTAMPS["contract"],
        {
            "contract_id": contract_id,
            "source_watch_observation": str(watch_path),
            "derived_at": DEMO_TIMESTAMPS["contract"],
            "contract": {
                "timestamp": DEMO_TIMESTAMPS["contract"],
                "profile": profile_id,
                "observed_state": "stopped",
                "recommendation": "restart_candidate",
                "classification": "runtime_stopped",
                "allowed_action": "restart_once",
                "verification_required": "health_ready",
                "eligible": True,
                "reason": "demo recovery contract for stopped runtime",
            },
        },
    )


def _write_recovery(profile_id: str, profile_root: Path, contract_id: str, recovery_id: str) -> Path:
    return _write_artifact(
        profile_root / "recoveries",
        DEMO_TIMESTAMPS["recovery_verified"],
        {
            "recovery_id": recovery_id,
            "timestamp": DEMO_TIMESTAMPS["recovery_verified"],
            "contract_id": contract_id,
            "executed_action": "restart_once",
            "verification_result": "recovery_succeeded",
            "health_after": "READY",
            "process_running_after": True,
            "success": True,
            "reason": "demo runtime returned to READY state",
        },
    )


def _write_snapshot(profile_id: str, profile_root: Path, contract_id: str, recovery_id: str) -> Path:
    snapshot_id = f"{profile_id}-{_timestamp_for_filename(DEMO_TIMESTAMPS['snapshot'])}"
    return _write_artifact(
        profile_root / "snapshots",
        DEMO_TIMESTAMPS["snapshot"],
        {
            "metadata": {
                "snapshot_id": snapshot_id,
                "timestamp": DEMO_TIMESTAMPS["snapshot"],
                "profile": profile_id,
            },
            "current_runtime": {
                "current_state": "healthy",
                "latest_health": "READY",
                "process_running": "true",
            },
            "watch": {
                "observed_state": "stopped",
                "recommendation": "restart_candidate",
                "reason": "demo runtime stopped after previously READY state",
            },
            "recovery_contract": {
                "allowed_action": "restart_once",
                "eligible": "True",
                "verification_required": "health_ready",
            },
            "latest_recovery": {
                "verification_result": "recovery_succeeded",
                "success": "True",
                "health_after": "READY",
            },
            "recent_history": {
                "recent_failures": 0,
                "success_rate_last_5": "100.0",
                "trend_summary": "stable",
            },
            "transitions": {
                "recent_transition_count": 3,
                "latest_transition": {
                    "event": "health_transition",
                    "profile": profile_id,
                    "timestamp": DEMO_TIMESTAMPS["final_health"],
                    "from": "STOPPED",
                    "to": "READY",
                    "reason": "demo_recovery_verified",
                },
            },
            "next_step": {
                "recommended_next_step": "none",
            },
            "demo": {
                "contract_id": contract_id,
                "recovery_id": recovery_id,
            },
        },
    )


def _write_recovery_index(profile_id: str, profile_root: Path) -> Path:
    recoveries_dir = profile_root / "recoveries"
    artifacts = []
    for path in _artifact_paths(recoveries_dir):
        data = _read_json(path)
        artifacts.append(
            {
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
        )
    return _write_json(
        recoveries_dir / "index.json",
        {
            "profile": profile_id,
            "generated_at": DEMO_TIMESTAMPS["snapshot"],
            "artifacts": artifacts,
        },
    )


def _write_snapshot_index(profile_id: str, profile_root: Path) -> Path:
    snapshots_dir = profile_root / "snapshots"
    artifacts = []
    for path in _artifact_paths(snapshots_dir):
        data = _read_json(path)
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
    return _write_json(
        snapshots_dir / "index.json",
        {
            "profile": profile_id,
            "generated_at": DEMO_TIMESTAMPS["snapshot"],
            "artifacts": artifacts,
        },
    )


def _write_artifact(directory: Path, timestamp: str, data: dict[str, object]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{_timestamp_for_filename(timestamp)}.json"
    suffix = 1
    while path.exists():
        path = directory / f"{_timestamp_for_filename(timestamp)}-{suffix}.json"
        suffix += 1
    return _write_json(path, data)


def _write_json(path: Path, data: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def _read_json(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data
    return {}


def _artifact_paths(directory: Path) -> list[Path]:
    paths = [path for path in directory.glob("*.json") if path.name != "index.json"]
    return sorted(paths, key=lambda path: path.name, reverse=True)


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


def _timestamp_for_filename(value: str) -> str:
    return value.replace(":", "-")
