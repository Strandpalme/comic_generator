from pathlib import Path

import pytest
from typer.testing import CliRunner

from comic.cli import app
from comic.schema import Page, Panel, Project

EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config.example.toml"


def _write_cli_project(root: Path) -> tuple[Path, Path]:
    project_root = root / "demo"
    page_root = project_root / "pages" / "01"
    page_root.mkdir(parents=True)
    project = Project(
        title="CLI test",
        language="en",
        page_width=400,
        page_height=600,
    )
    page = Page(
        page=1,
        layout="full_splash",
        panels=[
            Panel(
                id="p01",
                slot=0,
                scene="A quiet room",
                shot="wide",
                seed=42,
            )
        ],
    )
    (project_root / "project.json").write_text(
        project.model_dump_json(),
        encoding="utf-8",
    )
    (page_root / "plan.json").write_text(
        page.model_dump_json(),
        encoding="utf-8",
    )
    config_data = EXAMPLE_CONFIG.read_text(encoding="utf-8")
    config_data = config_data.replace(
        'projects_root = "projects"',
        f'projects_root = "{root.as_posix()}"',
    )
    config_path = root / "config.toml"
    config_path.write_text(config_data, encoding="utf-8")
    return config_path, page_root


def test_compose_command_writes_page(tmp_path: Path) -> None:
    config_path, page_root = _write_cli_project(tmp_path)
    runner = CliRunner()

    result = runner.invoke(
        app,
        ["compose", "demo", "--config", str(config_path)],
    )

    assert result.exit_code == 0, result.output
    assert "Composed page:" in result.output
    assert (page_root / "page.png").is_file()


def test_compose_command_rejects_invalid_page(tmp_path: Path) -> None:
    config_path, _ = _write_cli_project(tmp_path)
    runner = CliRunner()

    result = runner.invoke(
        app,
        ["compose", "demo", "--page", "0", "--config", str(config_path)],
    )

    assert result.exit_code != 0


def test_plan_command_calls_planner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path, _ = _write_cli_project(tmp_path)
    expected = tmp_path / "demo" / "pages" / "02" / "plan.json"

    def fake_plan(
        settings: object,
        name: str,
        *,
        page: int | None = None,
        force: bool = False,
    ) -> Path:
        assert name == "demo"
        assert page == 2
        assert force is True
        return expected

    monkeypatch.setattr("comic.cli.plan_project", fake_plan)
    result = CliRunner().invoke(
        app,
        [
            "plan",
            "demo",
            "--page",
            "2",
            "--force",
            "--config",
            str(config_path),
        ],
    )

    assert result.exit_code == 0, result.output
    assert f"Planned page: {expected}" in result.output


def test_invalid_configuration_is_a_cli_error(tmp_path: Path) -> None:
    config_path = tmp_path / "broken.toml"
    config_path.write_text("[paths\n", encoding="utf-8")

    result = CliRunner().invoke(app, ["status", "demo", "--config", str(config_path)])

    assert result.exit_code != 0
    assert "invalid configuration" in result.output


def test_render_dry_run_requires_a_planned_page(tmp_path: Path) -> None:
    config_path, page_root = _write_cli_project(tmp_path)
    (page_root / "plan.json").unlink()

    result = CliRunner().invoke(
        app, ["render", "demo", "--dry-run", "--config", str(config_path)]
    )

    assert result.exit_code != 0
    assert "Error" in result.output


def test_render_runtime_error_is_a_cli_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path, _ = _write_cli_project(tmp_path)

    def fail_render(*args: object, **kwargs: object) -> None:
        raise RuntimeError("ComfyUI failed")

    monkeypatch.setattr("comic.cli.render_project", fail_render)
    result = CliRunner().invoke(app, ["render", "demo", "--config", str(config_path)])

    assert result.exit_code != 0
    assert "ComfyUI failed" in result.output
