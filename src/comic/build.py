"""End-to-end build orchestration for comic projects (M4).

Planning, rendering, and composition remain separate file-based phases. The
build function calls them in order so the LLM and ComfyUI are never loaded at
the same time.
"""

import logging
from pathlib import Path

from comic.compose import compose_project_page
from comic.config import Settings
from comic.paths import page_dir, project_dir
from comic.planner import next_page_number, plan_project
from comic.render import render_project, selected_page_roots

logger = logging.getLogger(__name__)


def build_page_numbers(
    project_root: str | Path,
    *,
    page: int | None = None,
    pages: int | None = None,
) -> list[int]:
    """Return the page numbers selected for a build.

    ``page`` builds exactly one page. ``pages=N`` builds the next N pages
    starting at the first unplanned page. Without either option, all existing
    plans are built, or page 1 is planned when the project has no plans.
    """
    if page is not None and pages is not None:
        raise ValueError("page and pages are mutually exclusive")
    root = Path(project_root)
    if page is not None:
        if page < 1:
            raise ValueError("page number must be positive")
        return [page]
    if pages is not None:
        if pages < 1:
            raise ValueError("pages must be positive")
        first = next_page_number(root)
        return list(range(first, first + pages))

    planned = selected_page_roots(root, None)
    if planned:
        return [int(path.name) for path in planned]
    return [next_page_number(root)]


def build_project(
    settings: Settings,
    name: str,
    *,
    page: int | None = None,
    pages: int | None = None,
    force: bool = False,
    from_beats: bool = False,
) -> list[Path]:
    """Plan missing pages, render selected panels, and compose each page.

    Existing plans are reused. ``force`` re-renders panels but never replaces
    an existing plan. The returned paths are the composed page images in build
    order. Each phase finishes and closes its server before the next begins.
    """
    project_root = project_dir(settings.paths.projects_root, name)
    if not project_root.is_dir():
        raise FileNotFoundError(f"project not found: {project_root}")
    page_numbers = build_page_numbers(project_root, page=page, pages=pages)

    for number in page_numbers:
        page_root = page_dir(project_root, number)
        if not (page_root / "plan.json").is_file():
            if from_beats:
                plan_project(settings, name, page=number, from_beats=True)
            else:
                plan_project(settings, name, page=number)

    # render_project starts and stops ComfyUI once for all selected pages. It
    # returns without starting a server when every panel is already current.
    render_project(settings, name, page_numbers=page_numbers, force=force)

    outputs: list[Path] = []
    for number in page_numbers:
        output = compose_project_page(
            projects_root=settings.paths.projects_root,
            name=name,
            page_number=number,
            font_path=settings.defaults.font_path,
        )
        outputs.append(output)
        logger.info("built page %s: %s", number, output)
    return outputs
