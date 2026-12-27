"""Command-line interface for the comic generator."""

from pathlib import Path

import typer

from comic.compose import compose_project_page
from comic.config import load_settings

app = typer.Typer(help="Generate and compose comic pages.")


@app.callback()
def main() -> None:
    """Generate and compose comic pages."""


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
    try:
        settings = load_settings(config)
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
