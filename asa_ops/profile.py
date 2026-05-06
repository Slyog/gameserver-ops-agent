from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Ports:
    game: int
    query: int


@dataclass(frozen=True)
class Passwords:
    admin: str


@dataclass(frozen=True)
class Runtime:
    type: str
    install_dir: Path
    steamcmd_path: Path


@dataclass(frozen=True)
class ServerProfile:
    id: str
    game: str
    map: str
    server_name: str
    max_players: int
    presets: list[str]
    ports: Ports
    passwords: Passwords
    runtime: Runtime


def load_profile(profile_id: str, profiles_dir: Path = Path("server_profiles")) -> ServerProfile:
    path = profiles_dir / f"{profile_id}.yaml"
    if not path.exists():
        raise ValueError(f"profile not found: {path}")

    data = _read_minimal_yaml(path)
    if data.get("id") != profile_id:
        raise ValueError(f"profile id mismatch in {path}")
    if data.get("game") != "asa":
        raise ValueError("v0 only supports game: asa")

    runtime = data.get("runtime", {})
    if runtime.get("type") != "local_windows":
        raise ValueError("v0 only supports runtime.type: local_windows")

    ports = data.get("ports", {})
    passwords = data.get("passwords", {})

    return ServerProfile(
        id=_required_str(data, "id"),
        game=_required_str(data, "game"),
        map=_required_str(data, "map"),
        server_name=_required_str(data, "server_name"),
        max_players=_required_int(data, "max_players"),
        presets=_optional_str_list(data, "presets"),
        ports=Ports(
            game=_required_int(ports, "game"),
            query=_required_int(ports, "query"),
        ),
        passwords=Passwords(admin=_required_str(passwords, "admin")),
        runtime=Runtime(
            type=_required_str(runtime, "type"),
            install_dir=Path(_required_str(runtime, "install_dir")),
            steamcmd_path=Path(_required_str(runtime, "steamcmd_path")),
        ),
    )


def _required_str(data: dict[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"missing required string: {key}")
    return value


def _required_int(data: dict[str, object], key: str) -> int:
    value = data.get(key)
    if isinstance(value, int):
        return value
    raise ValueError(f"missing required integer: {key}")


def _optional_str_list(data: dict[str, object], key: str) -> list[str]:
    value = data.get(key, [])
    if isinstance(value, list) and all(isinstance(item, str) and item for item in value):
        return value
    raise ValueError(f"missing required string list: {key}")


def _read_minimal_yaml(path: Path) -> dict[str, object]:
    root: dict[str, object] = {}
    current_section: dict[str, object] | None = None
    current_list: list[object] | None = None

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue

        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()
        if indent == 2 and stripped.startswith("- ") and current_list is not None:
            current_list.append(_parse_scalar(stripped[2:].strip()))
            continue

        key, sep, value = line.strip().partition(":")
        if sep != ":":
            raise ValueError(f"invalid profile line: {raw_line}")

        if indent == 0:
            if value.strip():
                root[key] = _parse_scalar(value.strip())
                current_section = None
                current_list = None
            else:
                if key == "presets":
                    section_list: list[object] = []
                    root[key] = section_list
                    current_section = None
                    current_list = section_list
                else:
                    section = {}
                    root[key] = section
                    current_section = section
                    current_list = None
        elif indent == 2 and current_section is not None:
            current_section[key] = _parse_scalar(value.strip())
        else:
            raise ValueError(f"unsupported profile indentation: {raw_line}")

    return root


def _parse_scalar(value: str) -> object:
    if value.isdecimal():
        return int(value)
    return value
