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


# Precomputed float margin-box geometry: (top, bottom, left, right, float_mode)
FloatRectEntry = tuple[float, float, float, float, str]


class FloatManager:
    """Tracks active floats within a single Block Formatting Context (BFC)."""

    __slots__ = (
        "floats",
        "_entries",
        "_max_bottom",
        "_max_left_bottom",
        "_max_right_bottom",
    )

    def __init__(self) -> None:
        self.floats: list[Box] = []
        self._entries: list[FloatRectEntry] = []
        self._max_bottom: float = 0.0
        self._max_left_bottom: float = 0.0
        self._max_right_bottom: float = 0.0

    def add_float(self, box: Box) -> None:
        """Register a laid-out floating box and cache its margin-box bounds."""
        self.floats.append(box)

        # Precompute margin-box bounds once so per-line queries avoid getattr().
        total_width = _margin_box_width(box)
        total_height = _margin_box_height(box)
        float_top = box.y
        float_bottom = float_top + total_height
        float_left = box.x
        float_right = float_left + total_width
        mode = getattr(box, "float_mode", "none")

        self._entries.append((float_top, float_bottom, float_left, float_right, mode))

        if float_bottom > self._max_bottom:
            self._max_bottom = float_bottom

        # Track clearance high-water marks per side for O(1) clear: left/right/both.
        clear_bottom = (
            box.y
            + box.h
            + getattr(box, "padding_bottom", 0.0)
            + getattr(box, "border_bottom", 0.0)
            + getattr(box, "margin_bottom", 0.0)
        )
        if mode == "left" and clear_bottom > self._max_left_bottom:
            self._max_left_bottom = clear_bottom
        elif mode == "right" and clear_bottom > self._max_right_bottom:
            self._max_right_bottom = clear_bottom

    def get_clearance_y(self, clear_mode: str) -> float:
        """Return the minimum Y coordinate needed to clear matching active floats."""
        if clear_mode == "both":
            return max(self._max_left_bottom, self._max_right_bottom)
        if clear_mode == "left":
            return self._max_left_bottom
        if clear_mode == "right":
            return self._max_right_bottom
        return 0.0

    def get_line_geometry(
        self, y: float, h: float, cb_x: float, cb_w: float
    ) -> tuple[float, float]:
        """Return ``(line_x, line_w)`` avoiding floats overlapping ``[y, y + h]``."""
        entries = self._entries

        # Fast O(1) exit when no floats exist or current line is below all floats.
        if not entries or y >= self._max_bottom:
            return cb_x, cb_w

        line_left = cb_x
        line_right = cb_x + cb_w
        line_bottom = y + h

        for float_top, float_bottom, float_left, float_right, mode in entries:
            if float_bottom <= y or float_top >= line_bottom:
                continue

            if mode == "left" and float_right > line_left:
                line_left = float_right
            elif mode == "right" and float_left < line_right:
                line_right = float_left

        return line_left, max(0.0, line_right - line_left)
