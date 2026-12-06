"""Command-line interface for orca."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TextIO

from orca import __version__
from orca.client import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    DEFAULT_TIMEOUT,
    GrokClient,
    Message,
    OrcaError,
    UsageError,
)
from orca.completion import SCRIPTS
from orca.config import config_dir, load_config, resolve_api_key
from orca.files import compose_content, load_images, load_text_files
from orca.pricing import format_usage
from orca.sessions import (
    Session,
    delete_session,
    list_sessions,
    load_session,
    new_session_id,
    now_stamp,
    save_session,
)

CHAT_HELP = """\
Commands:
  /help              show this help
  /new, /reset       start a new conversation (keeps the system prompt)
  /system [TEXT]     show or replace the system prompt
  /model [NAME]      show or switch the model
  /save              write this conversation to a session file
  /exit, /quit       leave chat (Ctrl-D works too)
"""

EPILOG = f"""\
examples:
  orca "What is the capital of Australia?"
  git diff | orca "Review this diff"
  orca -f notes.md --preset review "What should I fix?"
  orca --usage "Say hello in one sentence"
  orca chat --resume last
  orca sessions list
  orca models
  orca config path

environment:
  XAI_API_KEY       xAI API key (or api_key in the config file)
  ORCA_MODEL        default model (else config, else {DEFAULT_MODEL})
  ORCA_BASE_URL     API base URL (default: {DEFAULT_BASE_URL})
  ORCA_CONFIG_DIR   directory for config.toml and saved sessions
"""

MISSING_KEY = """\
orca: error: XAI_API_KEY is not set.
Create a key at https://console.x.ai and export it, e.g.:
  export XAI_API_KEY="xai-..."
Or set api_key in the local config file (see: orca config path).
"""


class Interrupted(Exception):
    """The user hit Ctrl-C. partial is the text already written."""

    def __init__(self, partial: str) -> None:
        super().__init__(partial)
        self.partial = partial


def _temperature(value: str) -> float:
    try:
        temp = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid number: {value!r}") from None
    if not 0.0 <= temp <= 2.0:
        raise argparse.ArgumentTypeError("must be between 0 and 2")
    return temp


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer: {value!r}") from None
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid number: {value!r}") from None
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def build_parser(env: Mapping[str, str]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orca",
        usage=(
            "orca [options] QUESTION...\n"
            "       orca chat [options] [MESSAGE...]\n"
            "       orca sessions list|show|rm [ID]\n"
            "       orca models\n"
            "       orca config path|show\n"
            "       orca completion bash|zsh"
        ),
        description=(
            "Ask Grok (xAI API) questions from your terminal. "
            "Piped stdin is appended to a one-shot question. "
            "Answers stream when stdout is a terminal."
        ),
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("prompt", nargs="*", metavar="QUESTION", help=argparse.SUPPRESS)
    parser.add_argument(
        "-m",
        "--model",
        help=f"model to use (default: $ORCA_MODEL, config, or {DEFAULT_MODEL})",
    )
    parser.add_argument("-s", "--system", help="system prompt to steer the model")
    parser.add_argument(
        "--preset",
        help="named system prompt from the config file (overridden by --system)",
    )
    parser.add_argument(
        "-t",
        "--temperature",
        type=_temperature,
        help="sampling temperature between 0 and 2 (default: config or API default)",
    )
    parser.add_argument(
        "--max-tokens", type=_positive_int, help="maximum number of tokens to generate"
    )
    parser.add_argument(
        "--stream",
        action="store_true",
        help="stream the answer even when stdout is not a terminal",
    )
    parser.add_argument(
        "--no-stream",
        action="store_true",
        help="wait for the full answer instead of streaming it",
    )
    parser.add_argument(
        "-f",
        "--file",
        action="append",
        help="attach a UTF-8 text file (repeatable; 1 MiB each, 4 MiB total)",
    )
    parser.add_argument(
        "-i",
        "--image",
        action="append",
        help="attach an image for a vision model (jpeg, png, webp, ico; repeatable)",
    )
    parser.add_argument("--resume", help="chat only: resume a saved session id, or 'last'")
    parser.add_argument("--json", action="store_true", help="print the raw API response JSON")
    parser.add_argument(
        "--raw",
        action="store_true",
        help="print the answer exactly, with no added newline or decoration",
    )
    parser.add_argument(
        "--usage",
        action="store_true",
        help="print token usage and an estimated cost on stderr",
    )
    parser.add_argument(
        "--base-url",
        default=env.get("ORCA_BASE_URL") or DEFAULT_BASE_URL,
        help="API base URL (default: $ORCA_BASE_URL or %(default)s)",
    )
    parser.add_argument(
        "--timeout",
        type=_positive_float,
        default=DEFAULT_TIMEOUT,
        help="request timeout in seconds (default: %(default)g)",
    )
    parser.add_argument("-V", "--version", action="version", version=f"orca {__version__}")
    return parser


def classify(words: list[str]) -> tuple[str, list[str]]:
    """Split a leading command off the positional words. Anything else is a question."""
    if not words:
        return "ask", words
    head, tail = words[0], words[1:]
    if head == "chat":
        return "chat", tail
    if head == "models" and not tail:
        return "models", tail
    if head == "sessions" and (not tail or tail[0] in {"list", "show", "rm"}):
        return "sessions", tail
    if head == "config" and (not tail or tail[0] in {"path", "show"}):
        return "config", tail
    if head == "completion" and (not tail or tail[0] in SCRIPTS):
        return "completion", tail
    return "ask", words


def resolve_settings(args: argparse.Namespace, env: Mapping[str, str], config: Any, stdout: TextIO):
    """Layer flags over the environment over the config file over built-in defaults."""
    args.model_explicit = bool(args.model)
    args.system_explicit = args.system is not None or bool(args.preset)
    if args.preset:
        try:
            preset = config.presets[args.preset]
        except KeyError:
            known = ", ".join(sorted(config.presets)) or "(none)"
            raise UsageError(f"unknown preset {args.preset!r}. Available: {known}") from None
        if args.system is None:
            args.system = preset
    if args.system is None and config.system:
        args.system = config.system
    if not args.model:
        args.model = (env.get("ORCA_MODEL") or "").strip() or config.model or DEFAULT_MODEL
    if args.temperature is None:
        args.temperature = config.temperature
    forced_stream = bool(args.stream)
    if args.json or args.no_stream:
        args.stream = False
    elif forced_stream:
        args.stream = True
    else:
        args.stream = bool(stdout.isatty())
    return args


def enable_readline(stdin: TextIO, directory: Path) -> Any | None:
    """Turn on readline history when the real terminal is stdin. Returns the module or None."""
    if stdin is not sys.stdin or not stdin.isatty():
        return None
    try:
        import readline
    except ImportError:
        return None
    path = directory / "history"
    with contextlib.suppress(OSError):
        if path.is_file():
            readline.read_history_file(str(path))
    with contextlib.suppress(AttributeError):
        readline.set_history_length(1000)
    return readline


def save_readline(readline_mod: Any | None, directory: Path) -> None:
    if readline_mod is None:
        return
    with contextlib.suppress(OSError):
        directory.mkdir(parents=True, exist_ok=True)
        readline_mod.write_history_file(str(directory / "history"))


def _history_system(history: list[Message]) -> str | None:
    for message in history:
        if message.get("role") == "system" and isinstance(message.get("content"), str):
            return message["content"]
    return None


class App:
    def __init__(
        self,
        args: argparse.Namespace,
        client: GrokClient,
        stdin: TextIO,
        stdout: TextIO,
        stderr: TextIO,
        directory: Path,
        files: list[tuple[str, str]] | None = None,
        images: list[dict[str, object]] | None = None,
    ) -> None:
        self.args = args
        self.client = client
        self.stdin = stdin
        self.stdout = stdout
        self.stderr = stderr
        self.config_dir = directory
        self.pending_files = list(files or [])
        self.pending_images = list(images or [])
        self.history: list[Message] = []
        self.session_id: str | None = None
        self.created: str | None = None

    def respond(self, messages: list[Message]) -> str:
        """Send messages, print the reply, and return it."""
        self.client.last_usage = None
        self.client.last_raw = None
        options = {"temperature": self.args.temperature, "max_tokens": self.args.max_tokens}
        parts: list[str] = []
        try:
            if self.args.stream:
                for chunk in self.client.stream(messages, self.args.model, **options):
                    parts.append(chunk)
                    self.stdout.write(chunk)
                    self.stdout.flush()
                reply = "".join(parts)
            else:
                reply = self.client.complete(messages, self.args.model, **options)
                parts.append(reply)
                if self.args.json:
                    self._write_json()
                    self._write_usage()
                    return reply
                self.stdout.write(reply)
        except KeyboardInterrupt:
            reply = "".join(parts)
            if reply and not self.args.raw and not reply.endswith("\n"):
                self.stdout.write("\n")
            self.stdout.flush()
            self._write_usage()
            raise Interrupted(reply) from None
        self._finish_text(reply)
        self._write_usage()
        return reply

    def _finish_text(self, reply: str) -> None:
        if not self.args.raw and reply and not reply.endswith("\n"):
            self.stdout.write("\n")
        self.stdout.flush()

    def _write_json(self) -> None:
        raw = self.client.last_raw
        if raw is None:
            raise OrcaError("the API returned no response body")
        self.stdout.write(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
        self.stdout.flush()

    def _write_usage(self) -> None:
        if not self.args.usage:
            return
        self.stderr.write(format_usage(self.args.model, self.client.last_usage))
        self.stderr.flush()

    def base_messages(self) -> list[Message]:
        if self.args.system:
            return [{"role": "system", "content": self.args.system}]
        return []

    def ask(
        self,
        question: str,
        piped: str,
        files: list[tuple[str, str]],
        images: list[dict[str, object]],
    ) -> int:
        content = compose_content(question, piped, files, images)
        self.respond([*self.base_messages(), {"role": "user", "content": content}])
        return 0

    def chat(self, first_message: str) -> int:
        interactive = self.stdin.isatty()
        readline_mod = enable_readline(self.stdin, self.config_dir) if interactive else None
        try:
            return self._chat(first_message, interactive)
        finally:
            save_readline(readline_mod, self.config_dir)

    def _chat(self, first_message: str, interactive: bool) -> int:
        self._start_history()
        if interactive:
            self.stderr.write(
                f"orca chat with {self.args.model}. Type /help for commands, Ctrl-D to exit.\n"
            )
        pending = first_message.strip()
        while True:
            if pending:
                line, pending = pending, ""
                if interactive:
                    self.stdout.write(f"you> {line}\n")
            else:
                line = self._read_line(interactive)
                if line is None:
                    if interactive:
                        self.stdout.write("\n")
                    return 0
                line = line.strip()
            if not line:
                continue
            if line.startswith("/"):
                if self._command(line):
                    return 0
                continue
            self._turn(line, interactive)

    def _start_history(self) -> None:
        if not self.args.resume:
            self.history = self.base_messages()
            return
        session = load_session(self.config_dir, self.args.resume)
        self.session_id = session.id
        self.created = session.created
        self.history = [dict(message) for message in session.messages]
        if not self.args.model_explicit and session.model:
            self.args.model = session.model
        if self.args.system_explicit:
            self._replace_system(self.args.system)
        else:
            self.args.system = _history_system(self.history)
        self.stderr.write(f"[resumed {session.id}]\n")

    def _turn(self, line: str, interactive: bool) -> None:
        content = self._user_content(line)
        self.history.append({"role": "user", "content": content})
        try:
            if interactive:
                self.stdout.write("grok> ")
                self.stdout.flush()
            reply = self.respond(self.history)
        except Interrupted as exc:
            if exc.partial:
                self.history.append({"role": "assistant", "content": exc.partial})
                self._persist(announce=False)
                self.stderr.write("[interrupted; partial answer kept]\n")
            else:
                self.history.pop()
                self.stderr.write("[interrupted]\n")
            return
        except OrcaError as exc:
            self.history.pop()
            self.stdout.write("\n")
            self.stderr.write(f"orca: error: {exc}\n")
            return
        self.history.append({"role": "assistant", "content": reply})
        self._persist(announce=False)
        if interactive:
            self.stdout.write("\n")

    def _user_content(self, text: str):
        files, images = self.pending_files, self.pending_images
        self.pending_files = []
        self.pending_images = []
        return compose_content(text, "", files, images)

    def _read_line(self, interactive: bool) -> str | None:
        if interactive and self.stdin is sys.stdin:
            try:
                return input("you> ")
            except EOFError:
                return None
        if interactive:
            self.stdout.write("you> ")
            self.stdout.flush()
        line = self.stdin.readline()
        return line if line else None

    def _command(self, line: str) -> bool:
        """Handle a /command. Returns True when chat should end."""
        name, _, arg = line.partition(" ")
        arg = arg.strip()
        if name in ("/exit", "/quit"):
            return True
        if name == "/help":
            self.stderr.write(CHAT_HELP)
        elif name in ("/new", "/reset", "/clear"):
            self.history = self.base_messages()
            self.session_id = None
            self.created = None
            self.stderr.write("[conversation cleared]\n")
        elif name == "/system":
            if arg:
                self._replace_system(arg)
                self.stderr.write("[system prompt set]\n")
            else:
                self.stderr.write(f"[system: {self.args.system or '(none)'}]\n")
        elif name == "/model":
            if arg:
                self.args.model = arg
            self.stderr.write(f"[model: {self.args.model}]\n")
        elif name == "/save":
            self._persist(announce=True)
        else:
            self.stderr.write(f"unknown command {name!r}; type /help\n")
        return False

    def _replace_system(self, text: str | None) -> None:
        self.history = [message for message in self.history if message.get("role") != "system"]
        if text:
            self.history.insert(0, {"role": "system", "content": text})
        self.args.system = text

    def _persist(self, announce: bool) -> None:
        if not any(message.get("role") != "system" for message in self.history):
            if announce:
                self.stderr.write("[nothing to save]\n")
            return
        fresh = self.session_id is None
        if fresh:
            self.session_id = new_session_id(self.config_dir)
            self.created = now_stamp()
        assert self.session_id is not None
        session = Session(
            id=self.session_id,
            created=self.created or now_stamp(),
            updated=now_stamp(),
            model=self.args.model,
            system=_history_system(self.history),
            messages=self.history,
        )
        save_session(self.config_dir, session)
        if announce:
            self.stderr.write(f"[saved {self.session_id}]\n")
        elif fresh:
            self.stderr.write(f"[session {self.session_id}]\n")


def _dispatch(
    args: argparse.Namespace,
    command: str,
    rest: list[str],
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    env: Mapping[str, str],
    directory: Path,
) -> int:
    if command == "completion":
        return _cmd_completion(rest, stdout, stderr)
    if command == "config" and not rest:
        stderr.write("usage: orca config path|show\n")
        return 2
    if command == "config" and rest[0] == "path":
        if len(rest) != 1:
            stderr.write("usage: orca config path\n")
            return 2
        stdout.write(str(directory / "config.toml") + "\n")
        return 0
    if command == "sessions":
        return _cmd_sessions(directory, rest, args, stdout)

    config = load_config(directory)
    if command == "config":
        return _cmd_config_show(config, env, args, rest, stdout, stderr)

    if command == "chat" and args.json:
        raise UsageError("--json is for one-shot questions; chat prints text")
    if (args.file or args.image) and command not in {"ask", "chat"}:
        raise UsageError("-f/--file and -i/--image apply to questions and chat")
    if args.resume and command != "chat":
        raise UsageError("--resume is only valid with: orca chat --resume <id|last>")

    resolve_settings(args, env, config, stdout)
    api_key = resolve_api_key(env, config)
    if not api_key:
        stderr.write(MISSING_KEY)
        return 2

    def on_retry(number: int, total: int, delay: float, reason: str) -> None:
        stderr.write(f"orca: {reason}, retry {number}/{total} in {delay:g}s\n")
        stderr.flush()

    client = GrokClient(
        api_key,
        base_url=args.base_url,
        timeout=args.timeout,
        on_retry=on_retry,
    )
    if command == "models":
        if rest:
            raise UsageError("usage: orca models")
        return _cmd_models(client, args, stdout)

    files = load_text_files(args.file or [])
    images = load_images(args.image or [])
    app = App(args, client, stdin, stdout, stderr, directory, files, images)
    if command == "chat":
        return app.chat(" ".join(rest))
    piped = "" if stdin.isatty() else stdin.read()
    return app.ask(" ".join(rest), piped, files, images)


def _cmd_completion(rest: list[str], stdout: TextIO, stderr: TextIO) -> int:
    if len(rest) != 1 or rest[0] not in SCRIPTS:
        stderr.write("usage: orca completion bash|zsh\n")
        return 2
    script = SCRIPTS[rest[0]]
    stdout.write(script if script.endswith("\n") else script + "\n")
    return 0


def _cmd_sessions(
    directory: Path, rest: list[str], args: argparse.Namespace, stdout: TextIO
) -> int:
    action = rest[0] if rest else "list"
    extra = rest[1:]
    if action == "list":
        if extra:
            raise UsageError("usage: orca sessions list")
        sessions = list_sessions(directory)
        if args.json:
            stdout.write(json.dumps([session.to_dict() for session in sessions], indent=2) + "\n")
            return 0
        if not sessions:
            stdout.write("no saved sessions\n")
            return 0
        for session in sessions:
            stdout.write(f"{session.id}  {session.updated}  {session.model}  {session.preview()}\n")
        return 0
    if action == "show":
        if len(extra) != 1:
            raise UsageError("usage: orca sessions show <id|last>")
        session = load_session(directory, extra[0])
        if args.json:
            stdout.write(json.dumps(session.to_dict(), indent=2, ensure_ascii=False) + "\n")
            return 0
        stdout.write(session.format_text())
        return 0
    if action == "rm":
        if len(extra) != 1:
            raise UsageError("usage: orca sessions rm <id|last>")
        removed = delete_session(directory, extra[0])
        stdout.write(f"removed {removed}\n")
        return 0
    raise UsageError("usage: orca sessions list|show|rm")


def _cmd_config_show(
    config: Any,
    env: Mapping[str, str],
    args: argparse.Namespace,
    rest: list[str],
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    if rest != ["show"]:
        stderr.write("usage: orca config path|show\n")
        return 2
    env_set = bool((env.get("XAI_API_KEY") or "").strip())
    if env_set:
        key_source = "environment"
        key_label = "from environment XAI_API_KEY"
        if config.api_key:
            key_label += " (config file value ignored)"
    elif config.api_key:
        key_source = "config"
        key_label = "set in config file"
    else:
        key_source = "unset"
        key_label = "not set"
    if args.json:
        payload = {
            "path": str(config.path),
            "exists": config.exists,
            "model": config.model,
            "temperature": config.temperature,
            "system": config.system,
            "api_key": key_source,
            "presets": config.presets,
        }
        stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        return 0
    model = config.model or f"(unset, default {DEFAULT_MODEL})"
    temperature = "(unset)" if config.temperature is None else str(config.temperature)
    system = config.system if config.system else "(unset)"
    lines = [
        f"path: {config.path}" + ("" if config.exists else " (not created)"),
        f"model: {model}",
        f"temperature: {temperature}",
        f"system: {system}",
        f"api_key: {key_label}",
        "presets:",
    ]
    if not config.presets:
        lines.append("  (none)")
    else:
        for name in sorted(config.presets):
            text = config.presets[name].replace("\n", "\n    ")
            lines.append(f"  {name} = {text}")
    stdout.write("\n".join(lines) + "\n")
    return 0


def _cmd_models(client: GrokClient, args: argparse.Namespace, stdout: TextIO) -> int:
    ids, raw = client.list_models()
    if args.json:
        stdout.write(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
        return 0
    if not ids:
        stdout.write("(no models returned)\n")
        return 0
    for model_id in ids:
        stdout.write(model_id + "\n")
    return 0


def main(
    argv: list[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr
    env = env if env is not None else os.environ

    parser = build_parser(env)
    args = parser.parse_intermixed_args(argv)
    if args.stream and args.no_stream:
        stderr.write("orca: error: --stream and --no-stream cannot be used together\n")
        return 2
    if args.json and args.raw:
        stderr.write("orca: error: --json and --raw cannot be used together\n")
        return 2

    directory = config_dir(env)
    command, rest = classify(list(args.prompt))
    try:
        return _dispatch(
            args,
            command,
            rest,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            env=env,
            directory=directory,
        )
    except Interrupted:
        return 130
    except UsageError as exc:
        stderr.write(f"orca: error: {exc}\n")
        return 2
    except OrcaError as exc:
        stdout.flush()
        stderr.write(f"orca: error: {exc}\n")
        return 1
    except KeyboardInterrupt:
        stdout.write("\n")
        return 130
    except BrokenPipeError:
        # Output was piped into something like `head` that exited early.
        if stdout is sys.stdout:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        return 0


if __name__ == "__main__":
    sys.exit(main())
