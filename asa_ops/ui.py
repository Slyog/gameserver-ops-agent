from __future__ import annotations

import html
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .ops_report import ops_summary
from .profile import ServerProfile, load_profile
from .server import GENERATED_ROOT


LOCAL_HOST = "127.0.0.1"


def serve_ui(port: int = 8080) -> None:
    server = create_ui_server(port=port)
    print(f"[ui] serving read-only runtime ledger at http://{LOCAL_HOST}:{server.server_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[ui] stopped")
    finally:
        server.server_close()


def create_ui_server(
    host: str = LOCAL_HOST,
    port: int = 8080,
    generated_root: Path | None = None,
    profiles_dir: Path = Path("server_profiles"),
) -> ThreadingHTTPServer:
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("ui server binds to localhost only")

    root = GENERATED_ROOT if generated_root is None else generated_root

    class RuntimeLedgerHandler(_RuntimeLedgerHandler):
        ledger_root = root
        profile_dir = profiles_dir

    return ThreadingHTTPServer((host, port), RuntimeLedgerHandler)


def render_ui(
    profile_id: str | None = None,
    generated_root: Path | None = None,
    profiles_dir: Path = Path("server_profiles"),
) -> str:
    root = GENERATED_ROOT if generated_root is None else generated_root
    profiles = _load_profiles(profiles_dir)
    selected = profile_id if profile_id is not None else (profiles[0].id if profiles else None)
    profile = next((candidate for candidate in profiles if candidate.id == selected), None)

    if profile is None:
        model = _empty_model(selected or "UNKNOWN", root, profiles)
    else:
        model = _profile_model(profile, root, profiles)
    return _render_page(model)


class _RuntimeLedgerHandler(BaseHTTPRequestHandler):
    ledger_root: Path
    profile_dir: Path

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path not in {"/", "/index.html"}:
            self.send_error(HTTPStatus.NOT_FOUND, "not found")
            return
        profile = parse_qs(parsed.query).get("profile", [None])[0]
        body = render_ui(profile, self.ledger_root, self.profile_dir).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()

    def do_POST(self) -> None:
        self._reject_mutation()

    def do_PUT(self) -> None:
        self._reject_mutation()

    def do_PATCH(self) -> None:
        self._reject_mutation()

    def do_DELETE(self) -> None:
        self._reject_mutation()

    def _reject_mutation(self) -> None:
        length = self.headers.get("Content-Length")
        if length is not None and length.isdecimal():
            self.rfile.read(int(length))
        self.send_error(HTTPStatus.METHOD_NOT_ALLOWED, "read-only ui")

    def log_message(self, format: str, *args: object) -> None:
        return


def _profile_model(profile: ServerProfile, generated_root: Path, profiles: list[ServerProfile]) -> dict[str, object]:
    summary = ops_summary(profile, generated_root)
    profile_root = generated_root / profile.id
    return {
        "profile": profile.id,
        "profiles": [candidate.id for candidate in profiles],
        "ops": summary,
        "timeline": _timeline_entries(profile_root),
        "recoveries": _recovery_entries(profile_root),
        "snapshots": _snapshot_entries(profile_root),
        "overview": {
            "profile_name": profile.id,
            "artifact_counts": _artifact_counts(profile_root),
            "latest_runtime_state": _value(_section(summary, "current"), "current_state"),
        },
    }


def _empty_model(profile_id: str, generated_root: Path, profiles: list[ServerProfile]) -> dict[str, object]:
    profile_root = generated_root / profile_id
    return {
        "profile": profile_id,
        "profiles": [profile.id for profile in profiles],
        "ops": {
            "current": {
                "current_state": "UNKNOWN",
                "latest_health": "UNKNOWN",
                "process_running": "false",
            },
            "recent_history": {"trend_summary": "insufficient_history"},
            "next_step": {"recommended_next_step": "manual_intervention"},
        },
        "timeline": _timeline_entries(profile_root),
        "recoveries": _recovery_entries(profile_root),
        "snapshots": _snapshot_entries(profile_root),
        "overview": {
            "profile_name": profile_id,
            "artifact_counts": _artifact_counts(profile_root),
            "latest_runtime_state": "UNKNOWN",
        },
    }


def _load_profiles(profiles_dir: Path) -> list[ServerProfile]:
    if not profiles_dir.exists():
        return []
    profiles = []
    for path in sorted(profiles_dir.glob("*.yaml")):
        try:
            profiles.append(load_profile(path.stem, profiles_dir))
        except ValueError:
            continue
    return profiles


def _timeline_entries(profile_root: Path) -> list[dict[str, str]]:
    entries = []
    entries.extend(_event_entries(profile_root / "events.jsonl"))
    entries.extend(_watch_entries(profile_root / "watch-observations"))
    entries.extend(_recovery_timeline_entries(profile_root / "recoveries"))
    entries.extend(_snapshot_timeline_entries(profile_root / "snapshots"))
    return sorted(entries, key=lambda entry: (entry["timestamp"], entry["kind"], entry["detail"]), reverse=True)


def _event_entries(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    entries = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        data = _json_line(raw_line)
        if not data:
            continue
        event = _value(data, "event")
        detail = event
        if event == "health_transition":
            detail = f"{event}: {_value(data, 'from')} -> {_value(data, 'to')}"
        elif event in {"recovery_started", "recovery_verified", "recovery_failed"}:
            detail = f"{event}: {_value(data, 'verification_result')}"
        entries.append({"timestamp": _value(data, "timestamp"), "kind": event, "detail": detail})
    return entries


def _watch_entries(directory: Path) -> list[dict[str, str]]:
    return [
        {
            "timestamp": _value(data, "timestamp"),
            "kind": "watch observation",
            "detail": f"{_value(data, 'observed_state')} / {_value(data, 'recommendation')}",
        }
        for data in _json_artifacts(directory)
    ]


def _recovery_timeline_entries(directory: Path) -> list[dict[str, str]]:
    entries = []
    for data in _index_or_artifacts(directory, _recovery_artifact_entry):
        verification = _value(data, "verification_result")
        entries.append(
            {
                "timestamp": _value(data, "timestamp"),
                "kind": verification if verification != "UNKNOWN" else "recovery",
                "detail": f"{_value(data, 'executed_action')} -> {verification}",
            }
        )
    return entries


def _snapshot_timeline_entries(directory: Path) -> list[dict[str, str]]:
    entries = []
    for data in _index_or_artifacts(directory, _snapshot_artifact_entry):
        entries.append(
            {
                "timestamp": _value(data, "timestamp"),
                "kind": "snapshot_created",
                "detail": _value(data, "snapshot_id"),
            }
        )
    return entries


def _recovery_entries(profile_root: Path) -> list[dict[str, str]]:
    return [
        {
            "timestamp": _value(entry, "timestamp"),
            "action": _value(entry, "executed_action"),
            "verification_result": _value(entry, "verification_result"),
            "success": _value(entry, "success"),
            "health_after": _value(entry, "health_after"),
        }
        for entry in _index_or_artifacts(profile_root / "recoveries", _recovery_artifact_entry)
    ]


def _snapshot_entries(profile_root: Path) -> list[dict[str, str]]:
    return [
        {
            "snapshot_id": _value(entry, "snapshot_id"),
            "timestamp": _value(entry, "timestamp"),
            "current_state": _value(entry, "current_state"),
            "trend_summary": _value(entry, "trend_summary"),
            "recommended_next_step": _value(entry, "recommended_next_step"),
        }
        for entry in _index_or_artifacts(profile_root / "snapshots", _snapshot_artifact_entry)
    ]


def _artifact_counts(profile_root: Path) -> str:
    counts = {
        "events": _line_count(profile_root / "events.jsonl"),
        "watch": len(_json_artifacts(profile_root / "watch-observations")),
        "recoveries": len(_index_or_artifacts(profile_root / "recoveries", _recovery_artifact_entry)),
        "snapshots": len(_index_or_artifacts(profile_root / "snapshots", _snapshot_artifact_entry)),
        "plan_runs": len(_read_index_artifacts(profile_root / "plan-runs" / "index.json")),
    }
    return ", ".join(f"{key}={value}" for key, value in counts.items())


def _index_or_artifacts(directory: Path, artifact_reader) -> list[dict[str, object]]:
    indexed = _read_index_artifacts(directory / "index.json")
    if indexed:
        return indexed
    return [artifact_reader(data, path.name) for path, data in _json_artifacts_with_paths(directory)]


def _read_index_artifacts(index_path: Path) -> list[dict[str, object]]:
    if not index_path.exists():
        return []
    data = _read_json(index_path)
    artifacts = data.get("artifacts")
    if isinstance(artifacts, list):
        return [entry for entry in artifacts if isinstance(entry, dict)]
    return []


def _recovery_artifact_entry(data: dict[str, object], artifact: str) -> dict[str, object]:
    return {
        "artifact": artifact,
        "timestamp": data.get("timestamp"),
        "executed_action": data.get("executed_action"),
        "verification_result": data.get("verification_result"),
        "success": data.get("success"),
        "health_after": data.get("health_after"),
    }


def _snapshot_artifact_entry(data: dict[str, object], artifact: str) -> dict[str, object]:
    metadata = _section(data, "metadata")
    current = _section(data, "current_runtime")
    history = _section(data, "recent_history")
    next_step = _section(data, "next_step")
    return {
        "artifact": artifact,
        "snapshot_id": _value(metadata, "snapshot_id"),
        "timestamp": _value(metadata, "timestamp"),
        "current_state": _value(current, "current_state"),
        "trend_summary": _value(history, "trend_summary"),
        "recommended_next_step": _value(next_step, "recommended_next_step"),
    }


def _json_artifacts(directory: Path) -> list[dict[str, object]]:
    return [data for _, data in _json_artifacts_with_paths(directory)]


def _json_artifacts_with_paths(directory: Path) -> list[tuple[Path, dict[str, object]]]:
    if not directory.exists():
        return []
    paths = sorted([path for path in directory.glob("*.json") if path.name != "index.json"], key=lambda path: path.name, reverse=True)
    return [(path, _read_json(path)) for path in paths]


def _read_json(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data
    return {}


def _json_line(raw_line: str) -> dict[str, object]:
    try:
        data = json.loads(raw_line)
    except json.JSONDecodeError:
        return {}
    if isinstance(data, dict):
        return data
    return {}


def _line_count(path: Path) -> int:
    if not path.exists():
        return 0
    return len(path.read_text(encoding="utf-8").splitlines())


def _render_page(model: dict[str, object]) -> str:
    ops = _section(model, "ops")
    current = _section(ops, "current")
    history = _section(ops, "recent_history")
    next_step = _section(ops, "next_step")
    overview = _section(model, "overview")
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Runtime Ledger</title>
  <style>
    :root {{ color-scheme: dark; --bg:#101214; --panel:#181b1f; --line:#2c3238; --text:#e2e6ea; --muted:#98a2ad; --accent:#7bd88f; --warn:#f4bf75; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; background:var(--bg); color:var(--text); font-family:Consolas, "SFMono-Regular", Menlo, monospace; font-size:14px; line-height:1.45; }}
    header {{ padding:18px 24px; border-bottom:1px solid var(--line); display:flex; justify-content:space-between; gap:16px; align-items:flex-end; }}
    h1 {{ margin:0; font-size:18px; font-weight:700; letter-spacing:0; }}
    main {{ padding:18px 24px 32px; display:grid; gap:16px; grid-template-columns:repeat(2, minmax(0, 1fr)); }}
    section {{ border:1px solid var(--line); border-radius:6px; background:var(--panel); min-width:0; }}
    h2 {{ margin:0; padding:10px 12px; border-bottom:1px solid var(--line); font-size:13px; color:var(--accent); text-transform:uppercase; letter-spacing:0; }}
    .content {{ padding:12px; }}
    .wide {{ grid-column:1 / -1; }}
    .kv {{ display:grid; grid-template-columns:190px minmax(0, 1fr); gap:6px 12px; }}
    .key, .muted {{ color:var(--muted); }}
    .value {{ overflow-wrap:anywhere; }}
    table {{ width:100%; border-collapse:collapse; }}
    th, td {{ padding:7px 8px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; overflow-wrap:anywhere; }}
    th {{ color:var(--muted); font-weight:400; }}
    .timeline {{ display:grid; gap:8px; }}
    .event {{ display:grid; grid-template-columns:210px 170px minmax(0, 1fr); gap:10px; padding:8px 0; border-bottom:1px solid var(--line); }}
    .empty {{ color:var(--warn); }}
    a {{ color:var(--text); text-decoration:none; border-bottom:1px solid var(--line); }}
    @media (max-width: 860px) {{ main {{ grid-template-columns:1fr; padding:14px; }} header {{ padding:14px; display:block; }} .event {{ grid-template-columns:1fr; gap:2px; }} .kv {{ grid-template-columns:1fr; }} }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Runtime Ledger</h1>
      <div class="muted">local read-only operational console</div>
    </div>
    <div class="muted">profile: {_e(_value(model, "profile"))}</div>
  </header>
  <main>
    <section>
      <h2>Current Ops Report</h2>
      <div class="content kv">
        {_kv("current_state", _value(current, "current_state"))}
        {_kv("latest_health", _value(current, "latest_health"))}
        {_kv("process_running", _value(current, "process_running"))}
        {_kv("trend_summary", _value(history, "trend_summary"))}
        {_kv("recommended_next_step", _value(next_step, "recommended_next_step"))}
      </div>
    </section>
    <section>
      <h2>Profile Overview</h2>
      <div class="content kv">
        {_kv("profile_name", _value(overview, "profile_name"))}
        {_kv("artifact_counts", _value(overview, "artifact_counts"))}
        {_kv("latest_runtime_state", _value(overview, "latest_runtime_state"))}
      </div>
    </section>
    <section class="wide">
      <h2>Runtime Timeline</h2>
      <div class="content timeline">
        {_render_timeline(_list(model, "timeline"))}
      </div>
    </section>
    <section class="wide">
      <h2>Recovery History</h2>
      <div class="content">
        {_render_recoveries(_list(model, "recoveries"))}
      </div>
    </section>
    <section class="wide">
      <h2>Snapshot Browser</h2>
      <div class="content">
        {_render_snapshots(_list(model, "snapshots"))}
      </div>
    </section>
  </main>
</body>
</html>"""


def _render_timeline(entries: list[object]) -> str:
    if not entries:
        return '<div class="empty">no persisted timeline artifacts found</div>'
    return "\n".join(
        f'<div class="event"><span class="muted">{_e(_value(entry, "timestamp"))}</span><span>{_e(_value(entry, "kind"))}</span><span>{_e(_value(entry, "detail"))}</span></div>'
        for entry in entries
        if isinstance(entry, dict)
    )


def _render_recoveries(entries: list[object]) -> str:
    if not entries:
        return '<div class="empty">no recovery executions found</div>'
    rows = "\n".join(
        "<tr>"
        f"<td>{_e(_value(entry, 'timestamp'))}</td>"
        f"<td>{_e(_value(entry, 'action'))}</td>"
        f"<td>{_e(_value(entry, 'verification_result'))}</td>"
        f"<td>{_e(_value(entry, 'success'))}</td>"
        f"<td>{_e(_value(entry, 'health_after'))}</td>"
        "</tr>"
        for entry in entries
        if isinstance(entry, dict)
    )
    return f"<table><thead><tr><th>timestamp</th><th>action</th><th>verification</th><th>success</th><th>health_after</th></tr></thead><tbody>{rows}</tbody></table>"


def _render_snapshots(entries: list[object]) -> str:
    if not entries:
        return '<div class="empty">no snapshots found</div>'
    rows = "\n".join(
        "<tr>"
        f"<td>{_e(_value(entry, 'snapshot_id'))}</td>"
        f"<td>{_e(_value(entry, 'timestamp'))}</td>"
        f"<td>{_e(_value(entry, 'current_state'))}</td>"
        f"<td>{_e(_value(entry, 'trend_summary'))}</td>"
        f"<td>{_e(_value(entry, 'recommended_next_step'))}</td>"
        "</tr>"
        for entry in entries
        if isinstance(entry, dict)
    )
    return f"<table><thead><tr><th>snapshot id</th><th>timestamp</th><th>current_state</th><th>trend_summary</th><th>recommended_next_step</th></tr></thead><tbody>{rows}</tbody></table>"


def _section(data: dict[str, object], key: str) -> dict[str, object]:
    value = data.get(key)
    if isinstance(value, dict):
        return value
    return {}


def _list(data: dict[str, object], key: str) -> list[object]:
    value = data.get(key)
    if isinstance(value, list):
        return value
    return []


def _value(data: dict[str, Any] | object, key: str) -> str:
    if not isinstance(data, dict):
        return "UNKNOWN"
    value = data.get(key)
    if value is None:
        return "UNKNOWN"
    return str(value)


def _kv(key: str, value: str) -> str:
    return f'<div class="key">{_e(key)}</div><div class="value">{_e(value)}</div>'


def _e(value: str) -> str:
    return html.escape(value, quote=True)
