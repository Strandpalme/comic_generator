"""PDF export for composed comic pages."""

import tempfile
from pathlib import Path

from PIL import Image

from comic.paths import project_dir


def export_project_pdf(projects_root: str | Path, name: str) -> Path:
    """Export all composed pages of a project to ``comic.pdf``.

    Every planned page must have a composed ``page.png``; otherwise the export
    fails instead of silently omitting part of the comic.
    """
    root = project_dir(projects_root, name)
    if not root.is_dir():
        raise FileNotFoundError(f"project not found: {root}")
    pages_root = root / "pages"
    planned = []
    if pages_root.is_dir():
        planned = sorted(
            (
                path
                for path in pages_root.iterdir()
                if path.is_dir()
                and path.name.isdigit()
                and (path / "plan.json").is_file()
            ),
            key=lambda path: int(path.name),
        )
    if not planned:
        raise FileNotFoundError(f"no planned pages found in {root}")

    images: list[Image.Image] = []
    for page_root in planned:
        image_path = page_root / "page.png"
        if not image_path.is_file():
            raise FileNotFoundError(
                f"page {page_root.name} is not composed: {image_path}"
            )
        with Image.open(image_path) as image:
            images.append(image.convert("RGB"))

    output_path = root / "comic.pdf"
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=root,
            prefix=".comic-",
            suffix=".pdf",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
        images[0].save(
            temporary_path,
            format="PDF",
            save_all=True,
            append_images=images[1:],
            resolution=150.0,
        )
        temporary_path.replace(output_path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
    return output_path
