"""
pypdfpatra.rendering.borders
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
CSS border painter (solid, dashed, dotted, double, ridge, groove, inset, outset).
"""

from __future__ import annotations

import fpdf

from pypdfpatra.colors import parse_color
from pypdfpatra.defaults import DEFAULT_COLOR, PAGE_HEIGHT
from pypdfpatra.rendering.backend import ensure_page, get_page_margins


def _get_shades(
    base_rgb: tuple[int, int, int],
) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    def clamp(c: int) -> int:
        return max(0, min(255, int(c)))

    r, g, b = base_rgb
    light = (clamp(r + 50), clamp(g + 50), clamp(b + 50))
    dark = (clamp(r - 50), clamp(g - 50), clamp(b - 50))
    return light, dark


def draw_borders(
    pdf: fpdf.FPDF,
    style: dict,
    border_top: float,
    border_bottom: float,
    border_left: float,
    border_right: float,
    border_box_x: float,
    border_box_y: float,
    border_box_w: float,
    border_box_h: float,
    page_rules: list | None = None,
    page_names: dict | None = None,
    skip_clipping: bool = False,
) -> None:
    """Paint element borders with styles: solid, dashed, dotted, double, 3D."""
    if (
        border_top <= 0
        and border_bottom <= 0
        and border_left <= 0
        and border_right <= 0
    ):
        return
    if style.get("visibility") == "hidden":
        return

    # Use butt caps (0 J) so borders meet precisely at corners.
    pdf._out("0 J")

    def half(w: float) -> float:
        return w / 2.0

    edges = [
        (
            "top",
            border_top,
            border_box_x,
            border_box_y + half(border_top),
            border_box_x + border_box_w,
            border_box_y + half(border_top),
        ),
        (
            "bottom",
            border_bottom,
            border_box_x,
            border_box_y + border_box_h - half(border_bottom),
            border_box_x + border_box_w,
            border_box_y + border_box_h - half(border_bottom),
        ),
        (
            "left",
            border_left,
            border_box_x + half(border_left),
            border_box_y + border_top,
            border_box_x + half(border_left),
            border_box_y + border_box_h - border_bottom,
        ),
        (
            "right",
            border_right,
            border_box_x + border_box_w - half(border_right),
            border_box_y + border_top,
            border_box_x + border_box_w - half(border_right),
            border_box_y + border_box_h - border_bottom,
        ),
    ]

    for edge, b_w, line_x1, line_y1, line_x2, line_y2 in edges:
        border_style = style.get(
            f"border-{edge}-style", style.get("border-style", "solid")
        )
        if b_w <= 0 or border_style in ("none", "hidden"):
            continue

        color_str = style.get(
            f"border-{edge}-color", style.get("border-color", DEFAULT_COLOR)
        )
        rgb = parse_color(color_str)
        if rgb is None:
            continue
        r, g, b = rgb

        start_page = int(line_y1 / PAGE_HEIGHT)
        end_page = int(line_y2 / PAGE_HEIGHT)

        if skip_clipping:
            pages_to_draw = [pdf.page - 1]
        else:
            pages_to_draw = range(start_page, end_page + 1)

        light, dark = _get_shades((r, g, b))

        for p in pages_to_draw:
            if not getattr(pdf, "_suppress_page_jump", False):
                ensure_page(pdf, p, page_rules=page_rules, page_names=page_names)
            pdf.set_draw_color(r, g, b)
            pdf.set_line_width(b_w)

            if skip_clipping:
                p_y1 = line_y1 % PAGE_HEIGHT
                p_y2 = line_y2 % PAGE_HEIGHT
            else:
                p_y1 = line_y1 - (p * PAGE_HEIGHT)
                p_y2 = line_y2 - (p * PAGE_HEIGHT)

            if not skip_clipping:
                mt, mb, _ml, _mr = get_page_margins(pdf, p, page_rules, page_names)
                is_in_flow = style.get("position", "static") not in (
                    "absolute",
                    "fixed",
                )
                limit_top = mt if is_in_flow else 0.0
                limit_bottom = (PAGE_HEIGHT - mb) if is_in_flow else PAGE_HEIGHT

                p_y1 = max(limit_top, min(limit_bottom, p_y1))
                p_y2 = max(limit_top, min(limit_bottom, p_y2))

            if p_y1 == p_y2 and edge in ("left", "right"):
                continue

            if not skip_clipping:
                if edge == "top" and p != start_page:
                    continue
                if edge == "bottom" and p != end_page:
                    continue

            def _draw_line(x1, y1, x2, y2, color_rgb=None, width=None):
                if color_rgb:
                    pdf.set_draw_color(*color_rgb)
                if width is not None:
                    pdf.set_line_width(width)
                pdf.line(x1, y1, x2, y2)

            if border_style == "dashed":
                pdf.set_dash_pattern(dash=b_w * 3, gap=b_w * 2)
                _draw_line(line_x1, p_y1, line_x2, p_y2)
                pdf.set_dash_pattern()
            elif border_style == "dotted":
                pdf.set_dash_pattern(dash=b_w, gap=b_w)
                _draw_line(line_x1, p_y1, line_x2, p_y2)
                pdf.set_dash_pattern()
            elif border_style == "double":
                third = b_w / 3.0
                offset = third
                if edge in ("top", "bottom"):
                    _draw_line(
                        line_x1, p_y1 - offset, line_x2, p_y2 - offset, width=third
                    )
                    _draw_line(
                        line_x1, p_y1 + offset, line_x2, p_y2 + offset, width=third
                    )
                else:
                    _draw_line(
                        line_x1 - offset, p_y1, line_x2 - offset, p_y2, width=third
                    )
                    _draw_line(
                        line_x1 + offset, p_y1, line_x2 + offset, p_y2, width=third
                    )
            elif border_style in ("ridge", "groove"):
                half_w = b_w / 2.0
                off = half_w / 2.0
                is_ridge = border_style == "ridge"
                c1 = light if is_ridge else dark
                c2 = dark if is_ridge else light
                if edge not in ("top", "left"):
                    c1, c2 = c2, c1

                if edge in ("top", "bottom"):
                    _draw_line(
                        line_x1,
                        p_y1 - off,
                        line_x2,
                        p_y2 - off,
                        color_rgb=c1,
                        width=half_w,
                    )
                    _draw_line(
                        line_x1,
                        p_y1 + off,
                        line_x2,
                        p_y2 + off,
                        color_rgb=c2,
                        width=half_w,
                    )
                else:
                    _draw_line(
                        line_x1 - off,
                        p_y1,
                        line_x2 - off,
                        p_y2,
                        color_rgb=c1,
                        width=half_w,
                    )
                    _draw_line(
                        line_x1 + off,
                        p_y1,
                        line_x2 + off,
                        p_y2,
                        color_rgb=c2,
                        width=half_w,
                    )
            elif border_style in ("inset", "outset"):
                is_inset = border_style == "inset"
                shade = (
                    dark
                    if (is_inset and edge in ("top", "left"))
                    or (not is_inset and edge in ("bottom", "right"))
                    else light
                )
                _draw_line(line_x1, p_y1, line_x2, p_y2, color_rgb=shade)
            else:
                _draw_line(line_x1, p_y1, line_x2, p_y2)

    pdf.set_line_width(0.2)
    pdf.set_draw_color(0, 0, 0)
    pdf._out("2 J")
