# Gameserver Ops Agent

## What this is

gameserver-ops-agent is a deterministic CLI-based ops system for dedicated game servers.

It provisions, runs, validates, and controls servers through a fixed execution loop:

install → start → validate → control → observe → interpret → persist → timeline

It currently supports ARK: Survival Ascended (ASA) on Windows as the first real-world target.

## Current Capabilities (v6)

```powershell
python -m asa_ops install asa-local
python -m asa_ops doctor asa-local
python -m asa_ops generate asa-local
python -m asa_ops config asa-local
python -m asa_ops start asa-local
python -m asa_ops status asa-local
python -m asa_ops logs asa-local
python -m asa_ops health asa-local
python -m asa_ops timeline asa-local
python -m asa_ops stop asa-local
python -m asa_ops run-plan plans/asa-smoke.json
python -m asa_ops rebuild-index asa-local
python -m asa_ops query-runs asa-local
python -m asa_ops stats asa-local
python -m asa_ops trends asa-local
python -m asa_ops watch-once asa-local
python -m asa_ops recovery-contracts asa-local
python -m asa_ops recover asa-local
python -m asa_ops ops-report asa-local
python -m asa_ops snapshot asa-local
python -m asa_ops recovery-history asa-local
python -m asa_ops demo-seed asa-demo
python -m asa_ops ui
python -m asa_ops replay-recovery .generated/asa-local/recoveries/<artifact>.json
python -m asa_ops replay asa-local
python -m asa_ops replay-plan .generated/asa-local/plan-runs/<artifact>.json
```

- `install` creates the install directory and runs the configured SteamCMD executable.
- `doctor` validates the local ASA install path and expected binary.
- `generate` writes a deterministic PowerShell start script.
- `config` writes deterministic ASA config values from explicit presets.
- `start` launches ASA and records a PID.
- `status` checks whether the tracked process is alive.
- `logs` reads the expected ASA log file.
- `health` reads ASA startup log signals and reports READY / STARTING / NOT READY.
- `timeline` prints emitted events for the profile.
- `stop` stops the tracked process.
- `run-plan` executes an explicit JSON plan step by step.
- `rebuild-index` rebuilds the local plan artifact index from persisted artifacts.
- `query-runs` lists and filters persisted plan artifacts without executing server actions.
- `stats` aggregates persisted plan artifacts into deterministic runtime statistics.
- `trends` derives deterministic operational trend signals from persisted plan artifacts.
- `watch-once` observes current runtime truth once and writes a deterministic recommendation artifact without executing recovery.
- `recovery-contracts` derives declarative recovery contracts without executing recovery.
- `recover` executes at most one supervised `restart_once` action from the latest eligible recovery contract, then verifies and persists the outcome.
- `ops-report` renders a read-only consolidated operator report from persisted runtime truth.
- `snapshot` materializes a point-in-time deterministic runtime snapshot under `.generated`.
- `recovery-history` lists and filters persisted recovery execution artifacts.
- `demo-seed` writes deterministic local demo Runtime Ledger artifacts without executing runtime or recovery actions.
- `ui` starts a local read-only Runtime Ledger UI on `http://127.0.0.1:8080`.
- `replay-recovery` reconstructs one persisted recovery execution without executing recovery.
- `replay` renders persisted runtime history without executing server actions.
- `replay-plan` renders one persisted plan artifact without executing server actions.

The default profile lives at `server_profiles/asa-local.yaml`.

Generated files are written under `.generated/<profile_id>/`.

The runtime truth model is frozen in [docs/RUNTIME_SEMANTICS.md](docs/RUNTIME_SEMANTICS.md).

## State over Time (minimal)

- `health` detects server readiness from ASA log signals.
- READY requires both READY log signals and a running tracked process.
- READY emits a `server_ready` event.
- Health state changes emit `health_transition` events.
- Events are stored in `.generated/<profile_id>/events.jsonl`.
- Last observed health state is stored in `.generated/<profile_id>/health-state.json`.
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
- No cloud UI or mutation dashboard
- No multi-server orchestration
- No AI agent layer
- No complex log parsing
- No background monitoring

## Commands

- `install <profile_id>` creates the install directory and downloads or updates ASA server files through the configured SteamCMD executable.
- `doctor <profile_id>` checks the profile, configured install path, expected ASA binary, and generated start script.
- `generate <profile_id>` creates a minimal PowerShell start script.
- `config <profile_id>` writes `.generated\<profile_id>\GameUserSettings.ini` from explicit profile presets.
- `start <profile_id>` generates the script if needed and starts the server.
- `status <profile_id>` checks whether the tracked server process is still running.
- `logs <profile_id>` prints the last 80 lines from `ShooterGame\Saved\Logs\ShooterGame.log`.
- `health <profile_id>` checks fixed ASA log startup signals and reports readiness.
- `timeline <profile_id>` prints timestamp and event name from `events.jsonl`.
- `stop <profile_id>` stops the server process recorded in `process.json`.
- `run-plan <plan_path>` loads a deterministic JSON plan and executes only the explicit steps listed in it.
- `rebuild-index <profile_id>` writes `.generated\<profile_id>\plan-runs\index.json` from existing plan artifacts.
- `query-runs <profile_id>` reads indexed plan artifacts and filters them with `--status`, `--classification`, `--ended-in`, and `--limit`.
- `stats <profile_id>` aggregates indexed plan artifacts into local deterministic runtime statistics.
- `trends <profile_id>` derives deterministic recent-history trend signals from indexed plan artifacts.
- `watch-once <profile_id>` performs one deterministic observation pass over current runtime truth plus persisted history and writes `.generated\<profile_id>\watch-observations\<timestamp>.json`.
- `recovery-contracts <profile_id>` maps current observation semantics to explicit allowed recovery actions and verification requirements under `.generated\<profile_id>\recovery-contracts\`.
- `recover <profile_id>` loads the latest recovery contract and, only when eligible with `allowed_action=restart_once`, performs one supervised restart action, verifies runtime truth, appends recovery events, and writes `.generated\<profile_id>\recoveries\<timestamp>.json`.
- `ops-report <profile_id>` summarizes current state, latest watch/contract/recovery, recent failures, trend summary, and deterministic next-step label without mutating runtime state.
- `snapshot <profile_id>` writes an append-only materialized operational view under `.generated\<profile_id>\snapshots\` and updates that snapshot index only.
- `recovery-history <profile_id>` lists persisted recovery outcomes with optional `--success`, `--verification`, and `--limit` filters.
- `demo-seed <profile_id>` creates a deterministic local demo story under `.generated\<profile_id>\` for UI inspection only. It does not start a server, stop a server, execute recovery, poll, or run background work.
- `ui` starts the stdlib-only local read-only Runtime Ledger UI. Open `http://127.0.0.1:8080` after startup.
- `replay-recovery <artifact_path>` replays persisted recovery outcome, contract, and recovery events without touching runtime state.
- `replay <profile_id>` renders the latest persisted plan artifact for a profile.
- `replay-plan <artifact_path>` renders one persisted plan artifact.

## Local Demo UI

Seed a deterministic demo Runtime Ledger story, then open the local UI:

```powershell
python -m asa_ops demo-seed asa-demo
python -m asa_ops ui
```

Open:

```text
http://127.0.0.1:8080
```

The demo seed writes only local persisted artifacts under `.generated/asa-demo/`. It does not execute server start/stop, recovery, AI, polling, or orchestration.

## Plan Runner

The plan runner is deterministic. It does not parse natural language, call AI, retry failed steps, run steps in parallel, or monitor anything in the background.

It can make fixed adaptive decisions from observed runtime state. Today, `health` is a decision point: in plan context, `READY` means the health log signal is present and the tracked process is running. `STARTING`, `NOT READY`, `no logs available`, and stale READY logs without a running process fail the plan with `health_not_ready`.

Example plan:

```json
{
  "profile": "asa-local",
  "steps": ["doctor", "generate", "config", "start", "health", "timeline", "stop"]
}
```

Run it with:

```powershell
python -m asa_ops run-plan plans/asa-smoke.json
```

This is the future foundation for adaptive execution, but it is not an AI agent yet.

Each plan run writes an append-only JSON result artifact under `.generated/<profile_id>/plan-runs/`. The artifact records the plan path, profile, timing fields, final status, per-step status, health transitions observed during that plan's time window, a deterministic `runtime_summary` derived from those transitions, a deterministic `failure_summary` derived from the result status and runtime summary, and a compact deterministic `outcome` for future UI, filtering, analytics, and interpretation.

## Health Transitions

Each `health` run compares the current observed health state with the last persisted state. When the state changes, it appends a `health_transition` event to `events.jsonl` and updates `.generated/<profile_id>/health-state.json`.

This is deterministic local persistence only. There is no database, background loop, restart automation, retry logic, or AI behavior.

## Controlled Failure

The plan runner supports controlled failure. If a decision step such as `health` observes a non-ready state, the plan stops immediately and writes a failed result artifact with `failed_step` and `reason`.

Example failure proof plan:

```powershell
python -m asa_ops stop asa-local
python -m asa_ops run-plan plans/asa-health-fail.json
```

## Roadmap (next steps)

- Event hygiene (dedup / start-stop events)
- Basic health transitions
- Multi-profile support
- Optional persistence layer later
- Agent layer much later
