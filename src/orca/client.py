"""Minimal client for the xAI chat completions API (OpenAI-compatible)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

from orca import __version__

DEFAULT_BASE_URL = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4.7"
DEFAULT_TIMEOUT = 600.0

Message = dict[str, str]


class OrcaError(Exception):
    """An error that should be reported to the user without a traceback."""


class APIError(OrcaError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class GrokClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        if not api_key:
            raise OrcaError("an API key is required")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def complete(self, messages: list[Message], model: str, **options: Any) -> str:
        """Send a non-streaming request and return the assistant's reply."""
        payload = self._payload(messages, model, stream=False, **options)
        with self._open(payload) as resp:
            body = resp.read().decode("utf-8")
        try:
            data = json.loads(body)
            return data["choices"][0]["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise APIError(f"unexpected response from API: {body[:200]}") from exc

    def stream(self, messages: list[Message], model: str, **options: Any) -> Iterator[str]:
        """Send a streaming request and yield content chunks as they arrive."""
        payload = self._payload(messages, model, stream=True, **options)
        with self._open(payload) as resp:
            for raw in resp:
                line = raw.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                data = line[len("data:") :].strip()
                if data == "[DONE]":
                    return
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                if "error" in event:
                    raise APIError(_error_message(event))
                for choice in event.get("choices") or []:
                    content = (choice.get("delta") or {}).get("content")
                    if content:
                        yield content

    def _payload(
        self,
        messages: list[Message],
        model: str,
        stream: bool,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"model": model, "messages": messages, "stream": stream}
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        return payload

    def _open(self, payload: dict[str, Any]):
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream" if payload["stream"] else "application/json",
                "User-Agent": f"orca/{__version__}",
            },
        )
        try:
            return urllib.request.urlopen(request, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise APIError(_http_error_message(exc.code, body), status=exc.code) from None
        except urllib.error.URLError as exc:
            raise APIError(f"could not reach {self.base_url}: {exc.reason}") from None
        except TimeoutError:
            raise APIError(f"request timed out after {self.timeout:g}s") from None


def _error_message(data: Any) -> str:
    if isinstance(data, dict):
        err = data.get("error", data)
        if isinstance(err, dict):
            return str(err.get("message") or err)
        if err:
            return str(err)
    return str(data)


def _http_error_message(status: int, body: str) -> str:
    try:
        detail = _error_message(json.loads(body))
    except ValueError:
        detail = body.strip() or "no details"
    message = f"API request failed (HTTP {status}): {detail}"
    if status in (401, 403):
        message += "\nCheck that XAI_API_KEY is set to a valid key (https://console.x.ai)."
    elif status == 404:
        message += "\nCheck the model name (--model / ORCA_MODEL) and base URL."
    elif status == 429:
        message += "\nRate limited or out of credits; wait a moment and retry."
    return message
