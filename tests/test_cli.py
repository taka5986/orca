import io

import pytest

from orca.cli import main
from orca.client import DEFAULT_MODEL


class TTY(io.StringIO):
    def isatty(self):
        return True


def run(argv, fake_api=None, stdin=None, env=None):
    stdout, stderr = io.StringIO(), io.StringIO()
    environ = {"XAI_API_KEY": "xai-test"}
    if fake_api is not None:
        environ["ORCA_BASE_URL"] = fake_api.url
    environ.update(env or {})
    code = main(
        argv,
        stdin=stdin if stdin is not None else TTY(""),
        stdout=stdout,
        stderr=stderr,
        env=environ,
    )
    return code, stdout.getvalue(), stderr.getvalue()


def test_one_shot_streams_answer(fake_api):
    fake_api.replies = ["Canberra is the capital."]

    code, out, err = run(["What", "is", "the", "capital?"], fake_api)

    assert code == 0
    assert out == "Canberra is the capital.\n"
    body = fake_api.requests[0]["body"]
    assert body["stream"] is True
    assert body["model"] == DEFAULT_MODEL
    assert body["messages"] == [{"role": "user", "content": "What is the capital?"}]
    assert "temperature" not in body


def test_no_stream_system_model_temperature(fake_api):
    fake_api.replies = ["ok"]

    code, out, _ = run(
        ["--no-stream", "-s", "Be brief.", "--model", "grok-x", "-t", "0.5", "hello"],
        fake_api,
    )

    assert code == 0
    assert out == "ok\n"
    body = fake_api.requests[0]["body"]
    assert body["stream"] is False
    assert body["model"] == "grok-x"
    assert body["temperature"] == 0.5
    assert body["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "hello"},
    ]


def test_model_from_environment(fake_api):
    run(["hi"], fake_api, env={"ORCA_MODEL": "grok-env"})
    assert fake_api.requests[0]["body"]["model"] == "grok-env"


def test_options_after_question_are_parsed(fake_api):
    run(["summarize", "this", "--no-stream", "-m", "grok-y"], fake_api)
    body = fake_api.requests[0]["body"]
    assert body["model"] == "grok-y"
    assert body["stream"] is False
    assert body["messages"][-1]["content"] == "summarize this"


def test_piped_stdin_is_appended_to_question(fake_api):
    code, _, _ = run(["summarize"], fake_api, stdin=io.StringIO("line one\nline two\n"))

    assert code == 0
    content = fake_api.requests[0]["body"]["messages"][0]["content"]
    assert content == "summarize\n\nline one\nline two"


def test_piped_stdin_alone_is_the_question(fake_api):
    run([], fake_api, stdin=io.StringIO("why is the sky blue?"))
    assert fake_api.requests[0]["body"]["messages"][0]["content"] == "why is the sky blue?"


def test_no_question_is_an_error(fake_api):
    code, _, err = run([], fake_api)
    assert code == 1
    assert "no question given" in err
    assert fake_api.requests == []


def test_missing_api_key_is_a_clear_error():
    stderr = io.StringIO()
    code = main(["hi"], stdin=TTY(""), stdout=io.StringIO(), stderr=stderr, env={})
    assert code == 2
    assert "XAI_API_KEY is not set" in stderr.getvalue()


def test_api_error_is_reported_without_traceback(fake_api):
    fake_api.error = (401, '{"error": "Incorrect API key provided"}')

    code, out, err = run(["hi"], fake_api)

    assert code == 1
    assert out == ""
    assert err.startswith("orca: error: API request failed (HTTP 401)")


@pytest.mark.parametrize("value", ["3", "-1", "warm"])
def test_invalid_temperature_rejected(value, capsys):
    with pytest.raises(SystemExit) as info:
        run(["-t", value, "hi"])
    assert info.value.code == 2
    assert "temperature" in capsys.readouterr().err


def test_chat_keeps_history(fake_api):
    fake_api.replies = ["Nice to meet you, Ann.", "Your name is Ann."]
    stdin = io.StringIO("My name is Ann.\n\nWhat is my name?\n")

    code, out, _ = run(["chat", "--system", "Be friendly."], fake_api, stdin=stdin)

    assert code == 0
    assert out == "Nice to meet you, Ann.\nYour name is Ann.\n"
    assert len(fake_api.requests) == 2
    assert fake_api.requests[1]["body"]["messages"] == [
        {"role": "system", "content": "Be friendly."},
        {"role": "user", "content": "My name is Ann."},
        {"role": "assistant", "content": "Nice to meet you, Ann."},
        {"role": "user", "content": "What is my name?"},
    ]


def test_chat_first_message_from_arguments(fake_api):
    run(["chat", "hello", "there"], fake_api, stdin=io.StringIO(""))
    assert fake_api.requests[0]["body"]["messages"] == [{"role": "user", "content": "hello there"}]


def test_chat_commands(fake_api):
    stdin = io.StringIO("first\n/reset\n/model grok-other\n/bogus\n/help\nsecond\n/exit\nnever\n")

    code, _, err = run(["chat", "--no-stream"], fake_api, stdin=stdin)

    assert code == 0
    assert "[conversation cleared]" in err
    assert "[model: grok-other]" in err
    assert "unknown command '/bogus'" in err
    assert "/reset" in err
    assert len(fake_api.requests) == 2
    second = fake_api.requests[1]["body"]
    assert second["model"] == "grok-other"
    assert second["messages"] == [{"role": "user", "content": "second"}]


def test_chat_recovers_from_api_error(fake_api):
    fake_api.error = (500, "boom")

    code, _, err = run(["chat"], fake_api, stdin=io.StringIO("hi\n"))

    assert code == 0
    assert "HTTP 500" in err


def test_question_starting_with_chat_word_is_not_chat_mode(fake_api):
    run(["chat is fun?"], fake_api)
    assert fake_api.requests[0]["body"]["messages"][0]["content"] == "chat is fun?"


def test_version(capsys):
    with pytest.raises(SystemExit) as info:
        main(["--version"], env={})
    assert info.value.code == 0
    assert "orca" in capsys.readouterr().out
