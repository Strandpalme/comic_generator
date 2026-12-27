"""Create a new comic project directory with starter files."""

import json
from pathlib import Path

from comic.paths import logs_dir, project_dir
from comic.schema import Character, Project


def init_project(
    projects_root: str | Path,
    name: str,
    *,
    title: str,
    language: str = "en",
    style: str = "",
    page_width: int,
    page_height: int,
) -> Path:
    """Create the project directory with project.json, characters.json, and folders.

    Raises FileExistsError if the project directory already exists.
    """
    root = project_dir(projects_root, name)
    if root.exists():
        raise FileExistsError(f"project already exists: {root}")
    root.mkdir(parents=True)
    logs_dir(root).mkdir()
    (root / "pages").mkdir()

    project = Project(
        title=title,
        style=style,
        language=language,
        page_width=page_width,
        page_height=page_height,
    )
    (root / "project.json").write_text(
        project.model_dump_json(indent=2),
        encoding="utf-8",
    )
    characters: list[Character] = []
    (root / "characters.json").write_text(
        json.dumps([c.model_dump() for c in characters], indent=2) + "\n",
        encoding="utf-8",
    )
    return root
