"""Local text files and images attached to a prompt."""

from __future__ import annotations

import base64
from pathlib import Path

from orca.errors import OrcaError

MAX_TEXT_BYTES = 1_048_576
MAX_TEXT_TOTAL_BYTES = 4_194_304
MAX_IMAGE_BYTES = 10 * 1024 * 1024

IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}

NO_QUESTION = 'no question given. Try: orca "your question" (or see orca --help)'


def load_text_files(paths: list[str]) -> list[tuple[str, str]]:
    loaded: list[tuple[str, str]] = []
    total = 0
    for raw in paths:
        path = Path(raw)
        data = _read_limited(path, MAX_TEXT_BYTES, "file")
        total += len(data)
        if total > MAX_TEXT_TOTAL_BYTES:
            raise OrcaError(f"attached files exceed the {MAX_TEXT_TOTAL_BYTES} byte total limit")
        if b"\0" in data:
            raise OrcaError(f"{path} looks like a binary file; use -i for images")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise OrcaError(f"{path} is not valid UTF-8") from None
        loaded.append((raw, text.replace("\r\n", "\n").replace("\r", "\n")))
    return loaded


def load_images(paths: list[str]) -> list[dict[str, object]]:
    images: list[dict[str, object]] = []
    for raw in paths:
        path = Path(raw)
        mime = IMAGE_TYPES.get(path.suffix.lower())
        if mime is None:
            supported = ", ".join(sorted({ext for ext in IMAGE_TYPES}))
            raise OrcaError(f"{path} is not a supported image ({supported})")
        data = _read_limited(path, MAX_IMAGE_BYTES, "image")
        if not data:
            raise OrcaError(f"{path} is empty")
        encoded = base64.b64encode(data).decode("ascii")
        images.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{encoded}", "detail": "auto"},
            }
        )
    return images


def compose_content(
    question: str,
    piped: str,
    files: list[tuple[str, str]],
    images: list[dict[str, object]],
) -> str | list[dict[str, object]]:
    """Build the user message. Without files or images this matches a plain question."""
    parts: list[str] = []
    if question.strip():
        parts.append(question.strip())
    for name, text in files:
        parts.append(f"<file {name}>\n{text.rstrip()}\n</file>")
    if piped.strip():
        parts.append(piped.strip())
    text = "\n\n".join(parts)
    if images:
        blocks: list[dict[str, object]] = list(images)
        if text:
            blocks.append({"type": "text", "text": text})
        return blocks
    if not text:
        raise OrcaError(NO_QUESTION)
    return text


def _read_limited(path: Path, limit: int, kind: str) -> bytes:
    if not path.exists():
        raise OrcaError(f"{kind} not found: {path}")
    if not path.is_file():
        raise OrcaError(f"not a file: {path}")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise OrcaError(f"could not read {path}: {exc}") from None
    if size > limit:
        raise OrcaError(f"{path} is {size} bytes, over the {limit} byte limit for a {kind}")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise OrcaError(f"could not read {path}: {exc}") from None
