from pathlib import Path

import pytest

from orca.config import _loads_subset, config_dir, load_config, loads
from orca.errors import UsageError

SAMPLE = """\
# a comment
model = "grok-4.7"
temperature = 0.2
system = "Be concise."
api_key = "xai-..."

[presets]
review = "You are careful."
poem = \"\"\"
line one
line two
\"\"\"
"""


def test_subset_parser_reads_the_sample():
    data = _loads_subset(SAMPLE)
    assert data["model"] == "grok-4.7"
    assert data["temperature"] == 0.2
    assert data["presets"]["poem"] == "line one\nline two\n"


def test_subset_parser_matches_tomllib():
    tomllib = pytest.importorskip("tomllib")
    assert _loads_subset(SAMPLE) == tomllib.loads(SAMPLE)
    assert loads(SAMPLE)["presets"]["poem"] == "line one\nline two\n"


def test_subset_parser_escapes_and_comments():
    data = _loads_subset('system = "a\\nb" # trailing\ntemperature = 0\n')
    assert data == {"system": "a\nb", "temperature": 0}


def test_config_dir_resolution(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    custom = tmp_path / "override"
    assert config_dir({"ORCA_CONFIG_DIR": str(custom)}, system="darwin") == custom
    assert (
        config_dir({"ORCA_CONFIG_DIR": "~/orca-cfg"}, system="linux")
        == Path("~/orca-cfg").expanduser()
    )
    assert (
        config_dir({"XDG_CONFIG_HOME": str(tmp_path / "xdg")}, system="linux")
        == tmp_path / "xdg" / "orca"
    )
    assert config_dir({}, system="linux") == tmp_path / ".config" / "orca"
    assert config_dir({}, system="darwin") == (
        tmp_path / "Library" / "Application Support" / "orca"
    )
    assert config_dir({"APPDATA": str(tmp_path / "AppData")}, system="win32") == (
        tmp_path / "AppData" / "orca"
    )
    assert config_dir({}, system="win32") == tmp_path / ".config" / "orca"


def test_load_config_and_rejects_bad_temperature(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('model = "grok-4.6"\ntemperature = 0.4\n', encoding="utf-8")
    config = load_config(tmp_path)
    assert config.exists
    assert config.model == "grok-4.6"
    assert config.temperature == 0.4
    path.write_text("temperature = 9\n", encoding="utf-8")
    with pytest.raises(UsageError, match="between 0 and 2"):
        load_config(tmp_path)


def test_missing_config_is_empty(tmp_path):
    config = load_config(tmp_path)
    assert config.exists is False
    assert config.model is None
    assert config.presets == {}
