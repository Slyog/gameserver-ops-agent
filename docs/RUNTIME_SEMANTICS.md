# Runtime Semantics

This document freezes the deterministic runtime semantics of Gameserver Ops Agent after v14.

## Core Principle

LLM/Agent proposes.
Ops system executes.
Observed runtime signals decide truth.

The system is deterministic-first. AI planning is intentionally not implemented yet.

## Runtime Truth Model

Runtime truth is derived from real observed signals:

- tracked process state
- log signals
- generated config files
- `events.jsonl`
- plan-run artifacts

Old logs alone are not truth.

In plan context, `READY` requires both:

- a READY log signal
- a tracked process running

A stale READY log without a running process is treated as `STOPPED` and as `health_not_ready`.

## Health States

Current health states:

- `UNKNOWN`
- `READY`
- `STARTING`
- `NOT_READY`
- `NO_LOGS`
- `STOPPED`

`.generated/<profile>/health-state.json` stores the last known health state per profile.

## Health Transitions

`health_transition` events are emitted only when the observed health state changes. Duplicate transitions are not emitted when the state stays the same.

Transitions are appended to `.generated/<profile>/events.jsonl`. Events are temporal history, not commands.

Example:

```json
{
  "event": "health_transition",
  "profile": "asa-local",
  "timestamp": "...",
  "from": "UNKNOWN",
  "to": "READY",
  "reason": "ready_log_and_process_running"
}
```

## Plan Execution Semantics

Current deterministic execution model:

```text
Plan
-> Step
-> Execute
-> Observe
-> Decide
-> Continue or Fail
```

Plan steps run sequentially. `health` is a decision gate.

The current system does not retry, replan, restart, or call AI during plan execution.

## Plan Result Artifact Semantics

Every plan-run artifact can include:

- `started_at`: ISO timestamp when plan execution started.
- `completed_at`: ISO timestamp when plan execution completed or failed.
- `duration_seconds`: deterministic duration between start and completion.
- `observed_transitions`: health transitions observed inside the plan time window.
- `runtime_summary`: deterministic replay summary derived from `observed_transitions`.
- `failure_summary`: deterministic failure context derived from result status and runtime summary.
- `outcome`: compact deterministic outcome classification for future UI, filtering, analytics, and interpretation.

## Runtime Summary

`runtime_summary` is derived only from `observed_transitions`. It does not execute anything and does not change behavior.

Example:

```json
{
  "runtime_summary": {
    "started_in": "UNKNOWN",
    "ended_in": "READY",
    "transition_count": 1,
    "became_ready": true,
    "ended_ready": true,
    "ended_stopped": false,
    "ended_not_ready": false
  }
}
```

## Failure Summary

`failure_summary` is derived from plan result status, `failed_step`, `reason`, and `runtime_summary`. It does not change execution behavior.

Example:

```json
{
  "failure_summary": {
    "failed": true,
    "failed_step": "health",
    "reason": "health_not_ready",
    "runtime_ended_in": "STOPPED",
    "became_ready_before_failure": false
  }
}
```

## Outcome Classification

`outcome` is derived only from `runtime_summary` and `failure_summary`. It uses deterministic fixed classifications and fixed explanation strings.

It is meant for future UI, filtering, analytics, and eventual AI interpretation.

Current classifications:

- `became_ready`
- `completed_without_transitions`
- `completed`
- `health_check_failed`
- `runtime_stopped`
- `failed_after_ready`
- `failed`

Example:

```json
{
  "outcome": {
    "status": "failed",
    "classification": "health_check_failed",
    "explanation": "Plan failed because runtime was not READY"
  }
}
```

## Explicit Non-Goals

The current system intentionally does not include:

- retries
- auto-restart
- background monitoring loop
- database persistence
- cloud/IaC
- plugin system
- LLM/AI planning
- freeform command execution

## Why This Matters

This creates a stable deterministic truth layer before any AI layer is added.

Future AI can generate plans or explain artifacts, but it must not be the source of runtime truth.
