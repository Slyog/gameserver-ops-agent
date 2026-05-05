# Gameserver Ops Agent

## What this is

gameserver-ops-agent is a deterministic CLI-based ops system for dedicated game servers.

It provisions, runs, validates, and controls servers through a fixed execution loop:

install → start → validate → control → observe → interpret → persist → timeline

It currently supports ARK: Survival Ascended (ASA) on Windows as the first real-world target.

## Current Capabilities (v3)

```powershell
python -m asa_ops install asa-local
python -m asa_ops doctor asa-local
python -m asa_ops generate asa-local
python -m asa_ops start asa-local
python -m asa_ops status asa-local
python -m asa_ops logs asa-local
python -m asa_ops health asa-local
python -m asa_ops timeline asa-local
python -m asa_ops stop asa-local
```

- `install` creates the install directory and runs the configured SteamCMD executable.
- `doctor` validates the local ASA install path and expected binary.
- `generate` writes a deterministic PowerShell start script.
- `start` launches ASA and records a PID.
- `status` checks whether the tracked process is alive.
- `logs` reads the expected ASA log file.
- `health` reads ASA startup log signals and reports READY / STARTING / NOT READY.
- `timeline` prints emitted events for the profile.
- `stop` stops the tracked process.

The default profile lives at `server_profiles/asa-local.yaml`.

Generated files are written under `.generated/<profile_id>/`.

## State over Time (minimal)

- `health` detects server readiness from ASA log signals.
- READY emits a `server_ready` event.
- Events are stored in `.generated/<profile_id>/events.jsonl`.
- `timeline` renders those events as timestamp + event name.

## Verified Runs

- Real ASA installation via SteamCMD
- Real server start/stop cycles
- Real log-based health detection
- Real event emission and timeline output

## Boundaries

This is intentional:

- No database
- No plugins
- No UI
- No multi-server orchestration
- No AI agent layer
- No complex log parsing
- No background monitoring

## Commands

- `install <profile_id>` creates the install directory and downloads or updates ASA server files through the configured SteamCMD executable.
- `doctor <profile_id>` checks the profile, configured install path, expected ASA binary, and generated start script.
- `generate <profile_id>` creates a minimal PowerShell start script.
- `start <profile_id>` generates the script if needed and starts the server.
- `status <profile_id>` checks whether the tracked server process is still running.
- `logs <profile_id>` prints the last 80 lines from `ShooterGame\Saved\Logs\ShooterGame.log`.
- `health <profile_id>` checks fixed ASA log startup signals and reports readiness.
- `timeline <profile_id>` prints timestamp and event name from `events.jsonl`.
- `stop <profile_id>` stops the server process recorded in `process.json`.

## Roadmap (next steps)

- Event hygiene (dedup / start-stop events)
- Basic health transitions
- Multi-profile support
- Optional persistence layer later
- Agent layer much later
