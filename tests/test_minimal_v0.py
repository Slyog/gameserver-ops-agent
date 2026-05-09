import json
import threading
from dataclasses import replace
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from asa_ops.artifact_index import rebuild_index
from asa_ops.cli import main
from asa_ops.demo_seed import demo_seed
from asa_ops.ops_report import ops_report
from asa_ops.plan_runner import PlanRunFailed, run_plan
from asa_ops.profile import Runtime, load_profile
from asa_ops.presets import format_game_user_settings, merge_presets
from asa_ops.query_runs import query_runs
from asa_ops.recover import recover
from asa_ops.recovery import recovery_contracts
from asa_ops.recovery_audit import recovery_history, replay_recovery
from asa_ops.replay import replay_plan, replay_profile
from asa_ops.server import doctor_profile, events_file_path, game_user_settings_path, generate_config, generate_start_script, health_server, health_state_file_path, install_server, read_logs, start_server, status_server, stop_server, timeline_server
from asa_ops.snapshot import create_snapshot
from asa_ops.stats import runtime_statistics
from asa_ops.trends import runtime_trends
from asa_ops.ui import _timeline_entries, create_ui_server, render_ui
from asa_ops.watch import watch_once


class MinimalV0Tests(TestCase):
    def test_loads_default_profile(self):
        profile = load_profile("asa-local")

        self.assertEqual(profile.id, "asa-local")
        self.assertEqual(profile.game, "asa")
        self.assertEqual(profile.map, "TheIsland_WP")
        self.assertEqual(profile.ports.game, 7777)
        self.assertEqual(profile.presets, ["mid_rate", "high_xp"])
        self.assertEqual(profile.runtime.install_dir, Path("C:/asa-server"))
        self.assertEqual(profile.runtime.steamcmd_path, Path("C:/steamcmd/steamcmd.exe"))

    def test_preset_merge(self):
        self.assertEqual(
            merge_presets(["mid_rate"]),
            {
                "XPMultiplier": 2,
                "HarvestAmountMultiplier": 3,
                "TamingSpeedMultiplier": 5,
            },
        )

    def test_preset_override_order(self):
        self.assertEqual(
            merge_presets(["mid_rate", "high_xp"]),
            {
                "XPMultiplier": 5,
                "HarvestAmountMultiplier": 3,
                "TamingSpeedMultiplier": 5,
            },
        )

    def test_config_output_is_deterministic(self):
        values = {
            "TamingSpeedMultiplier": 5,
            "XPMultiplier": 5,
            "HarvestAmountMultiplier": 3,
        }

        self.assertEqual(
            format_game_user_settings(values),
            "XPMultiplier=5\n"
            "HarvestAmountMultiplier=3\n"
            "TamingSpeedMultiplier=5\n",
        )

    def test_generates_game_user_settings_from_profile_presets(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                config_path = generate_config(profile)
                first = config_path.read_text(encoding="utf-8")
                generate_config(profile)
                second = game_user_settings_path(profile, generated_root).read_text(encoding="utf-8")

        self.assertEqual(config_path, generated_root / "asa-local" / "GameUserSettings.ini")
        self.assertEqual(
            first,
            "XPMultiplier=5\n"
            "HarvestAmountMultiplier=3\n"
            "TamingSpeedMultiplier=5\n",
        )
        self.assertEqual(first, second)

    def test_replay_plan_renders_artifact_deterministically(self):
        with TemporaryDirectory() as temp_dir:
            artifact_path = Path(temp_dir) / "plan.json"
            artifact_path.write_text(json.dumps(_sample_plan_artifact()) + "\n", encoding="utf-8")

            output = replay_plan(artifact_path)

        self.assertEqual(
            output,
            "\n".join(
                [
                    "PLAN REPLAY",
                    "-----------",
                    "profile: asa-local",
                    f"artifact: {artifact_path}",
                    "",
                    "METADATA",
                    "--------",
                    "started_at: 2026-05-06T01:02:03Z",
                    "completed_at: 2026-05-06T01:02:08Z",
                    "duration_seconds: 5.0",
                    "",
                    "STEPS",
                    "-----",
                    "doctor: OK",
                    "health: OK",
                    "",
                    "TRANSITIONS",
                    "-----------",
                    "UNKNOWN -> READY",
                    "reason: ready_log_and_process_running",
                    "",
                    "RUNTIME SUMMARY",
                    "---------------",
                    "ended_in: READY",
                    "transition_count: 1",
                    "became_ready: true",
                    "",
                    "FAILURE SUMMARY",
                    "---------------",
                    "failed: false",
                    "failed_step: null",
                    "reason: null",
                    "runtime_ended_in: READY",
                    "",
                    "OUTCOME",
                    "-------",
                    "status: success",
                    "classification: became_ready",
                    "explanation: Plan completed and runtime ended READY",
                ]
            ),
        )

    def test_replay_handles_missing_profile_history(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.replay.GENERATED_ROOT", generated_root):
                output = replay_profile("asa-local")

        self.assertEqual(output, "[replay] profile=asa-local -> no persisted runtime history found")

    def test_replay_selects_latest_plan_artifact(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            plan_runs = generated_root / "asa-local" / "plan-runs"
            plan_runs.mkdir(parents=True)
            older = _sample_plan_artifact(profile="asa-local")
            older["outcome"]["classification"] = "completed_without_transitions"
            newer = _sample_plan_artifact(profile="asa-local")
            newer["outcome"]["classification"] = "became_ready"
            (plan_runs / "20260506T010205.000000Z.json").write_text(json.dumps(older) + "\n", encoding="utf-8")
            (plan_runs / "2026-05-06T01-02-06.000000Z.json").write_text(json.dumps(newer) + "\n", encoding="utf-8")

            with patch("asa_ops.replay.GENERATED_ROOT", generated_root):
                output = replay_profile("asa-local")

        self.assertIn("artifact: " + str(plan_runs / "2026-05-06T01-02-06.000000Z.json"), output)
        self.assertIn("classification: became_ready", output)

    def test_replay_uses_index_when_present(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            plan_runs = generated_root / "asa-local" / "plan-runs"
            plan_runs.mkdir(parents=True)
            artifact = _sample_plan_artifact()
            artifact["outcome"]["classification"] = "from_index"
            artifact_path = plan_runs / "2026-05-06T01-02-03.000000Z.json"
            artifact_path.write_text(json.dumps(artifact) + "\n", encoding="utf-8")
            index_path = plan_runs / "index.json"
            index_path.write_text(
                json.dumps(
                    {
                        "profile": "asa-local",
                        "generated_at": "2026-05-06T01:02:04Z",
                        "artifacts": [
                            {
                                "artifact": artifact_path.name,
                                "started_at": "2026-05-06T01:02:03Z",
                                "completed_at": "2026-05-06T01:02:08Z",
                                "duration_seconds": 5.0,
                                "status": "success",
                                "classification": "from_index",
                                "runtime_ended_in": "READY",
                            }
                        ],
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            with patch("asa_ops.replay.GENERATED_ROOT", generated_root):
                with patch("asa_ops.artifact_index.GENERATED_ROOT", generated_root):
                    output = replay_profile("asa-local")

        self.assertIn("artifact: " + str(artifact_path), output)
        self.assertIn("classification: from_index", output)

    def test_replay_does_not_mutate_runtime_files(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            profile_root = generated_root / "asa-local"
            plan_runs = profile_root / "plan-runs"
            plan_runs.mkdir(parents=True)
            events_path = profile_root / "events.jsonl"
            state_path = profile_root / "health-state.json"
            artifact_path = plan_runs / "2026-05-06T01-02-03Z.json"
            events_path.write_text('{"event":"server_ready","profile":"asa-local","timestamp":"2026-05-06T01:02:03Z"}\n', encoding="utf-8")
            state_path.write_text('{\n  "state": "READY"\n}\n', encoding="utf-8")
            artifact_path.write_text(json.dumps(_sample_plan_artifact()) + "\n", encoding="utf-8")
            before = {
                events_path: events_path.read_text(encoding="utf-8"),
                state_path: state_path.read_text(encoding="utf-8"),
                artifact_path: artifact_path.read_text(encoding="utf-8"),
            }

            with patch("asa_ops.replay.GENERATED_ROOT", generated_root):
                replay_profile("asa-local")
            replay_plan(artifact_path)

            after = {
                events_path: events_path.read_text(encoding="utf-8"),
                state_path: state_path.read_text(encoding="utf-8"),
                artifact_path: artifact_path.read_text(encoding="utf-8"),
            }

        self.assertEqual(before, after)

    def test_rebuild_index_writes_sorted_artifacts_newest_first(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            plan_runs = generated_root / "asa-local" / "plan-runs"
            plan_runs.mkdir(parents=True)
            older = _sample_plan_artifact()
            older["started_at"] = "2026-05-06T01:02:03Z"
            older["outcome"]["classification"] = "older"
            newer = _sample_plan_artifact()
            newer["started_at"] = "2026-05-06T01:02:04Z"
            newer["outcome"]["classification"] = "newer"
            (plan_runs / "2026-05-06T01-02-03.000000Z.json").write_text(json.dumps(older) + "\n", encoding="utf-8")
            (plan_runs / "2026-05-06T01-02-04.000000Z.json").write_text(json.dumps(newer) + "\n", encoding="utf-8")

            with patch("asa_ops.artifact_index.GENERATED_ROOT", generated_root):
                with patch("asa_ops.artifact_index._now_timestamp", return_value="2026-05-06T01:02:05Z"):
                    index_path = rebuild_index("asa-local")
                    index = json.loads(index_path.read_text(encoding="utf-8"))

        self.assertEqual(index["profile"], "asa-local")
        self.assertEqual(index["generated_at"], "2026-05-06T01:02:05Z")
        self.assertEqual(
            [artifact["artifact"] for artifact in index["artifacts"]],
            ["2026-05-06T01-02-04.000000Z.json", "2026-05-06T01-02-03.000000Z.json"],
        )
        self.assertEqual(index["artifacts"][0]["classification"], "newer")

    def test_rebuild_index_ignores_index_json(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            plan_runs = generated_root / "asa-local" / "plan-runs"
            plan_runs.mkdir(parents=True)
            (plan_runs / "2026-05-06T01-02-03.000000Z.json").write_text(json.dumps(_sample_plan_artifact()) + "\n", encoding="utf-8")
            (plan_runs / "index.json").write_text('{"artifacts":[{"artifact":"old.json"}]}\n', encoding="utf-8")

            with patch("asa_ops.artifact_index.GENERATED_ROOT", generated_root):
                with patch("asa_ops.artifact_index._now_timestamp", return_value="2026-05-06T01:02:05Z"):
                    index = json.loads(rebuild_index("asa-local").read_text(encoding="utf-8"))

        self.assertEqual(len(index["artifacts"]), 1)
        self.assertEqual(index["artifacts"][0]["artifact"], "2026-05-06T01-02-03.000000Z.json")

    def test_rebuild_index_handles_no_artifacts(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.artifact_index.GENERATED_ROOT", generated_root):
                with patch("asa_ops.artifact_index._now_timestamp", return_value="2026-05-06T01:02:05Z"):
                    index = json.loads(rebuild_index("asa-local").read_text(encoding="utf-8"))

        self.assertEqual(index["artifacts"], [])

    def test_rebuild_index_is_deterministic_with_fixed_time(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            plan_runs = generated_root / "asa-local" / "plan-runs"
            plan_runs.mkdir(parents=True)
            (plan_runs / "2026-05-06T01-02-03.000000Z.json").write_text(json.dumps(_sample_plan_artifact()) + "\n", encoding="utf-8")

            with patch("asa_ops.artifact_index.GENERATED_ROOT", generated_root):
                with patch("asa_ops.artifact_index._now_timestamp", return_value="2026-05-06T01:02:05Z"):
                    first_path = rebuild_index("asa-local")
                    first = first_path.read_text(encoding="utf-8")
                    second_path = rebuild_index("asa-local")
                    second = second_path.read_text(encoding="utf-8")

        self.assertEqual(first, second)

    def test_query_runs_lists_indexed_artifacts(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            plan_runs = generated_root / "asa-local" / "plan-runs"
            plan_runs.mkdir(parents=True)
            (plan_runs / "index.json").write_text(
                json.dumps(
                    {
                        "profile": "asa-local",
                        "generated_at": "2026-05-06T01:02:05Z",
                        "artifacts": [
                            _query_index_entry("newer.json", "2026-05-06T01:02:04Z", "success", "became_ready", "READY", 1.25),
                            _query_index_entry("older.json", "2026-05-06T01:02:03Z", "failed", "health_check_failed", "NOT_READY", 2.5),
                        ],
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            with patch("asa_ops.query_runs.GENERATED_ROOT", generated_root):
                output = query_runs("asa-local")

        self.assertEqual(
            output,
            "\n".join(
                [
                    "PLAN RUNS",
                    "---------",
                    "artifact | started_at | status | classification | runtime_ended_in | duration_seconds",
                    "newer.json | 2026-05-06T01:02:04Z | success | became_ready | READY | 1.25",
                    "older.json | 2026-05-06T01:02:03Z | failed | health_check_failed | NOT_READY | 2.5",
                ]
            ),
        )

    def test_query_runs_status_filter_works(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_query_index(temp_dir)

            with patch("asa_ops.query_runs.GENERATED_ROOT", generated_root):
                output = query_runs("asa-local", status="failed")

        self.assertIn("failed.json | 2026-05-06T01:02:03Z | failed | health_check_failed | NOT_READY | 2.5", output)
        self.assertNotIn("success.json", output)

    def test_query_runs_classification_filter_works(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_query_index(temp_dir)

            with patch("asa_ops.query_runs.GENERATED_ROOT", generated_root):
                output = query_runs("asa-local", classification="became_ready")

        self.assertIn("success.json | 2026-05-06T01:02:04Z | success | became_ready | READY | 1.25", output)
        self.assertNotIn("failed.json", output)

    def test_query_runs_ended_in_filter_works(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_query_index(temp_dir)

            with patch("asa_ops.query_runs.GENERATED_ROOT", generated_root):
                output = query_runs("asa-local", ended_in="NOT_READY")

        self.assertIn("failed.json | 2026-05-06T01:02:03Z | failed | health_check_failed | NOT_READY | 2.5", output)
        self.assertNotIn("success.json", output)

    def test_query_runs_limit_works(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_query_index(temp_dir)

            with patch("asa_ops.query_runs.GENERATED_ROOT", generated_root):
                output = query_runs("asa-local", limit=1)

        self.assertIn("success.json | 2026-05-06T01:02:04Z | success | became_ready | READY | 1.25", output)
        self.assertNotIn("failed.json", output)

    def test_query_runs_missing_index_works_from_artifacts(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            plan_runs = generated_root / "asa-local" / "plan-runs"
            plan_runs.mkdir(parents=True)
            artifact = _sample_plan_artifact()
            artifact["started_at"] = "2026-05-06T01:02:03Z"
            artifact["duration_seconds"] = 5.0
            (plan_runs / "2026-05-06T01-02-03.000000Z.json").write_text(json.dumps(artifact) + "\n", encoding="utf-8")

            with patch("asa_ops.query_runs.GENERATED_ROOT", generated_root):
                output = query_runs("asa-local")

        self.assertEqual(
            output,
            "\n".join(
                [
                    "PLAN RUNS",
                    "---------",
                    "artifact | started_at | status | classification | runtime_ended_in | duration_seconds",
                    "2026-05-06T01-02-03.000000Z.json | 2026-05-06T01:02:03Z | success | became_ready | READY | 5.0",
                ]
            ),
        )
        self.assertFalse((plan_runs / "index.json").exists())

    def test_query_runs_no_matches_prints_deterministic_message(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_query_index(temp_dir)

            with patch("asa_ops.query_runs.GENERATED_ROOT", generated_root):
                output = query_runs("asa-local", classification="runtime_stopped")

        self.assertEqual(output, "[query-runs] profile=asa-local -> no matching plan runs")

    def test_query_runs_does_not_mutate_runtime_files(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_query_index(temp_dir)
            profile_root = generated_root / "asa-local"
            events_path = profile_root / "events.jsonl"
            state_path = profile_root / "health-state.json"
            events_path.write_text('{"event":"server_ready","profile":"asa-local","timestamp":"2026-05-06T01:02:03Z"}\n', encoding="utf-8")
            state_path.write_text('{\n  "state": "READY"\n}\n', encoding="utf-8")
            before = {
                events_path: events_path.read_text(encoding="utf-8"),
                state_path: state_path.read_text(encoding="utf-8"),
            }

            with patch("asa_ops.query_runs.GENERATED_ROOT", generated_root):
                query_runs("asa-local", status="success")

            after = {
                events_path: events_path.read_text(encoding="utf-8"),
                state_path: state_path.read_text(encoding="utf-8"),
            }

        self.assertEqual(before, after)

    def test_stats_aggregation_works(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_stats_index(temp_dir)

            with patch("asa_ops.stats.GENERATED_ROOT", generated_root):
                output = runtime_statistics("asa-local")

        self.assertEqual(
            output,
            "\n".join(
                [
                    "RUNTIME STATISTICS",
                    "------------------",
                    "profile: asa-local",
                    "",
                    "RUN COUNTS",
                    "----------",
                    "total_runs: 4",
                    "successful_runs: 2",
                    "failed_runs: 2",
                    "success_rate_percent: 50.00",
                    "",
                    "CLASSIFICATIONS",
                    "---------------",
                    "became_ready: 1",
                    "completed_without_transitions: 1",
                    "completed: 0",
                    "health_check_failed: 1",
                    "runtime_stopped: 0",
                    "failed_after_ready: 0",
                    "failed: 1",
                    "",
                    "RUNTIME END STATES",
                    "------------------",
                    "READY: 1",
                    "NOT_READY: 1",
                    "STOPPED: 0",
                    "STARTING: 0",
                    "UNKNOWN: 1",
                    "NO_LOGS: 1",
                    "",
                    "DURATIONS",
                    "---------",
                    "average_duration_seconds: 3.0",
                    "shortest_duration_seconds: 0.0",
                    "longest_duration_seconds: 6.0",
                    "",
                    "LATEST",
                    "------",
                    "artifact: run-4.json",
                    "status: success",
                    "classification: became_ready",
                ]
            ),
        )

    def test_stats_success_and_failure_counts_are_correct(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_stats_index(temp_dir)

            with patch("asa_ops.stats.GENERATED_ROOT", generated_root):
                output = runtime_statistics("asa-local")

        self.assertIn("total_runs: 4", output)
        self.assertIn("successful_runs: 2", output)
        self.assertIn("failed_runs: 2", output)
        self.assertIn("success_rate_percent: 50.00", output)

    def test_stats_classification_counts_are_correct(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_stats_index(temp_dir)

            with patch("asa_ops.stats.GENERATED_ROOT", generated_root):
                output = runtime_statistics("asa-local")

        self.assertIn("became_ready: 1", output)
        self.assertIn("completed_without_transitions: 1", output)
        self.assertIn("health_check_failed: 1", output)
        self.assertIn("failed: 1", output)

    def test_stats_runtime_end_state_counts_are_correct(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_stats_index(temp_dir)

            with patch("asa_ops.stats.GENERATED_ROOT", generated_root):
                output = runtime_statistics("asa-local")

        self.assertIn("READY: 1", output)
        self.assertIn("NOT_READY: 1", output)
        self.assertIn("UNKNOWN: 1", output)
        self.assertIn("NO_LOGS: 1", output)

    def test_stats_duration_calculations_are_correct(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_stats_index(temp_dir)

            with patch("asa_ops.stats.GENERATED_ROOT", generated_root):
                output = runtime_statistics("asa-local")

        self.assertIn("average_duration_seconds: 3.0", output)
        self.assertIn("shortest_duration_seconds: 0.0", output)
        self.assertIn("longest_duration_seconds: 6.0", output)

    def test_stats_missing_index_works_from_artifacts(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            plan_runs = generated_root / "asa-local" / "plan-runs"
            plan_runs.mkdir(parents=True)
            ready = _sample_plan_artifact()
            ready["duration_seconds"] = 4.0
            failed = _sample_plan_artifact()
            failed["duration_seconds"] = 2.0
            failed["failure_summary"]["failed"] = True
            failed["failure_summary"]["runtime_ended_in"] = "NOT_READY"
            failed["outcome"] = {
                "status": "failed",
                "classification": "health_check_failed",
                "explanation": "Plan failed because runtime was not READY",
            }
            (plan_runs / "2026-05-06T01-02-04.000000Z.json").write_text(json.dumps(ready) + "\n", encoding="utf-8")
            (plan_runs / "2026-05-06T01-02-03.000000Z.json").write_text(json.dumps(failed) + "\n", encoding="utf-8")

            with patch("asa_ops.stats.GENERATED_ROOT", generated_root):
                output = runtime_statistics("asa-local")

        self.assertIn("total_runs: 2", output)
        self.assertIn("successful_runs: 1", output)
        self.assertIn("failed_runs: 1", output)
        self.assertIn("average_duration_seconds: 3.0", output)
        self.assertIn("artifact: 2026-05-06T01-02-04.000000Z.json", output)
        self.assertFalse((plan_runs / "index.json").exists())

    def test_stats_empty_artifact_case_prints_deterministic_message(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.stats.GENERATED_ROOT", generated_root):
                output = runtime_statistics("asa-local")

        self.assertEqual(output, "[stats] profile=asa-local -> no persisted plan artifacts found")

    def test_stats_command_is_read_only(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_stats_index(temp_dir)
            profile_root = generated_root / "asa-local"
            events_path = profile_root / "events.jsonl"
            state_path = profile_root / "health-state.json"
            index_path = profile_root / "plan-runs" / "index.json"
            events_path.write_text('{"event":"server_ready","profile":"asa-local","timestamp":"2026-05-06T01:02:03Z"}\n', encoding="utf-8")
            state_path.write_text('{\n  "state": "READY"\n}\n', encoding="utf-8")
            before = {
                events_path: events_path.read_text(encoding="utf-8"),
                state_path: state_path.read_text(encoding="utf-8"),
                index_path: index_path.read_text(encoding="utf-8"),
            }
            stdout = StringIO()

            with patch("asa_ops.stats.GENERATED_ROOT", generated_root):
                with redirect_stdout(stdout):
                    exit_code = main(["stats", "asa-local"])

            after = {
                events_path: events_path.read_text(encoding="utf-8"),
                state_path: state_path.read_text(encoding="utf-8"),
                index_path: index_path.read_text(encoding="utf-8"),
            }

        self.assertEqual(exit_code, 0)
        self.assertIn("RUNTIME STATISTICS", stdout.getvalue())
        self.assertEqual(before, after)

    def test_trends_streak_calculations_work(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_trends_index(temp_dir)

            with patch("asa_ops.trends.GENERATED_ROOT", generated_root):
                output = runtime_trends("asa-local")

        self.assertIn("consecutive_successes: 2", output)
        self.assertIn("consecutive_failures: 0", output)

    def test_trends_recent_success_rates_work(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_trends_index(temp_dir)

            with patch("asa_ops.trends.GENERATED_ROOT", generated_root):
                output = runtime_trends("asa-local")

        self.assertIn("success_rate_last_5: 60.0", output)
        self.assertIn("success_rate_last_10: 70.0", output)

    def test_trends_health_failure_counts_work(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_trends_index(temp_dir)

            with patch("asa_ops.trends.GENERATED_ROOT", generated_root):
                output = runtime_trends("asa-local")

        self.assertIn("health_check_failures_last_5: 2", output)
        self.assertIn("health_check_failures_last_10: 2", output)

    def test_trends_failures_increasing_logic_works(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_trends_index(temp_dir)

            with patch("asa_ops.trends.GENERATED_ROOT", generated_root):
                output = runtime_trends("asa-local")

        self.assertIn("failures_increasing: true", output)
        self.assertIn("failures_decreasing: false", output)

    def test_trends_failures_decreasing_logic_works(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_decreasing_trends_index(temp_dir)

            with patch("asa_ops.trends.GENERATED_ROOT", generated_root):
                output = runtime_trends("asa-local")

        self.assertIn("failures_increasing: false", output)
        self.assertIn("failures_decreasing: true", output)

    def test_trends_unstable_runtime_pattern_logic_works(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_trends_index(temp_dir)

            with patch("asa_ops.trends.GENERATED_ROOT", generated_root):
                output = runtime_trends("asa-local")

        self.assertIn("unstable_runtime_pattern: true", output)
        self.assertIn("stable_success_pattern: false", output)

    def test_trends_missing_index_works_from_artifacts(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            plan_runs = generated_root / "asa-local" / "plan-runs"
            plan_runs.mkdir(parents=True)
            ready = _sample_plan_artifact()
            ready["failure_summary"]["runtime_ended_in"] = "READY"
            ready["outcome"] = {
                "status": "success",
                "classification": "became_ready",
                "explanation": "Plan completed and runtime ended READY",
            }
            failed = _sample_plan_artifact()
            failed["failure_summary"]["runtime_ended_in"] = "NOT_READY"
            failed["outcome"] = {
                "status": "failed",
                "classification": "health_check_failed",
                "explanation": "Plan failed because runtime was not READY",
            }
            (plan_runs / "2026-05-06T01-02-04.000000Z.json").write_text(json.dumps(ready) + "\n", encoding="utf-8")
            (plan_runs / "2026-05-06T01-02-03.000000Z.json").write_text(json.dumps(failed) + "\n", encoding="utf-8")

            with patch("asa_ops.trends.GENERATED_ROOT", generated_root):
                output = runtime_trends("asa-local")

        self.assertIn("status: success", output)
        self.assertIn("classification: became_ready", output)
        self.assertIn("runtime_end_state: READY", output)
        self.assertIn("success_rate_last_5: 50.0", output)
        self.assertFalse((plan_runs / "index.json").exists())

    def test_trends_empty_history_case_works(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.trends.GENERATED_ROOT", generated_root):
                output = runtime_trends("asa-local")

        self.assertEqual(output, "no persisted runtime history found")

    def test_trends_command_is_read_only(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_trends_index(temp_dir)
            profile_root = generated_root / "asa-local"
            events_path = profile_root / "events.jsonl"
            state_path = profile_root / "health-state.json"
            index_path = profile_root / "plan-runs" / "index.json"
            events_path.write_text('{"event":"server_ready","profile":"asa-local","timestamp":"2026-05-06T01:02:03Z"}\n', encoding="utf-8")
            state_path.write_text('{\n  "state": "READY"\n}\n', encoding="utf-8")
            before = {
                events_path: events_path.read_text(encoding="utf-8"),
                state_path: state_path.read_text(encoding="utf-8"),
                index_path: index_path.read_text(encoding="utf-8"),
            }
            stdout = StringIO()

            with patch("asa_ops.trends.GENERATED_ROOT", generated_root):
                with redirect_stdout(stdout):
                    exit_code = main(["trends", "asa-local"])

            after = {
                events_path: events_path.read_text(encoding="utf-8"),
                state_path: state_path.read_text(encoding="utf-8"),
                index_path: index_path.read_text(encoding="utf-8"),
            }

        self.assertEqual(exit_code, 0)
        self.assertIn("RUNTIME TRENDS", stdout.getvalue())
        self.assertEqual(before, after)

    def test_watch_once_healthy_derivation(self):
        with TemporaryDirectory() as temp_dir:
            profile = _profile_with_log(temp_dir, _ready_log_text())
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.watch.GENERATED_ROOT", generated_root):
                with patch("asa_ops.watch._tracked_process_running", return_value=True):
                    with patch("asa_ops.watch._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        output = watch_once(profile)

        self.assertEqual(
            output,
            "[watch]\n"
            "profile=asa-local\n"
            "observed_state=healthy\n"
            "recommendation=none\n"
            "reason=runtime currently READY and process active",
        )

    def test_watch_once_stopped_derivation(self):
        with TemporaryDirectory() as temp_dir:
            profile = _profile_with_log(temp_dir, _ready_log_text())
            generated_root = Path(temp_dir) / "generated"
            profile_root = generated_root / "asa-local"
            profile_root.mkdir(parents=True)
            (profile_root / "health-state.json").write_text('{\n  "state": "READY"\n}\n', encoding="utf-8")
            (profile_root / "events.jsonl").write_text(
                '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:03Z","from":"READY","to":"STOPPED","reason":"ready_log_but_process_missing"}\n',
                encoding="utf-8",
            )

            with patch("asa_ops.watch.GENERATED_ROOT", generated_root):
                with patch("asa_ops.watch._tracked_process_running", return_value=False):
                    with patch("asa_ops.watch._now_timestamp", return_value="2026-05-06T01:02:04Z"):
                        output = watch_once(profile)

        self.assertIn("observed_state=stopped", output)
        self.assertIn("recommendation=restart_candidate", output)
        self.assertIn("reason=process stopped after previously READY runtime", output)

    def test_watch_once_unstable_derivation(self):
        with TemporaryDirectory() as temp_dir:
            profile = _profile_with_log(temp_dir, "booting\n")
            generated_root = Path(temp_dir) / "generated"
            profile_root = generated_root / "asa-local"
            profile_root.mkdir(parents=True)
            (profile_root / "events.jsonl").write_text(
                "\n".join(
                    [
                        '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:01Z","from":"UNKNOWN","to":"READY","reason":"ready_log_and_process_running"}',
                        '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:02Z","from":"READY","to":"STOPPED","reason":"ready_log_but_process_missing"}',
                        '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:03Z","from":"STOPPED","to":"READY","reason":"ready_log_and_process_running"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            with patch("asa_ops.watch.GENERATED_ROOT", generated_root):
                with patch("asa_ops.watch._tracked_process_running", return_value=False):
                    with patch("asa_ops.watch._now_timestamp", return_value="2026-05-06T01:02:04Z"):
                        output = watch_once(profile)

        self.assertIn("observed_state=unstable", output)
        self.assertIn("recommendation=investigate_runtime", output)

    def test_watch_once_unknown_derivation(self):
        with TemporaryDirectory() as temp_dir:
            profile = _profile_with_log(temp_dir, None)
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.watch.GENERATED_ROOT", generated_root):
                with patch("asa_ops.watch._tracked_process_running", return_value=False):
                    with patch("asa_ops.watch._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        output = watch_once(profile)

        self.assertIn("observed_state=unknown", output)
        self.assertIn("recommendation=observe", output)
        self.assertIn("reason=no process tracked and logs are missing", output)

    def test_watch_once_persists_observation_artifact(self):
        with TemporaryDirectory() as temp_dir:
            profile = _profile_with_log(temp_dir, _ready_log_text())
            generated_root = Path(temp_dir) / "generated"
            _write_watch_history(generated_root)

            with patch("asa_ops.watch.GENERATED_ROOT", generated_root):
                with patch("asa_ops.watch._tracked_process_running", return_value=True):
                    with patch("asa_ops.watch._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        watch_once(profile)

            artifact_path = generated_root / "asa-local" / "watch-observations" / "2026-05-06T01-02-03Z.json"
            artifact = json.loads(artifact_path.read_text(encoding="utf-8"))

        self.assertEqual(artifact["profile"], "asa-local")
        self.assertEqual(artifact["observed_state"], "healthy")
        self.assertEqual(artifact["recommendation"], "none")
        self.assertEqual(artifact["process_running"], True)
        self.assertEqual(artifact["current_health"], "READY")
        self.assertEqual(artifact["recent_transition_count"], 1)
        self.assertEqual(artifact["recent_classifications"], ["became_ready", "health_check_failed"])
        self.assertEqual(artifact["recent_failures"], 1)

    def test_watch_once_does_not_mutate_runtime_state_files(self):
        with TemporaryDirectory() as temp_dir:
            profile = _profile_with_log(temp_dir, _ready_log_text())
            generated_root = Path(temp_dir) / "generated"
            _write_watch_history(generated_root)
            profile_root = generated_root / "asa-local"
            state_path = profile_root / "health-state.json"
            events_path = profile_root / "events.jsonl"
            index_path = profile_root / "plan-runs" / "index.json"
            state_path.write_text('{\n  "state": "READY"\n}\n', encoding="utf-8")
            before = {
                state_path: state_path.read_text(encoding="utf-8"),
                events_path: events_path.read_text(encoding="utf-8"),
                index_path: index_path.read_text(encoding="utf-8"),
            }
            stdout = StringIO()

            with patch("asa_ops.watch.GENERATED_ROOT", generated_root):
                with patch("asa_ops.watch._tracked_process_running", return_value=True):
                    with patch("asa_ops.watch._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        with redirect_stdout(stdout):
                            exit_code = main(["watch-once", "asa-local"])

            after = {
                state_path: state_path.read_text(encoding="utf-8"),
                events_path: events_path.read_text(encoding="utf-8"),
                index_path: index_path.read_text(encoding="utf-8"),
            }
            artifact_path = profile_root / "watch-observations" / "2026-05-06T01-02-03Z.json"
            artifact_exists = artifact_path.exists()

        self.assertEqual(exit_code, 0)
        self.assertIn("[watch]", stdout.getvalue())
        self.assertEqual(before, after)
        self.assertTrue(artifact_exists)

    def test_watch_once_recommendation_semantics(self):
        with TemporaryDirectory() as temp_dir:
            profile = _profile_with_log(temp_dir, "BattlEye successfully started.\n")
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.watch.GENERATED_ROOT", generated_root):
                with patch("asa_ops.watch._tracked_process_running", return_value=True):
                    with patch("asa_ops.watch._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        output = watch_once(profile)

        self.assertIn("observed_state=starting", output)
        self.assertIn("recommendation=observe", output)

    def test_recovery_contract_stopped_maps_to_restart_once(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.recovery.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recovery._observation", return_value=_watch_observation("stopped", "restart_candidate", ["runtime_stopped"])):
                    with patch("asa_ops.recovery._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        output = recovery_contracts(profile)

        self.assertIn("classification=runtime_stopped", output)
        self.assertIn("allowed_action=restart_once", output)
        self.assertIn("verification_required=health_ready", output)
        self.assertIn("eligible=true", output)

    def test_recovery_contract_healthy_maps_to_no_action(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.recovery.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recovery._observation", return_value=_watch_observation("healthy", "none", ["became_ready"])):
                    with patch("asa_ops.recovery._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        output = recovery_contracts(profile)

        self.assertIn("classification=healthy", output)
        self.assertIn("allowed_action=none", output)
        self.assertIn("eligible=false", output)
        self.assertIn("reason=no recovery action required", output)

    def test_recovery_contract_unstable_maps_to_inspect_logs(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.recovery.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recovery._observation", return_value=_watch_observation("unstable", "investigate_runtime", ["failed"])):
                    with patch("asa_ops.recovery._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        output = recovery_contracts(profile)

        self.assertIn("allowed_action=inspect_logs", output)
        self.assertIn("eligible=false", output)
        self.assertIn("reason=runtime instability requires log inspection", output)

    def test_recovery_contract_unknown_maps_to_manual_intervention(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.recovery.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recovery._observation", return_value=_watch_observation("unknown", "observe", [])):
                    with patch("asa_ops.recovery._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        output = recovery_contracts(profile)

        self.assertIn("classification=unknown", output)
        self.assertIn("allowed_action=manual_intervention", output)
        self.assertIn("eligible=false", output)

    def test_recovery_contract_failed_after_ready_mapping(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.recovery.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recovery._observation", return_value=_watch_observation("not_ready", "inspect_logs", ["failed_after_ready"])):
                    with patch("asa_ops.recovery._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        output = recovery_contracts(profile)

        self.assertIn("classification=failed_after_ready", output)
        self.assertIn("allowed_action=restart_once", output)
        self.assertIn("verification_required=health_ready", output)

    def test_recovery_contract_artifact_persistence(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            watch_dir = generated_root / "asa-local" / "watch-observations"
            watch_dir.mkdir(parents=True)
            source_watch = watch_dir / "2026-05-06T01-02-02Z.json"
            source_watch.write_text('{"observed_state":"stopped"}\n', encoding="utf-8")

            with patch("asa_ops.recovery.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recovery._observation", return_value=_watch_observation("stopped", "restart_candidate", ["runtime_stopped"])):
                    with patch("asa_ops.recovery._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        recovery_contracts(profile)

            artifact_path = generated_root / "asa-local" / "recovery-contracts" / "2026-05-06T01-02-03Z.json"
            artifact = json.loads(artifact_path.read_text(encoding="utf-8"))

        self.assertEqual(artifact["contract_id"], "asa-local-2026-05-06T01-02-03Z")
        self.assertEqual(artifact["source_watch_observation"], str(source_watch))
        self.assertEqual(artifact["derived_at"], "2026-05-06T01:02:03Z")
        self.assertEqual(artifact["contract"]["allowed_action"], "restart_once")
        self.assertEqual(artifact["contract"]["verification_required"], "health_ready")
        self.assertEqual(artifact["contract"]["eligible"], True)

    def test_recovery_contract_append_only_behavior(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.recovery.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recovery._observation", return_value=_watch_observation("healthy", "none", ["became_ready"])):
                    with patch("asa_ops.recovery._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        recovery_contracts(profile)
                        recovery_contracts(profile)

            artifacts = sorted((generated_root / "asa-local" / "recovery-contracts").glob("*.json"))

        self.assertEqual([artifact.name for artifact in artifacts], ["2026-05-06T01-02-03Z-1.json", "2026-05-06T01-02-03Z.json"])

    def test_recovery_contract_read_only_guarantee(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            profile_root = generated_root / "asa-local"
            plan_runs = profile_root / "plan-runs"
            plan_runs.mkdir(parents=True)
            events_path = profile_root / "events.jsonl"
            state_path = profile_root / "health-state.json"
            index_path = plan_runs / "index.json"
            events_path.write_text('{"event":"server_ready","profile":"asa-local","timestamp":"2026-05-06T01:02:03Z"}\n', encoding="utf-8")
            state_path.write_text('{\n  "state": "READY"\n}\n', encoding="utf-8")
            index_path.write_text('{"artifacts":[]}\n', encoding="utf-8")
            before = {
                events_path: events_path.read_text(encoding="utf-8"),
                state_path: state_path.read_text(encoding="utf-8"),
                index_path: index_path.read_text(encoding="utf-8"),
            }
            stdout = StringIO()

            with patch("asa_ops.recovery.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recovery._observation", return_value=_watch_observation("healthy", "none", ["became_ready"])):
                    with patch("asa_ops.recovery._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                        with redirect_stdout(stdout):
                            exit_code = main(["recovery-contracts", "asa-local"])

            after = {
                events_path: events_path.read_text(encoding="utf-8"),
                state_path: state_path.read_text(encoding="utf-8"),
                index_path: index_path.read_text(encoding="utf-8"),
            }

        self.assertEqual(exit_code, 0)
        self.assertIn("[recovery-contract]", stdout.getvalue())
        self.assertEqual(before, after)

    def test_recover_eligible_restart_success(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            _write_recovery_contract(generated_root, eligible=True, allowed_action="restart_once")

            with patch("asa_ops.recover.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recover.stop_server", return_value="[stop] ok") as stop:
                    with patch("asa_ops.recover.start_server", return_value="[start] ok") as start:
                        with patch("asa_ops.recover._verification_state", return_value=("READY", True)):
                            with patch("asa_ops.recover._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                                output = recover(profile)

            recovery_path = generated_root / "asa-local" / "recoveries" / "2026-05-06T01-02-03Z.json"
            result = json.loads(recovery_path.read_text(encoding="utf-8"))
            events = [json.loads(line) for line in (generated_root / "asa-local" / "events.jsonl").read_text(encoding="utf-8").splitlines()]

        self.assertIn("action=restart_once", output)
        self.assertIn("verification=recovery_succeeded", output)
        self.assertEqual(result["verification_result"], "recovery_succeeded")
        self.assertEqual(result["health_after"], "READY")
        self.assertEqual(result["process_running_after"], True)
        self.assertEqual(result["success"], True)
        self.assertEqual([event["event"] for event in events], ["recovery_started", "recovery_verified"])
        stop.assert_called_once_with(profile)
        start.assert_called_once_with(profile)

    def test_recover_eligible_restart_failure(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            _write_recovery_contract(generated_root, eligible=True, allowed_action="restart_once")

            with patch("asa_ops.recover.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recover.stop_server", return_value="[stop] ok"):
                    with patch("asa_ops.recover.start_server", return_value="[start] ok"):
                        with patch("asa_ops.recover._verification_state", return_value=("NOT_READY", True)):
                            with patch("asa_ops.recover._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                                output = recover(profile)

            result = json.loads((generated_root / "asa-local" / "recoveries" / "2026-05-06T01-02-03Z.json").read_text(encoding="utf-8"))
            events = [json.loads(line) for line in (generated_root / "asa-local" / "events.jsonl").read_text(encoding="utf-8").splitlines()]

        self.assertIn("verification=recovery_failed", output)
        self.assertEqual(result["verification_result"], "recovery_failed")
        self.assertEqual(result["health_after"], "NOT_READY")
        self.assertEqual(result["success"], False)
        self.assertEqual([event["event"] for event in events], ["recovery_started", "recovery_failed"])

    def test_recover_ineligible_contract_refusal(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            _write_recovery_contract(generated_root, eligible=False, allowed_action="restart_once")

            with patch("asa_ops.recover.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recover.stop_server") as stop:
                    with patch("asa_ops.recover.start_server") as start:
                        with patch("asa_ops.recover._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                            output = recover(profile)

            result = json.loads((generated_root / "asa-local" / "recoveries" / "2026-05-06T01-02-03Z.json").read_text(encoding="utf-8"))

        self.assertIn("verification=recovery_not_allowed", output)
        self.assertEqual(result["executed_action"], "none")
        self.assertEqual(result["reason"], "latest contract not eligible")
        stop.assert_not_called()
        start.assert_not_called()

    def test_recover_skips_unsupported_action(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            _write_recovery_contract(generated_root, eligible=True, allowed_action="inspect_logs")

            with patch("asa_ops.recover.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recover.stop_server") as stop:
                    with patch("asa_ops.recover.start_server") as start:
                        with patch("asa_ops.recover._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                            output = recover(profile)

            result = json.loads((generated_root / "asa-local" / "recoveries" / "2026-05-06T01-02-03Z.json").read_text(encoding="utf-8"))

        self.assertIn("verification=recovery_skipped", output)
        self.assertEqual(result["reason"], "latest contract action is not supported")
        stop.assert_not_called()
        start.assert_not_called()

    def test_recover_artifact_persistence(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            _write_recovery_contract(generated_root, eligible=True, allowed_action="restart_once", contract_id="contract-123")

            with patch("asa_ops.recover.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recover.stop_server", return_value="[stop] ok"):
                    with patch("asa_ops.recover.start_server", return_value="[start] ok"):
                        with patch("asa_ops.recover._verification_state", return_value=("READY", True)):
                            with patch("asa_ops.recover._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                                recover(profile)

            result = json.loads((generated_root / "asa-local" / "recoveries" / "2026-05-06T01-02-03Z.json").read_text(encoding="utf-8"))

        self.assertEqual(
            result,
            {
                "recovery_id": "asa-local-2026-05-06T01-02-03Z",
                "timestamp": "2026-05-06T01:02:03Z",
                "contract_id": "contract-123",
                "executed_action": "restart_once",
                "verification_result": "recovery_succeeded",
                "health_after": "READY",
                "process_running_after": True,
                "success": True,
                "reason": "runtime returned to READY state",
            },
        )

    def test_recover_event_emission(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            _write_recovery_contract(generated_root, eligible=False, allowed_action="restart_once")

            with patch("asa_ops.recover.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recover._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                    recover(profile)

            events = [json.loads(line) for line in (generated_root / "asa-local" / "events.jsonl").read_text(encoding="utf-8").splitlines()]

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event"], "recovery_skipped")
        self.assertEqual(events[0]["verification_result"], "recovery_not_allowed")

    def test_recover_single_action_guarantee_and_no_retry_behavior(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            _write_recovery_contract(generated_root, eligible=True, allowed_action="restart_once")

            with patch("asa_ops.recover.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recover.stop_server", return_value="[stop] ok") as stop:
                    with patch("asa_ops.recover.start_server", side_effect=RuntimeError("start failed")) as start:
                        with patch("asa_ops.recover._verification_state", return_value=("NOT_READY", False)):
                            with patch("asa_ops.recover._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                                output = recover(profile)

        self.assertIn("verification=recovery_failed", output)
        self.assertIn("reason=restart_once action failed before READY verification", output)
        stop.assert_called_once_with(profile)
        start.assert_called_once_with(profile)

    def test_recover_writes_recovery_index(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            _write_recovery_contract(generated_root, eligible=False, allowed_action="restart_once")

            with patch("asa_ops.recover.GENERATED_ROOT", generated_root):
                with patch("asa_ops.recover._now_timestamp", return_value="2026-05-06T01:02:03Z"):
                    recover(profile)

            index = json.loads((generated_root / "asa-local" / "recoveries" / "index.json").read_text(encoding="utf-8"))

        self.assertEqual(index["profile"], "asa-local")
        self.assertEqual(index["artifacts"][0]["artifact"], "2026-05-06T01-02-03Z.json")
        self.assertEqual(index["artifacts"][0]["verification_result"], "recovery_not_allowed")

    def test_recovery_history_listing(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_recovery_audit_history(temp_dir)

            with patch("asa_ops.recovery_audit.GENERATED_ROOT", generated_root):
                output = recovery_history("asa-local")

        self.assertEqual(
            output,
            "\n".join(
                [
                    "[recovery-history]",
                    "2026-05-06T01:02:04Z",
                    "action=restart_once",
                    "verification=recovery_failed",
                    "success=False",
                    "contract_id=contract-2",
                    "health_after=NOT_READY",
                    "reason=runtime failed READY verification",
                    "2026-05-06T01:02:03Z",
                    "action=restart_once",
                    "verification=recovery_succeeded",
                    "success=True",
                    "contract_id=contract-1",
                    "health_after=READY",
                    "reason=runtime returned to READY state",
                ]
            ),
        )

    def test_recovery_history_success_filtering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_recovery_audit_history(temp_dir)

            with patch("asa_ops.recovery_audit.GENERATED_ROOT", generated_root):
                output = recovery_history("asa-local", success=True)

        self.assertIn("verification=recovery_succeeded", output)
        self.assertNotIn("verification=recovery_failed", output)

    def test_recovery_history_limit_filtering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_recovery_audit_history(temp_dir)

            with patch("asa_ops.recovery_audit.GENERATED_ROOT", generated_root):
                output = recovery_history("asa-local", limit=1)

        self.assertIn("2026-05-06T01:02:04Z", output)
        self.assertNotIn("2026-05-06T01:02:03Z", output)

    def test_replay_recovery_reconstruction(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_recovery_audit_history(temp_dir)
            artifact_path = generated_root / "asa-local" / "recoveries" / "2026-05-06T01-02-03Z.json"

            with patch("asa_ops.recovery_audit.GENERATED_ROOT", generated_root):
                output = replay_recovery(artifact_path)

        self.assertEqual(
            output,
            "\n".join(
                [
                    "[replay-recovery]",
                    "recovery_id=asa-local-2026-05-06T01-02-03Z",
                    "contract_id=contract-1",
                    "action=restart_once",
                    "",
                    "contract:",
                    "allowed_action=restart_once",
                    "eligible=True",
                    "verification_required=health_ready",
                    "",
                    "events:",
                    "- recovery_started",
                    "- recovery_verified",
                    "",
                    "verification_result=recovery_succeeded",
                    "health_after=READY",
                    "process_running_after=True",
                    "success=True",
                    "reason=runtime returned to READY state",
                ]
            ),
        )

    def test_replay_recovery_read_only_guarantee(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_recovery_audit_history(temp_dir)
            artifact_path = generated_root / "asa-local" / "recoveries" / "2026-05-06T01-02-03Z.json"
            files = [
                generated_root / "asa-local" / "events.jsonl",
                generated_root / "asa-local" / "recoveries" / "2026-05-06T01-02-03Z.json",
                generated_root / "asa-local" / "recoveries" / "index.json",
                generated_root / "asa-local" / "recovery-contracts" / "2026-05-06T01-02-02Z.json",
            ]
            before = {path: path.read_text(encoding="utf-8") for path in files}

            with patch("asa_ops.recovery_audit.GENERATED_ROOT", generated_root):
                replay_recovery(artifact_path)

            after = {path: path.read_text(encoding="utf-8") for path in files}

        self.assertEqual(before, after)

    def test_recovery_history_fallback_without_index(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_recovery_audit_history(temp_dir)
            (generated_root / "asa-local" / "recoveries" / "index.json").unlink()

            with patch("asa_ops.recovery_audit.GENERATED_ROOT", generated_root):
                output = recovery_history("asa-local")

        self.assertIn("verification=recovery_failed", output)
        self.assertIn("verification=recovery_succeeded", output)
        self.assertFalse((generated_root / "asa-local" / "recoveries" / "index.json").exists())

    def test_recovery_audit_append_only_semantics(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            _write_recovery_contract(generated_root, eligible=False, allowed_action="restart_once")

            with patch("asa_ops.recover.GENERATED_ROOT", generated_root):
                with patch(
                    "asa_ops.recover._now_timestamp",
                    side_effect=[
                        "2026-05-06T01:02:03Z",
                        "2026-05-06T01:02:03Z",
                        "2026-05-06T01:02:03Z",
                        "2026-05-06T01:02:04Z",
                        "2026-05-06T01:02:04Z",
                        "2026-05-06T01:02:04Z",
                    ],
                ):
                    recover(profile)
                    recover(profile)

            artifacts = sorted(path.name for path in (generated_root / "asa-local" / "recoveries").glob("*.json"))

        self.assertEqual(artifacts, ["2026-05-06T01-02-03Z.json", "2026-05-06T01-02-04Z.json", "index.json"])

    def test_ops_report_healthy(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="healthy", recommendation="none", contract_eligible=False)

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.ops_report._process_running", return_value=True):
                    output = ops_report(profile)

        self.assertIn("current_state: healthy", output)
        self.assertIn("latest_health: READY", output)
        self.assertIn("process_running: true", output)
        self.assertIn("recommended_next_step: none", output)

    def test_ops_report_stopped_runtime(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="stopped", recommendation="restart_candidate", contract_eligible=True)

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.ops_report._process_running", return_value=False):
                    output = ops_report(profile)

        self.assertIn("current_state: stopped", output)
        self.assertIn("observed_state: stopped", output)
        self.assertIn("recommendation: restart_candidate", output)
        self.assertIn("recommended_next_step: supervised_recover_available", output)

    def test_ops_report_unstable_runtime(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="unstable", recommendation="investigate_runtime", contract_eligible=False)

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.ops_report._process_running", return_value=False):
                    output = ops_report(profile)

        self.assertIn("current_state: unstable", output)
        self.assertIn("recommended_next_step: inspect_logs", output)

    def test_ops_report_recovery_contract_rendering(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="stopped", recommendation="restart_candidate", contract_eligible=True)

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                output = ops_report(profile)

        self.assertIn("allowed_action: restart_once", output)
        self.assertIn("eligible: True", output)
        self.assertIn("verification_required: health_ready", output)

    def test_ops_report_latest_recovery_rendering(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="stopped", recommendation="restart_candidate", contract_eligible=True)

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                output = ops_report(profile)

        self.assertIn("verification_result: recovery_succeeded", output)
        self.assertIn("success: True", output)
        self.assertIn("health_after: READY", output)

    def test_ops_report_deterministic_next_step_mapping(self):
        profile = load_profile("asa-local")
        cases = [
            ("healthy", "none", False, "none"),
            ("stopped", "restart_candidate", False, "derive_recovery_contract"),
            ("unknown", "observe", False, "manual_intervention"),
            ("starting", "observe", False, "observe"),
        ]
        for observed_state, recommendation, eligible, expected in cases:
            with TemporaryDirectory() as temp_dir:
                generated_root = _write_ops_report_state(temp_dir, observed_state=observed_state, recommendation=recommendation, contract_eligible=eligible)

                with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                    output = ops_report(profile)

            self.assertIn(f"recommended_next_step: {expected}", output)

    def test_ops_report_read_only_guarantee(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="stopped", recommendation="restart_candidate", contract_eligible=True)
            files = [path for path in generated_root.rglob("*") if path.is_file()]
            before = {path: path.read_text(encoding="utf-8") for path in files}
            stdout = StringIO()

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with redirect_stdout(stdout):
                    exit_code = main(["ops-report", "asa-local"])

            after = {path: path.read_text(encoding="utf-8") for path in files}

        self.assertEqual(exit_code, 0)
        self.assertIn("OPS REPORT", stdout.getvalue())
        self.assertEqual(before, after)

    def test_ops_report_missing_artifact_fallback_handling(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.ops_report._process_running", return_value=False):
                    output = ops_report(profile)

        self.assertIn("current_state: unknown", output)
        self.assertIn("observed_state: UNKNOWN", output)
        self.assertIn("allowed_action: UNKNOWN", output)
        self.assertIn("verification_result: UNKNOWN", output)
        self.assertIn("recent_failures: 0", output)
        self.assertIn("trend_summary: insufficient_history", output)
        self.assertIn("recommended_next_step: manual_intervention", output)

    def test_snapshot_creation(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="stopped", recommendation="restart_candidate", contract_eligible=True)

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.snapshot.GENERATED_ROOT", generated_root):
                    with patch("asa_ops.snapshot._now_timestamp", return_value="2026-05-06T01:02:08Z"):
                        output = create_snapshot(profile)

            snapshot_path = generated_root / "asa-local" / "snapshots" / "2026-05-06T01-02-08Z.json"
            snapshot_exists = snapshot_path.exists()

        self.assertIn("[snapshot]", output)
        self.assertIn("snapshot_id=asa-local-2026-05-06T01-02-08Z", output)
        self.assertIn("current_state=stopped", output)
        self.assertTrue(snapshot_exists)

    def test_snapshot_index_updates(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="stopped", recommendation="restart_candidate", contract_eligible=True)

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.snapshot.GENERATED_ROOT", generated_root):
                    with patch("asa_ops.snapshot._now_timestamp", return_value="2026-05-06T01:02:08Z"):
                        create_snapshot(profile)

            index = json.loads((generated_root / "asa-local" / "snapshots" / "index.json").read_text(encoding="utf-8"))

        self.assertEqual(index["profile"], "asa-local")
        self.assertEqual(index["artifacts"][0]["snapshot_id"], "asa-local-2026-05-06T01-02-08Z")
        self.assertEqual(index["artifacts"][0]["current_state"], "stopped")
        self.assertEqual(index["artifacts"][0]["trend_summary"], "failures_increasing")
        self.assertEqual(index["artifacts"][0]["recommended_next_step"], "supervised_recover_available")

    def test_snapshot_append_only_semantics(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="healthy", recommendation="none", contract_eligible=False)

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.snapshot.GENERATED_ROOT", generated_root):
                    with patch(
                        "asa_ops.snapshot._now_timestamp",
                        side_effect=[
                            "2026-05-06T01:02:08Z",
                            "2026-05-06T01:02:08Z",
                            "2026-05-06T01:02:08Z",
                            "2026-05-06T01:02:08Z",
                        ],
                    ):
                        create_snapshot(profile)
                        create_snapshot(profile)

            artifacts = sorted(path.name for path in (generated_root / "asa-local" / "snapshots").glob("*.json"))

        self.assertEqual(artifacts, ["2026-05-06T01-02-08Z-1.json", "2026-05-06T01-02-08Z.json", "index.json"])

    def test_snapshot_content_correctness(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="stopped", recommendation="restart_candidate", contract_eligible=True)
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.write_text(
                '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:01Z","from":"READY","to":"STOPPED","reason":"ready_log_but_process_missing"}\n',
                encoding="utf-8",
            )

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.snapshot.GENERATED_ROOT", generated_root):
                    with patch("asa_ops.snapshot._now_timestamp", return_value="2026-05-06T01:02:08Z"):
                        create_snapshot(profile)

            snapshot = json.loads((generated_root / "asa-local" / "snapshots" / "2026-05-06T01-02-08Z.json").read_text(encoding="utf-8"))

        self.assertEqual(snapshot["metadata"]["profile"], "asa-local")
        self.assertEqual(snapshot["current_runtime"]["current_state"], "stopped")
        self.assertEqual(snapshot["watch"]["recommendation"], "restart_candidate")
        self.assertEqual(snapshot["recovery_contract"]["allowed_action"], "restart_once")
        self.assertEqual(snapshot["latest_recovery"]["verification_result"], "recovery_succeeded")
        self.assertEqual(snapshot["recent_history"]["recent_failures"], 1)
        self.assertEqual(snapshot["transitions"]["recent_transition_count"], 1)
        self.assertEqual(snapshot["transitions"]["latest_transition"]["to"], "STOPPED")
        self.assertEqual(snapshot["next_step"]["recommended_next_step"], "supervised_recover_available")

    def test_snapshot_fallback_handling(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.snapshot.GENERATED_ROOT", generated_root):
                    with patch("asa_ops.snapshot._now_timestamp", return_value="2026-05-06T01:02:08Z"):
                        output = create_snapshot(profile)

            snapshot = json.loads((generated_root / "asa-local" / "snapshots" / "2026-05-06T01-02-08Z.json").read_text(encoding="utf-8"))

        self.assertIn("current_state=unknown", output)
        self.assertEqual(snapshot["current_runtime"]["latest_health"], "UNKNOWN")
        self.assertEqual(snapshot["watch"]["observed_state"], "UNKNOWN")
        self.assertEqual(snapshot["transitions"]["latest_transition"], "UNKNOWN")
        self.assertEqual(snapshot["next_step"]["recommended_next_step"], "manual_intervention")

    def test_snapshot_read_only_guarantee(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="stopped", recommendation="restart_candidate", contract_eligible=True)
            files = [path for path in generated_root.rglob("*") if path.is_file()]
            before = {path: path.read_text(encoding="utf-8") for path in files}
            stdout = StringIO()

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.snapshot.GENERATED_ROOT", generated_root):
                    with patch("asa_ops.snapshot._now_timestamp", return_value="2026-05-06T01:02:08Z"):
                        with redirect_stdout(stdout):
                            exit_code = main(["snapshot", "asa-local"])

            after = {path: path.read_text(encoding="utf-8") for path in files}

        self.assertEqual(exit_code, 0)
        self.assertIn("[snapshot]", stdout.getvalue())
        self.assertEqual(before, after)

    def test_snapshot_deterministic_next_step_inclusion(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ops_report_state(temp_dir, observed_state="healthy", recommendation="none", contract_eligible=False)

            with patch("asa_ops.ops_report.GENERATED_ROOT", generated_root):
                with patch("asa_ops.snapshot.GENERATED_ROOT", generated_root):
                    with patch("asa_ops.snapshot._now_timestamp", return_value="2026-05-06T01:02:08Z"):
                        create_snapshot(profile)

            snapshot = json.loads((generated_root / "asa-local" / "snapshots" / "2026-05-06T01-02-08Z.json").read_text(encoding="utf-8"))

        self.assertEqual(snapshot["next_step"]["recommended_next_step"], "none")

    def test_ui_server_starts_on_loopback(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            server = create_ui_server(port=0, generated_root=generated_root)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            try:
                response = urlopen(f"http://127.0.0.1:{server.server_port}", timeout=5)
                body = response.read().decode("utf-8")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

        self.assertEqual(response.status, 200)
        self.assertIn("Runtime Ledger", body)
        self.assertIn("local read-only operational console", body)

    def test_ui_timeline_rendering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ui_state(temp_dir)

            html = render_ui("asa-local", generated_root)

        self.assertIn("Runtime Timeline", html)
        self.assertIn("health_transition: READY -&gt; STOPPED", html)
        self.assertIn("watch observation", html)
        self.assertIn("restart_once -&gt; recovery_succeeded", html)
        self.assertIn("snapshot_created", html)

    def test_ui_recovery_rendering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ui_state(temp_dir)

            html = render_ui("asa-local", generated_root)

        self.assertIn("Recovery History", html)
        self.assertIn("restart_once", html)
        self.assertIn("recovery_succeeded", html)
        self.assertIn("signal--ok", html)
        self.assertIn("READY", html)

    def test_ui_snapshot_rendering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ui_state(temp_dir)

            html = render_ui("asa-local", generated_root)

        self.assertIn("Snapshot Browser", html)
        self.assertIn("asa-local-2026-05-06T01-02-08Z", html)
        self.assertIn("stopped", html)
        self.assertIn("stable", html)
        self.assertIn("supervised_recover_available", html)

    def test_ui_watch_section_rendering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ui_state(temp_dir)

            html = render_ui("asa-local", generated_root)

        self.assertIn("WATCH", html)
        self.assertIn("observed_state", html)
        self.assertIn("recommendation", html)
        self.assertIn("reason", html)
        self.assertIn("test watch reason", html)

    def test_ui_recovery_contract_section_rendering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ui_state(temp_dir)

            html = render_ui("asa-local", generated_root)

        self.assertIn("RECOVERY CONTRACT", html)
        self.assertIn("allowed_action", html)
        self.assertIn("restart_once", html)
        self.assertIn("eligible", html)
        self.assertIn("verification_required", html)
        self.assertIn("health_ready", html)

    def test_ui_latest_recovery_section_rendering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ui_state(temp_dir)

            html = render_ui("asa-local", generated_root)

        self.assertIn("LATEST RECOVERY", html)
        self.assertIn("verification_result", html)
        self.assertIn("recovery_succeeded", html)
        self.assertIn("success", html)
        self.assertIn("health_after", html)

    def test_ui_recent_history_section_rendering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ui_state(temp_dir)

            html = render_ui("asa-local", generated_root)

        self.assertIn("RECENT HISTORY", html)
        self.assertIn("recent_failures", html)
        self.assertIn("1", html)
        self.assertIn("success_rate_last_5", html)
        self.assertIn("80.0", html)
        self.assertIn("trend_summary", html)
        self.assertIn("failures_increasing", html)

    def test_ui_status_badges_rendering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ui_state(temp_dir)

            html = render_ui("asa-local", generated_root)

        self.assertIn('class="signal signal--danger">stopped</span>', html)
        self.assertIn('class="signal signal--ok">recovery_succeeded</span>', html)
        self.assertIn('class="signal signal--warn">restart_candidate</span>', html)
        self.assertIn('class="signal signal--warn">supervised_recover_available</span>', html)
        self.assertIn("event--health", html)
        self.assertIn("event--recovery-ok", html)

    def test_ui_missing_artifact_fallback_rendering(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            html = render_ui("asa-local", generated_root)

        self.assertIn("current_state", html)
        self.assertIn("UNKNOWN", html)
        self.assertIn("no persisted timeline artifacts found", html)
        self.assertIn("no recovery executions found", html)
        self.assertIn("no snapshots found", html)

    def test_ui_read_only_guarantee(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_ui_state(temp_dir)
            before = _file_contents(generated_root)
            server = create_ui_server(port=0, generated_root=generated_root)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            try:
                urlopen(f"http://127.0.0.1:{server.server_port}", timeout=5).read()
                request = Request(f"http://127.0.0.1:{server.server_port}", method="POST", data=b"mutate=true")
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=5)
                error.exception.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

            after = _file_contents(generated_root)

        self.assertEqual(error.exception.code, 405)
        self.assertEqual(before, after)

    def test_ui_timeline_suppresses_duplicate_snapshot_created(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_timeline_dedup_state(temp_dir)

            entries = _timeline_entries(generated_root / "asa-local")

        snapshot_entries = [entry for entry in entries if entry["kind"] == "snapshot_created"]
        self.assertEqual(len(snapshot_entries), 1)
        self.assertEqual(snapshot_entries[0]["source"], "events")

    def test_ui_timeline_suppresses_duplicate_recovery_event(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_timeline_dedup_state(temp_dir)

            entries = _timeline_entries(generated_root / "asa-local")

        recovery_entries = [
            entry
            for entry in entries
            if entry.get("recovery_id") == "recovery-1" and entry.get("verification_result") == "recovery_succeeded"
        ]
        self.assertEqual(len(recovery_entries), 1)
        self.assertEqual(recovery_entries[0]["source"], "events")

    def test_ui_timeline_keeps_unique_events_after_deduplication(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_timeline_dedup_state(temp_dir)

            entries = _timeline_entries(generated_root / "asa-local")
            kinds = [entry["kind"] for entry in entries]

        self.assertIn("server_started", kinds)
        self.assertIn("watch observation", kinds)
        self.assertIn("snapshot_created", kinds)
        self.assertIn("recovery_verified", kinds)

    def test_ui_timeline_deduplication_does_not_mutate_persistence(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = _write_timeline_dedup_state(temp_dir)
            before = _file_contents(generated_root)

            _timeline_entries(generated_root / "asa-local")
            render_ui("asa-local", generated_root)

            after = _file_contents(generated_root)

        self.assertEqual(before, after)

    def test_demo_seed_creates_expected_artifact_structure(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.demo_seed.GENERATED_ROOT", generated_root):
                output = demo_seed("asa-demo")

            profile_root = generated_root / "asa-demo"
            events = [json.loads(line) for line in (profile_root / "events.jsonl").read_text(encoding="utf-8").splitlines()]
            health = json.loads((profile_root / "health-state.json").read_text(encoding="utf-8"))
            recovery_index = json.loads((profile_root / "recoveries" / "index.json").read_text(encoding="utf-8"))
            snapshot_index = json.loads((profile_root / "snapshots" / "index.json").read_text(encoding="utf-8"))
            watch_exists = (profile_root / "watch-observations" / "2026-05-07T10-04-05Z.json").exists()
            contract_exists = (profile_root / "recovery-contracts" / "2026-05-07T10-04-08Z.json").exists()

        self.assertIn("[demo-seed]", output)
        self.assertEqual(health["state"], "READY")
        self.assertEqual(
            [event["event"] for event in events],
            [
                "server_started",
                "server_ready",
                "health_transition",
                "server_stopped",
                "health_transition",
                "recovery_started",
                "recovery_verified",
                "health_transition",
                "snapshot_created",
            ],
        )
        self.assertTrue(watch_exists)
        self.assertTrue(contract_exists)
        self.assertEqual(recovery_index["artifacts"][0]["verification_result"], "recovery_succeeded")
        self.assertEqual(snapshot_index["artifacts"][0]["current_state"], "healthy")
        self.assertEqual(snapshot_index["artifacts"][0]["recommended_next_step"], "none")

    def test_ui_renders_seeded_demo_data(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.demo_seed.GENERATED_ROOT", generated_root):
                demo_seed("asa-demo")
            html = render_ui("asa-demo", generated_root)
            default_html = render_ui(None, generated_root)

        self.assertIn("asa-demo", html)
        self.assertIn("asa-demo", default_html)
        self.assertIn("healthy", html)
        self.assertIn("READY", html)
        self.assertIn("none", html)
        self.assertIn("recovery_succeeded", html)
        self.assertIn("snapshot_created", html)
        self.assertIn("restart_candidate", html)

    def test_demo_seed_does_not_call_runtime_mutation_commands(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            stdout = StringIO()

            with patch("asa_ops.demo_seed.GENERATED_ROOT", generated_root):
                with patch("asa_ops.cli.start_server") as start:
                    with patch("asa_ops.cli.stop_server") as stop:
                        with patch("asa_ops.cli.recover") as recover_command:
                            with redirect_stdout(stdout):
                                exit_code = main(["demo-seed", "asa-demo"])

        self.assertEqual(exit_code, 0)
        self.assertIn("[demo-seed]", stdout.getvalue())
        start.assert_not_called()
        stop.assert_not_called()
        recover_command.assert_not_called()

    def test_demo_seed_append_only_behavior(self):
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.demo_seed.GENERATED_ROOT", generated_root):
                demo_seed("asa-demo")
                demo_seed("asa-demo")

            profile_root = generated_root / "asa-demo"
            event_lines = (profile_root / "events.jsonl").read_text(encoding="utf-8").splitlines()
            watch_artifacts = [path for path in (profile_root / "watch-observations").glob("*.json") if path.name != "index.json"]
            recovery_artifacts = [path for path in (profile_root / "recoveries").glob("*.json") if path.name != "index.json"]
            snapshot_artifacts = [path for path in (profile_root / "snapshots").glob("*.json") if path.name != "index.json"]
            recovery_index = json.loads((profile_root / "recoveries" / "index.json").read_text(encoding="utf-8"))
            snapshot_index = json.loads((profile_root / "snapshots" / "index.json").read_text(encoding="utf-8"))

        self.assertEqual(len(event_lines), 18)
        self.assertEqual(len(watch_artifacts), 2)
        self.assertEqual(len(recovery_artifacts), 2)
        self.assertEqual(len(snapshot_artifacts), 2)
        self.assertEqual(len(recovery_index["artifacts"]), 2)
        self.assertEqual(len(snapshot_index["artifacts"]), 2)

    def test_run_plan_rejects_invalid_plan_file(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "missing.json"

            with self.assertRaisesRegex(ValueError, "plan file not found"):
                run_plan(plan_path)

    def test_run_plan_rejects_missing_profile(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            plan_path.write_text(
                json.dumps({"profile": "missing-profile", "steps": ["doctor"]}),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "profile not found"):
                run_plan(plan_path)

    def test_run_plan_rejects_unknown_step(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "unknown"]}),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "unknown plan step: unknown"):
                run_plan(plan_path)

    def test_run_plan_executes_steps_in_order(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "generate", "config", "stop"]}),
                encoding="utf-8",
            )
            calls = []

            def doctor(profile):
                calls.append("doctor")
                return "doctor output"

            def generate(profile):
                calls.append("generate")
                return Path("generated-start.ps1")

            def config(profile):
                calls.append("config")
                return Path("GameUserSettings.ini")

            def stop(profile):
                calls.append("stop")
                return "stop output"

            with patch("asa_ops.plan_runner.doctor_profile", side_effect=doctor):
                with patch("asa_ops.plan_runner.generate_start_script", side_effect=generate):
                    with patch("asa_ops.plan_runner.generate_config", side_effect=config):
                        with patch("asa_ops.plan_runner.stop_server", side_effect=stop):
                            with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                                output = run_plan(str(plan_path))

        self.assertEqual(calls, ["doctor", "generate", "config", "stop"])
        self.assertIn(f"[plan] loaded {plan_path}", output)
        self.assertIn("[step 1/4] doctor", output)
        self.assertIn("[step 4/4] stop", output)
        self.assertTrue(output.endswith("[plan] completed"))

    def test_run_plan_failure_stops_remaining_steps(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "start", "stop"]}),
                encoding="utf-8",
            )
            calls = []

            def doctor(profile):
                calls.append("doctor")
                return "doctor output"

            def start(profile):
                calls.append("start")
                raise RuntimeError("start failed")

            def stop(profile):
                calls.append("stop")
                return "stop output"

            with patch("asa_ops.plan_runner.doctor_profile", side_effect=doctor):
                with patch("asa_ops.plan_runner.start_server", side_effect=start):
                    with patch("asa_ops.plan_runner.stop_server", side_effect=stop):
                        with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                            with self.assertRaises(PlanRunFailed) as error:
                                run_plan(str(plan_path))

        self.assertEqual(calls, ["doctor", "start"])
        output = error.exception.output
        self.assertIn("[plan] failed at step 2: start", output)
        self.assertNotIn("[step 3/3] stop", output)
        self.assertNotIn("[plan] completed", output)

    def test_run_plan_writes_completed_result_artifact(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, 4, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 8, 504000, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "stop"]}),
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.doctor_profile", return_value="doctor output"):
                with patch("asa_ops.plan_runner.stop_server", return_value="stop output"):
                    with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                        with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                            run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03.000004Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(
            result,
            {
                "plan": str(plan_path),
                "profile": "asa-local",
                "status": "completed",
                "started_at": "2026-05-06T01:02:03.000004Z",
                "completed_at": "2026-05-06T01:02:08.504000Z",
                "duration_seconds": 5.504,
                "observed_transitions": [],
                "runtime_summary": {
                    "started_in": "UNKNOWN",
                    "ended_in": "UNKNOWN",
                    "transition_count": 0,
                    "became_ready": False,
                    "ended_ready": False,
                    "ended_stopped": False,
                    "ended_not_ready": False,
                },
                "failure_summary": {
                    "failed": False,
                    "failed_step": None,
                    "reason": None,
                    "runtime_ended_in": "UNKNOWN",
                    "became_ready_before_failure": False,
                },
                "outcome": {
                    "status": "success",
                    "classification": "completed_without_transitions",
                    "explanation": "Plan completed without runtime transitions",
                },
                "steps": [
                    {"name": "doctor", "status": "ok"},
                    {"name": "stop", "status": "ok"},
                ],
            },
        )

    def test_run_plan_updates_artifact_index(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 4, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "stop"]}),
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.doctor_profile", return_value="doctor output"):
                with patch("asa_ops.plan_runner.stop_server", return_value="stop output"):
                    with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                        with patch("asa_ops.artifact_index.GENERATED_ROOT", generated_root):
                            with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                                with patch("asa_ops.artifact_index._now_timestamp", return_value="2026-05-06T01:02:05Z"):
                                    run_plan(str(plan_path))

            index_path = generated_root / "asa-local" / "plan-runs" / "index.json"
            index = json.loads(index_path.read_text(encoding="utf-8"))

        self.assertEqual(index["artifacts"][0]["artifact"], "2026-05-06T01-02-03Z.json")

    def test_run_plan_writes_failed_result_artifact(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, 5, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 4, 255000, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "health", "stop"]}),
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.doctor_profile", return_value="doctor output"):
                with patch("asa_ops.plan_runner.health_server", side_effect=RuntimeError("health failed")):
                    with patch("asa_ops.plan_runner.stop_server", return_value="stop output"):
                        with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                            with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                                with self.assertRaises(PlanRunFailed):
                                    run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03.000005Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(
            result,
            {
                "plan": str(plan_path),
                "profile": "asa-local",
                "status": "failed",
                "started_at": "2026-05-06T01:02:03.000005Z",
                "completed_at": "2026-05-06T01:02:04.255000Z",
                "duration_seconds": 1.255,
                "observed_transitions": [],
                "runtime_summary": {
                    "started_in": "UNKNOWN",
                    "ended_in": "UNKNOWN",
                    "transition_count": 0,
                    "became_ready": False,
                    "ended_ready": False,
                    "ended_stopped": False,
                    "ended_not_ready": False,
                },
                "failed_step": "health",
                "reason": "step_failed",
                "failure_summary": {
                    "failed": True,
                    "failed_step": "health",
                    "reason": "step_failed",
                    "runtime_ended_in": "UNKNOWN",
                    "became_ready_before_failure": False,
                },
                "outcome": {
                    "status": "failed",
                    "classification": "failed",
                    "explanation": "Plan execution failed",
                },
                "steps": [
                    {"name": "doctor", "status": "ok"},
                    {"name": "health", "status": "failed"},
                ],
            },
        )

    def test_run_plan_result_includes_observed_transitions(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 8, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "stop"]}),
                encoding="utf-8",
            )
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.parent.mkdir(parents=True)
            events_path.write_text(
                '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:05+00:00","from":"UNKNOWN","to":"STARTING","reason":"starting_log_detected"}\n',
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.doctor_profile", return_value="doctor output"):
                with patch("asa_ops.plan_runner.stop_server", return_value="stop output"):
                    with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                        with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                            run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(
            result["observed_transitions"],
            [
                {
                    "timestamp": "2026-05-06T01:02:05+00:00",
                    "from": "UNKNOWN",
                    "to": "STARTING",
                    "reason": "starting_log_detected",
                }
            ],
        )

    def test_run_plan_result_only_includes_transitions_inside_plan_window(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 8, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "stop"]}),
                encoding="utf-8",
            )
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.parent.mkdir(parents=True)
            events_path.write_text(
                "\n".join(
                    [
                        '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:02+00:00","from":"UNKNOWN","to":"NO_LOGS","reason":"no_logs_available"}',
                        '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:03+00:00","from":"NO_LOGS","to":"STARTING","reason":"starting_log_detected"}',
                        '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:08+00:00","from":"STARTING","to":"READY","reason":"ready_log_and_process_running"}',
                        '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:09+00:00","from":"READY","to":"STOPPED","reason":"ready_log_but_process_missing"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.doctor_profile", return_value="doctor output"):
                with patch("asa_ops.plan_runner.stop_server", return_value="stop output"):
                    with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                        with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                            run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(
            [transition["to"] for transition in result["observed_transitions"]],
            ["STARTING", "READY"],
        )
        self.assertEqual(
            result["runtime_summary"],
            {
                "started_in": "NO_LOGS",
                "ended_in": "READY",
                "transition_count": 2,
                "became_ready": True,
                "ended_ready": True,
                "ended_stopped": False,
                "ended_not_ready": False,
            },
        )
        self.assertEqual(
            result["outcome"],
            {
                "status": "success",
                "classification": "became_ready",
                "explanation": "Plan completed and runtime ended READY",
            },
        )

    def test_run_plan_result_ignores_unrelated_events(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 8, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "stop"]}),
                encoding="utf-8",
            )
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.parent.mkdir(parents=True)
            events_path.write_text(
                "\n".join(
                    [
                        '{"event":"server_ready","profile":"asa-local","timestamp":"2026-05-06T01:02:04+00:00"}',
                        '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:05+00:00","from":"UNKNOWN","to":"READY","reason":"ready_log_and_process_running"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.doctor_profile", return_value="doctor output"):
                with patch("asa_ops.plan_runner.stop_server", return_value="stop output"):
                    with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                        with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                            run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(len(result["observed_transitions"]), 1)
        self.assertEqual(result["observed_transitions"][0]["to"], "READY")

    def test_run_plan_runtime_summary_derives_stopped(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 8, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "stop"]}),
                encoding="utf-8",
            )
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.parent.mkdir(parents=True)
            events_path.write_text(
                '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:05+00:00","from":"READY","to":"STOPPED","reason":"ready_log_but_process_missing"}\n',
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.doctor_profile", return_value="doctor output"):
                with patch("asa_ops.plan_runner.stop_server", return_value="stop output"):
                    with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                        with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                            run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(
            result["runtime_summary"],
            {
                "started_in": "READY",
                "ended_in": "STOPPED",
                "transition_count": 1,
                "became_ready": False,
                "ended_ready": False,
                "ended_stopped": True,
                "ended_not_ready": False,
            },
        )
        self.assertEqual(result["failure_summary"]["runtime_ended_in"], "STOPPED")

    def test_run_plan_outcome_success_with_transitions_but_not_ready_is_completed(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 8, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "stop"]}),
                encoding="utf-8",
            )
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.parent.mkdir(parents=True)
            events_path.write_text(
                '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:05+00:00","from":"UNKNOWN","to":"STARTING","reason":"starting_log_detected"}\n',
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.doctor_profile", return_value="doctor output"):
                with patch("asa_ops.plan_runner.stop_server", return_value="stop output"):
                    with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                        with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                            run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(
            result["outcome"],
            {
                "status": "success",
                "classification": "completed",
                "explanation": "Plan completed",
            },
        )

    def test_run_plan_failure_summary_records_health_failure(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 8, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["health", "timeline"]}),
                encoding="utf-8",
            )
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.parent.mkdir(parents=True)
            events_path.write_text(
                '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:05+00:00","from":"READY","to":"STOPPED","reason":"ready_log_but_process_missing"}\n',
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.health_server", return_value="[health] profile=asa-local -> READY"):
                with patch("asa_ops.plan_runner.status_server", return_value="[status] profile=asa-local -> no process tracked"):
                    with patch("asa_ops.plan_runner.timeline_server", return_value="timeline output"):
                        with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                            with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                                with self.assertRaises(PlanRunFailed):
                                    run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(result["failed_step"], "health")
        self.assertEqual(result["reason"], "health_not_ready")
        self.assertEqual(
            result["failure_summary"],
            {
                "failed": True,
                "failed_step": "health",
                "reason": "health_not_ready",
                "runtime_ended_in": "STOPPED",
                "became_ready_before_failure": False,
            },
        )
        self.assertEqual(
            result["outcome"],
            {
                "status": "failed",
                "classification": "health_check_failed",
                "explanation": "Plan failed because runtime was not READY",
            },
        )

    def test_run_plan_outcome_runtime_stopped_for_non_health_failure(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 8, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["doctor", "timeline"]}),
                encoding="utf-8",
            )
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.parent.mkdir(parents=True)
            events_path.write_text(
                '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:05+00:00","from":"READY","to":"STOPPED","reason":"ready_log_but_process_missing"}\n',
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.doctor_profile", return_value="doctor output"):
                with patch("asa_ops.plan_runner.timeline_server", side_effect=RuntimeError("timeline failed")):
                    with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                        with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                            with self.assertRaises(PlanRunFailed):
                                run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(
            result["outcome"],
            {
                "status": "failed",
                "classification": "runtime_stopped",
                "explanation": "Plan failed and runtime ended STOPPED",
            },
        )

    def test_run_plan_failure_summary_marks_ready_before_failure(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 8, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["health", "timeline"]}),
                encoding="utf-8",
            )
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.parent.mkdir(parents=True)
            events_path.write_text(
                '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:05+00:00","from":"UNKNOWN","to":"READY","reason":"ready_log_and_process_running"}\n',
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.health_server", return_value="[health] profile=asa-local -> READY"):
                with patch("asa_ops.plan_runner.status_server", return_value="[status] profile=asa-local -> running (pid=12345)"):
                    with patch("asa_ops.plan_runner.timeline_server", side_effect=RuntimeError("timeline failed")):
                        with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                            with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                                with self.assertRaises(PlanRunFailed):
                                    run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(
            result["failure_summary"],
            {
                "failed": True,
                "failed_step": "timeline",
                "reason": "step_failed",
                "runtime_ended_in": "READY",
                "became_ready_before_failure": True,
            },
        )
        self.assertEqual(
            result["outcome"],
            {
                "status": "failed",
                "classification": "failed_after_ready",
                "explanation": "Plan failed after runtime previously became READY",
            },
        )

    def test_run_plan_health_ready_continues_execution(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 4, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["health", "stop"]}),
                encoding="utf-8",
            )
            calls = []

            def stop(profile):
                calls.append("stop")
                return "stop output"

            with patch("asa_ops.plan_runner.health_server", return_value="[health] profile=asa-local -> READY"):
                with patch("asa_ops.plan_runner.status_server", return_value="[status] profile=asa-local -> running (pid=12345)"):
                    with patch("asa_ops.plan_runner.stop_server", side_effect=stop):
                        with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                            with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                                output = run_plan(str(plan_path))

        self.assertEqual(calls, ["stop"])
        self.assertIn("[step 2/2] stop", output)
        self.assertTrue(output.endswith("[plan] completed"))

    def test_run_plan_health_starting_stops_plan(self):
        self._assert_health_failure_stops_plan("[health] profile=asa-local -> STARTING")

    def test_run_plan_health_not_ready_stops_plan(self):
        self._assert_health_failure_stops_plan("[health] profile=asa-local -> NOT READY")

    def test_run_plan_health_no_logs_available_stops_plan(self):
        self._assert_health_failure_stops_plan("[health] profile=asa-local -> no logs available")

    def test_failure_plan_stops_before_timeline(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "asa-health-fail.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 4, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["health", "timeline"]}),
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.health_server", return_value="[health] profile=asa-local -> NOT READY"):
                with patch("asa_ops.plan_runner.timeline_server", return_value="timeline output") as timeline:
                    with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                        with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                            with self.assertRaises(PlanRunFailed) as error:
                                run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        timeline.assert_not_called()
        self.assertIn("[plan] failed at step 1: health", error.exception.output)
        self.assertNotIn("[step 2/2] timeline", error.exception.output)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["failed_step"], "health")
        self.assertEqual(result["reason"], "health_not_ready")
        self.assertEqual(
            result["steps"],
            [{"name": "health", "status": "failed"}],
        )

    def test_failure_plan_stops_before_timeline_when_ready_logs_are_stale(self):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "asa-health-fail.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 4, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["health", "timeline"]}),
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.health_server", return_value="[health] profile=asa-local -> READY"):
                with patch("asa_ops.plan_runner.status_server", return_value="[status] profile=asa-local -> no process tracked"):
                    with patch("asa_ops.plan_runner.timeline_server", return_value="timeline output") as timeline:
                        with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                            with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                                with self.assertRaises(PlanRunFailed) as error:
                                    run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        timeline.assert_not_called()
        self.assertIn("[health] profile=asa-local -> READY", error.exception.output)
        self.assertIn("[plan] failed at step 1: health", error.exception.output)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["failed_step"], "health")
        self.assertEqual(result["reason"], "health_not_ready")

    def _assert_health_failure_stops_plan(self, health_output):
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "plan.json"
            generated_root = Path(temp_dir) / "generated"
            started_at = datetime(2026, 5, 6, 1, 2, 3, tzinfo=timezone.utc)
            completed_at = datetime(2026, 5, 6, 1, 2, 5, tzinfo=timezone.utc)
            plan_path.write_text(
                json.dumps({"profile": "asa-local", "steps": ["health", "stop"]}),
                encoding="utf-8",
            )

            with patch("asa_ops.plan_runner.health_server", return_value=health_output):
                with patch("asa_ops.plan_runner.stop_server", return_value="stop output") as stop:
                    with patch("asa_ops.plan_runner.GENERATED_ROOT", generated_root):
                        with patch("asa_ops.plan_runner._now", side_effect=[started_at, completed_at]):
                            with self.assertRaises(PlanRunFailed) as error:
                                run_plan(str(plan_path))

            result_path = generated_root / "asa-local" / "plan-runs" / "2026-05-06T01-02-03Z.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))

        stop.assert_not_called()
        output = error.exception.output
        self.assertIn(health_output, output)
        self.assertIn("[plan] failed at step 1: health", output)
        self.assertNotIn("[step 2/2] stop", output)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["failed_step"], "health")
        self.assertEqual(result["reason"], "health_not_ready")
        self.assertEqual(
            result["steps"],
            [{"name": "health", "status": "failed"}],
        )

    def test_generates_minimal_start_script(self):
        profile = load_profile("asa-local")
        script_path = generate_start_script(profile)

        script = script_path.read_text(encoding="utf-8")
        self.assertIn("ArkAscendedServer.exe", script)
        self.assertIn('TheIsland_WP?SessionName="My ASA Test Server"', script)
        self.assertIn('SessionName="My ASA Test Server"', script)
        self.assertIn("ServerAdminPassword=changeme -port=7777 -QueryPort=27015", script)
        self.assertNotIn("?Port=", script)
        self.assertIn("process.json", script)
        self.assertNotIn("server.pid", script)
        self.assertNotIn("mods", script.lower())
        self.assertNotIn("database", script.lower())

    def test_generated_start_script_preserves_server_name_spaces(self):
        profile = load_profile("asa-local")
        script_path = generate_start_script(profile)

        script = script_path.read_text(encoding="utf-8")
        self.assertIn('SessionName="My ASA Test Server"', script)
        self.assertNotIn("SessionName=My ASA Test Server?MaxPlayers", script)

    def test_generated_start_script_does_not_redirect_server_output(self):
        profile = load_profile("asa-local")
        script_path = generate_start_script(profile)

        script = script_path.read_text(encoding="utf-8")
        self.assertIn("Start-Process", script)
        self.assertIn("-PassThru -WindowStyle Hidden", script)
        self.assertNotIn("RedirectStandardOutput", script)
        self.assertNotIn("RedirectStandardError", script)

    def test_generate_is_deterministic(self):
        profile = load_profile("asa-local")

        script_path = generate_start_script(profile)
        first = script_path.read_text(encoding="utf-8")
        generate_start_script(profile)
        second = script_path.read_text(encoding="utf-8")

        self.assertEqual(first, second)

    def test_start_preflight_fails_when_binary_is_missing(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=Path(temp_dir) / "missing-asa"),
            )

            with patch("asa_ops.server.subprocess.run") as run:
                with self.assertRaisesRegex(RuntimeError, r"\[start\] profile=asa-local -> preflight failed") as error:
                    start_server(profile)

            expected = Path(temp_dir) / "missing-asa" / "ShooterGame" / "Binaries" / "Win64" / "ArkAscendedServer.exe"
            self.assertIn("missing binary:", str(error.exception))
            self.assertIn(str(expected), str(error.exception))
            self.assertIn("suggested fix:", str(error.exception))
            run.assert_not_called()

    def test_start_writes_process_file(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            binary_dir = install_dir / "ShooterGame" / "Binaries" / "Win64"
            binary_dir.mkdir(parents=True)
            (binary_dir / "ArkAscendedServer.exe").write_text("", encoding="utf-8")
            generated_root = Path(temp_dir) / "generated"
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                with patch("asa_ops.server.subprocess.run") as run:
                    run.return_value = SimpleNamespace(
                        returncode=0,
                        stdout="Started ASA server process 12345\n",
                        stderr="",
                    )

                    output = start_server(profile)

            process_file = generated_root / "asa-local" / "process.json"
            self.assertEqual(process_file.read_text(encoding="utf-8"), '{\n  "pid": 12345\n}\n')
            self.assertIn("[start] profile=asa-local -> launching process", output)

    def test_start_emits_server_started_event(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            binary_dir = install_dir / "ShooterGame" / "Binaries" / "Win64"
            binary_dir.mkdir(parents=True)
            (binary_dir / "ArkAscendedServer.exe").write_text("", encoding="utf-8")
            generated_root = Path(temp_dir) / "generated"
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                with patch("asa_ops.server.subprocess.run") as run:
                    run.return_value = SimpleNamespace(
                        returncode=0,
                        stdout="Started ASA server process 12345\n",
                        stderr="",
                    )

                    start_server(profile)

                event_line = events_file_path(profile, generated_root).read_text(encoding="utf-8").strip()

        event = json.loads(event_line)
        self.assertEqual(event["event"], "server_started")
        self.assertEqual(event["profile"], "asa-local")

    def test_stop_without_pid_file(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            with patch("asa_ops.server.GENERATED_ROOT", Path(temp_dir) / "generated"):
                with patch("asa_ops.server.subprocess.run") as run:
                    output = stop_server(profile)

        self.assertEqual(output, "[stop] profile=asa-local -> no running process found")
        run.assert_not_called()

    def test_stop_emits_server_stopped_event(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            process_file = generated_root / "asa-local" / "process.json"
            process_file.parent.mkdir(parents=True)
            process_file.write_text('{\n  "pid": 12345\n}\n', encoding="utf-8")

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                with patch("asa_ops.server.subprocess.run") as run:
                    run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
                    output = stop_server(profile)

                event_line = events_file_path(profile, generated_root).read_text(encoding="utf-8").strip()

        event = json.loads(event_line)
        self.assertEqual(output, "[stop] profile=asa-local -> stopped process 12345")
        self.assertEqual(event["event"], "server_stopped")
        self.assertEqual(event["profile"], "asa-local")

    def test_status_without_pid_file(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            with patch("asa_ops.server.GENERATED_ROOT", Path(temp_dir) / "generated"):
                with patch("asa_ops.server.subprocess.run") as run:
                    output = status_server(profile)

        self.assertEqual(output, "[status] profile=asa-local -> no process tracked")
        run.assert_not_called()

    def test_status_alive_process(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            process_file = generated_root / "asa-local" / "process.json"
            process_file.parent.mkdir(parents=True)
            process_file.write_text('{\n  "pid": 12345\n}\n', encoding="utf-8")

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                with patch("asa_ops.server.subprocess.run") as run:
                    run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
                    output = status_server(profile)

        self.assertEqual(output, "[status] profile=asa-local -> running (pid=12345)")

    def test_status_dead_process(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            process_file = generated_root / "asa-local" / "process.json"
            process_file.parent.mkdir(parents=True)
            process_file.write_text('{\n  "pid": 12345\n}\n', encoding="utf-8")

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                with patch("asa_ops.server.subprocess.run") as run:
                    run.return_value = SimpleNamespace(returncode=1, stdout="", stderr="")
                    output = status_server(profile)
                    self.assertTrue(process_file.exists())

        self.assertEqual(output, "[status] profile=asa-local -> not running (stale pid file)")

    def test_logs_reports_missing_log_dir(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            output = read_logs(profile)

        expected = install_dir / "ShooterGame" / "Saved" / "Logs"
        self.assertEqual(
            output,
            f"[logs] profile=asa-local -> log directory not found\nexpected:\n{expected}",
        )

    def test_logs_reports_missing_log_file(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            log_dir = install_dir / "ShooterGame" / "Saved" / "Logs"
            log_dir.mkdir(parents=True)
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            output = read_logs(profile)

        expected = log_dir / "ShooterGame.log"
        self.assertEqual(
            output,
            f"[logs] profile=asa-local -> log file not found\nexpected:\n{expected}",
        )

    def test_logs_shows_last_80_lines(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            log_dir = install_dir / "ShooterGame" / "Saved" / "Logs"
            log_dir.mkdir(parents=True)
            log_file = log_dir / "ShooterGame.log"
            log_file.write_text("\n".join(f"line {index}" for index in range(1, 101)), encoding="utf-8")
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            output = read_logs(profile)

        lines = output.splitlines()
        self.assertEqual(lines[0], "[logs] profile=asa-local -> showing last 80 lines")
        self.assertEqual(lines[1], "line 21")
        self.assertEqual(lines[-1], "line 100")
        self.assertEqual(len(lines), 81)

    def test_health_reports_no_logs_available(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=Path(temp_dir) / "asa"),
            )

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                output = health_server(profile)
                event = json.loads(events_file_path(profile, generated_root).read_text(encoding="utf-8").strip())
                health_state = json.loads(health_state_file_path(profile, generated_root).read_text(encoding="utf-8"))

        self.assertEqual(output, "[health] profile=asa-local -> no logs available")
        self.assertEqual(event["event"], "health_transition")
        self.assertEqual(event["from"], "UNKNOWN")
        self.assertEqual(event["to"], "NO_LOGS")
        self.assertEqual(event["reason"], "no_logs_available")
        self.assertEqual(health_state, {"state": "NO_LOGS"})

    def test_health_reports_starting_for_partial_logs(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            log_dir = install_dir / "ShooterGame" / "Saved" / "Logs"
            log_dir.mkdir(parents=True)
            (log_dir / "ShooterGame.log").write_text(
                "BattlEye successfully started.\n",
                encoding="utf-8",
            )
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                output = health_server(profile)
                event = json.loads(events_file_path(profile, generated_root).read_text(encoding="utf-8").strip())

            self.assertEqual(output, "[health] profile=asa-local -> STARTING")
        self.assertEqual(event["event"], "health_transition")
        self.assertEqual(event["from"], "UNKNOWN")
        self.assertEqual(event["to"], "STARTING")
        self.assertEqual(event["reason"], "starting_log_detected")

    def test_health_reports_ready_for_full_logs(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            log_dir = install_dir / "ShooterGame" / "Saved" / "Logs"
            log_dir.mkdir(parents=True)
            (log_dir / "ShooterGame.log").write_text(
                "\n".join(
                    [
                        "BattlEye successfully started.",
                        'Server: "My ASA Test Server" has successfully started!',
                        "Steam Subsystem initialized: Success",
                    ]
                ),
                encoding="utf-8",
            )
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            generated_root = Path(temp_dir) / "generated"
            process_file = generated_root / "asa-local" / "process.json"
            process_file.parent.mkdir(parents=True)
            process_file.write_text('{\n  "pid": 12345\n}\n', encoding="utf-8")

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                with patch("asa_ops.server.subprocess.run") as run:
                    run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
                    output = health_server(profile)
                    event_lines = (generated_root / "asa-local" / "events.jsonl").read_text(encoding="utf-8").splitlines()
                    health_state = json.loads(health_state_file_path(profile, generated_root).read_text(encoding="utf-8"))

        self.assertEqual(output, "[health] profile=asa-local -> READY")
        ready_event = json.loads(event_lines[0])
        transition_event = json.loads(event_lines[1])
        self.assertEqual(ready_event["event"], "server_ready")
        self.assertEqual(ready_event["profile"], "asa-local")
        self.assertEqual(transition_event["event"], "health_transition")
        self.assertEqual(transition_event["from"], "UNKNOWN")
        self.assertEqual(transition_event["to"], "READY")
        self.assertEqual(health_state, {"state": "READY"})

    def test_health_not_ready_writes_transition_event(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            log_dir = install_dir / "ShooterGame" / "Saved" / "Logs"
            log_dir.mkdir(parents=True)
            (log_dir / "ShooterGame.log").write_text("booting\n", encoding="utf-8")
            generated_root = Path(temp_dir) / "generated"
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                output = health_server(profile)
                event = json.loads(events_file_path(profile, generated_root).read_text(encoding="utf-8").strip())

            self.assertEqual(output, "[health] profile=asa-local -> NOT READY")
        self.assertEqual(event["event"], "health_transition")
        self.assertEqual(event["from"], "UNKNOWN")
        self.assertEqual(event["to"], "NOT_READY")
        self.assertEqual(event["reason"], "health_signal_changed")

    def test_health_ready_does_not_append_duplicate_ready_event(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            log_dir = install_dir / "ShooterGame" / "Saved" / "Logs"
            log_dir.mkdir(parents=True)
            (log_dir / "ShooterGame.log").write_text(
                "\n".join(
                    [
                        "BattlEye successfully started.",
                        'Server: "My ASA Test Server" has successfully started!',
                        "Steam Subsystem initialized: Success",
                    ]
                ),
                encoding="utf-8",
            )
            generated_root = Path(temp_dir) / "generated"
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.parent.mkdir(parents=True)
            events_path.write_text(
                '{"event":"server_ready","profile":"asa-local","timestamp":"2026-05-05T23:10:33.595552+00:00"}\n',
                encoding="utf-8",
            )
            health_state_file = generated_root / "asa-local" / "health-state.json"
            health_state_file.write_text('{\n  "state": "READY"\n}\n', encoding="utf-8")
            process_file = generated_root / "asa-local" / "process.json"
            process_file.write_text('{\n  "pid": 12345\n}\n', encoding="utf-8")
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                with patch("asa_ops.server.subprocess.run") as run:
                    run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
                    output = health_server(profile)
                    event_lines = events_path.read_text(encoding="utf-8").splitlines()

        self.assertEqual(output, "[health] profile=asa-local -> READY")
        self.assertEqual(
            event_lines,
            ['{"event":"server_ready","profile":"asa-local","timestamp":"2026-05-05T23:10:33.595552+00:00"}'],
        )

    def test_repeated_same_health_state_does_not_duplicate_transition(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            log_dir = install_dir / "ShooterGame" / "Saved" / "Logs"
            log_dir.mkdir(parents=True)
            (log_dir / "ShooterGame.log").write_text(
                "BattlEye successfully started.\n",
                encoding="utf-8",
            )
            generated_root = Path(temp_dir) / "generated"
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                first = health_server(profile)
                second = health_server(profile)
                event_lines = events_file_path(profile, generated_root).read_text(encoding="utf-8").splitlines()

        self.assertEqual(first, "[health] profile=asa-local -> STARTING")
        self.assertEqual(second, "[health] profile=asa-local -> STARTING")
        self.assertEqual(len(event_lines), 1)

    def test_health_ready_to_stopped_transition_when_process_disappears(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa"
            log_dir = install_dir / "ShooterGame" / "Saved" / "Logs"
            log_dir.mkdir(parents=True)
            (log_dir / "ShooterGame.log").write_text(
                "\n".join(
                    [
                        "BattlEye successfully started.",
                        'Server: "My ASA Test Server" has successfully started!',
                        "Steam Subsystem initialized: Success",
                    ]
                ),
                encoding="utf-8",
            )
            generated_root = Path(temp_dir) / "generated"
            state_path = generated_root / "asa-local" / "health-state.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text('{\n  "state": "READY"\n}\n', encoding="utf-8")
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir),
            )

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                output = health_server(profile)
                event = json.loads(events_file_path(profile, generated_root).read_text(encoding="utf-8").strip())
                health_state = json.loads(health_state_file_path(profile, generated_root).read_text(encoding="utf-8"))

        self.assertEqual(output, "[health] profile=asa-local -> STOPPED")
        self.assertEqual(event["event"], "health_transition")
        self.assertEqual(event["from"], "READY")
        self.assertEqual(event["to"], "STOPPED")
        self.assertEqual(event["reason"], "ready_log_but_process_missing")
        self.assertEqual(health_state, {"state": "STOPPED"})

    def test_timeline_reports_missing_events_file(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                output = timeline_server(profile)

        self.assertEqual(output, "[timeline] profile=asa-local -> no events found")

    def test_timeline_prints_existing_events_file(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            generated_root = Path(temp_dir) / "generated"
            events_path = generated_root / "asa-local" / "events.jsonl"
            events_path.parent.mkdir(parents=True)
            events_path.write_text(
                '{"event":"server_ready","profile":"asa-local","timestamp":"2026-05-05T23:10:33.595552+00:00"}\n',
                encoding="utf-8",
            )

            with patch("asa_ops.server.GENERATED_ROOT", generated_root):
                output = timeline_server(profile)

        self.assertEqual(
            output,
            "[timeline] profile=asa-local\n"
            "2026-05-05T23:10:33.595552+00:00 server_ready",
        )

    def test_doctor_reports_missing_binary_and_start_script_without_writing(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=Path(temp_dir) / "missing-asa"),
            )
            before = set(Path(temp_dir).rglob("*"))

            output = doctor_profile(profile, generated_root=Path(temp_dir) / "generated")

            after = set(Path(temp_dir).rglob("*"))
            self.assertEqual(before, after)
            self.assertIn("[doctor] profile=asa-local", output)
            self.assertIn("[ok] profile loaded", output)
            self.assertIn(f"[ok] runtime.install_dir configured: {Path(temp_dir) / 'missing-asa'}", output)
            self.assertIn("[fail] missing binary:", output)
            expected_script = Path(temp_dir) / "generated" / "asa-local" / "start.ps1"
            self.assertIn(f"[fail] missing generated start script: {expected_script}", output)

    def test_doctor_reports_missing_profile(self):
        stderr = StringIO()

        with redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as exit_context:
                main(["doctor", "missing-profile"])

        self.assertEqual(exit_context.exception.code, 1)
        self.assertEqual(
            stderr.getvalue(),
            "[doctor] profile=missing-profile\n"
            f"[fail] profile not found: {Path('server_profiles') / 'missing-profile.yaml'}\n",
        )

    def test_install_creates_install_dir(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa-server"
            steamcmd_path = Path(temp_dir) / "steamcmd" / "steamcmd.exe"
            steamcmd_path.parent.mkdir(parents=True)
            steamcmd_path.write_text("", encoding="utf-8")
            binary_path = install_dir / "ShooterGame" / "Binaries" / "Win64" / "ArkAscendedServer.exe"
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir, steamcmd_path=steamcmd_path),
            )

            def run_steamcmd(*args, **kwargs):
                binary_path.parent.mkdir(parents=True)
                binary_path.write_text("", encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch("asa_ops.server.subprocess.run", side_effect=run_steamcmd):
                install_server(profile)

            self.assertTrue(install_dir.exists())

    def test_install_missing_steamcmd_fails_clearly(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa-server"
            steamcmd_path = Path(temp_dir) / "steamcmd" / "steamcmd.exe"
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir, steamcmd_path=steamcmd_path),
            )

            with patch("asa_ops.server.subprocess.run") as run:
                with self.assertRaisesRegex(RuntimeError, r"\[install\] profile=asa-local -> preflight failed") as error:
                    install_server(profile)

            self.assertTrue(install_dir.exists())
            self.assertIn("missing steamcmd:", str(error.exception))
            self.assertIn(str(steamcmd_path), str(error.exception))
            self.assertIn("suggested fix:", str(error.exception))
            run.assert_not_called()

    def test_install_success_checks_expected_binary(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa-server"
            steamcmd_path = Path(temp_dir) / "steamcmd" / "steamcmd.exe"
            steamcmd_path.parent.mkdir(parents=True)
            steamcmd_path.write_text("", encoding="utf-8")
            binary_path = install_dir / "ShooterGame" / "Binaries" / "Win64" / "ArkAscendedServer.exe"
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir, steamcmd_path=steamcmd_path),
            )

            def run_steamcmd(*args, **kwargs):
                binary_path.parent.mkdir(parents=True)
                binary_path.write_text("", encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout="steam ok\n", stderr="")

            with patch("asa_ops.server.subprocess.run", side_effect=run_steamcmd) as run:
                output = install_server(profile)

            self.assertIn("steam ok", output)
            self.assertIn("[install] profile=asa-local -> running steamcmd", output)
            self.assertIn("[install] profile=asa-local -> installed", output)
            self.assertIn(f"binary:\n{binary_path}", output)
            run.assert_called_once()

    def test_install_steamcmd_nonzero_reports_exit_code(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir) / "asa-server"
            steamcmd_path = Path(temp_dir) / "steamcmd" / "steamcmd.exe"
            steamcmd_path.parent.mkdir(parents=True)
            steamcmd_path.write_text("", encoding="utf-8")
            profile = replace(
                profile,
                runtime=_runtime(profile, install_dir=install_dir, steamcmd_path=steamcmd_path),
            )

            with patch("asa_ops.server.subprocess.run") as run:
                run.return_value = SimpleNamespace(
                    returncode=7,
                    stdout="ERROR! Failed to install app '2430930' (Missing configuration)\n",
                    stderr="",
                )
                with self.assertRaisesRegex(RuntimeError, r"\[install\] profile=asa-local -> steamcmd failed") as error:
                    install_server(profile)

            message = str(error.exception)
            self.assertIn("[install] profile=asa-local -> running steamcmd", message)
            self.assertIn(f"{steamcmd_path} +force_install_dir {install_dir}", message)
            self.assertIn("exit_code=7", message)
            self.assertIn("ERROR! Failed to install app '2430930' (Missing configuration)", message)


def _runtime(profile, install_dir=None, steamcmd_path=None):
    return Runtime(
        type=profile.runtime.type,
        install_dir=install_dir if install_dir is not None else profile.runtime.install_dir,
        steamcmd_path=steamcmd_path if steamcmd_path is not None else profile.runtime.steamcmd_path,
    )


def _sample_plan_artifact(profile="asa-local"):
    return {
        "plan": "plans/asa-smoke.json",
        "profile": profile,
        "status": "completed",
        "started_at": "2026-05-06T01:02:03Z",
        "completed_at": "2026-05-06T01:02:08Z",
        "duration_seconds": 5.0,
        "observed_transitions": [
            {
                "timestamp": "2026-05-06T01:02:05Z",
                "from": "UNKNOWN",
                "to": "READY",
                "reason": "ready_log_and_process_running",
            }
        ],
        "runtime_summary": {
            "started_in": "UNKNOWN",
            "ended_in": "READY",
            "transition_count": 1,
            "became_ready": True,
            "ended_ready": True,
            "ended_stopped": False,
            "ended_not_ready": False,
        },
        "failure_summary": {
            "failed": False,
            "failed_step": None,
            "reason": None,
            "runtime_ended_in": "READY",
            "became_ready_before_failure": False,
        },
        "outcome": {
            "status": "success",
            "classification": "became_ready",
            "explanation": "Plan completed and runtime ended READY",
        },
        "steps": [
            {"name": "doctor", "status": "ok"},
            {"name": "health", "status": "ok"},
        ],
    }


def _query_index_entry(artifact, started_at, status, classification, runtime_ended_in, duration_seconds):
    return {
        "artifact": artifact,
        "started_at": started_at,
        "completed_at": "2026-05-06T01:02:08Z",
        "duration_seconds": duration_seconds,
        "status": status,
        "classification": classification,
        "runtime_ended_in": runtime_ended_in,
    }


def _write_query_index(temp_dir):
    generated_root = Path(temp_dir) / "generated"
    plan_runs = generated_root / "asa-local" / "plan-runs"
    plan_runs.mkdir(parents=True)
    (plan_runs / "index.json").write_text(
        json.dumps(
            {
                "profile": "asa-local",
                "generated_at": "2026-05-06T01:02:05Z",
                "artifacts": [
                    _query_index_entry("success.json", "2026-05-06T01:02:04Z", "success", "became_ready", "READY", 1.25),
                    _query_index_entry("failed.json", "2026-05-06T01:02:03Z", "failed", "health_check_failed", "NOT_READY", 2.5),
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return generated_root


def _stats_index_entry(artifact, status, classification, runtime_ended_in, duration_seconds):
    return {
        "artifact": artifact,
        "started_at": "2026-05-06T01:02:03Z",
        "completed_at": "2026-05-06T01:02:08Z",
        "duration_seconds": duration_seconds,
        "status": status,
        "classification": classification,
        "runtime_ended_in": runtime_ended_in,
    }


def _write_stats_index(temp_dir):
    generated_root = Path(temp_dir) / "generated"
    plan_runs = generated_root / "asa-local" / "plan-runs"
    plan_runs.mkdir(parents=True)
    (plan_runs / "index.json").write_text(
        json.dumps(
            {
                "profile": "asa-local",
                "generated_at": "2026-05-06T01:02:09Z",
                "artifacts": [
                    _stats_index_entry("run-4.json", "success", "became_ready", "READY", 6.0),
                    _stats_index_entry("run-3.json", "failed", "health_check_failed", "NOT_READY", 4.0),
                    _stats_index_entry("run-2.json", "success", "completed_without_transitions", "NO_LOGS", 2.0),
                    _stats_index_entry("run-1.json", "failed", "failed", None, None),
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return generated_root


def _trend_index_entry(artifact, status, classification, runtime_ended_in):
    return {
        "artifact": artifact,
        "started_at": "2026-05-06T01:02:03Z",
        "completed_at": "2026-05-06T01:02:08Z",
        "duration_seconds": 1.0,
        "status": status,
        "classification": classification,
        "runtime_ended_in": runtime_ended_in,
    }


def _write_trends_index(temp_dir):
    return _write_trends_entries(
        temp_dir,
        [
            _trend_index_entry("run-10.json", "success", "became_ready", "READY"),
            _trend_index_entry("run-9.json", "success", "became_ready", "READY"),
            _trend_index_entry("run-8.json", "failed", "health_check_failed", "NOT_READY"),
            _trend_index_entry("run-7.json", "failed", "health_check_failed", "STOPPED"),
            _trend_index_entry("run-6.json", "success", "completed", "STARTING"),
            _trend_index_entry("run-5.json", "success", "became_ready", "READY"),
            _trend_index_entry("run-4.json", "success", "became_ready", "READY"),
            _trend_index_entry("run-3.json", "success", "completed_without_transitions", "UNKNOWN"),
            _trend_index_entry("run-2.json", "success", "became_ready", "READY"),
            _trend_index_entry("run-1.json", "failed", "failed", "NO_LOGS"),
        ],
    )


def _write_decreasing_trends_index(temp_dir):
    return _write_trends_entries(
        temp_dir,
        [
            _trend_index_entry("run-10.json", "success", "became_ready", "READY"),
            _trend_index_entry("run-9.json", "success", "became_ready", "READY"),
            _trend_index_entry("run-8.json", "success", "became_ready", "READY"),
            _trend_index_entry("run-7.json", "success", "became_ready", "READY"),
            _trend_index_entry("run-6.json", "failed", "health_check_failed", "NOT_READY"),
            _trend_index_entry("run-5.json", "failed", "health_check_failed", "NOT_READY"),
            _trend_index_entry("run-4.json", "failed", "failed", "STOPPED"),
            _trend_index_entry("run-3.json", "success", "became_ready", "READY"),
            _trend_index_entry("run-2.json", "failed", "runtime_stopped", "STOPPED"),
            _trend_index_entry("run-1.json", "success", "became_ready", "READY"),
        ],
    )


def _write_trends_entries(temp_dir, entries):
    generated_root = Path(temp_dir) / "generated"
    plan_runs = generated_root / "asa-local" / "plan-runs"
    plan_runs.mkdir(parents=True)
    (plan_runs / "index.json").write_text(
        json.dumps(
            {
                "profile": "asa-local",
                "generated_at": "2026-05-06T01:02:09Z",
                "artifacts": entries,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return generated_root


def _profile_with_log(temp_dir, log_text):
    profile = load_profile("asa-local")
    install_dir = Path(temp_dir) / "asa"
    log_dir = install_dir / "ShooterGame" / "Saved" / "Logs"
    if log_text is not None:
        log_dir.mkdir(parents=True)
        (log_dir / "ShooterGame.log").write_text(log_text, encoding="utf-8")
    return replace(profile, runtime=_runtime(profile, install_dir=install_dir))


def _ready_log_text():
    return "\n".join(
        [
            "BattlEye successfully started.",
            'Server: "My ASA Test Server" has successfully started!',
            "Steam Subsystem initialized: Success",
        ]
    )


def _write_watch_history(generated_root):
    profile_root = generated_root / "asa-local"
    plan_runs = profile_root / "plan-runs"
    plan_runs.mkdir(parents=True)
    (profile_root / "events.jsonl").write_text(
        '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:01Z","from":"UNKNOWN","to":"READY","reason":"ready_log_and_process_running"}\n',
        encoding="utf-8",
    )
    (plan_runs / "index.json").write_text(
        json.dumps(
            {
                "profile": "asa-local",
                "generated_at": "2026-05-06T01:02:02Z",
                "artifacts": [
                    _trend_index_entry("run-2.json", "success", "became_ready", "READY"),
                    _trend_index_entry("run-1.json", "failed", "health_check_failed", "NOT_READY"),
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )


def _watch_observation(observed_state, recommendation, recent_classifications):
    return {
        "timestamp": "2026-05-06T01:02:02Z",
        "profile": "asa-local",
        "observed_state": observed_state,
        "recommendation": recommendation,
        "reason": "test observation",
        "process_running": observed_state == "healthy",
        "current_health": "READY" if observed_state == "healthy" else "NOT_READY",
        "recent_transition_count": 1,
        "recent_classifications": recent_classifications,
        "recent_failures": 1 if recent_classifications else 0,
    }


def _write_recovery_contract(generated_root, eligible, allowed_action, contract_id="contract-1"):
    contracts_dir = generated_root / "asa-local" / "recovery-contracts"
    contracts_dir.mkdir(parents=True)
    path = contracts_dir / "2026-05-06T01-02-02Z.json"
    path.write_text(
        json.dumps(
            {
                "contract_id": contract_id,
                "source_watch_observation": None,
                "derived_at": "2026-05-06T01:02:02Z",
                "contract": {
                    "timestamp": "2026-05-06T01:02:02Z",
                    "profile": "asa-local",
                    "observed_state": "stopped",
                    "recommendation": "restart_candidate",
                    "classification": "runtime_stopped",
                    "allowed_action": allowed_action,
                    "verification_required": "health_ready",
                    "eligible": eligible,
                    "reason": "test contract",
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def _write_recovery_audit_history(temp_dir):
    generated_root = Path(temp_dir) / "generated"
    profile_root = generated_root / "asa-local"
    recoveries = profile_root / "recoveries"
    contracts = profile_root / "recovery-contracts"
    recoveries.mkdir(parents=True)
    contracts.mkdir(parents=True)
    first = _recovery_result(
        "asa-local-2026-05-06T01-02-03Z",
        "2026-05-06T01:02:03Z",
        "contract-1",
        "recovery_succeeded",
        "READY",
        True,
        "runtime returned to READY state",
    )
    second = _recovery_result(
        "asa-local-2026-05-06T01-02-04Z",
        "2026-05-06T01:02:04Z",
        "contract-2",
        "recovery_failed",
        "NOT_READY",
        False,
        "runtime failed READY verification",
    )
    (recoveries / "2026-05-06T01-02-03Z.json").write_text(json.dumps(first, indent=2) + "\n", encoding="utf-8")
    (recoveries / "2026-05-06T01-02-04Z.json").write_text(json.dumps(second, indent=2) + "\n", encoding="utf-8")
    (recoveries / "index.json").write_text(
        json.dumps(
            {
                "profile": "asa-local",
                "generated_at": "2026-05-06T01:02:05Z",
                "artifacts": [
                    _recovery_index_entry("2026-05-06T01-02-04Z.json", second),
                    _recovery_index_entry("2026-05-06T01-02-03Z.json", first),
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (contracts / "2026-05-06T01-02-02Z.json").write_text(
        json.dumps(
            {
                "contract_id": "contract-1",
                "source_watch_observation": None,
                "derived_at": "2026-05-06T01:02:02Z",
                "contract": {
                    "allowed_action": "restart_once",
                    "eligible": True,
                    "verification_required": "health_ready",
                },
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (profile_root / "events.jsonl").write_text(
        "\n".join(
            [
                '{"event":"recovery_started","profile":"asa-local","timestamp":"2026-05-06T01:02:03Z","recovery_id":"asa-local-2026-05-06T01-02-03Z","contract_id":"contract-1","verification_result":"recovery_started"}',
                '{"event":"recovery_verified","profile":"asa-local","timestamp":"2026-05-06T01:02:04Z","recovery_id":"asa-local-2026-05-06T01-02-03Z","contract_id":"contract-1","verification_result":"recovery_succeeded"}',
                '{"event":"recovery_failed","profile":"asa-local","timestamp":"2026-05-06T01:02:05Z","recovery_id":"asa-local-2026-05-06T01-02-04Z","contract_id":"contract-2","verification_result":"recovery_failed"}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return generated_root


def _recovery_result(recovery_id, timestamp, contract_id, verification_result, health_after, success, reason):
    return {
        "recovery_id": recovery_id,
        "timestamp": timestamp,
        "contract_id": contract_id,
        "executed_action": "restart_once",
        "verification_result": verification_result,
        "health_after": health_after,
        "process_running_after": success,
        "success": success,
        "reason": reason,
    }


def _recovery_index_entry(artifact, result):
    return {
        "artifact": artifact,
        "timestamp": result["timestamp"],
        "executed_action": result["executed_action"],
        "verification_result": result["verification_result"],
        "success": result["success"],
        "contract_id": result["contract_id"],
        "reason": result["reason"],
        "health_after": result["health_after"],
        "recovery_id": result["recovery_id"],
    }


def _write_ops_report_state(temp_dir, observed_state, recommendation, contract_eligible):
    generated_root = Path(temp_dir) / "generated"
    profile_root = generated_root / "asa-local"
    profile_root.mkdir(parents=True)
    (profile_root / "health-state.json").write_text('{\n  "state": "READY"\n}\n', encoding="utf-8")

    watch_dir = profile_root / "watch-observations"
    watch_dir.mkdir()
    (watch_dir / "2026-05-06T01-02-03Z.json").write_text(
        json.dumps(
            {
                "timestamp": "2026-05-06T01:02:03Z",
                "profile": "asa-local",
                "observed_state": observed_state,
                "recommendation": recommendation,
                "reason": "test watch reason",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    contracts_dir = profile_root / "recovery-contracts"
    contracts_dir.mkdir()
    (contracts_dir / "2026-05-06T01-02-04Z.json").write_text(
        json.dumps(
            {
                "contract_id": "contract-1",
                "derived_at": "2026-05-06T01:02:04Z",
                "contract": {
                    "allowed_action": "restart_once",
                    "eligible": contract_eligible,
                    "verification_required": "health_ready",
                },
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    recoveries = profile_root / "recoveries"
    recoveries.mkdir()
    recovery = _recovery_result(
        "asa-local-2026-05-06T01-02-05Z",
        "2026-05-06T01:02:05Z",
        "contract-1",
        "recovery_succeeded",
        "READY",
        True,
        "runtime returned to READY state",
    )
    (recoveries / "2026-05-06T01-02-05Z.json").write_text(json.dumps(recovery, indent=2) + "\n", encoding="utf-8")
    (recoveries / "index.json").write_text(
        json.dumps(
            {
                "profile": "asa-local",
                "generated_at": "2026-05-06T01:02:06Z",
                "artifacts": [_recovery_index_entry("2026-05-06T01-02-05Z.json", recovery)],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    plan_runs = profile_root / "plan-runs"
    plan_runs.mkdir()
    (plan_runs / "index.json").write_text(
        json.dumps(
            {
                "profile": "asa-local",
                "generated_at": "2026-05-06T01:02:07Z",
                "artifacts": [
                    _query_index_entry("run-5.json", "2026-05-06T01:02:07Z", "success", "became_ready", "READY", 1.0),
                    _query_index_entry("run-4.json", "2026-05-06T01:02:06Z", "success", "became_ready", "READY", 1.0),
                    _query_index_entry("run-3.json", "2026-05-06T01:02:05Z", "failed", "health_check_failed", "NOT_READY", 1.0),
                    _query_index_entry("run-2.json", "2026-05-06T01:02:04Z", "success", "became_ready", "READY", 1.0),
                    _query_index_entry("run-1.json", "2026-05-06T01:02:03Z", "success", "became_ready", "READY", 1.0),
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return generated_root


def _write_ui_state(temp_dir):
    generated_root = _write_ops_report_state(temp_dir, observed_state="stopped", recommendation="restart_candidate", contract_eligible=True)
    profile_root = generated_root / "asa-local"
    (profile_root / "events.jsonl").write_text(
        "\n".join(
            [
                '{"event":"health_transition","profile":"asa-local","timestamp":"2026-05-06T01:02:01Z","from":"READY","to":"STOPPED","reason":"ready_log_but_process_missing"}',
                '{"event":"recovery_started","profile":"asa-local","timestamp":"2026-05-06T01:02:05Z","recovery_id":"asa-local-2026-05-06T01-02-05Z","contract_id":"contract-1","verification_result":"recovery_started"}',
                '{"event":"recovery_verified","profile":"asa-local","timestamp":"2026-05-06T01:02:06Z","recovery_id":"asa-local-2026-05-06T01-02-05Z","contract_id":"contract-1","verification_result":"recovery_succeeded"}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    snapshots = profile_root / "snapshots"
    snapshots.mkdir()
    snapshot = {
        "metadata": {
            "snapshot_id": "asa-local-2026-05-06T01-02-08Z",
            "timestamp": "2026-05-06T01:02:08Z",
            "profile": "asa-local",
        },
        "current_runtime": {"current_state": "stopped"},
        "recent_history": {"trend_summary": "stable"},
        "next_step": {"recommended_next_step": "supervised_recover_available"},
    }
    (snapshots / "2026-05-06T01-02-08Z.json").write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    (snapshots / "index.json").write_text(
        json.dumps(
            {
                "profile": "asa-local",
                "generated_at": "2026-05-06T01:02:09Z",
                "artifacts": [
                    {
                        "artifact": "2026-05-06T01-02-08Z.json",
                        "snapshot_id": "asa-local-2026-05-06T01-02-08Z",
                        "timestamp": "2026-05-06T01:02:08Z",
                        "current_state": "stopped",
                        "trend_summary": "stable",
                        "recommended_next_step": "supervised_recover_available",
                    }
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return generated_root


def _write_timeline_dedup_state(temp_dir):
    generated_root = Path(temp_dir) / "generated"
    profile_root = generated_root / "asa-local"
    profile_root.mkdir(parents=True)
    (profile_root / "health-state.json").write_text('{"state":"READY"}\n', encoding="utf-8")
    (profile_root / "events.jsonl").write_text(
        "\n".join(
            [
                '{"event":"server_started","profile":"asa-local","timestamp":"2026-05-06T01:01:00Z"}',
                '{"event":"recovery_verified","profile":"asa-local","timestamp":"2026-05-06T01:02:00Z","recovery_id":"recovery-1","contract_id":"contract-1","verification_result":"recovery_succeeded"}',
                '{"event":"snapshot_created","profile":"asa-local","timestamp":"2026-05-06T01:03:00Z","snapshot_id":"snapshot-1"}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    watch_dir = profile_root / "watch-observations"
    watch_dir.mkdir()
    (watch_dir / "2026-05-06T01-01-30Z.json").write_text(
        json.dumps(
            {
                "timestamp": "2026-05-06T01:01:30Z",
                "profile": "asa-local",
                "observed_state": "healthy",
                "recommendation": "none",
                "reason": "unique watch observation",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    recoveries = profile_root / "recoveries"
    recoveries.mkdir()
    recovery = {
        "recovery_id": "recovery-1",
        "timestamp": "2026-05-06T01:02:00Z",
        "contract_id": "contract-1",
        "executed_action": "restart_once",
        "verification_result": "recovery_succeeded",
        "success": True,
        "reason": "duplicate recovery artifact",
        "health_after": "READY",
    }
    (recoveries / "2026-05-06T01-02-00Z.json").write_text(json.dumps(recovery, indent=2) + "\n", encoding="utf-8")
    (recoveries / "index.json").write_text(
        json.dumps(
            {
                "profile": "asa-local",
                "generated_at": "2026-05-06T01:04:00Z",
                "artifacts": [_recovery_index_entry("2026-05-06T01-02-00Z.json", recovery)],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    snapshots = profile_root / "snapshots"
    snapshots.mkdir()
    snapshot = {
        "metadata": {
            "snapshot_id": "snapshot-1",
            "timestamp": "2026-05-06T01:03:00Z",
            "profile": "asa-local",
        },
        "current_runtime": {"current_state": "healthy"},
        "recent_history": {"trend_summary": "stable"},
        "next_step": {"recommended_next_step": "none"},
    }
    (snapshots / "2026-05-06T01-03-00Z.json").write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    (snapshots / "index.json").write_text(
        json.dumps(
            {
                "profile": "asa-local",
                "generated_at": "2026-05-06T01:04:00Z",
                "artifacts": [
                    {
                        "artifact": "2026-05-06T01-03-00Z.json",
                        "snapshot_id": "snapshot-1",
                        "timestamp": "2026-05-06T01:03:00Z",
                        "current_state": "healthy",
                        "trend_summary": "stable",
                        "recommended_next_step": "none",
                    }
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return generated_root


def _file_contents(root):
    return {
        path.relative_to(root): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
