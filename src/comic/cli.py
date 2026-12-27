"""Command-line interface for the comic generator."""

from pathlib import Path

import typer

from comic.compose import compose_project_page
from comic.config import Settings, load_settings
from comic.init import init_project
from comic.status import project_status

app = typer.Typer(help="Generate and compose comic pages.")


@app.callback()
def main() -> None:
    """Generate and compose comic pages."""


def _load(config: Path) -> Settings:
    try:
        return load_settings(config)
    except FileNotFoundError as error:
        raise typer.BadParameter(f"configuration file not found: {config}") from error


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


if __name__ == "__main__":
    app()
