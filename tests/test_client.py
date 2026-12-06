import pytest

from orca.client import APIError, GrokClient, OrcaError

MESSAGES = [{"role": "user", "content": "hi"}]


def test_complete_returns_content_and_sends_auth(fake_api):
    fake_api.replies = ["4"]
    client = GrokClient("xai-test", base_url=fake_api.url)

    assert client.complete(MESSAGES, "grok-test", temperature=0.2) == "4"

    req = fake_api.requests[0]
    assert req["path"] == "/v1/chat/completions"
    assert req["headers"]["Authorization"] == "Bearer xai-test"
    assert req["body"] == {
        "model": "grok-test",
        "messages": MESSAGES,
        "stream": False,
        "temperature": 0.2,
    }


def test_stream_yields_only_content_chunks(fake_api):
    fake_api.replies = ["streamed answer"]
    client = GrokClient("xai-test", base_url=fake_api.url + "/")

    chunks = list(client.stream(MESSAGES, "grok-test", max_tokens=50))

    assert "".join(chunks) == "streamed answer"
    assert len(chunks) > 1
    assert fake_api.requests[0]["body"]["stream"] is True
    assert fake_api.requests[0]["body"]["max_tokens"] == 50


def test_stream_error_event_raises(fake_api):
    fake_api.stream_error = "server overloaded"
    client = GrokClient("xai-test", base_url=fake_api.url)

    with pytest.raises(APIError, match="server overloaded"):
        list(client.stream(MESSAGES, "grok-test"))


def test_http_error_includes_api_message_and_hint(fake_api):
    fake_api.error = (401, '{"error": {"message": "Incorrect API key provided"}}')
    client = GrokClient("bad", base_url=fake_api.url)

    with pytest.raises(APIError) as info:
        client.complete(MESSAGES, "grok-test")

    assert info.value.status == 401
    assert "Incorrect API key provided" in str(info.value)
    assert "XAI_API_KEY" in str(info.value)


def test_http_error_with_plain_text_body(fake_api):
    fake_api.error = (500, "internal failure")
    client = GrokClient("xai-test", base_url=fake_api.url)

    with pytest.raises(APIError, match=r"HTTP 500\): internal failure"):
        client.complete(MESSAGES, "grok-test")


def test_unreachable_server_is_reported():
    # Some platforms refuse the connection; others wait until the timeout.
    client = GrokClient("xai-test", base_url="http://127.0.0.1:9/v1", timeout=0.5)

    with pytest.raises(APIError, match="could not reach|timed out"):
        client.complete(MESSAGES, "grok-test")


def test_empty_api_key_rejected():
    with pytest.raises(OrcaError):
        GrokClient("")


def test_stream_records_the_latest_usage(fake_api):
    fake_api.replies = ["abcdefghi"]
    client = GrokClient("xai-test", base_url=fake_api.url)

    assert "".join(client.stream(MESSAGES, "grok-test")) == "abcdefghi"
    assert client.last_usage is not None
    assert client.last_usage.prompt_tokens == 11
    assert client.last_usage.completion_tokens == 7
    assert client.last_usage.total_tokens == 18


def test_retries_honor_backoff_and_retry_after(fake_api):
    fake_api.script = [
        {"status": 503, "body": "unavailable"},
        {
            "status": 429,
            "body": '{"error":{"message":"slow down"}}',
            "headers": {"Retry-After": "2"},
        },
        {"reply": "ok"},
    ]
    client = GrokClient("xai-test", base_url=fake_api.url, sleep=lambda _seconds: None)

    assert client.complete(MESSAGES, "grok-test") == "ok"
    assert client.slept == [0.5, 2.0]
    assert len(fake_api.requests) == 3


def test_client_error_is_not_retried(fake_api):
    fake_api.script = [{"status": 400, "body": '{"error":{"message":"bad request"}}'}]
    client = GrokClient("xai-test", base_url=fake_api.url, sleep=lambda _seconds: None)

    with pytest.raises(APIError, match="HTTP 400"):
        client.complete(MESSAGES, "grok-test")

    assert fake_api.requests and len(fake_api.requests) == 1
    assert client.slept == []


def test_timeout_retries_then_fails(monkeypatch):
    def urlopen(request, timeout=None):
        raise TimeoutError()

    monkeypatch.setattr("orca.client.urllib.request.urlopen", urlopen)
    client = GrokClient("xai-test", timeout=5, sleep=lambda _seconds: None)

    with pytest.raises(APIError, match="timed out") as info:
        client.complete(MESSAGES, "grok-4.7")

    assert "failed after 3 attempts" in str(info.value)
    assert client.slept == [0.5, 1.0]


def test_list_models(fake_api):
    client = GrokClient("xai-test", base_url=fake_api.url)
    ids, raw = client.list_models()
    assert ids == ["grok-4.7", "grok-4.5"]
    assert raw["object"] == "list"
    assert fake_api.requests[0]["path"].endswith("/models")
