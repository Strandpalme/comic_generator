"""Relative layout templates and geometry helpers."""

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from numbers import Real
from types import MappingProxyType

_DEFAULT_MARGIN = 0.04
_DEFAULT_GUTTER = 0.02
_DEFAULT_BORDER = 0.002


@dataclass(frozen=True)
class Rect:
    """A rectangle expressed in relative page coordinates."""

    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        """Validate that the rectangle fits inside the unit page."""
        values = (self.x, self.y, self.width, self.height)
        if not all(isinstance(value, Real) and isfinite(value) for value in values):
            raise ValueError("rectangle values must be finite numbers")
        if self.x < 0 or self.y < 0 or self.width <= 0 or self.height <= 0:
            raise ValueError("rectangle position and size must be positive")
        if self.right > 1 + 1e-9 or self.bottom > 1 + 1e-9:
            raise ValueError("rectangle must fit inside the page")

    @property
    def right(self) -> float:
        """Return the right edge coordinate."""
        return self.x + self.width

    @property
    def bottom(self) -> float:
        """Return the bottom edge coordinate."""
        return self.y + self.height


@dataclass(frozen=True)
class LayoutTemplate:
    """A named collection of panel slots and relative spacing values."""

    id: str
    slots: tuple[Rect, ...]
    margin: float = _DEFAULT_MARGIN
    gutter: float = _DEFAULT_GUTTER
    border: float = _DEFAULT_BORDER

    def __post_init__(self) -> None:
        """Require a name, slots, and non-negative spacing values."""
        if not self.id.strip():
            raise ValueError("layout id must not be empty")
        if not self.slots:
            raise ValueError("layout must contain at least one slot")
        if self.margin < 0 or self.gutter < 0 or self.border < 0:
            raise ValueError("layout spacing and border must not be negative")


def _rows(count: int) -> tuple[Rect, ...]:
    margin = _DEFAULT_MARGIN
    gutter = _DEFAULT_GUTTER
    height = (1 - 2 * margin - (count - 1) * gutter) / count
    return tuple(
        Rect(
            x=margin,
            y=margin + index * (height + gutter),
            width=1 - 2 * margin,
            height=height,
        )
        for index in range(count)
    )


def _grid(columns: int, rows: int) -> tuple[Rect, ...]:
    margin = _DEFAULT_MARGIN
    gutter = _DEFAULT_GUTTER
    width = (1 - 2 * margin - (columns - 1) * gutter) / columns
    height = (1 - 2 * margin - (rows - 1) * gutter) / rows
    return tuple(
        Rect(
            x=margin + column * (width + gutter),
            y=margin + row * (height + gutter),
            width=width,
            height=height,
        )
        for row in range(rows)
        for column in range(columns)
    )


def _one_plus_two() -> tuple[Rect, ...]:
    margin = _DEFAULT_MARGIN
    gutter = _DEFAULT_GUTTER
    row_height = (1 - 2 * margin - gutter) / 2
    column_width = (1 - 2 * margin - gutter) / 2
    bottom_y = margin + row_height + gutter
    return (
        Rect(margin, margin, 1 - 2 * margin, row_height),
        Rect(margin, bottom_y, column_width, row_height),
        Rect(
            margin + column_width + gutter,
            bottom_y,
            column_width,
            row_height,
        ),
    )


def _build_layouts() -> dict[str, LayoutTemplate]:
    return {
        "full_splash": LayoutTemplate(
            id="full_splash",
            slots=(
                Rect(
                    _DEFAULT_MARGIN,
                    _DEFAULT_MARGIN,
                    1 - 2 * _DEFAULT_MARGIN,
                    1 - 2 * _DEFAULT_MARGIN,
                ),
            ),
        ),
        "two_rows": LayoutTemplate(id="two_rows", slots=_rows(2)),
        "three_rows": LayoutTemplate(id="three_rows", slots=_rows(3)),
        "grid_2x2": LayoutTemplate(id="grid_2x2", slots=_grid(2, 2)),
        "one_plus_two": LayoutTemplate(
            id="one_plus_two",
            slots=_one_plus_two(),
        ),
    }


LAYOUTS: Mapping[str, LayoutTemplate] = MappingProxyType(_build_layouts())


def layout_ids() -> tuple[str, ...]:
    """Return available layout identifiers in stable order."""
    return tuple(LAYOUTS)


def get_layout(layout_id: str) -> LayoutTemplate:
    """Return a layout template by its public identifier."""
    try:
        return LAYOUTS[layout_id]
    except KeyError:
        available = ", ".join(layout_ids())
        raise ValueError(
            f"Unknown layout {layout_id!r}. Available layouts: {available}"
        ) from None


def get_slot_rect(layout_id: str, slot: int) -> Rect:
    """Return the relative rectangle for one layout slot."""
    layout = get_layout(layout_id)
    if slot < 0 or slot >= len(layout.slots):
        raise IndexError(f"Slot {slot} is not available in layout {layout_id!r}")
    return layout.slots[slot]
