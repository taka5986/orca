"""Command-line interface for orca."""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
from collections.abc import Mapping
from typing import TextIO

from orca import __version__
from orca.client import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    DEFAULT_TIMEOUT,
    GrokClient,
    Message,
    OrcaError,
)

CHAT_HELP = """\
Commands:
  /help            show this help
  /reset           forget the conversation so far (keeps --system)
  /model [NAME]    show or switch the model
  /exit, /quit     leave chat (Ctrl-D works too)
"""

EPILOG = f"""\
examples:
  orca "What is the capital of Australia?"
  git diff | orca "Write a commit message for this diff"
  orca chat --system "You are a terse Linux expert."

environment:
  XAI_API_KEY      your xAI API key (required, https://console.x.ai)
  ORCA_MODEL       default model (default: {DEFAULT_MODEL})
  ORCA_BASE_URL    API base URL (default: {DEFAULT_BASE_URL})
"""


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
        usage="orca [options] QUESTION...\n       orca chat [options] [FIRST MESSAGE...]",
        description="Ask Grok (xAI API) questions from your terminal. "
        "Piped stdin is appended to the question as context.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("prompt", nargs="*", metavar="QUESTION", help=argparse.SUPPRESS)
    parser.add_argument(
        "-m",
        "--model",
        default=env.get("ORCA_MODEL") or DEFAULT_MODEL,
        help="model to use (default: $ORCA_MODEL or %(default)s)",
    )
    parser.add_argument("-s", "--system", help="system prompt to steer the model")
    parser.add_argument(
        "-t",
        "--temperature",
        type=_temperature,
        help="sampling temperature between 0 and 2 (default: API default)",
    )
    parser.add_argument(
        "--max-tokens", type=_positive_int, help="maximum number of tokens to generate"
    )
    parser.add_argument(
        "--no-stream",
        dest="stream",
        action="store_false",
        help="wait for the full answer instead of streaming it",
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


class App:
    def __init__(
        self,
        args: argparse.Namespace,
        client: GrokClient,
        stdin: TextIO,
        stdout: TextIO,
        stderr: TextIO,
    ) -> None:
        self.args = args
        self.client = client
        self.stdin = stdin
        self.stdout = stdout
        self.stderr = stderr

    def respond(self, messages: list[Message]) -> str:
        """Send messages to the API, print the reply, and return it."""
        options = {"temperature": self.args.temperature, "max_tokens": self.args.max_tokens}
        if self.args.stream:
            parts: list[str] = []
            for chunk in self.client.stream(messages, self.args.model, **options):
                parts.append(chunk)
                self.stdout.write(chunk)
                self.stdout.flush()
            reply = "".join(parts)
        else:
            reply = self.client.complete(messages, self.args.model, **options)
            self.stdout.write(reply)
        if not reply.endswith("\n"):
            self.stdout.write("\n")
        self.stdout.flush()
        return reply

    def base_messages(self) -> list[Message]:
        return [{"role": "system", "content": self.args.system}] if self.args.system else []

    def ask(self, question: str) -> int:
        piped = "" if self.stdin.isatty() else self.stdin.read()
        content = "\n\n".join(part for part in (question.strip(), piped.strip()) if part)
        if not content:
            raise OrcaError('no question given. Try: orca "your question" (or see orca --help)')
        self.respond([*self.base_messages(), {"role": "user", "content": content}])
        return 0

    def chat(self, first_message: str) -> int:
        interactive = self.stdin.isatty()
        if interactive:
            with contextlib.suppress(ImportError):
                import readline  # noqa: F401  (enables line editing and history for input())
            self.stderr.write(
                f"orca chat with {self.args.model}. Type /help for commands, Ctrl-D to exit.\n"
            )
        history = self.base_messages()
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
                if self._command(line, history):
                    return 0
                continue

            history.append({"role": "user", "content": line})
            try:
                if interactive:
                    self.stdout.write("grok> ")
                    self.stdout.flush()
                reply = self.respond(history)
            except KeyboardInterrupt:
                history.pop()
                self.stdout.write("\n")
                self.stderr.write("[interrupted; that turn was discarded]\n")
                continue
            except OrcaError as exc:
                history.pop()
                self.stdout.write("\n")
                self.stderr.write(f"orca: error: {exc}\n")
                continue
            history.append({"role": "assistant", "content": reply})
            if interactive:
                self.stdout.write("\n")

    def _read_line(self, interactive: bool) -> str | None:
        if interactive:
            try:
                return input("you> ")
            except EOFError:
                return None
        line = self.stdin.readline()
        return line if line else None

    def _command(self, line: str, history: list[Message]) -> bool:
        """Handle a /command. Returns True when chat should end."""
        name, _, arg = line.partition(" ")
        arg = arg.strip()
        if name in ("/exit", "/quit"):
            return True
        if name == "/help":
            self.stderr.write(CHAT_HELP)
        elif name in ("/reset", "/clear"):
            history[:] = self.base_messages()
            self.stderr.write("[conversation cleared]\n")
        elif name == "/model":
            if arg:
                self.args.model = arg
            self.stderr.write(f"[model: {self.args.model}]\n")
        else:
            self.stderr.write(f"unknown command {name!r}; type /help\n")
        return False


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

    api_key = (env.get("XAI_API_KEY") or "").strip()
    if not api_key:
        stderr.write(
            "orca: error: XAI_API_KEY is not set.\n"
            "Create a key at https://console.x.ai and export it, e.g.:\n"
            '  export XAI_API_KEY="xai-..."\n'
        )
        return 2

    try:
        client = GrokClient(api_key, base_url=args.base_url, timeout=args.timeout)
        app = App(args, client, stdin, stdout, stderr)
        if args.prompt and args.prompt[0] == "chat":
            return app.chat(" ".join(args.prompt[1:]))
        return app.ask(" ".join(args.prompt))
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
