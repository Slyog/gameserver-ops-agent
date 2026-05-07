from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .artifact_index import artifact_entries_from_files, index_file_path
from .profile import ServerProfile
from .server import GENERATED_ROOT, _is_process_alive, _read_process_pid, health_state_file_path, process_file_path


def ops_report(profile: ServerProfile) -> str:
    summary = ops_summary(profile)
    current = _section(summary, "current")
    watch = _section(summary, "watch")
    contract = _section(summary, "recovery_contract")
    recovery = _section(summary, "latest_recovery")
    history = _section(summary, "recent_history")
    next_step = _section(summary, "next_step")

    lines = [
        "OPS REPORT",
        "----------",
        f"profile: {profile.id}",
        "",
        "CURRENT",
        "-------",
        f"current_state: {_value(current, 'current_state')}",
        f"latest_health: {_value(current, 'latest_health')}",
        f"process_running: {_value(current, 'process_running')}",
        "",
        "WATCH",
        "-----",
        f"observed_state: {_value(watch, 'observed_state')}",
        f"recommendation: {_value(watch, 'recommendation')}",
        f"reason: {_value(watch, 'reason')}",
        "",
        "RECOVERY CONTRACT",
        "-----------------",
        f"allowed_action: {_value(contract, 'allowed_action')}",
        f"eligible: {_value(contract, 'eligible')}",
        f"verification_required: {_value(contract, 'verification_required')}",
        "",
        "LATEST RECOVERY",
        "---------------",
        f"verification_result: {_value(recovery, 'verification_result')}",
        f"success: {_value(recovery, 'success')}",
        f"health_after: {_value(recovery, 'health_after')}",
        "",
        "RECENT HISTORY",
        "--------------",
        f"recent_failures: {_value(history, 'recent_failures')}",
        f"success_rate_last_5: {_value(history, 'success_rate_last_5')}",
        f"trend_summary: {_value(history, 'trend_summary')}",
        "",
        "NEXT STEP",
        "---------",
        f"recommended_next_step: {_value(next_step, 'recommended_next_step')}",
    ]
    return "\n".join(lines)


def ops_summary(profile: ServerProfile, generated_root: Path | None = None) -> dict[str, object]:
    root = GENERATED_ROOT if generated_root is None else generated_root
    health = _latest_health(profile, root)
    process_running = _process_running(profile, root)
    watch = _latest_json(root / profile.id / "watch-observations")
    contract_artifact = _latest_json(root / profile.id / "recovery-contracts")
    recovery = _latest_recovery(profile.id, root)
    plan_entries = _plan_entries(profile.id, root)
    latest_contract = _contract_payload(contract_artifact)

    current_state = _current_state(health, process_running, watch)
    recent_failures = _failed_count(plan_entries[:5])
    success_rate_last_5 = _format_rate(_success_rate(plan_entries[:5]))
    trend_summary = _trend_summary(plan_entries)
    next_step = _recommended_next_step(current_state, watch, latest_contract)
    return {
        "profile": profile.id,
        "current": {
            "current_state": current_state,
            "latest_health": health,
            "process_running": _bool(process_running),
        },
        "watch": {
            "observed_state": _value(watch, "observed_state"),
            "recommendation": _value(watch, "recommendation"),
            "reason": _value(watch, "reason"),
        },
        "recovery_contract": {
            "allowed_action": _value(latest_contract, "allowed_action"),
            "eligible": _value(latest_contract, "eligible"),
            "verification_required": _value(latest_contract, "verification_required"),
        },
        "latest_recovery": {
            "verification_result": _value(recovery, "verification_result"),
            "success": _value(recovery, "success"),
            "health_after": _value(recovery, "health_after"),
        },
        "recent_history": {
            "recent_failures": recent_failures,
            "success_rate_last_5": success_rate_last_5,
            "trend_summary": trend_summary,
        },
        "next_step": {
            "recommended_next_step": next_step,
        },
    }


def _latest_health(profile: ServerProfile, generated_root: Path) -> str:
    state_path = health_state_file_path(profile, generated_root)
    if not state_path.exists():
        return "UNKNOWN"
    data = json.loads(state_path.read_text(encoding="utf-8"))
    return _value(data, "state")


def _process_running(profile: ServerProfile, generated_root: Path) -> bool:
    path = process_file_path(profile, generated_root)
    if not path.exists():
        return False
    pid = _read_process_pid(path)
    return _is_process_alive(pid)


def _current_state(health: str, process_running: bool, watch: dict[str, object]) -> str:
    observed = _value(watch, "observed_state")
    if observed != "UNKNOWN":
        return observed
    if health == "READY" and process_running:
        return "healthy"
    if health == "READY" and not process_running:
        return "stopped"
    if process_running:
        return "starting"
    return "unknown"


def _latest_json(directory: Path) -> dict[str, object]:
    if not directory.exists():
        return {}
    paths = sorted(directory.glob("*.json"), key=lambda path: path.name, reverse=True)
    if not paths:
        return {}
    data = json.loads(paths[0].read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data
    return {}


def _latest_recovery(profile_id: str, generated_root: Path) -> dict[str, object]:
    recoveries_dir = generated_root / profile_id / "recoveries"
    index_path = recoveries_dir / "index.json"
    if index_path.exists():
        data = json.loads(index_path.read_text(encoding="utf-8"))
        artifacts = data.get("artifacts")
        if isinstance(artifacts, list) and artifacts:
            first = artifacts[0]
            if isinstance(first, dict):
                return first
    return _latest_json(recoveries_dir)


def _contract_payload(contract_artifact: dict[str, object]) -> dict[str, object]:
    contract = contract_artifact.get("contract")
    if isinstance(contract, dict):
        return contract
    return {}


def _plan_entries(profile_id: str, generated_root: Path) -> list[dict[str, object]]:
    index_path = index_file_path(profile_id, generated_root)
    if index_path.exists():
        data = json.loads(index_path.read_text(encoding="utf-8"))
        artifacts = data.get("artifacts")
        if isinstance(artifacts, list):
            return [entry for entry in artifacts if isinstance(entry, dict)]
        return []
    return artifact_entries_from_files(profile_id, generated_root)


def _failed_count(entries: list[dict[str, object]]) -> int:
    return sum(1 for entry in entries if _value(entry, "status") == "failed")


def _success_rate(entries: list[dict[str, object]]) -> float:
    if not entries:
        return 0.0
    successes = sum(1 for entry in entries if _value(entry, "status") == "success")
    return (successes / len(entries)) * 100


def _trend_summary(entries: list[dict[str, object]]) -> str:
    latest_5 = entries[:5]
    previous_5 = entries[5:10]
    if len(latest_5) < 5:
        return "insufficient_history"
    if len({_value(entry, "runtime_ended_in") for entry in latest_5}) > 2:
        return "unstable"
    latest_failures = _failed_count(latest_5)
    previous_failures = _failed_count(previous_5)
    if latest_failures > previous_failures:
        return "failures_increasing"
    if latest_failures < previous_failures:
        return "failures_decreasing"
    return "stable"


def _recommended_next_step(
    current_state: str,
    watch: dict[str, object],
    contract: dict[str, object],
) -> str:
    if contract.get("eligible") is True:
        return "supervised_recover_available"
    if current_state == "healthy":
        return "none"
    observed_state = _value(watch, "observed_state")
    recommendation = _value(watch, "recommendation")
    if observed_state == "unstable" or recommendation in {"inspect_logs", "investigate_runtime"}:
        return "inspect_logs"
    if observed_state == "unknown" or current_state == "unknown":
        return "manual_intervention"
    if recommendation == "restart_candidate":
        return "derive_recovery_contract"
    return "observe"


def _section(summary: dict[str, object], key: str) -> dict[str, object]:
    value = summary.get(key)
    if isinstance(value, dict):
        return value
    return {}


def _value(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return "UNKNOWN"
    return str(value)


def _format_rate(value: float) -> str:
    return f"{value:.1f}"


def _bool(value: bool) -> str:
    return str(value).lower()
