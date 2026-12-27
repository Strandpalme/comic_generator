import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from comic.cli import app
from comic.init import init_project
from comic.schema import Character, Project

EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config.example.toml"


def _config_path(tmp_path: Path) -> Path:
    config_data = EXAMPLE_CONFIG.read_text(encoding="utf-8")
    config_data = config_data.replace(
        'projects_root = "projects"',
        f'projects_root = "{(tmp_path / "projects").as_posix()}"',
    )
    config_path = tmp_path / "config.toml"
    config_path.write_text(config_data, encoding="utf-8")
    return config_path


def test_init_project_creates_files(tmp_path: Path) -> None:
    root = init_project(
        tmp_path,
        "demo",
        title="Demo",
        page_width=1800,
        page_height=2700,
    )

    assert (root / "pages").is_dir()
    assert (root / "logs").is_dir()

    project = Project.model_validate_json(
        (root / "project.json").read_text(encoding="utf-8")
    )
    assert project.title == "Demo"
    assert project.page_width == 1800
    assert project.page_height == 2700

    characters = json.loads((root / "characters.json").read_text(encoding="utf-8"))
    assert characters == []


def test_init_project_rejects_existing_directory(tmp_path: Path) -> None:
    init_project(tmp_path, "demo", title="Demo", page_width=100, page_height=100)

    with pytest.raises(FileExistsError):
        init_project(tmp_path, "demo", title="Demo", page_width=100, page_height=100)


def test_init_project_rejects_traversal_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="single directory name"):
        init_project(tmp_path, "../evil", title="Evil", page_width=100, page_height=100)


def test_init_command_writes_project(tmp_path: Path) -> None:
    config_path = _config_path(tmp_path)
    runner = CliRunner()

    result = runner.invoke(
        app,
        ["init", "demo", "--title", "My Comic", "--config", str(config_path)],
    )

    assert result.exit_code == 0, result.output
    root = tmp_path / "projects" / "demo"
    assert (root / "project.json").is_file()
    project = Project.model_validate_json(
        (root / "project.json").read_text(encoding="utf-8")
    )
    assert project.title == "My Comic"


def test_init_command_title_defaults_to_name(tmp_path: Path) -> None:
    config_path = _config_path(tmp_path)
    runner = CliRunner()

    result = runner.invoke(app, ["init", "demo", "--config", str(config_path)])

    assert result.exit_code == 0, result.output
    project = Project.model_validate_json(
        (tmp_path / "projects" / "demo" / "project.json").read_text(encoding="utf-8")
    )
    assert project.title == "demo"


def test_init_command_rejects_duplicate(tmp_path: Path) -> None:
    config_path = _config_path(tmp_path)
    runner = CliRunner()

    first = runner.invoke(app, ["init", "demo", "--config", str(config_path)])
    second = runner.invoke(app, ["init", "demo", "--config", str(config_path)])

    assert first.exit_code == 0, first.output
    assert second.exit_code != 0


def test_character_round_trips_through_json() -> None:
    character = Character(id="mira", description="short black hair, green jacket")
    data = json.loads(character.model_dump_json())
    assert Character.model_validate(data) == character
