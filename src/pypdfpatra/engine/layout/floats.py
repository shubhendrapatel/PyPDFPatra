"""
pypdfpatra.engine.layout.floats
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
CSS 2.1 Float and Clearance manager for Block and Inline Formatting Contexts.

Tracks active left/right floats within a Block Formatting Context (BFC) so:
- Block boxes can compute ``clear: left | right | both`` vertical offsets.
- Inline Formatting Contexts (IFC) can shorten available line geometry around
  intersecting floats.
"""

from __future__ import annotations

from pypdfpatra.engine.tree import Box


def _margin_box_width(box: Box) -> float:
    """Return total horizontal margin-box width of a float box."""
    return (
        getattr(box, "margin_left", 0.0)
        + getattr(box, "border_left", 0.0)
        + getattr(box, "padding_left", 0.0)
        + box.w
        + getattr(box, "padding_right", 0.0)
        + getattr(box, "border_right", 0.0)
        + getattr(box, "margin_right", 0.0)
    )


def _margin_box_height(box: Box) -> float:
    """Return total vertical margin-box height of a float box."""
    return (
        getattr(box, "margin_top", 0.0)
        + getattr(box, "border_top", 0.0)
        + getattr(box, "padding_top", 0.0)
        + box.h
        + getattr(box, "padding_bottom", 0.0)
        + getattr(box, "border_bottom", 0.0)
        + getattr(box, "margin_bottom", 0.0)
    )


class FloatManager:
    """Tracks active floats within a single Block Formatting Context (BFC)."""

    __slots__ = ("floats",)

    def __init__(self) -> None:
        self.floats: list[Box] = []

    def add_float(self, box: Box) -> None:
        """Register a laid-out floating box in this BFC."""
        self.floats.append(box)

    def get_clearance_y(self, clear_mode: str) -> float:
        """Return the minimum Y coordinate needed to clear matching active floats."""
        if clear_mode == "none":
            return 0.0

        max_y = 0.0

        for f in self.floats:
            # Bottom edge of the float's margin box (f.y is content-box top)
            float_bottom = (
                f.y
                + f.h
                + getattr(f, "padding_bottom", 0.0)
                + getattr(f, "border_bottom", 0.0)
                + getattr(f, "margin_bottom", 0.0)
            )

            mode = getattr(f, "float_mode", "none")
            if clear_mode == "both":
                max_y = max(max_y, float_bottom)
            elif clear_mode == "left" and mode == "left":
                max_y = max(max_y, float_bottom)
            elif clear_mode == "right" and mode == "right":
                max_y = max(max_y, float_bottom)

        return max_y

    def get_line_geometry(
        self, y: float, h: float, cb_x: float, cb_w: float
    ) -> tuple[float, float]:
        """Return ``(line_x, line_w)`` avoiding floats overlapping ``[y, y + h]``."""
        line_left = cb_x
        line_right = cb_x + cb_w

        for f in self.floats:
            f_total_w = _margin_box_width(f)
            f_total_h = _margin_box_height(f)

            f_top = f.y
            f_bottom = f.y + f_total_h

            # Skip floats that do not overlap the line's vertical band
            if f_bottom <= y or f_top >= y + h:
                continue

            mode = getattr(f, "float_mode", "none")
            if mode == "left":
                line_left = max(line_left, f.x + f_total_w)
            elif mode == "right":
                line_right = min(line_right, f.x)

        return line_left, max(0.0, line_right - line_left)
