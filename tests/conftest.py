from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest


class FakeXAI:
    """A local HTTP server that imitates the xAI chat completions endpoint."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.replies: list[str] = []
        self.error: tuple[int, str] | None = None
        self.stream_error: str | None = None
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length))
                server.requests.append(
                    {"path": self.path, "headers": dict(self.headers), "body": body}
                )
                if server.error:
                    status, payload = server.error
                    self._send(status, "application/json", payload.encode())
                    return
                reply = server.replies.pop(0) if server.replies else "Hello from Grok!"
                if body.get("stream"):
                    self._send(200, "text/event-stream", server._sse(reply))
                else:
                    data = {
                        "id": "test",
                        "object": "chat.completion",
                        "model": body["model"],
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": reply},
                                "finish_reason": "stop",
                            }
                        ],
                    }
                    self._send(200, "application/json", json.dumps(data).encode())

            def _send(self, status: int, content_type: str, payload: bytes) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def _sse(self, reply: str) -> bytes:
        events = [{"choices": [{"index": 0, "delta": {"role": "assistant"}}]}]
        events.append({"choices": [{"index": 0, "delta": {"reasoning_content": "thinking"}}]})
        for i in range(0, len(reply), 4):
            events.append({"choices": [{"index": 0, "delta": {"content": reply[i : i + 4]}}]})
        lines = [f"data: {json.dumps(e)}\n\n" for e in events]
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
