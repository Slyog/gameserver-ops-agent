# Runtime Ledger Architecture

## 1. System Identity

Gameserver Ops Agent is a deterministic local runtime ledger for dedicated game server operations.

It is:

- deterministic
- local-first
- append-only
- replay-oriented
- operationally explainable

It is not:

- Kubernetes
- autonomous AI orchestration
- a daemon platform
- a cloud orchestrator
- a self-healing mesh

It is:

- a local runtime ledger
- a deterministic ops runtime
- a small control-plane core
- a temporal operational truth system

The system exists to execute explicit operations, observe runtime truth, persist that truth, derive deterministic summaries, and make operational history replayable. It does not hide mutation behind background services or inferred intent.

## 2. Core Principles

Runtime truth has priority over assumptions. A desired state, stale log line, previous success, or operator expectation is not runtime truth by itself.

Core principles:

- Runtime truth over assumptions.
- Append-only operational history.
- Deterministic derivation from persisted facts.
- Replayability for execution and recovery history.
- Explainable semantics with fixed classifications and labels.
- Controlled mutation through explicit commands only.
- Contracts before recovery execution.
- Snapshots are materialized views, not canonical truth.

`READY` has one precise meaning:

- READY log signal
- AND tracked process running

A stale READY log without a tracked running process is not READY.

## 3. Architecture Pipeline

Canonical pipeline:

```text
execute
-> observe
-> persist
-> classify
-> replay
-> query
-> aggregate
-> trend
-> watch
-> recovery_contracts
-> recover
-> recovery_audit
-> recovery_replay
-> ops_report
-> runtime_snapshots
```

Stage responsibilities:

- `execute`: Run explicit commands or explicit plan steps.
- `observe`: Read process state, log signals, health state, and events.
- `persist`: Store runtime facts and artifacts under `.generated/`.
- `classify`: Derive fixed outcome classifications from persisted execution truth.
- `replay`: Reconstruct persisted plan execution without running runtime actions.
- `query`: Filter persisted plan artifacts deterministically.
- `aggregate`: Compute statistics over persisted history.
- `trend`: Derive fixed recent-history trend signals.
- `watch`: Perform one deterministic observation pass and persist an observation.
- `recovery_contracts`: Map observation semantics to declarative recovery contracts.
- `recover`: Execute at most one supervised contract-governed recovery action.
- `recovery_audit`: List and filter persisted recovery executions.
- `recovery_replay`: Reconstruct one persisted recovery execution without mutation.
- `ops_report`: Consolidate current operational state for an operator.
- `runtime_snapshots`: Materialize a point-in-time operational view.

## 4. Layer Breakdown

### Execution Layer

Commands such as `install`, `start`, `stop`, `health`, and `run-plan` perform explicit operator-requested work. Plan execution is sequential and deterministic.

### Observation Layer

Observation reads tracked process state, fixed ASA log signals, health state, and persisted events. `watch-once` performs one observation pass and persists the result.

### Truth Layer

The truth layer is the set of persisted runtime facts: events, health state, plan artifacts, recovery artifacts, and snapshots. Events and artifacts are the basis for replay and derivation.

### Interpretation Layer

Classification, query, stats, and trends derive deterministic labels and counts from persisted artifacts. These layers do not execute runtime actions.

### Governance Layer

Recovery contracts define whether recovery is eligible, what action is allowed, and what verification is required. Contracts are declarative and do not execute recovery.

### Controlled Mutation Layer

`recover` is the supervised mutation layer. It is contract-governed and currently supports only one action: `restart_once`.

### Audit Layer

Recovery history and recovery replay expose persisted recovery execution truth. They do not touch runtime state.

### Operator Surface

`ops-report` provides a consolidated read-only view for operators. It summarizes current state, latest observation, latest contract, latest recovery, recent history, trends, and deterministic next-step label.

### Snapshot Layer

Snapshots materialize the current operational view into append-only artifacts. They are operational views, not replacements for canonical events or artifacts.

## 5. Runtime Truth Model

Runtime truth comes from observed local signals:

- tracked process state
- fixed health log signals
- persisted health state
- persisted events
- persisted plan artifacts
- persisted watch observations
- persisted recovery contracts
- persisted recovery executions

Process tracking is stored in `.generated/<profile>/process.json`. A tracked PID is checked against the local operating system before it is treated as running.

Health semantics are deterministic:

- `READY`: READY log signal and tracked process running.
- `STARTING`: partial startup log signal.
- `NOT_READY`: logs exist but do not satisfy READY or STARTING.
- `NO_LOGS`: expected log file is missing.
- `STOPPED`: READY log signal exists but tracked process is not running.
- `UNKNOWN`: no reliable persisted state is available.

Health transitions are appended to `events.jsonl` when the observed health state changes.

Classification is derived from plan result status, runtime summaries, and failure summaries. Classification is not an independent truth source and does not execute behavior.

Stale logs are not truth. A historical READY log does not prove current readiness without a tracked running process.

## 6. Persistence Model

All local generated runtime state lives under:

```text
.generated/<profile>/
```

Important paths:

- `events.jsonl`: append-only event history.
- `health-state.json`: last observed health state.
- `process.json`: tracked runtime process PID.
- `plan-runs/`: persisted plan execution artifacts and `index.json`.
- `watch-observations/`: persisted watch observations.
- `recovery-contracts/`: persisted declarative recovery contracts.
- `recoveries/`: persisted supervised recovery execution results and `index.json`.
- `snapshots/`: materialized runtime snapshots and `index.json`.

Append-only artifacts preserve operational history. Index files are catalogs for deterministic reading, not databases and not replacements for artifacts.

Events and artifacts remain canonical persisted truth. Snapshots and reports are derived operational views.

## 7. Read-Only vs Mutating Commands

Read-only or materializing commands:

- `doctor`
- `status`
- `logs`
- `timeline`
- `replay`
- `replay-plan`
- `query-runs`
- `stats`
- `trends`
- `watch-once`
- `recovery-contracts`
- `recovery-history`
- `replay-recovery`
- `ops-report`
- `snapshot`

These commands do not execute recovery actions. Some materialize append-only artifacts within their own scope, such as watch observations, recovery contracts, and snapshots.

Mutating runtime commands:

- `install`
- `generate`
- `config`
- `start`
- `stop`
- `health`
- `run-plan`
- `recover`

Mutation is explicit. Runtime-changing commands are never invoked by replay, query, stats, trends, audit, report, or snapshot surfaces.

## 8. Recovery Safety Model

Recovery is intentionally staged:

```text
watch observation
-> recovery contract
-> supervised recovery execution
-> verification
-> audit/replay
```

Safety rules:

- A contract must exist before recovery execution.
- The contract must be `eligible=true`.
- The allowed action must be explicit.
- v22 supports only `restart_once`.
- Recovery executes at most one action.
- Recovery performs verification after mutation.
- Verification uses runtime truth, especially READY log signal plus tracked process running.
- Recovery results are persisted.
- Recovery events are appended.
- No retry chains exist.

Autonomy is intentionally limited because recovery changes runtime state. The system records deterministic eligibility and execution facts, but does not create hidden loops or self-directed repair behavior.

## 9. Snapshot Semantics

Snapshots are materialized operational state.

They derive from:

- persisted health state
- tracked process state
- watch observations
- recovery contracts
- recovery artifacts
- events
- plan and recovery indexes
- deterministic trend derivations

Snapshots are append-only artifacts under `.generated/<profile>/snapshots/`.

Snapshots are not authoritative runtime truth. They are point-in-time operational views over canonical persisted history. Events and execution artifacts remain the durable source material for replay and audit.

## 10. Explicit Non-Goals

The system intentionally excludes:

- AI planning
- autonomous orchestration
- retry engines
- daemons
- scheduling
- cloud orchestration
- Kubernetes abstractions
- databases
- distributed coordination
- hidden mutation behavior
- freeform command execution
- background self-healing

These exclusions keep runtime behavior deterministic, local, inspectable, and governed by explicit commands.

## 11. Future Direction

Possible future concepts include:

- temporal comparisons
- drift analysis
- runtime timelines
- supervised automation expansion
- richer operational replay

These are direction markers only. They do not define implementation plans and do not change current runtime semantics.
