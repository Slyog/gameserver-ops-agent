from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .profile import ServerProfile
from .presets import format_game_user_settings, merge_presets


GENERATED_ROOT = Path(".generated")


def expected_binary_path(profile: ServerProfile) -> Path:
    return profile.runtime.install_dir / "ShooterGame" / "Binaries" / "Win64" / "ArkAscendedServer.exe"


def install_server(profile: ServerProfile, announce: bool = False) -> str:
    profile.runtime.install_dir.mkdir(parents=True, exist_ok=True)

    steamcmd_path = profile.runtime.steamcmd_path
    if not steamcmd_path.exists():
        raise RuntimeError(
            "\n".join(
                [
                    f"[install] profile={profile.id} -> preflight failed",
                    "missing steamcmd:",
                    str(steamcmd_path),
                    "",
                    "suggested fix:",
                    f"download SteamCMD for Windows and set runtime.steamcmd_path in server_profiles/{profile.id}.yaml",
                ]
            )
        )

    command = _steamcmd_install_command(profile)
    command_output = "\n".join(
        [
            f"[install] profile={profile.id} -> running steamcmd",
            _format_command(command),
        ]
    )
    if announce:
        print(command_output)

    result = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
    )
    output = "\n".join(part for part in [result.stdout.strip(), result.stderr.strip()] if part)
    if result.returncode != 0:
        lines = [
            command_output,
            f"[install] profile={profile.id} -> steamcmd failed",
            f"exit_code={result.returncode}",
        ]
        if output:
            lines.append(output)
        raise RuntimeError("\n".join(lines))

    binary_path = expected_binary_path(profile)
    status = (
        "\n".join(
            [
                f"[install] profile={profile.id} -> installed",
                "binary:",
                str(binary_path),
            ]
        )
        if binary_path.exists()
        else "\n".join(
            [
                f"[install] profile={profile.id} -> install finished but binary missing",
                "expected:",
                str(binary_path),
            ]
        )
    )
    lines = [] if announce else [command_output]
    if output:
        lines.append(output)
    lines.append(status)
    return "\n".join(lines)


def _generated_root(generated_root: Path | None = None) -> Path:
    return generated_root if generated_root is not None else GENERATED_ROOT


def generated_start_script_path(profile: ServerProfile, generated_root: Path | None = None) -> Path:
    return _generated_root(generated_root) / profile.id / "start.ps1"


def game_user_settings_path(profile: ServerProfile, generated_root: Path | None = None) -> Path:
    return _generated_root(generated_root) / profile.id / "GameUserSettings.ini"


def process_file_path(profile: ServerProfile, generated_root: Path | None = None) -> Path:
    return _generated_root(generated_root) / profile.id / "process.json"


def events_file_path(profile: ServerProfile, generated_root: Path | None = None) -> Path:
    return _generated_root(generated_root) / profile.id / "events.jsonl"


def health_state_file_path(profile: ServerProfile, generated_root: Path | None = None) -> Path:
    return _generated_root(generated_root) / profile.id / "health-state.json"


def expected_log_dir(profile: ServerProfile) -> Path:
    return profile.runtime.install_dir / "ShooterGame" / "Saved" / "Logs"


def expected_log_file(profile: ServerProfile) -> Path:
    return expected_log_dir(profile) / "ShooterGame.log"


def doctor_profile(profile: ServerProfile, generated_root: Path | None = None) -> str:
    lines = [
        f"[doctor] profile={profile.id}",
        "[ok] profile loaded",
    ]

    if str(profile.runtime.install_dir):
        lines.append(f"[ok] runtime.install_dir configured: {profile.runtime.install_dir}")
    else:
        lines.append("[fail] runtime.install_dir is not configured")

    binary_path = expected_binary_path(profile)
    if binary_path.exists():
        lines.append(f"[ok] binary found: {binary_path}")
    else:
        lines.append(f"[fail] missing binary: {binary_path}")

    script_path = generated_start_script_path(profile, generated_root)
    if script_path.exists():
        lines.append(f"[ok] generated start script exists: {script_path}")
    else:
        lines.append(f"[fail] missing generated start script: {script_path}")

    return "\n".join(lines)


def preflight_start(profile: ServerProfile) -> None:
    binary_path = expected_binary_path(profile)
    if binary_path.exists():
        return

    raise RuntimeError(
        "\n".join(
            [
                f"[start] profile={profile.id} -> preflight failed",
                "missing binary:",
                str(binary_path),
                "",
                "suggested fix:",
                f"set runtime.install_dir in server_profiles/{profile.id}.yaml to the real ASA install directory",
            ]
        )
    )


def generate_start_script(profile: ServerProfile) -> Path:
    run_dir = GENERATED_ROOT / profile.id
    run_dir.mkdir(parents=True, exist_ok=True)

    script_path = generated_start_script_path(profile)
    process_path = (run_dir / "process.json").resolve()
    server_dir = profile.runtime.install_dir / "ShooterGame" / "Binaries" / "Win64"
    launch_args = (
        f"{profile.map}"
        f'?SessionName="{profile.server_name}"'
        f"?MaxPlayers={profile.max_players}"
        f"?ServerAdminPassword={profile.passwords.admin}"
        f" -port={profile.ports.game}"
        f" -QueryPort={profile.ports.query}"
    )

    script_path.write_text(
        "\n".join(
            [
                "$ErrorActionPreference = 'Stop'",
                f"cd '{_ps_quote(str(server_dir))}'",
                f"$arguments = '{_ps_quote(launch_args)}'",
                f"$processPath = '{_ps_quote(str(process_path))}'",
                "if (!(Test-Path '.\\ArkAscendedServer.exe')) { throw 'ASA server executable not found: .\\ArkAscendedServer.exe' }",
                "# .\\ArkAscendedServer.exe $arguments",
                "$process = Start-Process -FilePath '.\\ArkAscendedServer.exe' -ArgumentList $arguments -PassThru -WindowStyle Hidden",
                "'{' | Set-Content -Path $processPath -Encoding ascii",
                "'  \"pid\": ' + $process.Id | Add-Content -Path $processPath -Encoding ascii",
                "'}' | Add-Content -Path $processPath -Encoding ascii",
                'Write-Host "Started ASA server process $($process.Id)"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    return script_path


def generate_config(profile: ServerProfile) -> Path:
    run_dir = GENERATED_ROOT / profile.id
    run_dir.mkdir(parents=True, exist_ok=True)

    config_path = game_user_settings_path(profile)
    values = merge_presets(profile.presets)
    config_path.write_text(format_game_user_settings(values), encoding="utf-8")
    return config_path


def start_server(profile: ServerProfile) -> str:
    preflight_start(profile)
    script_path = generate_start_script(profile)
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"failed to start server: {detail}")
    detail = result.stdout.strip()
    pid = _extract_pid(detail)
    if pid is not None:
        _write_process_file(profile, pid)
        _append_event(profile, "server_started")
    if detail:
        return f"[start] profile={profile.id} -> launching process\n{detail}"
    return f"[start] profile={profile.id} -> launching process"


def stop_server(profile: ServerProfile) -> str:
    process_path = process_file_path(profile)
    if not process_path.exists():
        return f"[stop] profile={profile.id} -> no running process found"

    pid = _read_process_pid(process_path)
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", f"Stop-Process -Id {pid} -ErrorAction Stop"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"failed to stop server {pid}: {detail}")

    process_path.unlink()
    _append_event(profile, "server_stopped")
    return f"[stop] profile={profile.id} -> stopped process {pid}"


def status_server(profile: ServerProfile) -> str:
    process_path = process_file_path(profile)
    if not process_path.exists():
        return f"[status] profile={profile.id} -> no process tracked"

    pid = _read_process_pid(process_path)
    if _is_process_alive(pid):
        return f"[status] profile={profile.id} -> running (pid={pid})"
    return f"[status] profile={profile.id} -> not running (stale pid file)"


def read_logs(profile: ServerProfile, lines: int = 80) -> str:
    log_dir = expected_log_dir(profile)
    if not log_dir.exists():
        return "\n".join(
            [
                f"[logs] profile={profile.id} -> log directory not found",
                "expected:",
                str(log_dir),
            ]
        )

    log_file = expected_log_file(profile)
    if not log_file.exists():
        return "\n".join(
            [
                f"[logs] profile={profile.id} -> log file not found",
                "expected:",
                str(log_file),
            ]
        )

    return "\n".join(
        [
            f"[logs] profile={profile.id} -> showing last {lines} lines",
            _tail(log_file, lines),
        ]
    )


def health_server(profile: ServerProfile) -> str:
    previous_state = _read_health_state(profile)
    status, reason = _observed_health_state(profile, previous_state)
    if status == "READY":
        _append_ready_event(profile)
    if previous_state != status:
        _append_health_transition(profile, previous_state, status, reason)
    _write_health_state(profile, status)
    if status == "NO_LOGS":
        return f"[health] profile={profile.id} -> no logs available"
    if status == "NOT_READY":
        return f"[health] profile={profile.id} -> NOT READY"
    return f"[health] profile={profile.id} -> {status}"


def timeline_server(profile: ServerProfile) -> str:
    events_path = events_file_path(profile)
    if not events_path.exists():
        return f"[timeline] profile={profile.id} -> no events found"

    lines = [f"[timeline] profile={profile.id}"]
    for raw_line in events_path.read_text(encoding="utf-8").splitlines():
        event = json.loads(raw_line)
        lines.append(f"{event['timestamp']} {event['event']}")
    return "\n".join(lines)


def _observed_health_state(profile: ServerProfile, previous_state: str) -> tuple[str, str]:
    signal = _health_signal(profile)
    if signal == "NO_LOGS":
        return "NO_LOGS", "no_logs_available"
    if signal == "READY":
        if _is_tracked_process_running(profile):
            return "READY", "ready_log_and_process_running"
        return "STOPPED", "ready_log_but_process_missing"
    if signal == "STARTING":
        return "STARTING", "starting_log_detected"
    return "NOT_READY", "health_signal_changed"


def _health_signal(profile: ServerProfile) -> str:
    log_file = expected_log_file(profile)
    if not log_file.exists():
        return "NO_LOGS"

    log_text = log_file.read_text(encoding="utf-8", errors="replace")
    checks = [
        " has successfully started!",
        "Steam Subsystem initialized: Success",
        "BattlEye successfully started.",
    ]
    matches = sum(1 for check in checks if check in log_text)
    if matches == len(checks):
        return "READY"
    if matches > 0:
        return "STARTING"
    return "NOT READY"


def _append_ready_event(profile: ServerProfile) -> None:
    if _last_event_name(profile) == "server_ready":
        return
    _append_event(profile, "server_ready")


def _append_health_transition(profile: ServerProfile, from_state: str, to_state: str, reason: str) -> None:
    _append_event(
        profile,
        "health_transition",
        {
            "from": from_state,
            "to": to_state,
            "reason": reason,
        },
    )


def _append_event(profile: ServerProfile, event_name: str, fields: dict[str, object] | None = None) -> None:
    events_path = events_file_path(profile)
    events_path.parent.mkdir(parents=True, exist_ok=True)
    event = {
        "event": event_name,
        "profile": profile.id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if fields is not None:
        event.update(fields)
    with events_path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event, separators=(",", ":")) + "\n")


def _read_health_state(profile: ServerProfile) -> str:
    state_path = health_state_file_path(profile)
    if not state_path.exists():
        return "UNKNOWN"
    data = json.loads(state_path.read_text(encoding="utf-8"))
    state = data.get("state")
    if isinstance(state, str):
        return state
    return "UNKNOWN"


def _write_health_state(profile: ServerProfile, state: str) -> None:
    state_path = health_state_file_path(profile)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({"state": state}, indent=2) + "\n", encoding="utf-8")


def _is_tracked_process_running(profile: ServerProfile) -> bool:
    process_path = process_file_path(profile)
    if not process_path.exists():
        return False
    pid = _read_process_pid(process_path)
    return _is_process_alive(pid)


def _last_event_name(profile: ServerProfile) -> str | None:
    events_path = events_file_path(profile)
    if not events_path.exists() or events_path.stat().st_size == 0:
        return None

    last_line = _read_last_line(events_path)
    if not last_line:
        return None
    event = json.loads(last_line)
    value = event.get("event")
    if isinstance(value, str):
        return value
    return None


def _read_last_line(path: Path) -> str:
    with path.open("rb") as file:
        file.seek(0, 2)
        position = file.tell()
        buffer = bytearray()
        while position > 0:
            position -= 1
            file.seek(position)
            char = file.read(1)
            if char == b"\n" and buffer:
                break
            if char != b"\n":
                buffer.extend(char)
    buffer.reverse()
    return buffer.decode("utf-8")


def _tail(path: Path, lines: int) -> str:
    content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(content[-lines:])


def _extract_pid(output: str) -> int | None:
    match = re.search(r"Started ASA server process (\d+)", output)
    if match is None:
        return None
    return int(match.group(1))


def _write_process_file(profile: ServerProfile, pid: int) -> None:
    process_path = process_file_path(profile)
    process_path.parent.mkdir(parents=True, exist_ok=True)
    process_path.write_text(json.dumps({"pid": pid}, indent=2) + "\n", encoding="utf-8")


def _read_process_pid(process_path: Path) -> int:
    data = json.loads(process_path.read_text(encoding="utf-8"))
    pid = data.get("pid")
    if not isinstance(pid, int):
        raise RuntimeError(f"invalid process file: {process_path}")
    return pid


def _is_process_alive(pid: int) -> bool:
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ exit 0 }} else {{ exit 1 }}",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _steamcmd_install_command(profile: ServerProfile) -> list[str]:
    return [
        str(profile.runtime.steamcmd_path),
        "+force_install_dir",
        str(profile.runtime.install_dir),
        "+login",
        "anonymous",
        "+app_update",
        "2430930",
        "validate",
        "+quit",
    ]


def _format_command(command: list[str]) -> str:
    return " ".join(command)


def _ps_quote(value: str) -> str:
    return value.replace("'", "''")
