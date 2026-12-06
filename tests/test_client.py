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
    client = GrokClient("xai-test", base_url="http://127.0.0.1:9/v1", timeout=2)

    with pytest.raises(APIError, match="could not reach"):
        client.complete(MESSAGES, "grok-test")


def test_empty_api_key_rejected():
    with pytest.raises(OrcaError):
        GrokClient("")
