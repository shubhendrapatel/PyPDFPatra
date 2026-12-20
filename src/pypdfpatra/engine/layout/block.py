"""
pypdfpatra.engine.layout.block
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
W3C Block Formatting Context (BFC) implementation.

Lays out boxes vertically according to the CSS2.1 Section 9.4.1 specification.
Accepts a Box (part of the Render Tree) and calculates geometry.
"""

from __future__ import annotations

import math

from pypdfpatra.engine.page import (
    PageGeometryTracker,
    get_page_tracker,
    reset_active_page_tracker,
    set_active_page_tracker,
)
from pypdfpatra.engine.styling.utils import parse_css_length, parse_font_size
from pypdfpatra.engine.tree import (
    AnonymousBlockBox,
    BlockBox,
    Box,
    ImageBox,
    InlineBlockBox,
    InlineBox,
    TextBox,
)

from .common import PosCB
from .floats import FloatManager
from .positioning import (
    get_outer_height as _get_outer_height,
    get_outer_width as _get_outer_width,
    layout_positioned_children as _layout_positioned_children,
)

__all__ = [
    "FloatManager",
    "layout_block_context",
    "_get_outer_height",
    "_get_outer_width",
    "_layout_positioned_children",
    "_parse_length",
    "_resolve_box_geometry",
]


def _parse_length(
    value: str,
    parent_value: float,
    default_auto: float | None = 0.0,
    font_size: float = 12.0,
    root_font_size: float = 12.0,
) -> float | None:
    """Delegate to canonical CSS length parser in styling.utils."""
    return parse_css_length(
        value,
        parent_value=parent_value,
        default_auto=default_auto,
        font_size=font_size,
        root_font_size=root_font_size,
    )


def _resolve_box_geometry(
    box: Box,
    aw: float,
    style: dict,
    pos_cb: PosCB = None,
    root_font_size: float = 12.0,
) -> tuple[str, float]:
    """Resolves margin, padding, border, and width metrics."""
    # W3C: For fixed-position elements, ALL percentage-based lengths resolve
    # against the viewport (full page dimensions), not the parent's cb_w.
    if box.position == "fixed":
        from pypdfpatra.engine.context import get_page_dimensions

        aw, _ = get_page_dimensions()

    # Resolve font-size for 'em' units using the canonical parser
    font_size = parse_font_size(
        style.get("font-size", "12pt"),
        base_size=12.0,
        root_font_size=root_font_size,
    )

    # Parse spacing.
    margin_top = _parse_length(
        style.get("margin-top", "0px"),
        aw,
        font_size=font_size,
        root_font_size=root_font_size,
    )
    margin_bottom = _parse_length(
        style.get("margin-bottom", "0px"),
        aw,
        font_size=font_size,
        root_font_size=root_font_size,
    )

    margin_left_str = style.get("margin-left", "0px").strip().lower()
    margin_right_str = style.get("margin-right", "0px").strip().lower()

    margin_left = _parse_length(
        margin_left_str, aw, font_size=font_size, root_font_size=root_font_size
    )
    margin_right = _parse_length(
        margin_right_str, aw, font_size=font_size, root_font_size=root_font_size
    )

    padding_top = _parse_length(
        style.get("padding-top", "0px"),
        aw,
        font_size=font_size,
        root_font_size=root_font_size,
    )
    padding_bottom = _parse_length(
        style.get("padding-bottom", "0px"),
        aw,
        font_size=font_size,
        root_font_size=root_font_size,
    )
    padding_left = _parse_length(
        style.get("padding-left", "0px"),
        aw,
        font_size=font_size,
        root_font_size=root_font_size,
    )
    padding_right = _parse_length(
        style.get("padding-right", "0px"),
        aw,
        font_size=font_size,
        root_font_size=root_font_size,
    )

    border_top = _parse_length(
        style.get("border-top-width", "0px"),
        aw,
        font_size=font_size,
        root_font_size=root_font_size,
    )
    border_bottom = _parse_length(
        style.get("border-bottom-width", "0px"),
        aw,
        font_size=font_size,
        root_font_size=root_font_size,
    )
    border_left = _parse_length(
        style.get("border-left-width", "0px"),
        aw,
        font_size=font_size,
        root_font_size=root_font_size,
    )
    border_right = _parse_length(
        style.get("border-right-width", "0px"),
        aw,
        font_size=font_size,
        root_font_size=root_font_size,
    )

    if style.get("border-top-style", "none") in ("none", "hidden"):
        border_top = 0.0
    if style.get("border-bottom-style", "none") in ("none", "hidden"):
        border_bottom = 0.0
    if style.get("border-left-style", "none") in ("none", "hidden"):
        border_left = 0.0
    if style.get("border-right-style", "none") in ("none", "hidden"):
        border_right = 0.0

    box.border_top = border_top
    box.border_bottom = border_bottom
    box.border_left = border_left
    box.border_right = border_right

    # --- W3C Width Calculation ---
    box_sizing = style.get("box-sizing", "content-box").strip().lower()
    css_width_str = style.get("width", "auto").strip().lower()
    css_width = _parse_length(
        css_width_str,
        aw,
        default_auto=None,
        font_size=font_size,
        root_font_size=root_font_size,
    )

    if css_width is not None:
        if box_sizing == "border-box":
            box.w = max(
                0.0,
                css_width - padding_left - padding_right - border_left - border_right,
            )
        else:  # content-box
            box.w = css_width

        # W3C auto margin calculation for centering
        remaining_w = aw - (
            box.w + padding_left + padding_right + border_left + border_right
        )
        if remaining_w > 0:
            if margin_left_str == "auto" and margin_right_str == "auto":
                margin_left = remaining_w / 2.0
                margin_right = remaining_w / 2.0
            elif margin_left_str == "auto":
                margin_left = remaining_w - margin_right
            elif margin_right_str == "auto":
                margin_right = remaining_w - margin_left
    else:
        # width: auto
        box.w = max(
            0.0,
            aw
            - margin_left
            - margin_right
            - padding_left
            - padding_right
            - border_left
            - border_right,
        )

    box.margin_top = margin_top
    box.margin_bottom = margin_bottom
    box.margin_left = margin_left
    box.margin_right = margin_right
    box.padding_top = padding_top
    box.padding_bottom = padding_bottom
    box.padding_left = padding_left
    box.padding_right = padding_right

    # Positioning (Phase 9)
    box.top = _parse_length(
        style.get("top", "nan"),
        aw,
        default_auto=float("nan"),
        root_font_size=root_font_size,
    )
    box.bottom = _parse_length(
        style.get("bottom", "nan"),
        aw,
        default_auto=float("nan"),
        root_font_size=root_font_size,
    )
    box.left = _parse_length(
        style.get("left", "nan"),
        aw,
        default_auto=float("nan"),
        root_font_size=root_font_size,
    )
    box.right = _parse_length(
        style.get("right", "nan"),
        aw,
        default_auto=float("nan"),
        root_font_size=root_font_size,
    )

    # --- W3C Absolute/Fixed Dimension Calculation (CSS2.1 10.3.7 & 10.6.4) ---
    if (box.position == "absolute" or box.position == "fixed") and pos_cb is not None:
        # Use viewport for fixed positioning stretching
        if box.position == "fixed":
            from pypdfpatra.engine.context import get_page_dimensions

            pcb_w, pcb_h = get_page_dimensions()
        else:
            pcb_w, pcb_h = pos_cb.w, pos_cb.h

        # Width calculation
        if math.isnan(box.w) or css_width_str == "auto":
            if not math.isnan(box.left) and not math.isnan(box.right):
                # Stretching width
                total_horizontal_box = pcb_w - box.left - box.right
                # Width is total minus horizontal padding/borders/margins
                extra_w = (
                    padding_left
                    + padding_right
                    + border_left
                    + border_right
                    + margin_left
                    + margin_right
                )
                box.w = max(0.0, total_horizontal_box - extra_w)

        # Height calculation (Preliminary based on offsets)
        if not math.isnan(box.top) and not math.isnan(box.bottom):
            total_vertical_box = pcb_h - box.top - box.bottom
            extra_h = (
                padding_top
                + padding_bottom
                + border_top
                + border_bottom
                + margin_top
                + margin_bottom
            )
            box.h = max(0.0, total_vertical_box - extra_h)

    return box_sizing, css_width, margin_top, margin_bottom


def _resolve_image_box_size(
    image_box: ImageBox,
    containing_w: float,
    style: dict,
    root_font_size: float = 12.0,
    clamp_to_container: bool = True,
) -> None:
    """Resolve content width, height, and auto horizontal margins for an ImageBox.

    Applies CSS ``width``, ``height``, ``max-width``, HTML dimension attributes,
    intrinsic aspect-ratio scaling, and ``margin: auto`` horizontal centering.
    """
    font_size = parse_font_size(
        style.get("font-size", "12pt"),
        base_size=12.0,
        root_font_size=root_font_size,
    )
    css_width = _parse_length(
        style.get("width", "auto"),
        containing_w,
        default_auto=None,
        font_size=font_size,
        root_font_size=root_font_size,
    )
    css_height = _parse_length(
        style.get("height", "auto"),
        containing_w,
        default_auto=None,
        font_size=font_size,
        root_font_size=root_font_size,
    )

    has_explicit_css_width = css_width is not None
    has_explicit_css_height = css_height is not None

    # Fallback to HTML width/height attributes when CSS dimensions are auto
    node_props = getattr(image_box.node, "props", {}) if image_box.node else {}
    if css_width is None and node_props.get("width"):
        try:
            css_width = float(str(node_props["width"]).replace("px", "").strip())
        except ValueError:
            pass
    if css_height is None and node_props.get("height"):
        try:
            css_height = float(str(node_props["height"]).replace("px", "").strip())
        except ValueError:
            pass

    img_w = image_box.image_w
    img_h = image_box.image_h

    if css_width is not None and css_height is not None:
        w, h = css_width, css_height
    elif css_width is not None:
        w = css_width
        h = (img_h * (w / img_w)) if img_w > 0 else w
    elif css_height is not None:
        h = css_height
        w = (img_w * (h / img_h)) if img_h > 0 else h
    else:
        w = img_w
        h = img_h

    # Respect CSS max-width while preserving aspect ratio when CSS height is auto
    max_w_str = style.get("max-width", "none").strip().lower()
    if max_w_str not in ("none", "auto", ""):
        max_w = _parse_length(
            max_w_str,
            containing_w,
            default_auto=None,
            font_size=font_size,
            root_font_size=root_font_size,
        )
        if max_w is not None and max_w >= 0.0 and w > max_w:
            if not has_explicit_css_height and w > 0:
                h *= max_w / w
            w = max_w

    # Prevent auto-sized flow images from overflowing their containing block
    if (
        clamp_to_container
        and not has_explicit_css_width
        and containing_w > 0
        and w > containing_w
    ):
        if not has_explicit_css_height and w > 0:
            h *= containing_w / w
        w = containing_w

    image_box.w = max(0.0, w)
    image_box.h = max(0.0, h)

    # Re-apply W3C auto horizontal margins based on resolved replaced width
    margin_left_str = style.get("margin-left", "0px").strip().lower()
    margin_right_str = style.get("margin-right", "0px").strip().lower()
    if margin_left_str == "auto" or margin_right_str == "auto":
        remaining_w = containing_w - (
            image_box.w
            + image_box.padding_left
            + image_box.padding_right
            + image_box.border_left
            + image_box.border_right
        )
        if remaining_w > 0:
            if margin_left_str == "auto" and margin_right_str == "auto":
                image_box.margin_left = remaining_w / 2.0
                image_box.margin_right = remaining_w / 2.0
            elif margin_left_str == "auto":
                image_box.margin_left = max(0.0, remaining_w - image_box.margin_right)
            elif margin_right_str == "auto":
                image_box.margin_right = max(0.0, remaining_w - image_box.margin_left)


def _measure_laid_out_content_width(box: Box) -> float:
    """Measure the shrink-to-fit content width of a laid-out block box."""
    origin_x = box.x
    max_right = origin_x
    stack = list(getattr(box, "children", None) or [])
    while stack:
        cur = stack.pop()
        if cur is None:
            continue
        cur_children = getattr(cur, "children", None)
        if not cur_children:
            # Leaf box (TextBox, ImageBox, MarkerBox, or empty styled box)
            right_edge = (
                cur.x
                + cur.w
                + getattr(cur, "padding_right", 0.0)
                + getattr(cur, "border_right", 0.0)
                + getattr(cur, "margin_right", 0.0)
            )
            if right_edge > max_right:
                max_right = right_edge
        else:
            stack.extend(cur_children)
    return max(0.0, max_right - origin_x)


def _wrap_inline_children(box: Box) -> None:
    """Pass 1: Wrap contiguous inline/text boxes into W3C anonymous block boxes"""
    new_children = []
    current_anonymous_block = None

    for child_box in box.children:
        # Block-level or out-of-flow ImageBoxes participate directly in BFC /
        # positioned layout rather than being wrapped in an inline run.
        is_inline_image = (
            child_box.__class__.__name__ == "ImageBox"
            and child_box.position not in ("absolute", "fixed")
            and (
                getattr(child_box.node, "style", {})
                .get("display", "inline")
                .strip()
                .lower()
                != "block"
            )
        )
        if (
            isinstance(child_box, (InlineBox, TextBox, InlineBlockBox))
            or is_inline_image
            or child_box.__class__.__name__ == "LineBox"
        ):
            if current_anonymous_block is None:
                current_anonymous_block = AnonymousBlockBox(node=None)
                current_anonymous_block.margin_top = (
                    current_anonymous_block.margin_bottom
                ) = 0.0
                current_anonymous_block.margin_left = (
                    current_anonymous_block.margin_right
                ) = 0.0
                current_anonymous_block.padding_top = (
                    current_anonymous_block.padding_bottom
                ) = 0.0
                current_anonymous_block.padding_left = (
                    current_anonymous_block.padding_right
                ) = 0.0
                new_children.append(current_anonymous_block)
            current_anonymous_block.children.append(child_box)
        else:
            current_anonymous_block = None
            new_children.append(child_box)

    box.children = new_children


def _layout_block_children(
    box: Box,
    content_x: float,
    content_y: float,
    pos_cb: PosCB = None,
    root_font_size: float = 12.0,
    current_page_name: str = "default",
    page_map: dict | None = None,
    page_rules: list | None = None,
    is_root: bool = False,
    float_manager: FloatManager | None = None,
    page_tracker: PageGeometryTracker | None = None,
) -> tuple[float, str]:
    style = getattr(box.node, "style", {}) if box.node else {}
    display = style.get("display", "block").strip().lower()

    if page_tracker is None:
        page_tracker = get_page_tracker(page_rules, page_map)

    if display == "flex":
        from .flex import layout_flex_context

        flex_y, flex_page = layout_flex_context(
            box,
            content_x,
            content_y,
            box.w,
            pos_cb=pos_cb,
            root_font_size=root_font_size,
            current_page_name=current_page_name,
            page_rules=page_rules,
            page_tracker=page_tracker,
        )
        return flex_y, flex_page

    if float_manager is None or is_root:
        float_manager = FloatManager()

    current_border_box_bottom = content_y
    if pos_cb and pos_cb.is_icb:
        initial_page = page_tracker.page_for_y(
            current_border_box_bottom, current_page_name
        )
        if current_border_box_bottom < initial_page.content_top:
            current_border_box_bottom = initial_page.content_top

    prev_margin_bottom = 0.0
    first_child = True
    # Remember the enclosing container's page name so a sibling's named page
    # (e.g. ``h2 { page: clean; }``) does not leak onto subsequent overflow pages
    # or following sibling sections.
    container_page_name = current_page_name

    # Use a running horizontal baseline that can change per page
    current_content_x = content_x
    current_cb_w = box.w

    for child_box in box.children:
        # Phase 9: Remove absolute/fixed from flow, but record the child's
        # static flow Y so positioning.py resolves its containing page accurately.
        if child_box.position in ("absolute", "fixed"):
            child_box.y = current_border_box_bottom
            continue

        # Handle Clearance
        if child_box.clear_mode != "none":
            clear_y = float_manager.get_clearance_y(child_box.clear_mode)
            current_border_box_bottom = max(current_border_box_bottom, clear_y)

        # Pagination: Determine the current page band and boundaries.
        curr_page = page_tracker.page_for_y(
            current_border_box_bottom, current_page_name
        )
        current_page_idx = curr_page.page_index
        mt = curr_page.margin_top

        # If we are in the main document flow (ICB) AND at a page boundary,
        # ensure content does not start above top margin.
        if (
            pos_cb
            and pos_cb.is_icb
            and getattr(box, "position", "static") == "static"
        ):
            if current_border_box_bottom < curr_page.content_top:
                current_border_box_bottom = curr_page.content_top

        page_boundary = curr_page.content_bottom

        if (
            isinstance(child_box, AnonymousBlockBox)
            or child_box.__class__.__name__ == "LineBox"
        ):
            # Establish Inline Formatting Context (IFC) for this block
            from .inline import layout_inline_context

            child_box.x = current_content_x
            child_box.y = current_border_box_bottom
            child_box.w = current_cb_w

            style = getattr(box.node, "style", {}) if box.node else {}
            text_align = style.get("text-align", "left").strip().lower()

            layout_inline_context(
                child_box,
                current_content_x,
                current_border_box_bottom,
                current_cb_w,
                text_align,
                root_font_size=root_font_size,
                current_page_name=current_page_name,
                page_rules=page_rules,
                float_manager=float_manager,
                page_tracker=page_tracker,
            )
            child_box.page_name = current_page_name

            current_border_box_bottom = child_box.y + child_box.h
            prev_margin_bottom = 0.0
            first_child = False

        elif (
            isinstance(child_box, (BlockBox, ImageBox))
            or child_box.__class__.__name__ == "TableBox"
        ):
            from .table import layout_table_context

            child_style = getattr(child_box.node, "style", {}) if child_box.node else {}
            # Support CSS2.1 page-break-before and CSS3 break-before
            break_before = (
                child_style.get("break-before")
                or child_style.get("page-break-before")
                or "auto"
            ).strip().lower()

            # W3C CSS Paged Media §6.2: named ``page`` applies to the element
            # and its descendants, not to following siblings (whose default is
            # the enclosing container's page name).
            child_page_prop = child_style.get("page")
            if child_page_prop is not None:
                parsed_page = child_page_prop.strip().lower()
                next_page_name = "default" if parsed_page == "auto" else parsed_page
                page_name_changed = next_page_name != current_page_name
            else:
                next_page_name = container_page_name
                page_name_changed = False

            force_break = break_before in ("always", "page", "left", "right")
            # True when no preceding content has been laid out on this page yet
            # (handles both fresh post-break pages and body/section top padding).
            at_page_top = first_child and (
                abs(current_border_box_bottom - curr_page.content_top) < 1.0
                or abs(current_border_box_bottom - content_y) < 1.0
            )
            if page_name_changed:
                current_page_name = next_page_name
                if at_page_top and not force_break:
                    # Already at the top of an empty/fresh page: apply the named
                    # page style to this page instead of inserting a blank page.
                    prev_page = curr_page
                    curr_page = page_tracker.set_page_name(
                        current_page_idx, current_page_name
                    )
                    current_border_box_bottom = curr_page.content_top
                    mt = curr_page.margin_top
                    page_boundary = curr_page.content_bottom
                    if pos_cb and pos_cb.is_icb:
                        current_content_x += (
                            curr_page.margin_left - prev_page.margin_left
                        )
                        current_cb_w += (
                            curr_page.content_width - prev_page.content_width
                        )
                else:
                    force_break = True
            else:
                current_page_name = next_page_name

            if force_break:
                prev_page = curr_page
                next_page = page_tracker.next_page(
                    current_page_idx,
                    current_page_name,
                    force_name=page_name_changed,
                )
                # Recto/verso parity breaks (0-indexed: even idx = odd/right page)
                if break_before == "right" and next_page.page_index % 2 != 0:
                    next_page = page_tracker.next_page(
                        next_page.page_index,
                        current_page_name,
                        force_name=page_name_changed,
                    )
                elif break_before == "left" and next_page.page_index % 2 == 0:
                    next_page = page_tracker.next_page(
                        next_page.page_index,
                        current_page_name,
                        force_name=page_name_changed,
                    )
                current_border_box_bottom = next_page.content_top
                curr_page = next_page
                current_page_idx = curr_page.page_index
                mt = curr_page.margin_top
                page_boundary = curr_page.content_bottom

                # Adjust horizontal baselines by page-margin & page-width deltas
                # so nested containers preserve ancestor insets while adapting
                # to portrait/landscape or per-page margin changes.
                if pos_cb and pos_cb.is_icb:
                    delta_ml = next_page.margin_left - prev_page.margin_left
                    delta_w = next_page.content_width - prev_page.content_width
                    current_content_x += delta_ml
                    current_cb_w += delta_w
                # Forced breaks reset margin collapsing
                prev_margin_bottom = 0.0
                first_child = True

            curr_page = page_tracker.page_for_y(
                current_border_box_bottom, current_page_name
            )
            current_page_idx = curr_page.page_index
            mt = curr_page.margin_top
            page_boundary = curr_page.content_bottom
            if page_map is not None and (
                child_page_prop is not None or current_page_idx not in page_map
            ):
                page_map[current_page_idx] = current_page_name
            child_box.page_name = (
                page_map.get(current_page_idx, current_page_name)
                if page_map is not None
                else current_page_name
            )

            # Phase 10: Clearance (CSS2.1 9.5.2)
            if child_box.clear_mode != "none":
                clear_y = float_manager.get_clearance_y(child_box.clear_mode)
                if clear_y > current_border_box_bottom:
                    current_border_box_bottom = clear_y

            child_mt = _parse_length(
                child_style.get("margin-top", "0px"),
                current_cb_w,
                root_font_size=root_font_size,
            )
            # ... existing margin collapse logic ...
            if first_child:
                collapsed_margin = child_mt
            else:
                collapsed_margin = max(prev_margin_bottom, child_mt)

            child_margin_box_y = current_border_box_bottom + collapsed_margin - child_mt

            is_atomic = (
                child_box.__class__.__name__ in ("ImageBox", "TableBox")
                or child_style.get("page-break-inside") == "avoid"
            )

            if is_atomic:
                _, predicted_w, _, _ = _resolve_box_geometry(
                    child_box, current_cb_w, child_style, root_font_size=root_font_size
                )
                if child_box.__class__.__name__ == "ImageBox":
                    _resolve_image_box_size(
                        child_box,
                        current_cb_w,
                        child_style,
                        root_font_size=root_font_size,
                    )
                    predicted_h = child_box.h
                else:
                    css_h = _parse_length(
                        child_style.get("height", "auto"),
                        current_cb_w,
                        default_auto=None,
                        root_font_size=root_font_size,
                    )
                    predicted_h = css_h if css_h is not None else 0.0
                total_h = (
                    predicted_h
                    + child_box.padding_top
                    + child_box.padding_bottom
                    + child_box.border_top
                    + child_box.border_bottom
                )

                local_child_y = child_margin_box_y - curr_page.virtual_y_start
                if (
                    child_margin_box_y + total_h > page_boundary
                    and local_child_y > mt + 5
                ):
                    prev_page = curr_page
                    next_page = page_tracker.next_page(
                        current_page_idx, current_page_name
                    )
                    current_border_box_bottom = next_page.content_top
                    curr_page = next_page
                    current_page_idx = curr_page.page_index

                    if pos_cb and pos_cb.is_icb:
                        delta_ml = next_page.margin_left - prev_page.margin_left
                        delta_w = next_page.content_width - prev_page.content_width
                        current_content_x += delta_ml
                        current_cb_w += delta_w

                    child_margin_box_y = (
                        current_border_box_bottom + collapsed_margin - child_mt
                    )
            else:
                # Predictive break for normal blocks: only if they have content
                has_content = child_box.children or getattr(
                    child_box.node, "pseudos", {}
                )
                if has_content and child_margin_box_y + 15 > page_boundary:
                    prev_page = curr_page
                    next_page = page_tracker.next_page(
                        current_page_idx, current_page_name
                    )
                    current_border_box_bottom = next_page.content_top
                    curr_page = next_page
                    current_page_idx = curr_page.page_index

                    if pos_cb and pos_cb.is_icb:
                        delta_ml = next_page.margin_left - prev_page.margin_left
                        delta_w = next_page.content_width - prev_page.content_width
                        current_content_x += delta_ml
                        current_cb_w += delta_w

                    child_margin_box_y = (
                        current_border_box_bottom + collapsed_margin - child_mt
                    )

            if child_box.__class__.__name__ == "TableBox":
                layout_table_context(
                    child_box,
                    current_content_x,
                    child_margin_box_y,
                    current_cb_w,
                    root_font_size=root_font_size,
                    current_page_name=current_page_name,
                    page_rules=page_rules,
                    pos_cb=pos_cb,
                    page_tracker=page_tracker,
                )
            elif child_box.__class__.__name__ == "ImageBox":
                _resolve_box_geometry(
                    child_box, current_cb_w, child_style, root_font_size=root_font_size
                )
                _resolve_image_box_size(
                    child_box,
                    current_cb_w,
                    child_style,
                    root_font_size=root_font_size,
                )
                child_box.x = (
                    current_content_x
                    + child_box.margin_left
                    + child_box.border_left
                    + child_box.padding_left
                )
                child_box.y = (
                    child_margin_box_y
                    + child_box.margin_top
                    + child_box.border_top
                    + child_box.padding_top
                )
            else:
                # If it's a float, pre-calculate its width to determine target x
                target_x = current_content_x
                float_is_auto_width = False
                if child_box.float_mode != "none":
                    _, float_css_w, _, _ = _resolve_box_geometry(
                        child_box,
                        current_cb_w,
                        child_style,
                        root_font_size=root_font_size,
                    )
                    float_is_auto_width = float_css_w is None
                    total_w = (
                        child_box.margin_left
                        + child_box.border_left
                        + child_box.padding_left
                        + child_box.w
                        + child_box.padding_right
                        + child_box.border_right
                        + child_box.margin_right
                    )
                    if child_box.float_mode == "left":
                        target_x = current_content_x
                    else:  # right
                        target_x = current_content_x + current_cb_w - total_w
                else:
                    target_x = current_content_x

                # Phase 15: Establish a new FloatManager for BFCs (flex, tables, etc.)
                # to prevent property leakage from the parent context.
                is_child_bfc = (
                    child_style.get("display", "block").strip().lower()
                    in ("flex", "inline-block", "table-cell")
                    or child_box.float_mode != "none"
                    or child_box.position != "static"
                )

                child_float_manager = FloatManager() if is_child_bfc else float_manager

                _, current_page_name = layout_block_context(
                    child_box,
                    target_x,
                    child_margin_box_y,
                    current_cb_w,
                    pos_cb=pos_cb,
                    root_font_size=root_font_size,
                    current_page_name=current_page_name,
                    page_map=page_map,
                    page_rules=page_rules,
                    is_root=False,
                    float_manager=child_float_manager,
                    page_tracker=page_tracker,
                )

                # W3C CSS 2.1 §10.3.5: non-replaced floats with width: auto use
                # shrink-to-fit width rather than expanding to the full container.
                if child_box.float_mode != "none" and float_is_auto_width:
                    shrunk_w = _measure_laid_out_content_width(child_box)
                    if shrunk_w < child_box.w:
                        old_w = child_box.w
                        child_box.w = shrunk_w
                        if child_box.float_mode == "right":
                            from .inline import shift_box

                            shift_box(child_box, old_w - shrunk_w, 0.0)

            # If the child was a float, add it to manager (don't advance flow)
            if child_box.float_mode != "none":
                float_manager.add_float(child_box)
            else:
                current_border_box_bottom = (
                    child_box.y
                    + child_box.h
                    + child_box.padding_bottom
                    + child_box.border_bottom
                )
                prev_margin_bottom = child_box.margin_bottom
                first_child = False  # Ensure subsequent children aren't first_child

            # Phase 11 / CSS Fragmentation Level 3: page-break-after & break-after
            break_after = (
                child_style.get("break-after")
                or child_style.get("page-break-after")
                or "auto"
            ).strip().lower()
            if break_after in ("always", "page", "left", "right"):
                page_after = page_tracker.page_for_y(
                    current_border_box_bottom, current_page_name
                )
                next_page = page_tracker.next_page(
                    page_after.page_index, container_page_name, force_name=True
                )
                if break_after == "right" and next_page.page_index % 2 != 0:
                    next_page = page_tracker.next_page(
                        next_page.page_index, container_page_name, force_name=True
                    )
                elif break_after == "left" and next_page.page_index % 2 == 0:
                    next_page = page_tracker.next_page(
                        next_page.page_index, container_page_name, force_name=True
                    )
                current_border_box_bottom = next_page.content_top
                current_page_name = container_page_name
                prev_margin_bottom = 0.0
                first_child = True
                if pos_cb and pos_cb.is_icb:
                    delta_ml = next_page.margin_left - page_after.margin_left
                    delta_w = next_page.content_width - page_after.content_width
                    current_content_x += delta_ml
                    current_cb_w += delta_w

        elif child_box.__class__.__name__ == "MarkerBox":
            from pypdfpatra.engine.font_metrics import (
                get_line_height,
                measure_text,
                parse_font,
            )

            style = getattr(box.node, "style", {}) if box.node else {}
            family, fpdf_style, size = parse_font(style)

            content = child_box.text_content
            if content in ("__disc__", "__circle__", "__square__"):
                marker_w = size * 0.4
                marker_h = size * 0.4
                y_offset = (size * 0.8) - marker_h
            else:
                marker_w = measure_text(content, family, size, fpdf_style)
                marker_h = get_line_height(family, size, fpdf_style)
                y_offset = 0.0

            child_box.x = current_content_x - marker_w - 5.0
            child_box.y = current_border_box_bottom + y_offset
            child_box.w = marker_w
            child_box.h = marker_h

    return current_border_box_bottom, current_page_name


def layout_block_context(
    box: Box,
    cb_x: float,
    cb_y: float,
    cb_w: float,
    pos_cb: PosCB = None,
    override_w: float | None = None,
    override_h: float | None = None,
    root_font_size: float = 12.0,
    current_page_name: str = "default",
    page_map: dict | None = None,
    page_rules: list | None = None,
    is_root: bool = False,
    float_manager: FloatManager | None = None,
    page_tracker: PageGeometryTracker | None = None,
) -> tuple[float, str]:
    """
    Recursively calculates the CSS Box Model layout for a block element.
    """
    tracker_token = None
    if page_tracker is None:
        page_tracker = get_page_tracker(page_rules, page_map)
        if is_root:
            tracker_token = set_active_page_tracker(page_tracker)
    elif is_root:
        tracker_token = set_active_page_tracker(page_tracker)

    try:
        return _layout_block_context_impl(
            box=box,
            cb_x=cb_x,
            cb_y=cb_y,
            cb_w=cb_w,
            pos_cb=pos_cb,
            override_w=override_w,
            override_h=override_h,
            root_font_size=root_font_size,
            current_page_name=current_page_name,
            page_map=page_map,
            page_rules=page_rules,
            is_root=is_root,
            float_manager=float_manager,
            page_tracker=page_tracker,
        )
    finally:
        if tracker_token is not None:
            reset_active_page_tracker(tracker_token)


def _layout_block_context_impl(
    box: Box,
    cb_x: float,
    cb_y: float,
    cb_w: float,
    pos_cb: PosCB = None,
    override_w: float | None = None,
    override_h: float | None = None,
    root_font_size: float = 12.0,
    current_page_name: str = "default",
    page_map: dict | None = None,
    page_rules: list | None = None,
    is_root: bool = False,
    float_manager: FloatManager | None = None,
    page_tracker: PageGeometryTracker | None = None,
) -> tuple[float, str]:
    page0 = (
        page_tracker.get_page(0, current_page_name)
        if is_root
        else page_tracker.get_page(0)
    )
    if is_root:
        cb_y = max(cb_y, page0.margin_top)
    if pos_cb is None:
        pos_cb = PosCB(0.0, 0.0, page0.width, page0.height, is_icb=True)

    style = getattr(box.node, "style", {}) if box.node else {}
    box_sizing, css_width, mt, mb = _resolve_box_geometry(
        box, cb_w, style, pos_cb=pos_cb, root_font_size=root_font_size
    )
    box.page_name = current_page_name

    if override_w is not None:
        box.w = override_w

    css_height = _parse_length(
        style.get("height", "auto"),
        cb_w,
        default_auto=None,
        root_font_size=root_font_size,
    )
    if override_h is not None:
        css_height = override_h

    if css_height is not None:
        total_h = css_height
        if box_sizing == "content-box":
            total_h += (
                box.padding_top
                + box.padding_bottom
                + box.border_top
                + box.border_bottom
            )

        curr_page = page_tracker.page_for_y(cb_y, current_page_name)
        current_page_idx = curr_page.page_index

        # Update page_map if needed
        if page_map is not None:
            page_map[current_page_idx] = current_page_name

        local_cb_y = cb_y - curr_page.virtual_y_start
        if (
            cb_y + total_h > curr_page.content_bottom
            and local_cb_y > curr_page.margin_top + 5
        ):
            next_page = page_tracker.next_page(current_page_idx, current_page_name)
            cb_y = next_page.content_top

    box.x = cb_x
    box.y = cb_y
    # In PyPDFPatra content tree, box.x and box.y are the origin of the CONTENT
    # area, not the margin or border areas.
    content_x = box.x + box.margin_left + box.border_left + box.padding_left
    content_y = box.y + box.margin_top + box.border_top + box.padding_top

    # Store finalized content position. Subsequent children layout and drawing
    # will be relative to this content origin.
    box.x = content_x
    box.y = content_y

    current_border_box_bottom = content_y

    from pypdfpatra.engine.font_metrics import parse_font

    parse_font(style)

    # Determine the containing block for absolute children
    padding_x = cb_x + box.margin_left + box.border_left
    padding_y = cb_y + box.margin_top + box.border_top
    padding_w = box.w + box.padding_left + box.padding_right
    # padding_h is yet to be determined if height is auto

    # BFC check: Does this box exit the Initial Containing Block (ICB) flow?
    # Floats, inline-blocks, flex items, table cells, and positioned elements
    # establish new contexts that should not snap to page margins.
    is_bfc = (
        box.position != "static"
        or box.float_mode != "none"
        or style.get("display", "block").strip().lower()
        in ("inline-block", "table-cell", "flex")
    )

    if is_bfc:
        # This box establishes a new containing block / formatting context
        child_pos_cb = PosCB(padding_x, padding_y, padding_w, 0.0, is_icb=False)
    else:
        child_pos_cb = pos_cb

    _wrap_inline_children(box)

    current_border_box_bottom, current_page_name = _layout_block_children(
        box,
        content_x,
        current_border_box_bottom,
        pos_cb=child_pos_cb,
        root_font_size=root_font_size,
        current_page_name=current_page_name,
        page_map=page_map,
        page_rules=page_rules,
        is_root=is_root,
        float_manager=float_manager,
        page_tracker=page_tracker,
    )

    if css_height is not None:
        if box_sizing == "border-box":
            box.h = max(
                0.0,
                css_height
                - box.padding_top
                - box.padding_bottom
                - box.border_top
                - box.border_bottom,
            )
        else:
            box.h = css_height
    elif (
        box.position == "absolute"
        and not math.isnan(box.top)
        and not math.isnan(box.bottom)
    ):
        # Height was already set in _resolve_box_geometry based on offsets
        pass
    else:
        content_bottom = current_border_box_bottom
        box.h = max(0.0, content_bottom - box.y)

        if isinstance(box, TextBox) and box.h == 0:
            box.h = 20.0

    # Final padding height is now known
    padding_h = box.h + box.padding_top + box.padding_bottom

    # Update the child_pos_cb with the resolved height if this box is positioned
    if box.position != "static":
        final_pos_cb = PosCB(padding_x, padding_y, padding_w, padding_h)
    else:
        final_pos_cb = pos_cb

    # Phase 9: Relative Positioning Offset (Visual shift only)
    if box.position == "relative":
        from .inline import shift_box

        dx = 0.0
        dy = 0.0
        if not math.isnan(box.left):
            dx = box.left
        elif not math.isnan(box.right):
            dx = -box.right

        if not math.isnan(box.top):
            dy = box.top
        elif not math.isnan(box.bottom):
            dy = -box.bottom

        if dx != 0 or dy != 0:
            shift_box(box, dx, dy)

    # Phase 9: Absolute Positioning (Simplified: Relative to Container/Page)
    # W3C: Absolute containing block is the PADDING box of the nearest
    # positioned ancestor.
    _layout_positioned_children(
        box,
        final_pos_cb,
        root_font_size=root_font_size,
        current_page_name=current_page_name,
        page_rules=page_rules,
        page_tracker=page_tracker,
    )

    return current_border_box_bottom, current_page_name
