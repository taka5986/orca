"""Saved chat transcripts as JSON files under the config directory."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from orca.errors import OrcaError, UsageError

_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def now_stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass
class Session:
    id: str
    created: str
    updated: str
    model: str
    system: str | None
    messages: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "created": self.created,
            "updated": self.updated,
            "model": self.model,
            "system": self.system,
            "messages": self.messages,
        }

    def preview(self) -> str:
        for message in self.messages:
            if message.get("role") != "user":
                continue
            text = " ".join(message_text(message).split())
            if not text:
                continue
            if len(text) > 60:
                return text[:57] + "..."
            return text
        return "(empty)"

    def format_text(self) -> str:
        lines = [f"# {self.id}  {self.model}  {self.updated}", ""]
        for message in self.messages:
            lines.append(f"{message.get('role', '?')}:")
            lines.append(message_text(message))
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"


def message_text(message: dict[str, Any]) -> str:
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
            elif block.get("type") == "image_url":
                parts.append("[image]")
        return "\n".join(parts)
    return str(content)


def sessions_dir(config_dir: Path) -> Path:
    return config_dir / "sessions"


def new_session_id(config_dir: Path) -> str:
    directory = sessions_dir(config_dir)
    for _ in range(8):
        session_id = uuid.uuid4().hex[:8]
        if not (directory / f"{session_id}.json").exists():
            return session_id
    return uuid.uuid4().hex


def save_session(config_dir: Path, session: Session) -> Path:
    directory = sessions_dir(config_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{session.id}.json"
        payload = json.dumps(session.to_dict(), indent=2, ensure_ascii=False) + "\n"
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(payload, encoding="utf-8")
        temporary.replace(path)
    except OSError as exc:
        raise OrcaError(f"could not save session: {exc}") from None
    return path


def list_sessions(config_dir: Path) -> list[Session]:
    directory = sessions_dir(config_dir)
    if not directory.is_dir():
        return []
    found: list[Session] = []
    for path in directory.glob("*.json"):
        found.append(_read(path))
    found.sort(key=lambda session: (session.updated, session.id), reverse=True)
    return found


def load_session(config_dir: Path, session_id: str) -> Session:
    if session_id == "last":
        found = list_sessions(config_dir)
        if not found:
            raise UsageError("no saved sessions")
        return found[0]
    path = _path_for(config_dir, session_id)
    if not path.is_file():
        raise UsageError(f"no session named {session_id}")
    return _read(path)


def delete_session(config_dir: Path, session_id: str) -> str:
    if session_id == "last":
        session = load_session(config_dir, "last")
        session_id = session.id
    path = _path_for(config_dir, session_id)
    if not path.is_file():
        raise UsageError(f"no session named {session_id}")
    try:
        path.unlink()
    except OSError as exc:
        raise OrcaError(f"could not remove session {session_id}: {exc}") from None
    return session_id


def _path_for(config_dir: Path, session_id: str) -> Path:
    if not _ID.fullmatch(session_id):
        raise UsageError(f"invalid session id {session_id!r}")
    return sessions_dir(config_dir) / f"{session_id}.json"


def _read(path: Path) -> Session:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OrcaError(f"could not read session {path.name}: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        raise OrcaError(f"session file {path.name} is not a conversation")
    session_id = str(data.get("id") or path.stem)
    messages = data["messages"]
    system = data.get("system")
    if system is not None and not isinstance(system, str):
        system = None
    return Session(
        id=session_id,
        created=str(data.get("created") or data.get("updated") or ""),
        updated=str(data.get("updated") or data.get("created") or ""),
        model=str(data.get("model") or ""),
        system=system,
        messages=messages,
    )
