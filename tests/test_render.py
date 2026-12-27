import pytest

from comic.layouts import get_slot_rect
from comic.render import panel_resolution

PAGE = (1800, 2700)


def test_full_splash_is_about_one_megapixel() -> None:
    rect = get_slot_rect("full_splash", 0)

    width, height = panel_resolution(PAGE, rect)

    assert width % 16 == 0
    assert height % 16 == 0
    assert 900_000 <= width * height <= 1_100_000


def test_aspect_ratio_is_preserved() -> None:
    rect = get_slot_rect("grid_2x2", 0)
    expected_aspect = (rect.width * PAGE[0]) / (rect.height * PAGE[1])

    width, height = panel_resolution(PAGE, rect)

    assert abs(width / height - expected_aspect) < 0.02


def test_slot_resolution_depends_on_page_size() -> None:
    rect = get_slot_rect("two_rows", 0)
    wide, _ = panel_resolution((2700, 1800), rect)
    tall, _ = panel_resolution((1800, 2700), rect)

    assert wide > tall


def test_custom_limits() -> None:
    rect = get_slot_rect("full_splash", 0)

    width, height = panel_resolution(PAGE, rect, max_pixels=250_000, multiple=8)

    assert width % 8 == 0 and height % 8 == 0
    assert width * height < 300_000


def test_minimum_size_is_one_multiple() -> None:
    rect = get_slot_rect("grid_2x2", 0)

    width, height = panel_resolution((16, 16), rect, max_pixels=1)

    assert (width, height) == (16, 16)


@pytest.mark.parametrize(
    ("page_size", "kwargs"),
    [
        ((0, 100), {}),
        ((100, -1), {}),
        ((100, 100), {"max_pixels": 0}),
        ((100, 100), {"multiple": 0}),
    ],
)
def test_invalid_arguments_raise(page_size: tuple[int, int], kwargs: dict) -> None:
    rect = get_slot_rect("full_splash", 0)
    with pytest.raises(ValueError):
        panel_resolution(page_size, rect, **kwargs)
