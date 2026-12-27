"""JSON and path helpers for the local web arrangement editor."""

import tempfile
from pathlib import Path
from typing import Any

from comic.layouts import LAYOUTS, get_layout
from comic.paths import page_dir, panel_image_path, project_dir
from comic.schema import Page, Panel, Project


def read_project(project_root: str | Path) -> Project:
    """Read and validate a project's ``project.json`` file."""
    root = Path(project_root)
    return Project.model_validate_json(
        (root / "project.json").read_text(encoding="utf-8")
    )


def read_page(project_root: str | Path, page_number: int) -> Page:
    """Read and validate one page plan from disk."""
    path = page_dir(Path(project_root), page_number) / "plan.json"
    return Page.model_validate_json(path.read_text(encoding="utf-8"))


def find_panel(page: Page, panel_id: str) -> Panel:
    """Return a panel by ID or raise a user-facing error."""
    for panel in page.panels:
        if panel.id == panel_id:
            return panel
    raise ValueError(f"page has no panel {panel_id!r}")


def validate_page(page: Page) -> None:
    """Validate layout references before writing an edited plan."""
    layout = get_layout(page.layout)
    for panel in page.panels:
        if panel.slot >= len(layout.slots):
            raise ValueError(
                f"panel {panel.id!r} uses slot {panel.slot}, but layout "
                f"{page.layout!r} has {len(layout.slots)} slots"
            )


def write_page(project_root: str | Path, page: Page) -> Path:
    """Atomically write a validated page plan as JSON."""
    validate_page(page)
    root = Path(project_root)
    path = page_dir(root, page.page) / "plan.json"
    if not path.parent.is_dir():
        raise FileNotFoundError(f"page directory not found: {path.parent}")
    content = page.model_dump_json(indent=2) + "\n"
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(content)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
    return path


def layout_payload() -> list[dict[str, Any]]:
    """Return layout IDs and relative slot rectangles for the editor."""
    return [
        {
            "id": template.id,
            "slots": [
                {
                    "x": rect.x,
                    "y": rect.y,
                    "width": rect.width,
                    "height": rect.height,
                }
                for rect in template.slots
            ],
            "margin": template.margin,
            "gutter": template.gutter,
            "border": template.border,
        }
        for template in LAYOUTS.values()
    ]


def safe_project_image(
    projects_root: str | Path,
    name: str,
    page_number: int,
    *,
    panel_id: str | None = None,
) -> Path:
    """Return an existing PNG only when it stays inside the project folder.

    ``panel_id=None`` selects the composed ``page.png``; otherwise the panel
    PNG is selected. Resolving symlinks prevents access outside ``projects/``.
    """
    root = Path(projects_root).resolve()
    project_root = project_dir(root, name).resolve()
    if not project_root.is_relative_to(root):
        raise ValueError("project path escapes projects root")
    page_root = page_dir(project_root, page_number).resolve()
    if not page_root.is_relative_to(project_root):
        raise ValueError("page path escapes project folder")
    if panel_id is None:
        candidate = page_root / "page.png"
    else:
        candidate = panel_image_path(page_root, panel_id)
    resolved = candidate.resolve()
    if not resolved.is_relative_to(project_root) or not resolved.is_relative_to(root):
        raise ValueError("image path escapes the project folder")
    if not resolved.is_file():
        raise FileNotFoundError(f"image not found: {resolved}")
    return resolved
