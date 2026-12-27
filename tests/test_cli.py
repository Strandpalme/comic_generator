from pathlib import Path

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
