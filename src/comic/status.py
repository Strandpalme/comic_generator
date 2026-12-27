"""Report planning, rendering, and composition status of a project."""

from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from comic.paths import panel_image_path, project_dir
from comic.schema import Page, Project


@dataclass(frozen=True)
class PageStatus:
    """Status of one page in a project."""

    page: int
    planned: bool
    panels_total: int
    panels_rendered: int
    composed: bool
    error: str | None = None


@dataclass(frozen=True)
class ProjectStatus:
    """Status of all pages in a project."""

    title: str
    pages: tuple[PageStatus, ...]


def project_status(projects_root: str | Path, name: str) -> ProjectStatus:
    """Collect per-page status from the project JSON files and images."""
    root = project_dir(projects_root, name)
    if not root.is_dir():
        raise FileNotFoundError(f"project not found: {root}")

    title = name
    project_json = root / "project.json"
    if project_json.is_file():
        try:
            title = Project.model_validate_json(
                project_json.read_text(encoding="utf-8")
            ).title
        except ValidationError:
            pass

    pages_root = root / "pages"
    page_statuses: list[PageStatus] = []
    if pages_root.is_dir():
        for page_root in sorted(p for p in pages_root.iterdir() if p.is_dir()):
            page_statuses.append(_page_status(page_root))

    return ProjectStatus(title=title, pages=tuple(page_statuses))


def _page_status(page_root: Path) -> PageStatus:
    """Determine the status of a single page directory."""
    try:
        page_number = int(page_root.name)
    except ValueError:
        return PageStatus(
            page=-1,
            planned=False,
            panels_total=0,
            panels_rendered=0,
            composed=False,
            error=f"invalid page directory name: {page_root.name!r}",
        )

    plan_path = page_root / "plan.json"
    composed = (page_root / "page.png").is_file()
    if not plan_path.is_file():
        return PageStatus(
            page=page_number,
            planned=False,
            panels_total=0,
            panels_rendered=0,
            composed=composed,
        )

    try:
        page = Page.model_validate_json(plan_path.read_text(encoding="utf-8"))
    except (ValidationError, OSError) as error:
        return PageStatus(
            page=page_number,
            planned=False,
            panels_total=0,
            panels_rendered=0,
            composed=composed,
            error=str(error).splitlines()[0],
        )

    rendered = sum(
        1 for panel in page.panels if panel_image_path(page_root, panel.id).is_file()
    )
    return PageStatus(
        page=page_number,
        planned=True,
        panels_total=len(page.panels),
        panels_rendered=rendered,
        composed=composed,
    )
