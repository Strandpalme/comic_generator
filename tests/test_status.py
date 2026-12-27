from pathlib import Path

import pytest
from PIL import Image
from typer.testing import CliRunner

from comic.cli import app
from comic.init import init_project
from comic.schema import Page, Panel
from comic.status import project_status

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


def _make_page(page_root: Path, *, panels: list[tuple[str, int]]) -> None:
    page_root.mkdir(parents=True)
    page = Page(
        page=int(page_root.name),
        layout="full_splash",
        panels=[
            Panel(id=panel_id, slot=slot, scene="scene", shot="wide", seed=42)
            for panel_id, slot in panels
        ],
    )
    (page_root / "plan.json").write_text(page.model_dump_json(), encoding="utf-8")


def test_status_empty_project(tmp_path: Path) -> None:
    init_project(tmp_path, "demo", title="Demo", page_width=100, page_height=100)

    report = project_status(tmp_path, "demo")

    assert report.title == "Demo"
    assert report.pages == ()


def test_status_mixed_pages(tmp_path: Path) -> None:
    init_project(tmp_path, "demo", title="Demo", page_width=100, page_height=100)
    root = tmp_path / "demo"

    _make_page(root / "pages" / "01", panels=[("p01", 0)])
    panels_dir = root / "pages" / "01" / "panels"
    panels_dir.mkdir()
    Image.new("RGB", (8, 8)).save(panels_dir / "p01.png")
    Image.new("RGB", (8, 8)).save(root / "pages" / "01" / "page.png")

    (root / "pages" / "02").mkdir(parents=True)
    (root / "pages" / "02" / "plan.json").write_text(
        Page(
            page=2,
            layout="two_rows",
            panels=[
                Panel(id="p01", slot=0, scene="s", shot="wide", seed=1),
                Panel(id="p02", slot=1, scene="s", shot="wide", seed=2),
            ],
        ).model_dump_json(),
        encoding="utf-8",
    )

    report = project_status(tmp_path, "demo")

    assert [page.page for page in report.pages] == [1, 2]
    first, second = report.pages
    assert first.planned and first.composed
    assert first.panels_total == 1 and first.panels_rendered == 1
    assert second.planned and not second.composed
    assert second.panels_total == 2 and second.panels_rendered == 0


def test_status_invalid_plan(tmp_path: Path) -> None:
    init_project(tmp_path, "demo", title="Demo", page_width=100, page_height=100)
    page_root = tmp_path / "demo" / "pages" / "01"
    page_root.mkdir(parents=True)
    (page_root / "plan.json").write_text("{not json", encoding="utf-8")

    report = project_status(tmp_path, "demo")

    assert len(report.pages) == 1
    assert not report.pages[0].planned
    assert report.pages[0].error is not None


def test_status_missing_project(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        project_status(tmp_path, "nope")


def test_status_command_output(tmp_path: Path) -> None:
    config_path = _config_path(tmp_path)
    runner = CliRunner()
    runner.invoke(app, ["init", "demo", "--config", str(config_path)])
    page_root = tmp_path / "projects" / "demo" / "pages" / "01"
    _make_page(page_root, panels=[("p01", 0)])

    result = runner.invoke(app, ["status", "demo", "--config", str(config_path)])

    assert result.exit_code == 0, result.output
    assert "page 01: planned, panels 0/1 rendered" in result.output


def test_status_command_missing_project(tmp_path: Path) -> None:
    config_path = _config_path(tmp_path)
    runner = CliRunner()

    result = runner.invoke(app, ["status", "nope", "--config", str(config_path)])

    assert result.exit_code != 0
