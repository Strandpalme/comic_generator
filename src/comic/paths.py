"""Helpers for paths inside a comic project."""

from pathlib import Path


def _is_safe_name(name: str) -> bool:
    return (
        bool(name)
        and name not in {".", ".."}
        and Path(name).name == name
        and "/" not in name
        and "\\" not in name
    )


def project_dir(projects_root: str | Path, name: str) -> Path:
    """Return a project directory while rejecting path traversal names."""
    if not _is_safe_name(name):
        raise ValueError("project name must be a single directory name")
    return Path(projects_root) / name


def page_dir(project_root: str | Path, page: int) -> Path:
    """Return the directory for a one-based page number."""
    if page < 1:
        raise ValueError("page number must be positive")
    return Path(project_root) / "pages" / f"{page:02d}"


def panels_dir(page_root: str | Path) -> Path:
    """Return the panel directory for a page."""
    return Path(page_root) / "panels"


def panel_image_path(page_root: str | Path, panel_id: str) -> Path:
    """Return a panel PNG path while rejecting path traversal IDs."""
    if not _is_safe_name(panel_id):
        raise ValueError("panel id must be a single file name")
    return panels_dir(page_root) / f"{panel_id}.png"


def references_dir(project_root: str | Path) -> Path:
    """Return the project-local character-reference directory."""
    return Path(project_root) / "references"


def reference_image_path(project_root: str | Path, character_id: str) -> Path:
    """Return a safe character-sheet PNG path inside the project."""
    if not _is_safe_name(character_id):
        raise ValueError("character id must be a single file name")
    return references_dir(project_root) / f"{character_id}.png"


def logs_dir(project_root: str | Path) -> Path:
    """Return the log directory for a project."""
    return Path(project_root) / "logs"


def ensure_path_within(project_root: str | Path, path: str | Path) -> Path:
    """Resolve ``path`` and reject symlinks or parents outside the project."""
    root = Path(project_root).resolve()
    resolved = Path(path).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"path escapes project folder: {path}")
    return resolved
