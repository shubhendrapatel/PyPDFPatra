"""
pypdfpatra.engine.layout.pagination
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Layout-time page fragmentation producing discrete ``PageBox`` trees in
page-local coordinates.

Design highlights:
- Single-page boxes (95%+ of a typical document) are localized **in-place**
  (subtracting ``page.virtual_y_start`` from each box's ``y`` once) without
  cloning, avoiding peak-memory doubling on large PDFs.
- Only multi-page container shells, repeating ``<thead>`` rows, and
  ``position: fixed`` subtrees are cloned (with deep-cloned child subtrees for
  duplicated headers and fixed elements so each page's boxes are independent).
- Out-of-flow (``position: fixed`` and ``position: absolute``) subtrees
  propagate an ``out_of_flow`` flag to all descendants so ``#text`` nodes
  inside fixed headers/footers are never clipped against page margins.
"""

from __future__ import annotations

import math

from pypdfpatra.engine.constants import (
    BOX_TYPE_IMAGE,
    BOX_TYPE_MARKER,
    BOX_TYPE_TABLE,
    BOX_TYPE_TEXT,
)
from pypdfpatra.engine.page import (
    PageGeometryTracker,
    PageRule,
    PageSpec,
    get_page_tracker,
    resolve_page_style,
)
from pypdfpatra.engine.tree import (
    AnonymousBlockBox,
    BlockBox,
    Box,
    ImageBox,
    InlineBlockBox,
    InlineBox,
    LineBox,
    MarkerBox,
    StyledBox,
    TableBox,
    TableCellBox,
    TableRowBox,
    TableRowGroupBox,
    TextBox,
)

__all__ = ["PageBox", "paginate_box_tree"]

# Tiny epsilon subtracted from border-box bottom so boxes ending right on a
# page boundary do not falsely spill onto the following page.
PAGE_BOUNDARY_EPSILON: float = 0.01

# Floating-point tolerance when checking whether an in-flow leaf stays within
# resolved @page top/bottom margins.
LEAF_MARGIN_TOLERANCE: float = 0.5

# Minimum child count on a multi-page container before pre-indexing children
# by intersecting page number.
MIN_CHILDREN_FOR_PAGE_BUCKETS: int = 4


# ---------------------------------------------------------------------------
# PageBox Model
# ---------------------------------------------------------------------------


class PageBox:
    """Discrete paginated page in page-local coordinates (0..width, 0..height)."""

    __slots__ = (
        "page_index",
        "page_name",
        "width",
        "height",
        "margin_top",
        "margin_bottom",
        "margin_left",
        "margin_right",
        "children",
        "fixed_children",
        "page_style",
        "inline_bg_regions",
    )

    def __init__(
        self,
        page_index: int,
        page_name: str,
        width: float,
        height: float,
        margin_top: float,
        margin_bottom: float,
        margin_left: float,
        margin_right: float,
        page_style: PageRule | None = None,
    ) -> None:
        self.page_index = page_index
        self.page_name = page_name
        self.width = width
        self.height = height
        self.margin_top = margin_top
        self.margin_bottom = margin_bottom
        self.margin_left = margin_left
        self.margin_right = margin_right
        self.children: list[Box] = []
        self.fixed_children: list[Box] = []
        self.page_style: PageRule = page_style if page_style is not None else PageRule()
        self.inline_bg_regions: dict[int, list[tuple[float, float, float, float]]] = {}

    @property
    def margins(self) -> tuple[float, float, float, float]:
        """Return ``(margin_top, margin_bottom, margin_left, margin_right)``."""
        return (
            self.margin_top,
            self.margin_bottom,
            self.margin_left,
            self.margin_right,
        )

    @property
    def content_width(self) -> float:
        """Usable content width inside ``margin_left`` and ``margin_right``."""
        return self.width - self.margin_left - self.margin_right

    @property
    def content_height(self) -> float:
        """Usable content height inside ``margin_top`` and ``margin_bottom``."""
        return self.height - self.margin_top - self.margin_bottom

    def __repr__(self) -> str:
        return (
            f"<PageBox idx={self.page_index} name={self.page_name!r} "
            f"{self.width}x{self.height} children={len(self.children)} "
            f"fixed={len(self.fixed_children)}>"
        )


# ---------------------------------------------------------------------------
# Box Cloning & Inline Background Localization
# ---------------------------------------------------------------------------


def _clone_box_shallow(box: Box) -> Box:
    """Create a shallow copy of any Cython ``Box`` / ``StyledBox`` subclass.

    Preserves all geometry, styling, positioning, and subclass-specific fields
    while leaving ``children`` empty (or ``None`` for leaf boxes).
    """
    cls = type(box)
    if cls is TextBox:
        clone = TextBox(box.text_content, box.node)
    elif cls is MarkerBox:
        clone = MarkerBox(box.text_content, box.node)
    elif cls is ImageBox:
        clone = ImageBox(box.img_src, box.image_w, box.image_h, box.alt_text, box.node)
    elif cls is LineBox:
        clone = LineBox(box.node)
    elif cls is AnonymousBlockBox:
        clone = AnonymousBlockBox(box.node)
    elif cls is BlockBox:
        clone = BlockBox(box.node)
    elif cls is InlineBox:
        clone = InlineBox(box.node)
        clone._inline_bg_regions = list(box._inline_bg_regions)
    elif cls is InlineBlockBox:
        clone = InlineBlockBox(box.node)
    elif cls is TableBox:
        clone = TableBox(box.node)
        clone.thead_rows = []
    elif cls is TableRowGroupBox:
        clone = TableRowGroupBox(box.node)
    elif cls is TableRowBox:
        clone = TableRowBox(box.node)
    elif cls is TableCellBox:
        clone = TableCellBox(box.node)
    elif isinstance(box, StyledBox):
        clone = StyledBox(box.node, init_children=box.children is not None)
    else:
        clone = Box(box.node, init_children=box.children is not None)

    clone.x = box.x
    clone.y = box.y
    clone.w = box.w
    clone.h = box.h
    clone.computed_font = box.computed_font
    clone.box_type = box.box_type

    if isinstance(box, StyledBox):
        clone.margin_top = box.margin_top
        clone.margin_right = box.margin_right
        clone.margin_bottom = box.margin_bottom
        clone.margin_left = box.margin_left
        clone.padding_top = box.padding_top
        clone.padding_right = box.padding_right
        clone.padding_bottom = box.padding_bottom
        clone.padding_left = box.padding_left
        clone.border_top = box.border_top
        clone.border_right = box.border_right
        clone.border_bottom = box.border_bottom
        clone.border_left = box.border_left
        clone.position = box.position
        clone.top = box.top
        clone.right = box.right
        clone.bottom = box.bottom
        clone.left = box.left
        clone.z_index = box.z_index
        clone.page_name = box.page_name
        clone.float_mode = box.float_mode
        clone.clear_mode = box.clear_mode
        clone.transform_matrix = box.transform_matrix

    return clone


def _record_inline_bg_for_page(
    box: Box, page_spec: PageSpec, page_box: PageBox, dy: float = 0.0
) -> None:
    """Extract and localize ``InlineBox._inline_bg_regions`` onto ``page_box``.

    Regions are stored per-page on ``page_box.inline_bg_regions`` rather than
    mutating the shared ``InlineBox`` on ``node.props``, so an inline ``<span>``
    wrapping across multiple pages paints cleanly on every page it spans.
    """
    if box.box_type != BOX_TYPE_TEXT or box.node is None:
        return
    props = getattr(box.node, "props", None)
    if not props:
        return
    parent_inline = props.get("_inline_parent_box")
    if parent_inline is None or type(parent_inline) is not InlineBox:
        return
    parent_id = id(parent_inline)
    if parent_id in page_box.inline_bg_regions:
        return

    bg_regions = getattr(parent_inline, "_inline_bg_regions", None)
    if not bg_regions:
        return

    localized: list[tuple[float, float, float, float]] = []
    p_start = page_spec.virtual_y_start
    limit_top = page_spec.margin_top
    limit_bottom = page_spec.height - page_spec.margin_bottom

    for rx, ry, rw, rh in bg_regions:
        local_y = (ry + dy) - p_start
        local_h = rh
        if local_y + local_h <= limit_top or local_y >= limit_bottom:
            continue
        if local_y < limit_top:
            local_h -= limit_top - local_y
            local_y = limit_top
        if local_y + local_h > limit_bottom:
            local_h = limit_bottom - local_y
        if local_h > 0:
            localized.append((rx, local_y, rw, local_h))

    if localized:
        page_box.inline_bg_regions[parent_id] = localized


def _deep_clone_shifted(
    box: Box,
    dx: float,
    dy: float,
    page_spec: PageSpec | None = None,
    page_box: PageBox | None = None,
) -> Box:
    """Deep-clone a box subtree (sharing ``.node``, never child ``Box``es).

    Shifts each node's own ``(x, y)`` by ``(dx, dy)`` exactly once.
    """
    clone = _clone_box_shallow(box)
    clone.x += dx
    clone.y += dy

    if page_spec is not None and page_box is not None and box.box_type == BOX_TYPE_TEXT:
        _record_inline_bg_for_page(box, page_spec, page_box, dy=0.0)

    children = box.children
    if children:
        clone.children = [
            _deep_clone_shifted(child, dx, dy, page_spec, page_box)
            for child in children
            if child is not None
        ]
    return clone


# ---------------------------------------------------------------------------
# Range Analysis & Tree Fragmentation
# ---------------------------------------------------------------------------


def _box_virtual_bounds(box: Box) -> tuple[float, float]:
    """Return the virtual border-box ``(top, bottom)`` of ``box``."""
    if isinstance(box, StyledBox):
        by_top = box.y - box.padding_top - box.border_top
        by_bottom = box.y + box.h + box.padding_bottom + box.border_bottom
    else:
        by_top = box.y
        by_bottom = box.y + box.h
    return by_top, by_bottom


def _build_child_page_buckets(
    active_children: list[tuple[Box, int, int]],
) -> dict[int, list[Box]]:
    """Index container children by every ``page_index`` their subtree spans."""
    by_page: dict[int, list[Box]] = {}

    for child, child_min, child_max in active_children:
        if child_min == child_max:
            bucket = by_page.get(child_min)
            if bucket is None:
                by_page[child_min] = [child]
            else:
                bucket.append(child)
        else:
            for page_idx in range(child_min, child_max + 1):
                bucket = by_page.get(page_idx)
                if bucket is None:
                    by_page[page_idx] = [child]
                else:
                    bucket.append(child)

    return by_page


def _collect_fixed_and_ranges(
    box: Box,
    page_tracker: PageGeometryTracker,
    ranges: dict[int, tuple[int, int, int, int]],
    fixed_boxes: list[Box],
    child_buckets: dict[int, dict[int, list[Box]]] | None = None,
) -> tuple[int, int] | None:
    """Single-pass scan collecting ``position: fixed`` boxes and per-box page ranges.

    ``ranges[id(box)]`` stores ``(own_start, own_end, subtree_min, subtree_max)``.
    For multi-page containers with many children, ``child_buckets[id(box)]`` maps
    each ``page_index`` to only the children intersecting that page so
    ``_fragment_box_for_page`` runs in ``O(boxes)`` instead of ``O(pages * boxes)``.
    Returns ``(subtree_min, subtree_max)`` for non-fixed boxes, or ``None`` if fixed.
    """
    if box is None:
        return None

    if isinstance(box, StyledBox) and box.position == "fixed":
        fixed_boxes.append(box)
        return None

    by_top, by_bottom = _box_virtual_bounds(box)
    own_start = page_tracker.page_for_y(max(0.0, by_top)).page_index
    end_probe = by_bottom - PAGE_BOUNDARY_EPSILON if by_bottom > by_top else by_top
    own_end = page_tracker.page_for_y(max(0.0, end_probe)).page_index
    if own_end < own_start:
        own_end = own_start

    sub_min = own_start
    sub_max = own_end

    children = box.children
    if children:
        should_index_children = (
            child_buckets is not None and len(children) > MIN_CHILDREN_FOR_PAGE_BUCKETS
        )
        active_children: list[tuple[Box, int, int]] | None = (
            [] if should_index_children else None
        )

        for child in children:
            child_range = _collect_fixed_and_ranges(
                child, page_tracker, ranges, fixed_boxes, child_buckets
            )
            if child_range is None:
                continue

            c_min, c_max = child_range
            if c_min < sub_min:
                sub_min = c_min
            if c_max > sub_max:
                sub_max = c_max

            if active_children is not None:
                active_children.append((child, c_min, c_max))

        if active_children and sub_max > sub_min and child_buckets is not None:
            child_buckets[id(box)] = _build_child_page_buckets(active_children)

    ranges[id(box)] = (own_start, own_end, sub_min, sub_max)
    return sub_min, sub_max


def _localize_subtree_in_place(
    box: Box,
    page_spec: PageSpec,
    page_box: PageBox,
    out_of_flow: bool = False,
) -> Box | None:
    """Shift a single-page box subtree in-place into ``page_box`` coordinates.

    Subtracts ``page_spec.virtual_y_start`` from each node's ``y`` exactly once.
    """
    if box is None:
        return None

    is_styled = isinstance(box, StyledBox)
    if is_styled and box.position == "fixed":
        return None

    is_oof = out_of_flow or (is_styled and box.position == "absolute")
    b_type = box.box_type

    # Record localized inline backgrounds before mutating y.
    if b_type == BOX_TYPE_TEXT:
        _record_inline_bg_for_page(box, page_spec, page_box)

    box.y -= page_spec.virtual_y_start

    # Leaf clipping guard: in-flow leaves stay inside page margins (with 0.5pt
    # floating-point tolerance); out-of-flow (position: absolute) descendants
    # are never clipped against page margins.
    if b_type in (BOX_TYPE_TEXT, BOX_TYPE_IMAGE, BOX_TYPE_MARKER):
        if not is_oof:
            mt = page_spec.margin_top
            mb_limit = page_spec.height - page_spec.margin_bottom
            if (
                box.y < mt - LEAF_MARGIN_TOLERANCE
                or box.y + box.h > mb_limit + LEAF_MARGIN_TOLERANCE
            ):
                return None
        return box

    # Compact children in-place only when a descendant is clipped out, avoiding
    # allocating a fresh list for every unchanged container and LineBox.
    children = box.children
    if children:
        write_idx = 0
        dropped = False

        for child in children:
            localized = _localize_subtree_in_place(child, page_spec, page_box, is_oof)
            if localized is not None:
                if dropped:
                    children[write_idx] = localized
                write_idx += 1
            else:
                dropped = True

        if dropped:
            del children[write_idx:]

    return box


def _fragment_box_for_page(
    box: Box,
    page_spec: PageSpec,
    page_box: PageBox,
    ranges: dict[int, tuple[int, int, int, int]],
    thead_templates: dict[int, tuple[float, list[Box]]],
    out_of_flow: bool = False,
    child_buckets: dict[int, dict[int, list[Box]]] | None = None,
) -> Box | None:
    """Return the page-local fragment of ``box`` for ``page_spec``, or ``None``."""
    if box is None:
        return None

    box_id = id(box)
    entry = ranges.get(box_id)
    if entry is None:
        return None  # position: fixed box

    own_start, own_end, sub_min, sub_max = entry
    p = page_spec.page_index
    if p < sub_min or p > sub_max:
        return None

    is_styled = isinstance(box, StyledBox)
    is_oof = out_of_flow or (is_styled and box.position == "absolute")

    # Fast zero-clone path: entire subtree lives on this single page.
    if sub_min == sub_max == p:
        return _localize_subtree_in_place(box, page_spec, page_box, is_oof)

    # Multi-page container path: create a shallow shell for this page.
    by_top, by_bottom = _box_virtual_bounds(box)
    limit_top = 0.0 if is_oof else page_spec.margin_top
    limit_bottom = (
        page_spec.height if is_oof else (page_spec.height - page_spec.margin_bottom)
    )

    local_by_top = by_top - page_spec.virtual_y_start
    local_by_bottom = by_bottom - page_spec.virtual_y_start
    slice_top = max(limit_top, local_by_top)
    slice_bottom = min(limit_bottom, local_by_bottom)

    frag = _clone_box_shallow(box)
    if isinstance(frag, StyledBox):
        # Open borders/padding at split edges so multi-page boxes do not draw
        # phantom horizontal rules across page breaks.
        if p > own_start:
            frag.border_top = 0.0
            frag.padding_top = 0.0
        if p < own_end:
            frag.border_bottom = 0.0
            frag.padding_bottom = 0.0

        # Box.y is the content-box top, so offset from the clipped border-box
        # top by border_top + padding_top and solve for content height h.
        if slice_bottom > slice_top:
            frag.y = slice_top + frag.border_top + frag.padding_top
            frag.h = max(
                0.0,
                slice_bottom - frag.y - frag.padding_bottom - frag.border_bottom,
            )
        else:
            frag.y = slice_top + frag.border_top + frag.padding_top
            frag.h = 0.0
    else:
        frag.y = slice_top
        frag.h = max(0.0, slice_bottom - slice_top)

    # Visit only children pre-bucketed onto page p when available; otherwise
    # scan box.children directly (small containers with <= 4 children).
    frag_children: list[Box] = []
    by_page = child_buckets.get(box_id) if child_buckets is not None else None
    candidate_children = by_page.get(p) if by_page is not None else box.children

    if candidate_children:
        for child in candidate_children:
            child_frag = _fragment_box_for_page(
                child,
                page_spec,
                page_box,
                ranges,
                thead_templates,
                is_oof,
                child_buckets,
            )
            if child_frag is not None:
                frag_children.append(child_frag)

    # Materialize repeating <thead> rows on continuation pages of multi-page tables.
    if (
        box.box_type == BOX_TYPE_TABLE
        and p > own_start
        and frag_children
        and box_id in thead_templates
    ):
        header_orig_y, header_clones = thead_templates[box_id]
        repeat_dy = page_spec.margin_top - header_orig_y
        repeated = [
            _deep_clone_shifted(row, 0.0, repeat_dy, page_spec, page_box)
            for row in header_clones
        ]
        frag_children = repeated + frag_children

    frag.children = frag_children
    return frag


def _capture_thead_templates(
    box: Box,
    ranges: dict[int, tuple[int, int, int, int]],
    thead_templates: dict[int, tuple[float, list[Box]]],
) -> None:
    """Deep-clone ``thead_rows`` for multi-page tables before in-place shifting."""
    if box is None:
        return
    entry = ranges.get(id(box))
    if entry is None:
        return

    if box.box_type == BOX_TYPE_TABLE:
        own_start, own_end, sub_min, sub_max = entry
        thead_rows = getattr(box, "thead_rows", None)
        if thead_rows and sub_max > own_start:
            header_orig_y = thead_rows[0].y
            templates = [_deep_clone_shifted(row, 0.0, 0.0) for row in thead_rows]
            thead_templates[id(box)] = (header_orig_y, templates)

    children = box.children
    if children:
        for child in children:
            _capture_thead_templates(child, ranges, thead_templates)


def _localize_fixed_for_page(
    fixed_box: Box,
    orig_page: PageSpec,
    target_page: PageSpec,
    page_box: PageBox,
) -> Box:
    """Deep-clone a ``position: fixed`` subtree into ``target_page`` coordinates.

    Adjusts horizontal/vertical anchoring when ``target_page`` has different
    dimensions from ``orig_page`` (e.g., portrait vs landscape).
    """
    dx = 0.0
    dy = -orig_page.virtual_y_start
    dw = target_page.width - orig_page.width
    dh = target_page.height - orig_page.height

    if isinstance(fixed_box, StyledBox):
        if dh != 0.0 and not math.isnan(fixed_box.bottom) and math.isnan(fixed_box.top):
            dy += dh
        if dw != 0.0 and not math.isnan(fixed_box.right) and math.isnan(fixed_box.left):
            dx += dw

    clone = _deep_clone_shifted(fixed_box, dx, dy, target_page, page_box)

    # Stretch fixed box width if page width changed and box spans viewport width.
    if dw != 0.0 and isinstance(clone, StyledBox):
        style = getattr(clone.node, "style", {}) if clone.node else {}
        width_str = str(style.get("width", "")).strip()
        if width_str == "100%" or (
            not math.isnan(clone.left) and not math.isnan(clone.right)
        ):
            clone.w = max(0.0, clone.w + dw)

    return clone


# ---------------------------------------------------------------------------
# Public Entry Point
# ---------------------------------------------------------------------------


def _page_has_leaf_content(box: Box | None) -> bool:
    """Return True if ``box`` contains any rendered text, image, or marker leaf."""
    if box is None:
        return False
    stack = [box]
    while stack:
        cur = stack.pop()
        if cur.box_type in (BOX_TYPE_TEXT, BOX_TYPE_IMAGE, BOX_TYPE_MARKER):
            if cur.box_type == BOX_TYPE_TEXT and not cur.text_content.strip():
                continue
            return True
        children = cur.children
        if children:
            stack.extend(children)
    return False


def paginate_box_tree(
    root_box: Box | None,
    page_rules: list[PageRule] | None = None,
    page_tracker: PageGeometryTracker | None = None,
) -> list[PageBox]:
    """Fragment a laid-out ``root_box`` into discrete ``list[PageBox]``.

    Args:
        root_box: The root Cython ``Box`` produced by ``layout_block_context``.
        page_rules: Parsed ``@page`` rules for resolving page styles & margin boxes.
        page_tracker: Optional ``PageGeometryTracker`` used during layout.

    Returns:
        Ordered ``list[PageBox]`` covering pages ``0 .. N-1`` in page-local
        coordinates, ready for sequential rendering.
    """
    rules = page_rules if page_rules is not None else []
    tracker = page_tracker if page_tracker is not None else get_page_tracker(rules)

    if root_box is None:
        spec0 = tracker.get_page(0)
        return [
            PageBox(
                page_index=0,
                page_name=spec0.page_name,
                width=spec0.width,
                height=spec0.height,
                margin_top=spec0.margin_top,
                margin_bottom=spec0.margin_bottom,
                margin_left=spec0.margin_left,
                margin_right=spec0.margin_right,
                page_style=resolve_page_style(rules, 0, spec0.page_name),
            )
        ]

    # 1. Single-pass scan for fixed boxes, per-box page ranges, and child page buckets.
    ranges: dict[int, tuple[int, int, int, int]] = {}
    child_buckets: dict[int, dict[int, list[Box]]] = {}
    fixed_boxes: list[Box] = []
    root_range = _collect_fixed_and_ranges(
        root_box, tracker, ranges, fixed_boxes, child_buckets
    )
    last_page_idx = root_range[1] if root_range is not None else 0

    # 2. Snapshot <thead> templates for multi-page tables before in-place shifts.
    thead_templates: dict[int, tuple[float, list[Box]]] = {}
    _capture_thead_templates(root_box, ranges, thead_templates)

    # 3. Record original page for each fixed box before any mutation.
    fixed_entries = [(fb, tracker.page_for_y(max(0.0, fb.y))) for fb in fixed_boxes]

    # 4. Build PageBox objects for pages 0 .. last_page_idx.
    pages: list[PageBox] = []
    for p_idx in range(last_page_idx + 1):
        spec = tracker.get_page(p_idx)
        page_style = resolve_page_style(rules, p_idx, spec.page_name)
        page_box = PageBox(
            page_index=p_idx,
            page_name=spec.page_name,
            width=spec.width,
            height=spec.height,
            margin_top=spec.margin_top,
            margin_bottom=spec.margin_bottom,
            margin_left=spec.margin_left,
            margin_right=spec.margin_right,
            page_style=page_style,
        )
        root_frag = _fragment_box_for_page(
            root_box,
            spec,
            page_box,
            ranges,
            thead_templates,
            out_of_flow=False,
            child_buckets=child_buckets,
        )
        if root_frag is not None:
            page_box.children.append(root_frag)

        # Apply @page :blank rules to empty verso/recto pages inserted by breaks
        if not _page_has_leaf_content(root_frag):
            page_box.page_style = resolve_page_style(
                rules, p_idx, spec.page_name, is_blank=True
            )

        for fb, orig_page in fixed_entries:
            page_box.fixed_children.append(
                _localize_fixed_for_page(fb, orig_page, spec, page_box)
            )

        pages.append(page_box)

    return pages
