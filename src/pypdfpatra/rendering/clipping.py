"""
pypdfpatra.rendering.clipping
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
CSS ``border-radius`` parsing (including elliptical slash syntax), PDF vector
clipping context managers, and ``cover`` image scaling helpers.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import fpdf

from pypdfpatra.engine.styling.utils import parse_css_length

# Cubic Bezier approximation constant for a quarter-ellipse: 4 * (sqrt(2) - 1) / 3
_KAPPA = 0.5522847498307936

CornerRadii = tuple[
    tuple[float, float],
    tuple[float, float],
    tuple[float, float],
    tuple[float, float],
]


def _expand_four_corners(values: list[float]) -> tuple[float, float, float, float]:
    """Expand 1..4 CSS corner values into (TL, TR, BR, BL)."""
    if len(values) == 1:
        v = values[0]
        return (v, v, v, v)
    if len(values) == 2:
        return (values[0], values[1], values[0], values[1])
    if len(values) == 3:
        return (values[0], values[1], values[2], values[1])
    return (values[0], values[1], values[2], values[3])


def parse_border_radius(
    radius_str: str | None,
    box_w: float,
    box_h: float,
    font_size: float = 12.0,
) -> CornerRadii | None:
    """Parse CSS ``border-radius`` into per-corner ``(rx, ry)`` pairs in points.

    Supports 1–4 values and elliptical ``rx ... / ry ...`` slash syntax
    (e.g. ``50%`` or ``0 0 50% 50% / 0 0 15mm 15mm``). Returns ``None`` if no
    corner has a positive radius.
    """
    if not radius_str:
        return None
    raw = radius_str.strip()
    if not raw or raw.lower() in ("none", "0", "0px", "0pt"):
        return None

    if "/" in raw:
        horiz_raw, vert_raw = raw.split("/", 1)
        h_tokens = horiz_raw.strip().split()
        v_tokens = vert_raw.strip().split()
    else:
        h_tokens = raw.split()
        v_tokens = h_tokens

    if not h_tokens or not v_tokens:
        return None

    rx_vals = [
        max(0.0, parse_css_length(tok, parent_value=box_w, font_size=font_size) or 0.0)
        for tok in h_tokens[:4]
    ]
    ry_vals = [
        max(0.0, parse_css_length(tok, parent_value=box_h, font_size=font_size) or 0.0)
        for tok in v_tokens[:4]
    ]
    rx4 = _expand_four_corners(rx_vals)
    ry4 = _expand_four_corners(ry_vals)

    # W3C CSS Backgrounds §5.5 overlapping-curve reduction factor
    scale = 1.0
    pairs = (
        (rx4[0] + rx4[1], box_w),
        (rx4[3] + rx4[2], box_w),
        (ry4[0] + ry4[3], box_h),
        (ry4[1] + ry4[2], box_h),
    )
    for sum_r, side in pairs:
        if sum_r > side and sum_r > 0 and side > 0:
            scale = min(scale, side / sum_r)

    corners: CornerRadii = (
        (rx4[0] * scale, ry4[0] * scale),
        (rx4[1] * scale, ry4[1] * scale),
        (rx4[2] * scale, ry4[2] * scale),
        (rx4[3] * scale, ry4[3] * scale),
    )
    if all(rx <= 0.0 or ry <= 0.0 for rx, ry in corners):
        return None
    return corners


@contextmanager
def rounded_rect_clip(
    pdf: fpdf.FPDF,
    x: float,
    y: float,
    w: float,
    h: float,
    radii: CornerRadii | None,
) -> Iterator[None]:
    """Clip PDF drawing to an elliptical rounded rectangle (or plain rectangle)."""
    if w <= 0.0 or h <= 0.0:
        yield
        return

    if radii is None:
        with pdf.rect_clip(x, y, w, h):
            yield
        return

    (tl_x, tl_y), (tr_x, tr_y), (br_x, br_y), (bl_x, bl_y) = radii
    # Convert from top-down FPDF coordinates (points) to bottom-up PDF user space.
    # PyPDFPatra initializes FPDF with unit="pt", so k == 1.0; use pdf.k & pdf.h_pt
    # to remain unit-agnostic.
    k = pdf.k
    h_pt = pdf.h_pt

    def _pt(px: float, py: float) -> tuple[float, float]:
        return (px * k, h_pt - py * k)

    def _move(px: float, py: float) -> str:
        ux, uy = _pt(px, py)
        return f"{ux:.3f} {uy:.3f} m"

    def _line(px: float, py: float) -> str:
        ux, uy = _pt(px, py)
        return f"{ux:.3f} {uy:.3f} l"

    def _curve(
        x1: float, y1: float, x2: float, y2: float, x3: float, y3: float
    ) -> str:
        u1, v1 = _pt(x1, y1)
        u2, v2 = _pt(x2, y2)
        u3, v3 = _pt(x3, y3)
        return f"{u1:.3f} {v1:.3f} {u2:.3f} {v2:.3f} {u3:.3f} {v3:.3f} c"

    ops: list[str] = [_move(x + tl_x, y)]

    # Top edge -> top-right corner
    ops.append(_line(x + w - tr_x, y))
    if tr_x > 0.0 and tr_y > 0.0:
        ops.append(
            _curve(
                x + w - tr_x * (1.0 - _KAPPA),
                y,
                x + w,
                y + tr_y * (1.0 - _KAPPA),
                x + w,
                y + tr_y,
            )
        )

    # Right edge -> bottom-right corner
    ops.append(_line(x + w, y + h - br_y))
    if br_x > 0.0 and br_y > 0.0:
        ops.append(
            _curve(
                x + w,
                y + h - br_y * (1.0 - _KAPPA),
                x + w - br_x * (1.0 - _KAPPA),
                y + h,
                x + w - br_x,
                y + h,
            )
        )

    # Bottom edge -> bottom-left corner
    ops.append(_line(x + bl_x, y + h))
    if bl_x > 0.0 and bl_y > 0.0:
        ops.append(
            _curve(
                x + bl_x * (1.0 - _KAPPA),
                y + h,
                x,
                y + h - bl_y * (1.0 - _KAPPA),
                x,
                y + h - bl_y,
            )
        )

    # Left edge -> top-left corner
    ops.append(_line(x, y + tl_y))
    if tl_x > 0.0 and tl_y > 0.0:
        ops.append(
            _curve(
                x,
                y + tl_y * (1.0 - _KAPPA),
                x + tl_x * (1.0 - _KAPPA),
                y,
                x + tl_x,
                y,
            )
        )

    ops.append("h W n")

    with pdf.local_context():
        pdf._out("\n".join(ops))
        yield


def compute_cover_rect(
    box_x: float,
    box_y: float,
    box_w: float,
    box_h: float,
    img_w: float,
    img_h: float,
) -> tuple[float, float, float, float]:
    """Compute centered ``cover`` draw rect ``(x, y, w, h)`` preserving aspect ratio."""
    if img_w <= 0.0 or img_h <= 0.0 or box_w <= 0.0 or box_h <= 0.0:
        return (box_x, box_y, box_w, box_h)
    scale = max(box_w / img_w, box_h / img_h)
    draw_w = img_w * scale
    draw_h = img_h * scale
    draw_x = box_x + (box_w - draw_w) / 2.0
    draw_y = box_y + (box_h - draw_h) / 2.0
    return (draw_x, draw_y, draw_w, draw_h)
