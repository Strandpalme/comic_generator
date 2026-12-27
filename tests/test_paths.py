from pathlib import Path

import pytest

from comic.paths import (
    ensure_path_within,
    logs_dir,
    page_dir,
    panel_image_path,
    panels_dir,
    project_dir,
)


def test_project_path_helpers(tmp_path: Path) -> None:
    root = project_dir(tmp_path, "demo")
    page = page_dir(root, 3)

    assert root == tmp_path / "demo"
    assert page == root / "pages" / "03"
    assert panels_dir(page) == page / "panels"
    assert panel_image_path(page, "p01") == page / "panels" / "p01.png"
    assert logs_dir(root) == root / "logs"


@pytest.mark.parametrize("name", ["", ".", "..", "nested/name", "nested\\name"])
def test_project_name_rejects_paths(name: str) -> None:
    with pytest.raises(ValueError, match="single directory name"):
        project_dir(Path("projects"), name)


@pytest.mark.parametrize("panel_id", ["", ".", "..", "../p01", "nested/p01"])
def test_panel_id_rejects_paths(panel_id: str) -> None:
    with pytest.raises(ValueError, match="single file name"):
        panel_image_path(Path("page"), panel_id)


@pytest.mark.parametrize("page", [0, -1])
def test_page_number_must_be_positive(page: int) -> None:
    with pytest.raises(ValueError, match="positive"):
        page_dir(Path("project"), page)


def test_project_path_rejects_symlink_escape(tmp_path: Path) -> None:
    project = tmp_path / "project"
    panels = project / "pages" / "01" / "panels"
    panels.mkdir(parents=True)
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"outside")
    (panels / "p01.png").symlink_to(outside)

    with pytest.raises(ValueError, match="escapes project"):
        ensure_path_within(project, panels / "p01.png")
