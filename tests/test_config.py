from pathlib import Path

import pytest
from pydantic import ValidationError

from comic.config import load_settings

EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config.example.toml"


def test_load_example_config() -> None:
    settings = load_settings(EXAMPLE_CONFIG)

    assert settings.paths.projects_root == "projects"
    assert settings.llama.port == 8080
    assert settings.comfy.port == 8188
    assert settings.comfy.nodes.positive_prompt.node == "6"
    assert settings.comfy.nodes.seed.input == "seed"
    assert settings.defaults.page_width == 1800
    assert settings.defaults.page_height == 2700
    assert settings.web.host == "127.0.0.1"
    assert settings.web.port == 8000
    assert settings.web.token == ""


def test_extra_args_have_an_empty_default(tmp_path: Path) -> None:
    data = EXAMPLE_CONFIG.read_text(encoding="utf-8")
    data = data.replace("extra_args = []\n", "", 1)
    config_path = tmp_path / "config.toml"
    config_path.write_text(data, encoding="utf-8")

    settings = load_settings(config_path)

    assert settings.llama.extra_args == []
    assert settings.comfy.extra_args == []


def test_invalid_port_is_rejected(tmp_path: Path) -> None:
    data = EXAMPLE_CONFIG.read_text(encoding="utf-8")
    data = data.replace("port = 8080", "port = 70000", 1)
    config_path = tmp_path / "config.toml"
    config_path.write_text(data, encoding="utf-8")

    with pytest.raises(ValidationError):
        load_settings(config_path)


def test_missing_config_raises_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_settings(tmp_path / "missing.toml")
