"""Command-line interface for the comic generator."""

import logging
from dataclasses import replace
from pathlib import Path

import httpx
import typer

from comic.build import build_project
from comic.compose import compose_project_page
from comic.config import Settings, load_settings
from comic.init import init_project
from comic.paths import project_dir
from comic.pdf import export_project_pdf
from comic.planner import plan_beat, plan_project
from comic.prompts import load_characters
from comic.references import generate_references
from comic.render import (
    build_panel_specs,
    is_up_to_date,
    render_project,
    selected_page_roots,
)
from comic.schema import Page, Project
from comic.status import project_status
from comic.workflow import load_workflow, workflow_digest

app = typer.Typer(help="Generate and compose comic pages.")


@app.callback()
def main() -> None:
    """Generate and compose comic pages."""


def _load(config: Path) -> Settings:
    try:
        return load_settings(config)
    except FileNotFoundError as error:
        raise typer.BadParameter(f"configuration file not found: {config}") from error
    except (OSError, ValueError) as error:
        raise typer.BadParameter(f"invalid configuration: {error}") from error


@app.command()
def init(
    name: str = typer.Argument(..., help="Project name."),
    title: str = typer.Option("", "--title", "-t", help="Project title."),
    language: str = typer.Option("en", "--language", "-l", help="Dialog language."),
    style: str = typer.Option("", "--style", "-s", help="Style prefix for prompts."),
    config: Path = typer.Option(
        Path("config.toml"),
        "--config",
        "-c",
        help="Configuration file.",
    ),
) -> None:
    """Create a new project directory with starter files."""
    settings = _load(config)
    try:
        root = init_project(
            projects_root=settings.paths.projects_root,
            name=name,
            title=title or name,
            language=language,
            style=style,
            page_width=settings.defaults.page_width,
            page_height=settings.defaults.page_height,
        )
    except (FileExistsError, ValueError) as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f"Created project: {root}")


@app.command()
def status(
    name: str = typer.Argument(..., help="Project name."),
    config: Path = typer.Option(
        Path("config.toml"),
        "--config",
        "-c",
        help="Configuration file.",
    ),
) -> None:
    """Show planning, rendering, and composition progress."""
    settings = _load(config)
    try:
        report = project_status(settings.paths.projects_root, name)
    except FileNotFoundError as error:
        raise typer.BadParameter(str(error)) from error

    typer.echo(f"{name} — {report.title}")
    if not report.pages:
        typer.echo("  no pages yet")
    for page in report.pages:
        if page.error:
            typer.echo(f"  page {page.page:02d}: ERROR {page.error}")
            continue
        if not page.planned:
            state = "not planned"
        else:
            state = (
                f"planned, panels {page.panels_rendered}/{page.panels_total} rendered"
            )
        if page.composed:
            state += ", composed"
        typer.echo(f"  page {page.page:02d}: {state}")


@app.command()
def beats(
    name: str = typer.Argument(..., help="Project name."),
    page: int = typer.Option(None, "--page", "-p", min=1, help="Page number."),
    force: bool = typer.Option(False, "--force", help="Replace an existing beat."),
    config: Path = typer.Option(
        Path("config.toml"),
        "--config",
        "-c",
        help="Configuration file.",
    ),
) -> None:
    """Generate one story beat through the configured LLM server."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    settings = _load(config)
    try:
        output = plan_beat(settings, name, page=page, force=force)
    except (
        FileNotFoundError,
        ValueError,
        RuntimeError,
        httpx.HTTPError,
    ) as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f"Beat: {output}")


@app.command()
def plan(
    name: str = typer.Argument(..., help="Project name."),
    page: int = typer.Option(None, "--page", "-p", min=1, help="Page number."),
    force: bool = typer.Option(False, "--force", help="Replace an existing page plan."),
    from_beats: bool = typer.Option(
        False,
        "--from-beats",
        help="Generate or reuse the page's story beat before planning.",
    ),
    config: Path = typer.Option(
        Path("config.toml"),
        "--config",
        "-c",
        help="Configuration file.",
    ),
) -> None:
    """Plan one page through the configured LLM server."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    settings = _load(config)
    try:
        if from_beats:
            output = plan_project(
                settings, name, page=page, force=force, from_beats=True
            )
        else:
            output = plan_project(settings, name, page=page, force=force)
    except (
        FileNotFoundError,
        FileExistsError,
        ValueError,
        RuntimeError,
        httpx.HTTPError,
    ) as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f"Planned page: {output}")


@app.command()
def references(
    name: str = typer.Argument(..., help="Project name."),
    force: bool = typer.Option(False, "--force", help="Re-render all references."),
    config: Path = typer.Option(
        Path("config.toml"),
        "--config",
        "-c",
        help="Configuration file.",
    ),
) -> None:
    """Generate character reference sheets through ComfyUI."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    settings = _load(config)
    try:
        outputs = generate_references(settings, name, force=force)
    except (
        FileNotFoundError,
        ValueError,
        RuntimeError,
        TimeoutError,
        httpx.HTTPError,
    ) as error:
        raise typer.BadParameter(str(error)) from error
    if not outputs:
        typer.echo("No characters configured.")
    for output in outputs:
        typer.echo(f"Reference: {output}")


@app.command()
def render(
    name: str = typer.Argument(..., help="Project name."),
    page: int = typer.Option(None, "--page", "-p", min=1, help="Page number."),
    panel: str = typer.Option(None, "--panel", help="Render only this panel id."),
    seed: int = typer.Option(None, "--seed", min=0, help="Override the panel seed."),
    force: bool = typer.Option(False, "--force", help="Re-render even if up to date."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show prompts and sizes without rendering."
    ),
    config: Path = typer.Option(
        Path("config.toml"),
        "--config",
        "-c",
        help="Configuration file.",
    ),
) -> None:
    """Render panel images for a project via ComfyUI."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    settings = _load(config)
    try:
        if dry_run:
            project_root = project_dir(settings.paths.projects_root, name)
            if not project_root.is_dir():
                raise FileNotFoundError(f"project not found: {project_root}")
            project = Project.model_validate_json(
                (project_root / "project.json").read_text(encoding="utf-8")
            )
            characters = load_characters(project_root)
            page_roots = selected_page_roots(project_root, page)
            if not page_roots:
                raise FileNotFoundError("no planned pages; run the plan phase first")
            for page_root in page_roots:
                page_plan = Page.model_validate_json(
                    (page_root / "plan.json").read_text(encoding="utf-8")
                )
                for spec in build_panel_specs(
                    project,
                    page_plan,
                    characters,
                    page_root,
                    max_pixels=settings.defaults.render_max_pixels,
                    multiple=settings.defaults.render_multiple,
                    seed_override=seed,
                    panel_filter=panel,
                    references_enabled=bool(settings.comfy.reference_workflow),
                    reference_resolution_max=(settings.comfy.reference_resolution_max),
                ):
                    typer.echo(
                        f"{spec.panel_id} {spec.width}x{spec.height} seed={spec.seed}"
                    )
                    typer.echo(f"  prompt: {spec.prompt}")
                    workflow_path = Path(
                        settings.comfy.reference_workflow
                        if spec.reference_images
                        else settings.comfy.workflow
                    )
                    workflow_name = None
                    if workflow_path.is_file():
                        spec = replace(
                            spec,
                            workflow_hash=workflow_digest(load_workflow(workflow_path)),
                        )
                        workflow_name = workflow_path.name
                    up_to_date = is_up_to_date(spec, workflow_name=workflow_name)
                    typer.echo(f"  {'up to date' if up_to_date else 'will render'}")
            return
        results = render_project(
            settings, name, page=page, panel=panel, seed=seed, force=force
        )
    except (
        FileNotFoundError,
        ValueError,
        RuntimeError,
        TimeoutError,
        httpx.HTTPError,
    ) as error:
        raise typer.BadParameter(str(error)) from error
    for panel_id, rendered in results:
        state = "rendered" if rendered else "up to date, skipped"
        typer.echo(f"panel {panel_id}: {state}")


@app.command()
def compose(
    name: str = typer.Argument(..., help="Project name."),
    page: int = typer.Option(1, "--page", "-p", min=1, help="Page number."),
    config: Path = typer.Option(
        Path("config.toml"),
        "--config",
        "-c",
        help="Configuration file.",
    ),
) -> None:
    """Compose one page from its JSON plan and panel images."""
    settings = _load(config)
    try:
        output = compose_project_page(
            projects_root=settings.paths.projects_root,
            name=name,
            page_number=page,
            font_path=settings.defaults.font_path,
        )
    except (FileNotFoundError, ValueError) as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f"Composed page: {output}")


@app.command()
def pdf(
    name: str = typer.Argument(..., help="Project name."),
    config: Path = typer.Option(
        Path("config.toml"),
        "--config",
        "-c",
        help="Configuration file.",
    ),
) -> None:
    """Export all composed pages as one PDF."""
    settings = _load(config)
    try:
        output = export_project_pdf(settings.paths.projects_root, name)
    except (FileNotFoundError, OSError, ValueError) as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f"PDF: {output}")


@app.command()
def build(
    name: str = typer.Argument(..., help="Project name."),
    page: int = typer.Option(None, "--page", "-p", min=1, help="Build one page."),
    pages: int = typer.Option(None, "--pages", min=1, help="Build the next N pages."),
    force: bool = typer.Option(
        False,
        "--force",
        help="Re-render panels; existing plans are kept.",
    ),
    from_beats: bool = typer.Option(
        False,
        "--from-beats",
        help="Use story beats when planning missing pages.",
    ),
    config: Path = typer.Option(
        Path("config.toml"),
        "--config",
        "-c",
        help="Configuration file.",
    ),
) -> None:
    """Plan missing pages, render panels, and compose selected pages."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    settings = _load(config)
    try:
        if from_beats:
            outputs = build_project(
                settings,
                name,
                page=page,
                pages=pages,
                force=force,
                from_beats=True,
            )
        else:
            outputs = build_project(settings, name, page=page, pages=pages, force=force)
    except (
        FileNotFoundError,
        FileExistsError,
        ValueError,
        RuntimeError,
        TimeoutError,
        httpx.HTTPError,
    ) as error:
        raise typer.BadParameter(str(error)) from error
    for output in outputs:
        typer.echo(f"Built page: {output}")


@app.command()
def web(
    name: str = typer.Argument(..., help="Project name."),
    config: Path = typer.Option(
        Path("config.toml"),
        "--config",
        "-c",
        help="Configuration file.",
    ),
) -> None:
    """Start the local web arrangement editor (M6)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    settings = _load(config)
    try:
        from comic.web.server import run_web

        typer.echo(f"Web editor: http://{settings.web.host}:{settings.web.port}")
        run_web(settings, name)
    except (FileNotFoundError, ValueError, RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error


if __name__ == "__main__":
    app()
