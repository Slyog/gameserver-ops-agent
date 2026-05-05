from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from contextlib import redirect_stderr
from types import SimpleNamespace

from asa_ops.cli import main
from asa_ops.profile import Runtime, load_profile
from asa_ops.server import doctor_profile, generate_start_script, read_logs, start_server, status_server, stop_server


class MinimalV0Tests(TestCase):
    def test_loads_default_profile(self):
        profile = load_profile("asa-local")

        self.assertEqual(profile.id, "asa-local")
        self.assertEqual(profile.game, "asa")
        self.assertEqual(profile.map, "TheIsland_WP")
        self.assertEqual(profile.ports.game, 7777)
        self.assertEqual(profile.runtime.install_dir, Path("C:/asa-server"))

    def test_generates_minimal_start_script(self):
        profile = load_profile("asa-local")
        script_path = generate_start_script(profile)

        script = script_path.read_text(encoding="utf-8")
        self.assertIn("ArkAscendedServer.exe", script)
        self.assertIn("TheIsland_WP?SessionName=My ASA Test Server", script)
        self.assertIn("SessionName=My ASA Test Server", script)
        self.assertIn("ServerAdminPassword=changeme -port=7777 -QueryPort=27015", script)
        self.assertNotIn("?Port=", script)
        self.assertIn("process.json", script)
        self.assertNotIn("server.pid", script)
        self.assertNotIn("mods", script.lower())
        self.assertNotIn("database", script.lower())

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
                runtime=Runtime(type=profile.runtime.type, install_dir=Path(temp_dir) / "missing-asa"),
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
                runtime=Runtime(type=profile.runtime.type, install_dir=install_dir),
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

    def test_stop_without_pid_file(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            with patch("asa_ops.server.GENERATED_ROOT", Path(temp_dir) / "generated"):
                with patch("asa_ops.server.subprocess.run") as run:
                    output = stop_server(profile)

        self.assertEqual(output, "[stop] profile=asa-local -> no running process found")
        run.assert_not_called()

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
                runtime=Runtime(type=profile.runtime.type, install_dir=install_dir),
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
                runtime=Runtime(type=profile.runtime.type, install_dir=install_dir),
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
                runtime=Runtime(type=profile.runtime.type, install_dir=install_dir),
            )

            output = read_logs(profile)

        lines = output.splitlines()
        self.assertEqual(lines[0], "[logs] profile=asa-local -> showing last 80 lines")
        self.assertEqual(lines[1], "line 21")
        self.assertEqual(lines[-1], "line 100")
        self.assertEqual(len(lines), 81)

    def test_doctor_reports_missing_binary_and_start_script_without_writing(self):
        profile = load_profile("asa-local")
        with TemporaryDirectory() as temp_dir:
            profile = replace(
                profile,
                runtime=Runtime(type=profile.runtime.type, install_dir=Path(temp_dir) / "missing-asa"),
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
