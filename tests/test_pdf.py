from pathlib import Path

import pytest
from PIL import Image
from typer.testing import CliRunner

from comic.cli import app
from comic.pdf import export_project_pdf

EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config.example.toml"


def _page(root: Path, number: int, *, composed: bool = True) -> None:
    page_root = root / "pages" / f"{number:02d}"
    page_root.mkdir(parents=True)
    (page_root / "plan.json").write_text("{}\n", encoding="utf-8")
    if composed:
        Image.new("RGB", (40, 60), (30 * number, 80, 120)).save(page_root / "page.png")


def test_pdf_export_writes_all_composed_pages(tmp_path: Path) -> None:
    root = tmp_path / "demo"
    _page(root, 1)
    _page(root, 2)

    output = export_project_pdf(tmp_path, "demo")

    assert output == root / "comic.pdf"
    assert output.read_bytes().startswith(b"%PDF")
    assert output.stat().st_size > 1000


def test_pdf_export_rejects_missing_composed_page(tmp_path: Path) -> None:
    root = tmp_path / "demo"
    _page(root, 1, composed=False)

    with pytest.raises(FileNotFoundError, match="not composed"):
        export_project_pdf(tmp_path, "demo")


def test_pdf_command(tmp_path: Path) -> None:
    root = tmp_path / "demo"
    _page(root, 1)
    data = EXAMPLE_CONFIG.read_text(encoding="utf-8").replace(
        'projects_root = "projects"', f'projects_root = "{tmp_path.as_posix()}"'
    )
    config = tmp_path / "config.toml"
    config.write_text(data, encoding="utf-8")

    result = CliRunner().invoke(app, ["pdf", "demo", "--config", str(config)])

    assert result.exit_code == 0, result.output
    assert "PDF:" in result.output
    assert (root / "comic.pdf").is_file()
