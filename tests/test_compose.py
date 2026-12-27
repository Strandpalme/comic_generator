from pathlib import Path

import pytest
from PIL import Image, ImageFont

from comic.compose import (
    compose_page,
    compose_project_page,
    cover_crop,
    rect_to_pixels,
    tail_target,
    wrap_text,
)
from comic.layouts import Rect
from comic.schema import Bubble, BubbleType, Page, Panel, Project


def _project() -> Project:
    return Project(
        title="Test comic",
        language="en",
        page_width=400,
        page_height=600,
    )


def _panel(
    panel_id: str = "p01",
    slot: int = 0,
    bubbles: list[Bubble] | None = None,
) -> Panel:
    return Panel(
        id=panel_id,
        slot=slot,
        scene="A quiet room",
        shot="wide",
        seed=42,
        bubbles=bubbles or [],
    )


def _write_project(root: Path) -> Path:
    project_root = root / "demo"
    page_root = project_root / "pages" / "01"
    page_root.mkdir(parents=True)
    (project_root / "project.json").write_text(
        _project().model_dump_json(),
        encoding="utf-8",
    )
    page = Page(
        page=1,
        layout="full_splash",
        panels=[
            _panel(
                bubbles=[
                    Bubble(
                        type=BubbleType.CAPTION,
                        text="A caption",
                        anchor="top-left",
                    )
                ]
            )
        ],
    )
    (page_root / "plan.json").write_text(page.model_dump_json(), encoding="utf-8")
    return page_root


def test_rect_to_pixels() -> None:
    box = rect_to_pixels(Rect(0.1, 0.2, 0.5, 0.4), (400, 600))

    assert box == (40, 120, 240, 360)


def test_cover_crop_returns_requested_size() -> None:
    source = Image.new("RGB", (100, 50), "red")

    result = cover_crop(source, (50, 50))

    assert result.size == (50, 50)
    assert result.mode == "RGB"


def test_wrap_text_respects_width_and_preserves_words() -> None:
    font = ImageFont.load_default()

    lines = wrap_text("one two three", font, 45)

    assert len(lines) > 1
    assert " ".join(lines) == "one two three"
    assert all(font.getlength(line) <= 45 for line in lines)


def test_wrap_text_splits_long_words() -> None:
    font = ImageFont.load_default()

    lines = wrap_text("abcdefghij", font, 20)

    assert len(lines) > 1
    assert "".join(lines) == "abcdefghij"


def test_compose_page_with_placeholders_and_bubbles() -> None:
    page = Page(
        page=1,
        layout="two_rows",
        panels=[
            _panel(
                bubbles=[
                    Bubble(
                        type=BubbleType.CAPTION,
                        text="A caption",
                        anchor="top-left",
                    ),
                    Bubble(
                        type=BubbleType.SPEECH,
                        speaker="mira",
                        text="Hello there",
                        x=0.4,
                        y=0.4,
                        tail_x=0.8,
                        tail_y=0.9,
                    ),
                ]
            ),
            _panel("p02", 1),
        ],
    )

    image = compose_page(_project(), page)

    assert image.size == (400, 600)
    assert image.mode == "RGB"


def test_compose_page_uses_supplied_panel_image() -> None:
    page = Page(page=1, layout="full_splash", panels=[_panel()])
    source = Image.new("RGB", (20, 20), (255, 0, 0))

    image = compose_page(_project(), page, {"p01": source})

    assert image.getpixel((200, 300)) == (255, 0, 0)


def test_compose_page_rejects_invalid_slot() -> None:
    page = Page(page=1, layout="full_splash", panels=[_panel(slot=1)])

    with pytest.raises(IndexError):
        compose_page(_project(), page)


def test_compose_project_page_writes_png(tmp_path: Path) -> None:
    page_root = _write_project(tmp_path)

    output = compose_project_page(tmp_path, "demo")

    assert output == page_root / "page.png"
    assert output.is_file()
    with Image.open(output) as image:
        assert image.size == (400, 600)


def test_tail_target_uses_relative_coordinates_and_clamps() -> None:
    bubble = Bubble(
        type=BubbleType.SPEECH,
        speaker="mira",
        text="Hello",
        tail_x=0.5,
        tail_y=0.25,
    )
    panel = (0, 0, 100, 200)
    bubble_box = (10, 20, 50, 60)

    assert tail_target(panel, bubble_box, bubble) == (50, 50)

    bubble.tail_x = 1.0
    bubble.tail_y = 1.0
    assert tail_target(panel, bubble_box, bubble) == (99, 199)
