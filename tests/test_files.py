import pytest

from orca.errors import OrcaError
from orca.files import MAX_TEXT_BYTES, compose_content, load_images, load_text_files


def test_crlf_text_is_normalized(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_bytes(b"alpha\r\nbeta\r\n")
    assert load_text_files([str(path)])[0][1] == "alpha\nbeta\n"


def test_compose_matches_plain_question_and_pipe():
    assert compose_content("summarize", "line one\nline two", [], []) == (
        "summarize\n\nline one\nline two"
    )
    assert compose_content("", "why is the sky blue?", [], []) == "why is the sky blue?"
    with pytest.raises(OrcaError, match="no question given"):
        compose_content("  ", "", [], [])


def test_text_limits_and_binary(monkeypatch, tmp_path):
    monkeypatch.setattr("orca.files.MAX_TEXT_BYTES", 8)
    big = tmp_path / "big.txt"
    big.write_text("0123456789", encoding="utf-8")
    with pytest.raises(OrcaError, match="over the 8 byte limit"):
        load_text_files([str(big)])

    binary = tmp_path / "bin.dat"
    binary.write_bytes(b"abc\0def")
    with pytest.raises(OrcaError, match="binary file"):
        load_text_files([str(binary)])

    missing = tmp_path / "nope.txt"
    with pytest.raises(OrcaError, match="file not found"):
        load_text_files([str(missing)])

    monkeypatch.setattr("orca.files.MAX_TEXT_BYTES", MAX_TEXT_BYTES)
    monkeypatch.setattr("orca.files.MAX_TEXT_TOTAL_BYTES", 10)
    one = tmp_path / "a.txt"
    two = tmp_path / "b.txt"
    one.write_text("012345", encoding="utf-8")
    two.write_text("012345", encoding="utf-8")
    with pytest.raises(OrcaError, match="total limit"):
        load_text_files([str(one), str(two)])


def test_image_type_and_size(monkeypatch, tmp_path):
    monkeypatch.setattr("orca.files.MAX_IMAGE_BYTES", 4)
    image = tmp_path / "a.png"
    image.write_bytes(b"12345")
    with pytest.raises(OrcaError, match="over the 4 byte limit"):
        load_images([str(image)])

    monkeypatch.setattr("orca.files.MAX_IMAGE_BYTES", 100)
    gif = tmp_path / "a.gif"
    gif.write_bytes(b"GIF")
    with pytest.raises(OrcaError, match="not a supported image"):
        load_images([str(gif)])

    image.write_bytes(b"\x89PNG")
    loaded = load_images([str(image)])
    assert loaded[0]["type"] == "image_url"
    assert loaded[0]["image_url"]["url"].startswith("data:image/png;base64,")
