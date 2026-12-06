from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

DEFAULT_USAGE = {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}


class FakeXAI:
    """A local HTTP server that imitates the xAI chat completions endpoint."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.replies: list[str] = []
        self.script: list[dict[str, Any]] = []
        self.error: tuple[int, str] | None = None
        self.stream_error: str | None = None
        self.models = ["grok-4.7", "grok-4.5"]
        self.models_error: tuple[int, str] | None = None
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                server.requests.append(
                    {
                        "method": "GET",
                        "path": self.path,
                        "headers": dict(self.headers),
                        "body": None,
                    }
                )
                if self.path.rstrip("/").endswith("/models"):
                    if server.models_error:
                        status, payload = server.models_error
                        self._send(status, "application/json", payload.encode())
                        return
                    data = {
                        "object": "list",
                        "data": [{"id": model_id, "object": "model"} for model_id in server.models],
                    }
                    self._send(200, "application/json", json.dumps(data).encode())
                    return
                self._send(404, "application/json", b'{"error":{"message":"not found"}}')

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length)
                body = json.loads(raw) if raw else {}
                server.requests.append(
                    {
                        "method": "POST",
                        "path": self.path,
                        "headers": dict(self.headers),
                        "body": body,
                    }
                )
                item = server.script.pop(0) if server.script else None
                if item is not None and int(item.get("status", 200)) >= 400:
                    payload = item.get("body", "error")
                    if not isinstance(payload, str):
                        payload = json.dumps(payload)
                    self._send(
                        int(item["status"]),
                        "application/json",
                        payload.encode(),
                        item.get("headers"),
                    )
                    return
                if item is None and server.error:
                    status, payload = server.error
                    self._send(status, "application/json", payload.encode())
                    return
                if item is not None and "reply" in item:
                    reply = item["reply"]
                elif server.replies:
                    reply = server.replies.pop(0)
                else:
                    reply = "Hello from Grok!"
                if item is not None and "usage" in item:
                    usage = item["usage"]
                else:
                    usage = dict(DEFAULT_USAGE)
                if body.get("stream"):
                    self._send(200, "text/event-stream", server._sse(reply, usage))
                    return
                data: dict[str, Any] = {
                    "id": "test",
                    "object": "chat.completion",
                    "model": body.get("model"),
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": reply},
                            "finish_reason": "stop",
                        }
                    ],
                }
                if usage is not None:
                    data["usage"] = usage
                self._send(200, "application/json", json.dumps(data).encode())

            def _send(
                self,
                status: int,
                content_type: str,
                payload: bytes,
                extra_headers: dict[str, str] | None = None,
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                for key, value in (extra_headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(payload)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def _sse(self, reply: str, usage: dict[str, Any] | None) -> bytes:
        events: list[dict[str, Any]] = [{"choices": [{"index": 0, "delta": {"role": "assistant"}}]}]
        events.append({"choices": [{"index": 0, "delta": {"reasoning_content": "thinking"}}]})
        for i in range(0, len(reply), 4):
            events.append({"choices": [{"index": 0, "delta": {"content": reply[i : i + 4]}}]})
        if usage is not None:
            events.append({"choices": [], "usage": usage})
        lines = [f"data: {json.dumps(event)}\n\n" for event in events]
        lines.insert(1, ": keep-alive comment\n\n")
        if self.stream_error:
            lines.append(f"data: {json.dumps({'error': {'message': self.stream_error}})}\n\n")
        lines.append("data: [DONE]\n\n")
        return "".join(lines).encode()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def fake_api():
    server = FakeXAI()
    yield server
    server.close()


@pytest.fixture(autouse=True)
def no_retry_sleep(monkeypatch):
    monkeypatch.setattr("orca.client.time.sleep", lambda *_args, **_kwargs: None)
