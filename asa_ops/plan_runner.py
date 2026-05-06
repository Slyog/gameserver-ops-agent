from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .artifact_index import rebuild_index
from .profile import ServerProfile, load_profile
from .server import GENERATED_ROOT, doctor_profile, generate_config, generate_start_script, health_server, read_logs, start_server, status_server, stop_server, timeline_server


ALLOWED_STEPS = {
    "doctor",
    "generate",
    "config",
    "start",
    "status",
    "logs",
    "health",
    "timeline",
    "stop",
}


class PlanRunFailed(RuntimeError):
    def __init__(self, output: str):
        super().__init__(output)
        self.output = output


def run_plan(plan_path: str | Path) -> str:
    display_path = str(plan_path)
    plan = _load_plan(Path(plan_path))
    profile = load_profile(plan["profile"])
    steps = plan["steps"]
    started_at = _now()

    lines = [
        f"[plan] loaded {display_path}",
        f"[plan] profile={profile.id}",
    ]

    total = len(steps)
    step_results = []
    for index, step in enumerate(steps, start=1):
        lines.append(f"[step {index}/{total}] {step}")
        try:
            output = _execute_step(profile, step)
        except Exception:
            step_results.append({"name": step, "status": "failed"})
            _write_plan_result(display_path, profile.id, "failed", started_at, step_results, failed_step=step, reason="step_failed")
            lines.append(f"[plan] failed at step {index}: {step}")
            raise PlanRunFailed("\n".join(lines))
        if output:
            lines.append(output)
        reason = _failure_reason_for_step(profile, step, output)
        if reason is not None:
            step_results.append({"name": step, "status": "failed"})
            _write_plan_result(display_path, profile.id, "failed", started_at, step_results, failed_step=step, reason=reason)
            lines.append(f"[plan] failed at step {index}: {step}")
            raise PlanRunFailed("\n".join(lines))
        step_results.append({"name": step, "status": "ok"})

    _write_plan_result(display_path, profile.id, "completed", started_at, step_results)
    lines.append("[plan] completed")
    return "\n".join(lines)


def _load_plan(path: Path) -> dict[str, object]:
    if not path.exists():
        raise ValueError(f"plan file not found: {path}")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid plan file: {path}") from exc

    if not isinstance(data, dict):
        raise ValueError("invalid plan: root must be an object")

    profile = data.get("profile")
    if not isinstance(profile, str) or not profile:
        raise ValueError("invalid plan: profile must be a non-empty string")

    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("invalid plan: steps must be a non-empty list")
    if not all(isinstance(step, str) and step for step in steps):
        raise ValueError("invalid plan: every step must be a non-empty string")

    for step in steps:
        if step not in ALLOWED_STEPS:
            raise ValueError(f"unknown plan step: {step}")

    return {
        "profile": profile,
        "steps": steps,
    }


def _execute_step(profile: ServerProfile, step: str) -> str:
    if step == "doctor":
        return doctor_profile(profile)
    if step == "generate":
        script_path = generate_start_script(profile)
        return f"[generate] profile={profile.id} -> wrote {script_path}"
    if step == "config":
        generate_config(profile)
        return f"[config] profile={profile.id} -> wrote GameUserSettings.ini"
    if step == "start":
        return start_server(profile)
    if step == "status":
        return status_server(profile)
    if step == "logs":
        return read_logs(profile)
    if step == "health":
        return health_server(profile)
    if step == "timeline":
        return timeline_server(profile)
    if step == "stop":
        return stop_server(profile)
    raise ValueError(f"unknown plan step: {step}")


def _failure_reason_for_step(profile: ServerProfile, step: str, output: str) -> str | None:
    if step != "health":
        return None
    if output.endswith("-> READY"):
        if "-> running " not in status_server(profile):
            return "health_not_ready"
        return None
    if output.endswith("-> STARTING"):
        return "health_not_ready"
    if output.endswith("-> NOT READY"):
        return "health_not_ready"
    if output.endswith("-> no logs available"):
        return "health_not_ready"
    return "health_not_ready"


def _write_plan_result(
    plan_path: str,
    profile_id: str,
    status: str,
    started_at: datetime,
    steps: list[dict[str, str]],
    failed_step: str | None = None,
    reason: str | None = None,
) -> Path:
    completed_at = _now()
    observed_transitions = _observed_transitions(profile_id, started_at, completed_at)
    runtime_summary = _runtime_summary(observed_transitions)
    failure_summary = _failure_summary(status, failed_step, reason, runtime_summary)
    result = {
        "plan": plan_path,
        "profile": profile_id,
        "status": status,
        "started_at": _format_timestamp(started_at),
        "completed_at": _format_timestamp(completed_at),
        "duration_seconds": round((completed_at - started_at).total_seconds(), 3),
        "observed_transitions": observed_transitions,
        "runtime_summary": runtime_summary,
        "failure_summary": failure_summary,
        "outcome": _outcome(runtime_summary, failure_summary),
    }
    if failed_step is not None:
        result["failed_step"] = failed_step
    if reason is not None:
        result["reason"] = reason
    result["steps"] = steps

    result_dir = GENERATED_ROOT / profile_id / "plan-runs"
    result_dir.mkdir(parents=True, exist_ok=True)
    result_path = result_dir / f"{_timestamp_for_filename(started_at)}.json"
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    rebuild_index(profile_id, GENERATED_ROOT)
    return result_path


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _observed_transitions(profile_id: str, started_at: datetime, completed_at: datetime) -> list[dict[str, str]]:
    events_path = GENERATED_ROOT / profile_id / "events.jsonl"
    if not events_path.exists():
        return []

    transitions = []
    for raw_line in events_path.read_text(encoding="utf-8").splitlines():
        event = json.loads(raw_line)
        if event.get("event") != "health_transition":
            continue
        timestamp = event.get("timestamp")
        if not isinstance(timestamp, str):
            continue
        event_time = _parse_timestamp(timestamp)
        if started_at <= event_time <= completed_at:
            transitions.append(
                {
                    "timestamp": timestamp,
                    "from": str(event.get("from", "")),
                    "to": str(event.get("to", "")),
                    "reason": str(event.get("reason", "")),
                }
            )
    return transitions


def _runtime_summary(observed_transitions: list[dict[str, str]]) -> dict[str, object]:
    if observed_transitions:
        started_in = observed_transitions[0]["from"]
        ended_in = observed_transitions[-1]["to"]
    else:
        started_in = "UNKNOWN"
        ended_in = "UNKNOWN"

    return {
        "started_in": started_in,
        "ended_in": ended_in,
        "transition_count": len(observed_transitions),
        "became_ready": any(transition["to"] == "READY" for transition in observed_transitions),
        "ended_ready": ended_in == "READY",
        "ended_stopped": ended_in == "STOPPED",
        "ended_not_ready": ended_in == "NOT_READY",
    }


def _failure_summary(
    status: str,
    failed_step: str | None,
    reason: str | None,
    runtime_summary: dict[str, object],
) -> dict[str, object]:
    failed = status == "failed"
    return {
        "failed": failed,
        "failed_step": failed_step if failed else None,
        "reason": reason if failed else None,
        "runtime_ended_in": runtime_summary.get("ended_in", "UNKNOWN"),
        "became_ready_before_failure": failed and runtime_summary.get("became_ready") is True,
    }


def _outcome(runtime_summary: dict[str, object], failure_summary: dict[str, object]) -> dict[str, str]:
    if failure_summary["failed"] is False:
        if runtime_summary["ended_ready"] is True:
            return {
                "status": "success",
                "classification": "became_ready",
                "explanation": "Plan completed and runtime ended READY",
            }
        if runtime_summary["transition_count"] == 0:
            return {
                "status": "success",
                "classification": "completed_without_transitions",
                "explanation": "Plan completed without runtime transitions",
            }
        return {
            "status": "success",
            "classification": "completed",
            "explanation": "Plan completed",
        }

    if failure_summary["reason"] == "health_not_ready":
        return {
            "status": "failed",
            "classification": "health_check_failed",
            "explanation": "Plan failed because runtime was not READY",
        }
    if runtime_summary["ended_stopped"] is True:
        return {
            "status": "failed",
            "classification": "runtime_stopped",
            "explanation": "Plan failed and runtime ended STOPPED",
        }
    if runtime_summary["became_ready"] is True:
        return {
            "status": "failed",
            "classification": "failed_after_ready",
            "explanation": "Plan failed after runtime previously became READY",
        }
    return {
        "status": "failed",
        "classification": "failed",
        "explanation": "Plan execution failed",
    }


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _format_timestamp(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _timestamp_for_filename(value: datetime) -> str:
    return _format_timestamp(value).replace(":", "-")
