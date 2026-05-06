from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .profile import ServerProfile
from .server import GENERATED_ROOT
from .watch import _observation


def recovery_contracts(profile: ServerProfile) -> str:
    current_observation = _observation(profile)
    source_watch_observation = _latest_watch_observation_path(profile)
    contract = _derive_contract(current_observation)
    artifact = {
        "contract_id": _contract_id(profile.id, str(contract["timestamp"])),
        "source_watch_observation": str(source_watch_observation) if source_watch_observation is not None else None,
        "derived_at": contract["timestamp"],
        "contract": contract,
    }
    _write_contract(profile, artifact)
    return "\n".join(
        [
            "[recovery-contract]",
            f"profile={profile.id}",
            f"classification={contract['classification']}",
            f"allowed_action={contract['allowed_action']}",
            f"verification_required={contract['verification_required']}",
            f"eligible={_bool(bool(contract['eligible']))}",
            f"reason={contract['reason']}",
        ]
    )


def _derive_contract(observation: dict[str, object]) -> dict[str, object]:
    observed_state = _value(observation, "observed_state")
    recommendation = _value(observation, "recommendation")
    classification = _classification(observation)
    allowed_action, verification_required, eligible, reason = _contract_terms(
        observed_state=observed_state,
        recommendation=recommendation,
        classification=classification,
    )
    return {
        "timestamp": _now_timestamp(),
        "profile": _value(observation, "profile"),
        "observed_state": observed_state,
        "recommendation": recommendation,
        "classification": classification,
        "allowed_action": allowed_action,
        "verification_required": verification_required,
        "eligible": eligible,
        "reason": reason,
    }


def _classification(observation: dict[str, object]) -> str:
    observed_state = _value(observation, "observed_state")
    recommendation = _value(observation, "recommendation")
    if observed_state == "healthy":
        return "healthy"
    recent_classifications = observation.get("recent_classifications")
    if isinstance(recent_classifications, list):
        for value in recent_classifications:
            if value == "failed_after_ready":
                return "failed_after_ready"
        for value in recent_classifications:
            if isinstance(value, str) and value not in {"UNKNOWN", "null", ""}:
                if observed_state == "stopped" and recommendation == "restart_candidate":
                    return "runtime_stopped"
                return value
    if observed_state == "stopped":
        return "runtime_stopped"
    return observed_state


def _contract_terms(
    observed_state: str,
    recommendation: str,
    classification: str,
) -> tuple[str, str, bool, str]:
    if observed_state == "healthy" and recommendation == "none":
        return "none", "none", False, "no recovery action required"
    if classification == "failed_after_ready":
        return "restart_once", "health_ready", True, "runtime failed after previously READY state"
    if observed_state == "stopped" and recommendation == "restart_candidate" and classification == "runtime_stopped":
        return "restart_once", "health_ready", True, "runtime stopped after previously READY state"
    if observed_state == "unstable":
        return "inspect_logs", "none", False, "runtime instability requires log inspection"
    if observed_state == "unknown":
        return "manual_intervention", "none", False, "runtime state is unknown"
    if recommendation == "inspect_logs" or observed_state == "not_ready":
        return "inspect_logs", "health_not_ready", False, "runtime is not READY and logs should be inspected"
    return "none", "none", False, "no eligible recovery contract"


def _latest_watch_observation_path(profile: ServerProfile) -> Path | None:
    observations_dir = GENERATED_ROOT / profile.id / "watch-observations"
    if not observations_dir.exists():
        return None
    paths = sorted(observations_dir.glob("*.json"), key=lambda path: path.name, reverse=True)
    if not paths:
        return None
    return paths[0]


def _write_contract(profile: ServerProfile, artifact: dict[str, object]) -> Path:
    contracts_dir = GENERATED_ROOT / profile.id / "recovery-contracts"
    contracts_dir.mkdir(parents=True, exist_ok=True)
    stem = _timestamp_for_filename(str(artifact["derived_at"]))
    path = contracts_dir / f"{stem}.json"
    suffix = 1
    while path.exists():
        path = contracts_dir / f"{stem}-{suffix}.json"
        suffix += 1
    path.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    return path


def _contract_id(profile_id: str, timestamp: str) -> str:
    return f"{profile_id}-{_timestamp_for_filename(timestamp)}"


def _value(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return "UNKNOWN"
    return str(value)


def _now_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _timestamp_for_filename(value: str) -> str:
    return value.replace(":", "-")


def _bool(value: bool) -> str:
    return str(value).lower()
