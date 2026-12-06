"""Client for the xAI chat completions API (OpenAI-compatible)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from orca import __version__
from orca.errors import APIError, OrcaError, UsageError

DEFAULT_BASE_URL = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4.7"
DEFAULT_TIMEOUT = 600.0
MAX_ATTEMPTS = 3

Message = dict[str, Any]
RetryHook = Callable[[int, int, float, str], None]

# Re-exported so existing imports from orca.client keep working.
__all__ = [
    "APIError",
    "DEFAULT_BASE_URL",
    "DEFAULT_MODEL",
    "DEFAULT_TIMEOUT",
    "GrokClient",
    "Message",
    "OrcaError",
    "Usage",
    "UsageError",
]


@dataclass
class Usage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cached_tokens: int = 0

    @classmethod
    def from_api(cls, data: Any) -> Usage | None:
        if not isinstance(data, dict):
            return None
        if "prompt_tokens" not in data and "input_tokens" not in data:
            return None
        try:
            prompt = int(_first(data, "prompt_tokens", "input_tokens"))
            completion = int(_first(data, "completion_tokens", "output_tokens"))
            total = int(data.get("total_tokens") or prompt + completion)
        except (TypeError, ValueError):
            return None
        details = data.get("prompt_tokens_details") or data.get("input_tokens_details") or {}
        cached = 0
        if isinstance(details, dict) and details.get("cached_tokens") is not None:
            try:
                cached = int(details["cached_tokens"])
            except (TypeError, ValueError):
                cached = 0
        return cls(prompt, completion, total, cached)


def _first(data: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if data.get(key) is not None:
            return data[key]
    return 0


class GrokClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        *,
        sleep: Callable[[float], None] | None = None,
        on_retry: RetryHook | None = None,
        max_attempts: int = MAX_ATTEMPTS,
    ) -> None:
        if not api_key:
            raise OrcaError("an API key is required")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._sleep = sleep
        self.on_retry = on_retry
        self.max_attempts = max(1, max_attempts)
        self.last_usage: Usage | None = None
        self.last_raw: dict[str, Any] | None = None
        self.slept: list[float] = []

    def complete(self, messages: list[Message], model: str, **options: Any) -> str:
        """Send a non-streaming request and return the assistant's reply."""
        payload = self._payload(messages, model, stream=False, **options)
        with self._send(payload) as resp:
            body = resp.read().decode("utf-8")
        try:
            data = json.loads(body)
            self.last_raw = data
            self.last_usage = Usage.from_api(data.get("usage"))
            content = data["choices"][0]["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise APIError(f"unexpected response from API: {body[:200]}") from exc
        if not isinstance(content, str):
            raise APIError("unexpected response from API: message content is not text")
        return content

    def stream(self, messages: list[Message], model: str, **options: Any) -> Iterator[str]:
        """Yield content chunks. The last usage object seen is kept on last_usage."""
        self.last_usage = None
        self.last_raw = None
        payload = self._payload(messages, model, stream=True, **options)
        with self._send(payload) as resp:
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
                if not isinstance(event, dict):
                    continue
                if event.get("error"):
                    raise APIError(_error_message(event))
                usage = Usage.from_api(event.get("usage"))
                if usage is not None:
                    self.last_usage = usage
                for choice in event.get("choices") or []:
                    content = (choice.get("delta") or {}).get("content")
                    if content:
                        yield content

    def list_models(self) -> tuple[list[str], dict[str, Any]]:
        with self._open("GET", "/models") as resp:
            body = resp.read().decode("utf-8")
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise APIError(f"unexpected response from API: {body[:200]}") from exc
        if not isinstance(data, dict):
            raise APIError(f"unexpected response from API: {body[:200]}")
        self.last_raw = data
        ids: list[str] = []
        for item in data.get("data") or []:
            if isinstance(item, dict) and item.get("id"):
                ids.append(str(item["id"]))
            elif isinstance(item, str):
                ids.append(item)
        return ids, data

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

    def _send(self, payload: dict[str, Any]):
        return self._open("POST", "/chat/completions", payload)

    def _open(self, method: str, path: str, payload: dict[str, Any] | None = None):
        last: OrcaError | None = None
        for attempt in range(self.max_attempts):
            request = self._build_request(method, path, payload)
            try:
                return urllib.request.urlopen(request, timeout=self.timeout)
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")
                err = APIError(_http_error_message(exc.code, body), status=exc.code)
                if not _retryable_status(exc.code) or attempt + 1 >= self.max_attempts:
                    raise _with_attempts(err, attempt) from None
                delay = _retry_delay(attempt, exc.headers)
                self._pause(attempt, delay, f"HTTP {exc.code}")
                last = err
            except urllib.error.URLError as exc:
                if isinstance(exc.reason, TimeoutError):
                    err = APIError(f"request timed out after {self.timeout:g}s")
                    reason = "timed out"
                else:
                    err = APIError(f"could not reach {self.base_url}: {exc.reason}")
                    reason = "connection failed"
                if attempt + 1 >= self.max_attempts:
                    raise _with_attempts(err, attempt) from None
                delay = _retry_delay(attempt, None)
                self._pause(attempt, delay, reason)
                last = err
            except TimeoutError:
                err = APIError(f"request timed out after {self.timeout:g}s")
                if attempt + 1 >= self.max_attempts:
                    raise _with_attempts(err, attempt) from None
                delay = _retry_delay(attempt, None)
                self._pause(attempt, delay, "timed out")
                last = err
        raise last or APIError("request failed")

    def _pause(self, attempt: int, delay: float, reason: str) -> None:
        self.slept.append(delay)
        if self.on_retry is not None:
            self.on_retry(attempt + 1, self.max_attempts - 1, delay, reason)
        if self._sleep is not None:
            self._sleep(delay)
        else:
            time.sleep(delay)

    def _build_request(
        self, method: str, path: str, payload: dict[str, Any] | None
    ) -> urllib.request.Request:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        accept = "application/json"
        if payload is not None and payload.get("stream"):
            accept = "text/event-stream"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": accept,
            "User-Agent": f"orca/{__version__}",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        return urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            method=method,
            headers=headers,
        )


def _retryable_status(status: int) -> bool:
    return status == 429 or status >= 500


def _retry_delay(attempt: int, headers: Any) -> float:
    if headers is not None:
        raw = headers.get("Retry-After")
        if raw:
            try:
                return min(max(float(raw), 0.0), 30.0)
            except (TypeError, ValueError):
                pass
    return min(0.5 * (2**attempt), 30.0)


def _with_attempts(err: APIError, attempt: int) -> APIError:
    if attempt <= 0:
        return err
    return APIError(f"{err} (failed after {attempt + 1} attempts)", status=err.status)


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
        message += "\nRate limited or out of credits; orca already retried."
    return message
