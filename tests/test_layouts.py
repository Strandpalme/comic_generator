import pytest

from comic.layouts import (
    LayoutTemplate,
    Rect,
    get_layout,
    get_slot_rect,
    layout_ids,
)


@pytest.mark.parametrize("layout_id", layout_ids())
def test_slots_fit_inside_page(layout_id: str) -> None:
    for rect in get_layout(layout_id).slots:
        assert 0 <= rect.x <= rect.right <= 1 + 1e-9
        assert 0 <= rect.y <= rect.bottom <= 1 + 1e-9
        assert rect.width > 0
        assert rect.height > 0


@pytest.mark.parametrize("layout_id", layout_ids())
def test_slots_do_not_overlap(layout_id: str) -> None:
    slots = get_layout(layout_id).slots
    for index, first in enumerate(slots):
        for second in slots[index + 1 :]:
            separated = (
                first.right <= second.x + 1e-9
                or second.right <= first.x + 1e-9
                or first.bottom <= second.y + 1e-9
                or second.bottom <= first.y + 1e-9
            )
            assert separated


def test_layout_slot_counts() -> None:
    assert {
        layout_id: len(get_layout(layout_id).slots) for layout_id in layout_ids()
    } == {
        "full_splash": 1,
        "two_rows": 2,
        "three_rows": 3,
        "grid_2x2": 4,
        "one_plus_two": 3,
    }


def test_layout_spacing_metadata() -> None:
    layout = get_layout("two_rows")

    assert layout.margin == 0.04
    assert layout.gutter == 0.02
    assert layout.border > 0


def test_unknown_layout_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown layout"):
        get_layout("missing")


def test_slot_out_of_range_is_rejected() -> None:
    with pytest.raises(IndexError):
        get_slot_rect("full_splash", 1)


def test_rect_outside_page_is_rejected() -> None:
    with pytest.raises(ValueError, match="fit inside"):
        Rect(x=0.9, y=0.0, width=0.2, height=0.1)


def test_layout_requires_slots() -> None:
    with pytest.raises(ValueError, match="at least one slot"):
        LayoutTemplate(id="empty", slots=())
