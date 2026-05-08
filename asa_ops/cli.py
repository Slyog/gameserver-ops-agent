from __future__ import annotations

import argparse
from pathlib import Path

from .artifact_index import rebuild_index
from .demo_seed import demo_seed
from .ops_report import ops_report
from .plan_runner import PlanRunFailed, run_plan
from .profile import load_profile
from .query_runs import query_runs
from .recover import recover
from .recovery import recovery_contracts
from .recovery_audit import recovery_history, replay_recovery
from .replay import replay_plan, replay_profile
from .server import doctor_profile, generate_config, generate_start_script, health_server, install_server, read_logs, start_server, status_server, stop_server, timeline_server
from .snapshot import create_snapshot
from .stats import runtime_statistics
from .trends import runtime_trends
from .ui import serve_ui
from .watch import watch_once


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="asa-ops")
    subparsers = parser.add_subparsers(dest="command", required=True)

    for command in ("install", "generate", "config", "start", "stop", "logs", "doctor", "status", "health", "timeline"):
        command_parser = subparsers.add_parser(command)
        command_parser.add_argument("profile_id")

    run_plan_parser = subparsers.add_parser("run-plan")
    run_plan_parser.add_argument("plan_path")

    replay_parser = subparsers.add_parser("replay")
    replay_parser.add_argument("profile_id")

    stats_parser = subparsers.add_parser("stats")
    stats_parser.add_argument("profile_id")

    trends_parser = subparsers.add_parser("trends")
    trends_parser.add_argument("profile_id")

    watch_once_parser = subparsers.add_parser("watch-once")
    watch_once_parser.add_argument("profile_id")

    recovery_contracts_parser = subparsers.add_parser("recovery-contracts")
    recovery_contracts_parser.add_argument("profile_id")

    recover_parser = subparsers.add_parser("recover")
    recover_parser.add_argument("profile_id")

    ops_report_parser = subparsers.add_parser("ops-report")
    ops_report_parser.add_argument("profile_id")

    snapshot_parser = subparsers.add_parser("snapshot")
    snapshot_parser.add_argument("profile_id")

    recovery_history_parser = subparsers.add_parser("recovery-history")
    recovery_history_parser.add_argument("profile_id")
    recovery_history_parser.add_argument("--success", choices=["true", "false"])
    recovery_history_parser.add_argument("--verification")
    recovery_history_parser.add_argument("--limit", type=int)

    replay_recovery_parser = subparsers.add_parser("replay-recovery")
    replay_recovery_parser.add_argument("recovery_artifact")

    replay_plan_parser = subparsers.add_parser("replay-plan")
    replay_plan_parser.add_argument("artifact_path")

    rebuild_index_parser = subparsers.add_parser("rebuild-index")
    rebuild_index_parser.add_argument("profile_id")

    query_runs_parser = subparsers.add_parser("query-runs")
    query_runs_parser.add_argument("profile_id")
    query_runs_parser.add_argument("--status", choices=["success", "failed"])
    query_runs_parser.add_argument("--classification")
    query_runs_parser.add_argument("--ended-in", dest="ended_in")
    query_runs_parser.add_argument("--limit", type=int)

    ui_parser = subparsers.add_parser("ui")
    ui_parser.add_argument("--port", type=int, default=8080)

    demo_seed_parser = subparsers.add_parser("demo-seed")
    demo_seed_parser.add_argument("profile_id")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "run-plan":
        try:
            print(run_plan(args.plan_path))
        except PlanRunFailed as exc:
            parser.exit(1, f"{exc.output}\n")
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        return 0

    if args.command == "replay":
        print(replay_profile(args.profile_id))
        return 0

    if args.command == "replay-plan":
        print(replay_plan(args.artifact_path))
        return 0

    if args.command == "stats":
        print(runtime_statistics(args.profile_id))
        return 0

    if args.command == "trends":
        print(runtime_trends(args.profile_id))
        return 0

    if args.command == "watch-once":
        try:
            profile = load_profile(args.profile_id)
            print(watch_once(profile))
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        return 0

    if args.command == "recovery-contracts":
        try:
            profile = load_profile(args.profile_id)
            print(recovery_contracts(profile))
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        return 0

    if args.command == "recover":
        try:
            profile = load_profile(args.profile_id)
            print(recover(profile))
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        return 0

    if args.command == "ops-report":
        try:
            profile = load_profile(args.profile_id)
            print(ops_report(profile))
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        return 0

    if args.command == "snapshot":
        try:
            profile = load_profile(args.profile_id)
            print(create_snapshot(profile))
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        return 0

    if args.command == "recovery-history":
        success_filter = None
        if args.success == "true":
            success_filter = True
        elif args.success == "false":
            success_filter = False
        print(
            recovery_history(
                args.profile_id,
                success=success_filter,
                verification_result=args.verification,
                limit=args.limit,
            )
        )
        return 0

    if args.command == "replay-recovery":
        print(replay_recovery(args.recovery_artifact))
        return 0

    if args.command == "rebuild-index":
        index_path = rebuild_index(args.profile_id)
        print(f"[index] profile={args.profile_id} -> wrote {index_path}")
        return 0

    if args.command == "query-runs":
        print(
            query_runs(
                args.profile_id,
                status=args.status,
                classification=args.classification,
                ended_in=args.ended_in,
                limit=args.limit,
            )
        )
        return 0

    if args.command == "ui":
        try:
            serve_ui(port=args.port)
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        return 0

    if args.command == "demo-seed":
        print(demo_seed(args.profile_id))
        return 0

    if args.command == "doctor":
        profile_path = Path("server_profiles") / f"{args.profile_id}.yaml"
        if not profile_path.exists():
            parser.exit(1, f"[doctor] profile={args.profile_id}\n[fail] profile not found: {profile_path}\n")

    try:
        profile = load_profile(args.profile_id)
        if args.command == "install":
            output = install_server(profile, announce=True)
            if output:
                print(output)
        elif args.command == "generate":
            script_path = generate_start_script(profile)
            print(f"[generate] profile={profile.id} -> wrote {script_path}")
        elif args.command == "config":
            generate_config(profile)
            print(f"[config] profile={profile.id} -> wrote GameUserSettings.ini")
        elif args.command == "start":
            print(start_server(profile))
        elif args.command == "stop":
            print(stop_server(profile))
        elif args.command == "status":
            print(status_server(profile))
        elif args.command == "logs":
            print(read_logs(profile))
        elif args.command == "health":
            print(health_server(profile))
        elif args.command == "timeline":
            print(timeline_server(profile))
        elif args.command == "doctor":
            print(doctor_profile(profile))
        else:
            parser.error(f"unknown command: {args.command}")
    except ValueError as exc:
        if args.command == "doctor":
            parser.exit(1, f"[doctor] profile={args.profile_id}\n[fail] profile loaded: {exc}\n")
        parser.exit(1, f"{exc}\n")
    except RuntimeError as exc:
        parser.exit(1, f"{exc}\n")

    return 0
