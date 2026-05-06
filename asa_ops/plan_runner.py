from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from .profile import ServerProfile, load_profile
from .server import doctor_profile, generate_config, generate_start_script, health_server, read_logs, start_server, status_server, stop_server, timeline_server


PlanStep = Callable[[ServerProfile], str]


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
    for index, step in enumerate(steps, start=1):
        lines.append(f"[step {index}/{total}] {step}")
        try:
            output = _execute_step(profile, step)
        except Exception:
            lines.append(f"[plan] failed at step {index}: {step}")
            raise PlanRunFailed("\n".join(lines))
        if output:
            lines.append(output)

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
