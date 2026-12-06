import io
import json
import sys
import tempfile

import pytest

from orca.cli import main
from orca.client import DEFAULT_MODEL, GrokClient


class TTY(io.StringIO):
    def isatty(self):
        return True


def run(argv, fake_api=None, stdin=None, env=None, tty_out=False, config_dir=None):
    stdout = TTY() if tty_out else io.StringIO()
    stderr = io.StringIO()
    if config_dir is None:
        config_dir = tempfile.mkdtemp(prefix="orca-test-")
    environ = {"XAI_API_KEY": "xai-test", "ORCA_CONFIG_DIR": str(config_dir)}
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

    code, out, err = run(["What", "is", "the", "capital?"], fake_api, tty_out=True)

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


def test_missing_api_key_is_a_clear_error(tmp_path):
    stderr = io.StringIO()
    code = main(
        ["hi"],
        stdin=TTY(""),
        stdout=io.StringIO(),
        stderr=stderr,
        env={"ORCA_CONFIG_DIR": str(tmp_path)},
    )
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


def test_tty_streams_and_pipe_does_not(fake_api):
    run(["hi"], fake_api, tty_out=True)
    run(["hi"], fake_api)
    run(["--stream", "hi"], fake_api)
    run(["--no-stream", "hi"], fake_api, tty_out=True)
    assert [item["body"]["stream"] for item in fake_api.requests] == [True, False, True, False]


def test_stream_and_no_stream_conflict(fake_api):
    code, _, err = run(["--stream", "--no-stream", "hi"], fake_api)
    assert code == 2
    assert "--stream and --no-stream" in err
    assert fake_api.requests == []


def test_json_is_the_raw_response(fake_api):
    code, out, err = run(["--json", "hi"], fake_api, tty_out=True)
    assert code == 0
    assert err == ""
    payload = json.loads(out)
    assert payload["choices"][0]["message"]["content"] == "Hello from Grok!"
    assert fake_api.requests[0]["body"]["stream"] is False


def test_raw_has_no_added_newline(fake_api):
    fake_api.replies = ["ok"]
    code, out, _ = run(["--raw", "--no-stream", "hi"], fake_api)
    assert code == 0
    assert out == "ok"


def test_usage_estimate_on_stderr(fake_api):
    code, out, err = run(["--usage", "--no-stream", "hi"], fake_api)
    assert code == 0
    assert out == "Hello from Grok!\n"
    assert "11 prompt + 7 completion = 18 tokens" in err
    assert "est. $0.000064" in err


def test_usage_from_stream(fake_api):
    code, _, err = run(["--usage", "--stream", "hi"], fake_api)
    assert code == 0
    assert "est. $0.000064" in err
    assert fake_api.requests[0]["body"]["stream"] is True


def test_files_are_attached(fake_api, tmp_path):
    notes = tmp_path / "notes.md"
    notes.write_text("alpha\nbeta\n", encoding="utf-8")
    code, _, _ = run(["--no-stream", "-f", str(notes), "summarize"], fake_api, config_dir=tmp_path)
    assert code == 0
    content = fake_api.requests[0]["body"]["messages"][0]["content"]
    assert content.startswith("summarize\n\n")
    assert f"<file {notes}>\nalpha\nbeta\n</file>" in content


def test_missing_file_is_an_error(fake_api, tmp_path):
    code, _, err = run(["-f", str(tmp_path / "nope.txt"), "hi"], fake_api)
    assert code == 1
    assert "file not found" in err
    assert fake_api.requests == []


def test_image_is_sent_as_data_url(fake_api, tmp_path):
    image = tmp_path / "diagram.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    code, _, _ = run(["--no-stream", "-i", str(image), "what is this?"], fake_api)
    assert code == 0
    content = fake_api.requests[0]["body"]["messages"][0]["content"]
    assert content[0]["type"] == "image_url"
    assert content[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert content[1] == {"type": "text", "text": "what is this?"}


def test_unsupported_image_type(fake_api, tmp_path):
    image = tmp_path / "pic.gif"
    image.write_bytes(b"GIF89a")
    code, _, err = run(["-i", str(image), "hi"], fake_api)
    assert code == 1
    assert "not a supported image" in err


def test_config_model_temperature_and_preset(fake_api, tmp_path):
    (tmp_path / "config.toml").write_text(
        'model = "grok-config"\ntemperature = 0.3\n\n[presets]\nreview = "Be a reviewer."\n',
        encoding="utf-8",
    )
    code, _, _ = run(["--preset", "review", "--no-stream", "look"], fake_api, config_dir=tmp_path)
    assert code == 0
    body = fake_api.requests[0]["body"]
    assert body["model"] == "grok-config"
    assert body["temperature"] == 0.3
    assert body["messages"][0] == {"role": "system", "content": "Be a reviewer."}


def test_flag_and_env_override_config(fake_api, tmp_path):
    (tmp_path / "config.toml").write_text('model = "grok-config"\n', encoding="utf-8")
    run(["hi"], fake_api, env={"ORCA_MODEL": "grok-env"}, config_dir=tmp_path)
    run(["--model", "grok-flag", "hi"], fake_api, config_dir=tmp_path)
    assert fake_api.requests[0]["body"]["model"] == "grok-env"
    assert fake_api.requests[1]["body"]["model"] == "grok-flag"


def test_unknown_preset(fake_api, tmp_path):
    code, _, err = run(["--preset", "missing", "hi"], fake_api, config_dir=tmp_path)
    assert code == 2
    assert "unknown preset 'missing'" in err
    assert fake_api.requests == []


def test_api_key_from_config_file(fake_api, tmp_path):
    (tmp_path / "config.toml").write_text('api_key = "xai-from-file"\n', encoding="utf-8")
    code, _, err = run(
        ["--no-stream", "hi"],
        fake_api,
        env={"XAI_API_KEY": "", "ORCA_CONFIG_DIR": str(tmp_path)},
        config_dir=tmp_path,
    )
    assert code == 0, err
    assert fake_api.requests[0]["headers"]["Authorization"] == "Bearer xai-from-file"


def test_config_path_and_show_redact_the_key(tmp_path):
    secret = "xai-super-secret-value"
    (tmp_path / "config.toml").write_text(
        f'model = "grok-4.7"\napi_key = "{secret}"\n\n[presets]\nterse = "Be brief."\n',
        encoding="utf-8",
    )
    code, out, _ = run(["config", "path"], env={"XAI_API_KEY": ""}, config_dir=tmp_path)
    assert code == 0
    assert out.strip() == str(tmp_path / "config.toml")
    code, shown, _ = run(["config", "show"], env={"XAI_API_KEY": ""}, config_dir=tmp_path)
    assert code == 0
    assert secret not in shown
    assert "set in config file" in shown
    assert "terse" in shown
    code, payload, _ = run(
        ["config", "show", "--json"], env={"XAI_API_KEY": ""}, config_dir=tmp_path
    )
    assert code == 0
    assert secret not in payload
    assert json.loads(payload)["api_key"] == "config"


def test_models_command(fake_api):
    code, out, _ = run(["models"], fake_api)
    assert code == 0
    assert out == "grok-4.7\ngrok-4.5\n"
    assert fake_api.requests[0]["method"] == "GET"
    assert fake_api.requests[0]["path"].endswith("/models")
    assert fake_api.requests[0]["headers"]["Authorization"] == "Bearer xai-test"


def test_question_that_mentions_models_is_not_the_command(fake_api):
    run(["models", "are", "confusing"], fake_api)
    assert fake_api.requests[0]["method"] == "POST"
    assert fake_api.requests[0]["body"]["messages"][0]["content"] == "models are confusing"


def test_sessions_round_trip(fake_api, tmp_path):
    code, _, err = run(
        ["chat", "--no-stream"],
        fake_api,
        stdin=io.StringIO("Remember the word kelp.\n/save\n/exit\n"),
        config_dir=tmp_path,
    )
    assert code == 0
    assert "[saved " in err
    code, listed, _ = run(["sessions", "list"], config_dir=tmp_path)
    assert code == 0
    session_id = listed.split()[0]
    assert "kelp" in listed

    code, shown, _ = run(["sessions", "show", session_id], config_dir=tmp_path)
    assert code == 0
    assert "Remember the word kelp." in shown

    fake_api.replies = ["You said kelp."]
    code, out, err = run(
        ["chat", "--resume", "last", "--no-stream"],
        fake_api,
        stdin=io.StringIO("What word?\n/exit\n"),
        config_dir=tmp_path,
    )
    assert code == 0
    assert f"[resumed {session_id}]" in err
    assert out == "You said kelp.\n"
    sent = fake_api.requests[-1]["body"]["messages"]
    assert sent[0]["content"] == "Remember the word kelp."
    assert sent[-1]["content"] == "What word?"

    code, removed, _ = run(["sessions", "rm", "last"], config_dir=tmp_path)
    assert code == 0
    assert removed == f"removed {session_id}\n"
    code, empty, _ = run(["sessions", "list"], config_dir=tmp_path)
    assert empty == "no saved sessions\n"


def test_chat_slash_system_and_new(fake_api):
    stdin = io.StringIO("/system Be brief.\n/system\nfirst\n/new\nsecond\n/exit\n")
    code, _, err = run(["chat", "--no-stream"], fake_api, stdin=stdin)
    assert code == 0
    assert "[system prompt set]" in err
    assert "[system: Be brief.]" in err
    assert "[conversation cleared]" in err
    assert fake_api.requests[0]["body"]["messages"][0] == {
        "role": "system",
        "content": "Be brief.",
    }
    assert fake_api.requests[1]["body"]["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "second"},
    ]


def test_chat_keeps_partial_answer_on_interrupt(monkeypatch, fake_api):
    original = GrokClient.stream
    calls = {"n": 0}

    def stream(self, messages, model, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            yield "Partial"
            raise KeyboardInterrupt
        yield from original(self, messages, model, **kwargs)

    monkeypatch.setattr(GrokClient, "stream", stream)
    fake_api.replies = ["done"]
    code, out, err = run(
        ["chat", "--stream"],
        fake_api,
        stdin=io.StringIO("hello\nagain\n"),
    )
    assert code == 0
    assert "Partial" in out
    assert "partial answer kept" in err
    sent = fake_api.requests[-1]["body"]["messages"]
    assert {"role": "assistant", "content": "Partial"} in sent
    assert sent[-1] == {"role": "user", "content": "again"}


def test_one_shot_interrupt_exits_130_and_keeps_text(monkeypatch, fake_api):
    def stream(self, messages, model, **kwargs):
        yield "Part"
        raise KeyboardInterrupt

    monkeypatch.setattr(GrokClient, "stream", stream)
    code, out, err = run(["--stream", "hi"], fake_api)
    assert code == 130
    assert out == "Part\n"
    assert "Traceback" not in err


def test_resume_unknown_session(tmp_path):
    code, _, err = run(["chat", "--resume", "missing"], config_dir=tmp_path)
    assert code == 2
    assert "no session named missing" in err


def test_session_id_path_traversal(tmp_path):
    code, _, err = run(["sessions", "rm", "../secret"], config_dir=tmp_path)
    assert code == 2
    assert "invalid session id" in err


def test_completion_script():
    code, out, _ = run(["completion", "bash"])
    assert code == 0
    assert "complete -o default -F _orca_complete orca" in out
    assert "--resume" in out
    assert "sessions" in out
    code, out, _ = run(["completion", "zsh"])
    assert code == 0
    assert "compdef _orca orca" in out
    code, _, err = run(["completion"])
    assert code == 2
    assert "bash|zsh" in err


def test_sessions_work_without_an_api_key(tmp_path):
    code, out, err = run(
        ["sessions", "list"],
        env={"XAI_API_KEY": "", "ORCA_CONFIG_DIR": str(tmp_path)},
        config_dir=tmp_path,
    )
    assert code == 0, err
    assert out == "no saved sessions\n"


def test_retry_then_success_is_visible(fake_api):
    fake_api.script = [
        {
            "status": 429,
            "body": '{"error":{"message":"slow down"}}',
            "headers": {"Retry-After": "0"},
        },
        {"reply": "recovered"},
    ]
    code, out, err = run(["--no-stream", "hi"], fake_api)
    assert code == 0
    assert out == "recovered\n"
    assert "retry 1/2" in err
    assert len(fake_api.requests) == 2


def test_chat_file_is_attached_only_to_the_first_turn(fake_api, tmp_path):
    notes = tmp_path / "n.txt"
    notes.write_text("BODY", encoding="utf-8")
    fake_api.replies = ["one", "two"]
    code, _, _ = run(
        ["chat", "--no-stream", "-f", str(notes)],
        fake_api,
        stdin=io.StringIO("first\nsecond\n"),
        config_dir=tmp_path,
    )
    assert code == 0
    first = fake_api.requests[0]["body"]["messages"][0]["content"]
    assert "first" in first
    assert "BODY" in first
    assert fake_api.requests[1]["body"]["messages"][-1]["content"] == "second"


def test_bad_config_is_a_usage_error(fake_api, tmp_path):
    (tmp_path / "config.toml").write_text("model = [\n", encoding="utf-8")
    code, _, err = run(["hi"], fake_api, config_dir=tmp_path)
    assert code == 2
    assert "config.toml" in err
    assert fake_api.requests == []


def test_json_and_raw_conflict():
    code, _, err = run(["--json", "--raw", "hi"])
    assert code == 2
    assert "--json and --raw" in err


def test_resume_flag_requires_chat():
    code, _, err = run(["--resume", "last", "hi"])
    assert code == 2
    assert "--resume" in err


def test_readline_history_round_trip(monkeypatch, tmp_path):
    events = {}

    class FakeReadline:
        def read_history_file(self, path):
            events["read"] = path

        def set_history_length(self, length):
            events["length"] = length

        def write_history_file(self, path):
            events["write"] = path

    monkeypatch.setitem(sys.modules, "readline", FakeReadline())
    stdin = io.StringIO()
    monkeypatch.setattr(stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys, "stdin", stdin)
    (tmp_path / "history").write_text("old\n", encoding="utf-8")

    from orca.cli import enable_readline, save_readline

    module = enable_readline(stdin, tmp_path)
    assert events["read"] == str(tmp_path / "history")
    assert events["length"] == 1000
    save_readline(module, tmp_path)
    assert events["write"] == str(tmp_path / "history")

    other = io.StringIO()
    monkeypatch.setattr(other, "isatty", lambda: True)
    assert enable_readline(other, tmp_path) is None


def test_bad_key_is_not_retried(fake_api):
    fake_api.error = (401, '{"error":{"message":"Incorrect API key provided"}}')
    code, _, err = run(["hi"], fake_api)
    assert code == 1
    assert "HTTP 401" in err
    assert len(fake_api.requests) == 1
