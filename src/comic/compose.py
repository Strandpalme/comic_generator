"""Compose comic pages with Pillow."""

from collections.abc import Mapping
from io import BytesIO
from math import ceil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from comic.file_utils import atomic_write_bytes
from comic.layouts import Rect, get_layout, get_slot_rect
from comic.paths import (
    ensure_path_within,
    page_dir,
    panel_image_path,
    project_dir,
)
from comic.schema import Bubble, BubbleType, Page, Project

PixelBox = tuple[int, int, int, int]

_PLACEHOLDER_COLORS = (
    (174, 198, 207),
    (207, 184, 174),
    (184, 207, 174),
    (207, 174, 198),
)


def rect_to_pixels(rect: Rect, page_size: tuple[int, int]) -> PixelBox:
    """Convert a relative rectangle to an exclusive pixel box."""
    page_width, page_height = page_size
    if page_width <= 0 or page_height <= 0:
        raise ValueError("page dimensions must be positive")
    box = (
        round(rect.x * page_width),
        round(rect.y * page_height),
        round(rect.right * page_width),
        round(rect.bottom * page_height),
    )
    if box[2] <= box[0] or box[3] <= box[1]:
        raise ValueError("rectangle is too small for the page")
    return box


def cover_crop(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Resize and center-crop an image to exactly fill the requested size."""
    if size[0] <= 0 or size[1] <= 0:
        raise ValueError("image dimensions must be positive")
    return ImageOps.fit(
        image.convert("RGB"),
        size,
        method=Image.Resampling.LANCZOS,
    )


def _text_width(text: str, font: ImageFont.ImageFont) -> float:
    return float(font.getlength(text))


def _split_long_word(
    word: str,
    font: ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    if _text_width(word, font) <= max_width:
        return [word]
    pieces: list[str] = []
    current = ""
    for character in word:
        candidate = current + character
        if current and _text_width(candidate, font) > max_width:
            pieces.append(current)
            current = character
        else:
            current = candidate
    if current:
        pieces.append(current)
    return pieces


def wrap_text(
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    """Wrap text to a pixel width while preserving explicit line breaks."""
    if max_width <= 0:
        raise ValueError("maximum text width must be positive")
    lines: list[str] = []
    for paragraph in text.split("\n"):
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = ""
        for word in words:
            for piece in _split_long_word(word, font, max_width):
                candidate = piece if not current else f"{current} {piece}"
                if not current or _text_width(candidate, font) <= max_width:
                    current = candidate
                else:
                    lines.append(current)
                    current = piece
        if current:
            lines.append(current)
    return lines or [""]


def _load_font(
    font_path: str | Path | None,
    size: int,
) -> ImageFont.ImageFont:
    if font_path:
        return ImageFont.truetype(str(font_path), size=size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        # Keep compatibility with older Pillow releases.
        return ImageFont.load_default()


def _font_size(panel_height: int) -> int:
    return max(10, min(32, round(panel_height * 0.04)))


def _line_height(font: ImageFont.ImageFont) -> int:
    bbox = font.getbbox("Ag")
    return max(1, bbox[3] - bbox[1])


def _placeholder(size: tuple[int, int], slot: int) -> Image.Image:
    color = _PLACEHOLDER_COLORS[slot % len(_PLACEHOLDER_COLORS)]
    return Image.new("RGB", size, color)


def _edge_margin(panel_box: PixelBox) -> int:
    panel_width = panel_box[2] - panel_box[0]
    panel_height = panel_box[3] - panel_box[1]
    return max(4, min(24, min(panel_width, panel_height) // 20))


def _anchor_position(
    anchor: str,
    panel_box: PixelBox,
    bubble_width: int,
    bubble_height: int,
) -> tuple[int, int]:
    left, top, right, bottom = panel_box
    margin = _edge_margin(panel_box)
    if anchor == "top-left":
        return left + margin, top + margin
    if anchor == "top-center":
        return (left + right - bubble_width) // 2, top + margin
    if anchor == "top-right":
        return right - bubble_width - margin, top + margin
    if anchor == "center":
        return (
            (left + right - bubble_width) // 2,
            (top + bottom - bubble_height) // 2,
        )
    if anchor == "bottom-left":
        return left + margin, bottom - bubble_height - margin
    if anchor == "bottom-center":
        return (left + right - bubble_width) // 2, bottom - bubble_height - margin
    if anchor == "bottom-right":
        return right - bubble_width - margin, bottom - bubble_height - margin
    raise ValueError(f"Unsupported bubble anchor: {anchor!r}")


def tail_target(
    panel_box: PixelBox,
    bubble_box: PixelBox,
    bubble: Bubble,
) -> tuple[int, int]:
    """Return a clamped tail target in panel pixel coordinates."""
    panel_left, panel_top, panel_right, panel_bottom = panel_box
    bubble_left, bubble_top, bubble_right, bubble_bottom = bubble_box
    if bubble.tail_x is not None and bubble.tail_y is not None:
        target_x = panel_left + round(bubble.tail_x * (panel_right - panel_left))
        target_y = panel_top + round(bubble.tail_y * (panel_bottom - panel_top))
    else:
        target_x = (bubble_left + bubble_right) // 2
        is_bottom = bubble.anchor in {
            "bottom-left",
            "bottom-center",
            "bottom-right",
        } or (bubble.y is not None and bubble.y > 0.5)
        distance = max(4, (panel_bottom - panel_top) // 10)
        target_y = bubble_top - distance if is_bottom else bubble_bottom + distance
    target_x = min(max(target_x, panel_left), panel_right - 1)
    target_y = min(max(target_y, panel_top), panel_bottom - 1)
    return target_x, target_y


def _draw_tail(
    draw: ImageDraw.ImageDraw,
    panel_box: PixelBox,
    bubble_box: PixelBox,
    bubble: Bubble,
) -> None:
    bubble_left, bubble_top, bubble_right, bubble_bottom = bubble_box
    target_x, target_y = tail_target(panel_box, bubble_box, bubble)
    base_x = (bubble_left + bubble_right) // 2
    base_y = bubble_bottom if target_y >= bubble_bottom else bubble_top
    half_width = max(2, (bubble_right - bubble_left) // 10)
    draw.polygon(
        [
            (base_x - half_width, base_y),
            (base_x + half_width, base_y),
            (target_x, target_y),
        ],
        fill="white",
        outline="black",
    )


def _draw_bubble(
    draw: ImageDraw.ImageDraw,
    panel_box: PixelBox,
    bubble: Bubble,
    font: ImageFont.ImageFont,
) -> None:
    left, top, right, bottom = panel_box
    panel_width = right - left
    panel_height = bottom - top
    edge = _edge_margin(panel_box)
    padding = max(4, min(12, panel_width // 20))
    max_bubble_width = max(1, panel_width - 2 * edge)
    max_text_width = max(1, max_bubble_width - 2 * padding)
    lines = wrap_text(bubble.text, font, max_text_width)
    text_width = max((_text_width(line, font) for line in lines), default=0.0)
    line_height = _line_height(font)
    bubble_width = min(
        max_bubble_width,
        max(1, ceil(text_width + 2 * padding)),
    )
    bubble_height = line_height * len(lines) + 2 * padding
    max_bubble_height = max(1, panel_height - 2 * edge)
    if bubble_height > max_bubble_height:
        raise ValueError(f"Bubble text does not fit in panel {panel_box}")

    if bubble.x is not None and bubble.y is not None:
        x = left + round(bubble.x * panel_width)
        y = top + round(bubble.y * panel_height)
    else:
        x, y = _anchor_position(
            bubble.anchor,
            panel_box,
            bubble_width,
            bubble_height,
        )
    x = min(max(x, left), max(left, right - bubble_width))
    y = min(max(y, top), max(top, bottom - bubble_height))
    bubble_box = (x, y, x + bubble_width, y + bubble_height)

    if bubble.type == BubbleType.SPEECH:
        _draw_tail(draw, panel_box, bubble_box, bubble)
        draw.ellipse(bubble_box, fill="white", outline="black", width=2)
    else:
        draw.rectangle(bubble_box, fill="white", outline="black", width=2)

    text_x = x + (bubble_width - text_width) / 2
    text_y = y + padding
    for index, line in enumerate(lines):
        draw.text(
            (round(text_x), round(text_y + index * line_height)),
            line,
            font=font,
            fill="black",
        )


def compose_page(
    project: Project,
    page: Page,
    panel_images: Mapping[str, Image.Image] | None = None,
    *,
    font_path: str | Path | None = None,
) -> Image.Image:
    """Compose a page, using placeholders for missing panel images."""
    layout = get_layout(page.layout)
    page_size = (project.page_width, project.page_height)
    canvas = Image.new("RGB", page_size, "white")
    draw = ImageDraw.Draw(canvas)
    border_width = round(layout.border * project.page_width)

    for panel in page.panels:
        box = rect_to_pixels(get_slot_rect(page.layout, panel.slot), page_size)
        size = (box[2] - box[0], box[3] - box[1])
        source = panel_images.get(panel.id) if panel_images is not None else None
        if source is None:
            source = _placeholder(size, panel.slot)
        canvas.paste(cover_crop(source, size), (box[0], box[1]))
        if border_width > 0:
            draw.rectangle(
                (box[0], box[1], box[2] - 1, box[3] - 1),
                outline="black",
                width=border_width,
            )
        if panel.bubbles:
            font = _load_font(font_path, _font_size(size[1]))
            for bubble in panel.bubbles:
                _draw_bubble(draw, box, bubble, font)
    return canvas


def _read_project(project_root: Path) -> Project:
    return Project.model_validate_json(
        (project_root / "project.json").read_text(encoding="utf-8")
    )


def _read_page(page_root: Path) -> Page:
    return Page.model_validate_json(
        (page_root / "plan.json").read_text(encoding="utf-8")
    )


def compose_project_page(
    projects_root: str | Path,
    name: str,
    page_number: int = 1,
    *,
    font_path: str | Path | None = None,
) -> Path:
    """Compose one project page from JSON files and panel PNGs."""
    project_root = project_dir(projects_root, name)
    page_root = page_dir(project_root, page_number)
    project = _read_project(project_root)
    page = _read_page(page_root)
    images: dict[str, Image.Image] = {}
    for panel in page.panels:
        image_path = panel_image_path(page_root, panel.id)
        ensure_path_within(project_root, image_path)
        if not image_path.exists():
            continue
        with Image.open(image_path) as image:
            images[panel.id] = image.convert("RGB")
    canvas = compose_page(project, page, images, font_path=font_path)
    output_path = page_root / "page.png"
    ensure_path_within(project_root, output_path)
    buffer = BytesIO()
    canvas.save(buffer, format="PNG")
    atomic_write_bytes(output_path, buffer.getvalue())
    return output_path
