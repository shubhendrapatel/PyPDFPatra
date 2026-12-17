"""
pypdfpatra.rendering
~~~~~~~~~~~~~~~~~~~~
Modular PDF painting sub-package for PyPDFPatra.
"""

from .backend import ensure_page, get_page_margins, invalidate_fpdf_state
from .backgrounds import draw_background, draw_inline_backgrounds
from .borders import draw_borders
from .images import draw_image
from .page_chrome import (
    collect_fixed_boxes,
    draw_margin_boxes_for_page,
    draw_page_border,
    draw_page_border_for_page,
    draw_page_decorations,
    draw_page_decorations_for_page,
    draw_page_margin_boxes,
    register_anchors,
    register_page_anchors,
)
from .text import DEFAULT_RGB, draw_text

__all__ = [
    "DEFAULT_RGB",
    "collect_fixed_boxes",
    "draw_background",
    "draw_borders",
    "draw_image",
    "draw_inline_backgrounds",
    "draw_margin_boxes_for_page",
    "draw_page_border",
    "draw_page_border_for_page",
    "draw_page_decorations",
    "draw_page_decorations_for_page",
    "draw_page_margin_boxes",
    "draw_text",
    "ensure_page",
    "get_page_margins",
    "invalidate_fpdf_state",
    "register_anchors",
    "register_page_anchors",
]
