"""Render panels through the ComfyUI HTTP API (phase 2).

Resolution geometry lives here as pure functions so it can be tested
without a GPU. The client and process wiring are added around it.
"""

from math import sqrt

from comic.layouts import Rect


def panel_resolution(
    page_size: tuple[int, int],
    rect: Rect,
    *,
    max_pixels: int = 1_000_000,
    multiple: int = 16,
) -> tuple[int, int]:
    """Return (width, height) for one panel slot.

    The slot's pixel aspect ratio (from the page size and the relative
    rectangle) is preserved, the area is limited to roughly ``max_pixels``,
    and both dimensions are rounded to multiples of ``multiple``.
    """
    page_width, page_height = page_size
    if page_width <= 0 or page_height <= 0:
        raise ValueError("page dimensions must be positive")
    if max_pixels <= 0:
        raise ValueError("max_pixels must be positive")
    if multiple <= 0:
        raise ValueError("multiple must be positive")

    aspect = (rect.width * page_width) / (rect.height * page_height)
    height = sqrt(max_pixels / aspect)
    width = aspect * height

    def snap(value: float) -> int:
        return max(multiple, round(value / multiple) * multiple)

    return snap(width), snap(height)
