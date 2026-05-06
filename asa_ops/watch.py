from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .artifact_index import artifact_entries_from_files, index_file_path
from .profile import ServerProfile
from .server import (
    GENERATED_ROOT,
    _health_signal,
    _is_process_alive,
    _read_process_pid,
    events_file_path,
    health_state_file_path,
    process_file_path,
)


def watch_once(profile: ServerProfile) -> str:
    observation = _observation(profile)
    _write_observation(profile, observation)
    return "\n".join(
        [
            "[watch]",
            f"profile={profile.id}",
            f"observed_state={observation['observed_state']}",
            f"recommendation={observation['recommendation']}",
            f"reason={observation['reason']}",
        ]
    )


def _observation(profile: ServerProfile) -> dict[str, object]:
    timestamp = _now_timestamp()
    previous_state = _read_previous_state(profile)
    process_running = _tracked_process_running(profile)
    current_health = _current_health(profile, process_running)
    recent_transitions = _recent_health_transitions(profile)
    recent_entries = _artifact_entries(profile)[:5]
    recent_classifications = [_value(entry, "classification") for entry in recent_entries]
    recent_failures = sum(1 for entry in recent_entries if _value(entry, "status") == "failed")

    observed_state, recommendation, reason = _derive(
        process_running=process_running,
        current_health=current_health,
        previous_state=previous_state,
        recent_transitions=recent_transitions,
    )

    return {
        "timestamp": timestamp,
        "profile": profile.id,
        "observed_state": observed_state,
        "recommendation": recommendation,
        "reason": reason,
        "process_running": process_running,
        "current_health": current_health,
        "recent_transition_count": len(recent_transitions),
        "recent_classifications": recent_classifications,
        "recent_failures": recent_failures,
    }


def _current_health(profile: ServerProfile, process_running: bool) -> str:
    signal = _health_signal(profile)
    if signal == "READY":
        if process_running:
            return "READY"
        return "STOPPED"
    if signal == "NO_LOGS":
        return "NO_LOGS"
    if signal == "STARTING":
        return "STARTING"
    return "NOT_READY"


def _read_previous_state(profile: ServerProfile) -> str:
    state_path = health_state_file_path(profile, GENERATED_ROOT)
    if not state_path.exists():
        return "UNKNOWN"
    data = json.loads(state_path.read_text(encoding="utf-8"))
    state = data.get("state")
    if isinstance(state, str):
        return state
    return "UNKNOWN"


def _tracked_process_running(profile: ServerProfile) -> bool:
    process_path = process_file_path(profile, GENERATED_ROOT)
    if not process_path.exists():
        return False
    pid = _read_process_pid(process_path)
    return _is_process_alive(pid)


def _derive(
    process_running: bool,
    current_health: str,
    previous_state: str,
    recent_transitions: list[dict[str, object]],
) -> tuple[str, str, str]:
    if process_running and current_health == "READY":
        return "healthy", "none", "runtime currently READY and process active"

    if _ready_stopped_flapping(recent_transitions):
        return "unstable", "investigate_runtime", "recent READY and STOPPED transitions indicate runtime instability"

    if not process_running and previous_state == "READY" and _recent_stopped_transition(recent_transitions):
        return "stopped", "restart_candidate", "process stopped after previously READY runtime"

    if not process_running and current_health == "NO_LOGS":
        return "unknown", "observe", "no process tracked and logs are missing"

    if process_running and current_health in {"STARTING", "NOT_READY", "NO_LOGS", "STOPPED"}:
        return "starting", "observe", "process active but runtime is not READY yet"

    if current_health == "NOT_READY":
        return "not_ready", "inspect_logs", "runtime health signal is not READY"

    if current_health == "STOPPED":
        return "stopped", "restart_candidate", "tracked process is not running"

    return "unknown", "observe", "runtime state could not be determined from local truth"


def _recent_health_transitions(profile: ServerProfile) -> list[dict[str, object]]:
    events_path = events_file_path(profile, GENERATED_ROOT)
    if not events_path.exists():
        return []
    transitions = []
    for raw_line in events_path.read_text(encoding="utf-8").splitlines():
        event = json.loads(raw_line)
        if event.get("event") == "health_transition":
            transitions.append(event)
    return transitions[-10:]


def _recent_stopped_transition(transitions: list[dict[str, object]]) -> bool:
    return any(_value(transition, "to") == "STOPPED" for transition in transitions)


def _ready_stopped_flapping(transitions: list[dict[str, object]]) -> bool:
    states = [_value(transition, "to") for transition in transitions]
    signal_states = [state for state in states if state in {"READY", "STOPPED"}]
    if len(signal_states) < 3:
        return False
    alternations = 0
    for previous, current in zip(signal_states, signal_states[1:]):
        if previous != current:
            alternations += 1
    return alternations >= 2


def _artifact_entries(profile: ServerProfile) -> list[dict[str, object]]:
    index_path = index_file_path(profile.id, GENERATED_ROOT)
    if index_path.exists():
        data = json.loads(index_path.read_text(encoding="utf-8"))
        artifacts = data.get("artifacts")
        if isinstance(artifacts, list):
            return [entry for entry in artifacts if isinstance(entry, dict)]
        return []
    return artifact_entries_from_files(profile.id, GENERATED_ROOT)


def _write_observation(profile: ServerProfile, observation: dict[str, object]) -> Path:
    observations_dir = GENERATED_ROOT / profile.id / "watch-observations"
    observations_dir.mkdir(parents=True, exist_ok=True)
    path = observations_dir / f"{_timestamp_for_filename(str(observation['timestamp']))}.json"
    path.write_text(json.dumps(observation, indent=2) + "\n", encoding="utf-8")
    return path


def _value(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return "UNKNOWN"
    return str(value)


def _now_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _timestamp_for_filename(value: str) -> str:
    return value.replace(":", "-")
