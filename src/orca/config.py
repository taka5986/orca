"""Config directory and TOML config file.

The file is read with tomllib (stdlib, Python 3.11+). Python 3.10 uses a small
built-in reader for the same subset: comments, strings, numbers, bools, and
single-level tables.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from orca.errors import UsageError

CONFIG_FILENAME = "config.toml"


def config_dir(env: Mapping[str, str], *, system: str | None = None) -> Path:
    """Directory for config.toml, saved sessions, and readline history.

    ORCA_CONFIG_DIR wins. Otherwise: XDG_CONFIG_HOME/orca (or ~/.config/orca) on
    Linux and other Unix systems, ~/Library/Application Support/orca on macOS,
    and %APPDATA%/orca on Windows, falling back to ~/.config/orca.
    """
    override = (env.get("ORCA_CONFIG_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    system = system if system is not None else sys.platform
    if system == "darwin":
        return Path.home() / "Library" / "Application Support" / "orca"
    if system == "win32":
        appdata = (env.get("APPDATA") or "").strip()
        if appdata:
            return Path(appdata) / "orca"
        return Path.home() / ".config" / "orca"
    xdg = (env.get("XDG_CONFIG_HOME") or "").strip()
    if xdg:
        return Path(xdg) / "orca"
    return Path.home() / ".config" / "orca"


@dataclass
class Config:
    path: Path
    exists: bool = False
    model: str | None = None
    temperature: float | None = None
    system: str | None = None
    api_key: str | None = None
    presets: dict[str, str] = field(default_factory=dict)


def load_config(directory: Path) -> Config:
    path = directory / CONFIG_FILENAME
    if not path.is_file():
        return Config(path=path, exists=False)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise UsageError(f"could not read {path}: {exc}") from None
    try:
        data = loads(text)
    except UsageError as exc:
        raise UsageError(f"{path}: {exc}") from None
    return _interpret(path, data)


def resolve_api_key(env: Mapping[str, str], config: Config) -> str:
    """Environment wins over the config file. Never logged."""
    env_key = (env.get("XAI_API_KEY") or "").strip()
    if env_key:
        return env_key
    if config.api_key and config.api_key.strip():
        return config.api_key.strip()
    return ""


def loads(text: str) -> dict[str, Any]:
    try:
        import tomllib
    except ModuleNotFoundError:
        return _loads_subset(text)
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise UsageError(f"could not parse TOML: {exc}") from None
    if not isinstance(data, dict):
        raise UsageError("config must be a TOML table")
    return data


def _interpret(path: Path, data: dict[str, Any]) -> Config:
    model = _optional_str(data.get("model"), path, "model")
    system = _optional_str(data.get("system"), path, "system")
    api_key = _optional_str(data.get("api_key"), path, "api_key")
    temperature = _temperature(data.get("temperature"), path)
    presets_raw = data.get("presets", {})
    if presets_raw is None:
        presets_raw = {}
    if not isinstance(presets_raw, dict):
        raise UsageError(f"{path}: presets must be a table")
    presets: dict[str, str] = {}
    for name, value in presets_raw.items():
        if not isinstance(value, str):
            raise UsageError(f"{path}: preset {name} must be a string")
        presets[str(name)] = value
    return Config(
        path=path,
        exists=True,
        model=model or None,
        temperature=temperature,
        system=system,
        api_key=api_key,
        presets=presets,
    )


def _optional_str(value: Any, path: Path, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise UsageError(f"{path}: {field_name} must be a string")
    return value


def _temperature(value: Any, path: Path) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise UsageError(f"{path}: temperature must be a number")
    number = float(value)
    if not 0.0 <= number <= 2.0:
        raise UsageError(f"{path}: temperature must be between 0 and 2")
    return number


def _loads_subset(text: str) -> dict[str, Any]:
    """Parse the subset of TOML that orca configs use."""
    root: dict[str, Any] = {}
    current: dict[str, Any] = root
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        if stripped.startswith("["):
            if not (stripped.endswith("]") and not stripped.startswith("[[")):
                raise UsageError(
                    f"line {index + 1}: only [table] headers are supported on this Python"
                )
            name = stripped[1:-1].strip()
            if not name or "." in name or any(ch.isspace() for ch in name):
                raise UsageError(f"line {index + 1}: unsupported table name {stripped!r}")
            table = root.get(name)
            if table is None:
                table = {}
                root[name] = table
            if not isinstance(table, dict):
                raise UsageError(f"line {index + 1}: {name} is not a table")
            current = table
            index += 1
            continue
        if "=" not in stripped:
            raise UsageError(f"line {index + 1}: expected key = value")
        key, _, raw_value = stripped.partition("=")
        key = key.strip()
        if not key or any(ch.isspace() for ch in key) or "." in key:
            raise UsageError(f"line {index + 1}: unsupported key {key!r}")
        try:
            value, index = _parse_value(raw_value.strip(), lines, index)
        except UsageError as exc:
            raise UsageError(f"line {index + 1}: {exc}") from None
        current[key] = value
        index += 1
    return root


def _parse_value(text: str, lines: list[str], index: int) -> tuple[Any, int]:
    if text.startswith('"""'):
        return _parse_triple(text, lines, index)
    value, rest = _parse_scalar(text)
    _trailing(rest)
    return value, index


def _parse_triple(text: str, lines: list[str], index: int) -> tuple[str, int]:
    rest = text[3:]
    close = rest.find('"""')
    if close != -1:
        content = rest[:close]
        _trailing(rest[close + 3 :])
        return content, index
    chunks = [rest]
    cursor = index + 1
    while cursor < len(lines):
        line = lines[cursor]
        close = line.find('"""')
        if close != -1:
            chunks.append(line[:close])
            content = "\n".join(chunks)
            if content.startswith("\n"):
                content = content[1:]
            _trailing(line[close + 3 :])
            return content, cursor
        chunks.append(line)
        cursor += 1
    raise UsageError("unterminated triple-quoted string")


def _parse_scalar(text: str) -> tuple[Any, str]:
    text = text.lstrip()
    if text.startswith('"'):
        value, consumed = _scan_basic_string(text)
        return value, text[consumed:]
    if text.startswith("'"):
        value, consumed = _scan_literal_string(text)
        return value, text[consumed:]
    end = 0
    while end < len(text) and text[end] not in " \t#":
        end += 1
    token = text[:end]
    if token == "true":
        return True, text[end:]
    if token == "false":
        return False, text[end:]
    try:
        if any(ch in token for ch in ".eE"):
            return float(token), text[end:]
        return int(token, 10), text[end:]
    except ValueError:
        raise UsageError(f"unsupported value {token!r}") from None


def _scan_basic_string(text: str) -> tuple[str, int]:
    chars: list[str] = []
    index = 1
    escapes = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
    while index < len(text):
        char = text[index]
        if char == '"':
            return "".join(chars), index + 1
        if char == "\\":
            if index + 1 >= len(text) or text[index + 1] not in escapes:
                raise UsageError("unsupported string escape")
            chars.append(escapes[text[index + 1]])
            index += 2
            continue
        if char == "\n":
            raise UsageError("newline in basic string")
        chars.append(char)
        index += 1
    raise UsageError("unterminated string")


def _scan_literal_string(text: str) -> tuple[str, int]:
    end = text.find("'", 1)
    if end == -1:
        raise UsageError("unterminated string")
    return text[1:end], end + 1


def _trailing(rest: str) -> None:
    rest = rest.strip()
    if rest and not rest.startswith("#"):
        raise UsageError(f"unexpected trailing {rest!r}")
