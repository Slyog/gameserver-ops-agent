from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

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
            _write_plan_result(display_path, profile.id, "failed", step_results, failed_step=step)
            lines.append(f"[plan] failed at step {index}: {step}")
            raise PlanRunFailed("\n".join(lines))
        step_results.append({"name": step, "status": "ok"})
        if output:
            lines.append(output)

    _write_plan_result(display_path, profile.id, "completed", step_results)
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


def _write_plan_result(
    plan_path: str,
    profile_id: str,
    status: str,
    steps: list[dict[str, str]],
    failed_step: str | None = None,
) -> Path:
    result = {
        "plan": plan_path,
        "profile": profile_id,
        "status": status,
    }
    if failed_step is not None:
        result["failed_step"] = failed_step
    result["steps"] = steps

    result_dir = GENERATED_ROOT / profile_id / "plan-runs"
    result_dir.mkdir(parents=True, exist_ok=True)
    result_path = result_dir / f"{_timestamp_for_filename()}.json"
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result_path


def _timestamp_for_filename() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
