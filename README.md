# Gameserver Ops Agent

Minimal ASA server operations scaffold.

## ASA v0 Workflow

ASA v0 does one thing: read one local ASA profile and operate a local Windows server with a small, deterministic command flow.

```powershell
python -m asa_ops install asa-local
python -m asa_ops doctor asa-local
python -m asa_ops generate asa-local
python -m asa_ops start asa-local
python -m asa_ops status asa-local
python -m asa_ops health asa-local
python -m asa_ops timeline asa-local
python -m asa_ops logs asa-local
python -m asa_ops stop asa-local
```

- `install` creates the install directory and runs the configured SteamCMD executable.
- `doctor` validates the local ASA install path.
- `generate` writes the start script.
- `start` launches ASA and records a PID.
- `status` checks the tracked process.
- `health` reads ASA startup log signals and reports READY / STARTING / NOT READY.
- When `health` reports READY, it appends a minimal `server_ready` event.
- `timeline` prints emitted events for the profile.
- `logs` reads the expected ASA log file.
- `stop` stops the tracked process.

The default profile lives at `server_profiles/asa-local.yaml`.

Generated files are written under `.generated/<profile_id>/`.

READY events are appended to `.generated/<profile_id>/events.jsonl`.

## Current v0 Boundaries

- No SteamCMD download automation yet
- No health history or monitoring loop yet
- No config settings beyond minimal launch
- No database
- No plugins
- No snapshots / rich timeline rendering / State over Time queries
- No AI agent behavior

## Verified

Unit tests cover install preflight, install directory creation, generate determinism, preflight, doctor, PID tracking, status, health detection, READY event emission, and log path handling.

## Commands

- `install <profile_id>` creates the install directory and downloads or updates ASA server files through the configured SteamCMD executable.
- `doctor <profile_id>` checks the profile, configured install path, expected ASA binary, and generated start script.
- `generate <profile_id>` creates a minimal PowerShell start script.
- `start <profile_id>` generates the script if needed and starts the server.
- `status <profile_id>` checks whether the tracked server process is still running.
- `health <profile_id>` checks fixed ASA log startup signals and reports readiness.
- `timeline <profile_id>` prints timestamp and event name from `events.jsonl`.
- `logs <profile_id>` prints the last 80 lines from `ShooterGame\Saved\Logs\ShooterGame.log`.
- `stop <profile_id>` stops the server process recorded in `process.json`.

## Roadmap

1. Minimal ASA local start workflow
2. Config generation
3. Log inspection
4. Health check
5. State over Time
6. Database
7. Plugins
8. Agent layer
