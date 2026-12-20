"""
pypdfpatra.engine.page
~~~~~~~~~~~~~~~~~~~~~
Handles @page rules and margin boxes for professional paged media.
"""

from bisect import bisect_right
from contextvars import ContextVar, Token
from typing import Dict, List

import tinycss2

from pypdfpatra.defaults import (
    DEFAULT_MARGIN_BOTTOM,
    DEFAULT_MARGIN_LEFT,
    DEFAULT_MARGIN_RIGHT,
    DEFAULT_MARGIN_TOP,
    PAGE_HEIGHT,
    PAGE_WIDTH,
)
from pypdfpatra.engine.styling.shorthand import expand_shorthand_properties
from pypdfpatra.engine.styling.utils import parse_length

# Standard CSS Paged Media page sizes in points (portrait: width, height).
NAMED_PAGE_SIZES: Dict[str, tuple[float, float]] = {
    "a3": (841.89, 1190.55),
    "a4": (595.0, 842.0),
    "a5": (419.53, 595.28),
    "b5": (498.9, 708.66),
    "letter": (612.0, 792.0),
    "legal": (612.0, 1008.0),
}


class PageRule:
    def __init__(self, selector: str = ""):
        self.selector = selector  # "", ":first", ":left", ":right", or named page
        self.style: Dict[str, str] = {}
        self.margin_boxes: Dict[str, Dict[str, str]] = {}

    def __repr__(self):
        return f"<PageRule {self.selector}>"


def parse_page_rule(rule: tinycss2.ast.AtRule) -> PageRule:
    """Parses an @page rule into a PageRule object."""
    # Prelude contains the page selector (e.g., :first, or a name)
    prelude = "".join([t.serialize() for t in rule.prelude]).strip()
    page_rule = PageRule(prelude)

    # Content contains declarations and nested at-rules (margin boxes)
    content = tinycss2.parse_declaration_list(
        rule.content, skip_comments=True, skip_whitespace=True
    )

    for item in content:
        if isinstance(item, tinycss2.ast.Declaration):
            val = "".join(
                [
                    t.serialize()
                    if hasattr(t, "serialize")
                    else str(getattr(t, "value", t))
                    for t in item.value
                ]
            ).strip()
            page_rule.style[item.name] = val
        elif isinstance(item, tinycss2.ast.AtRule):
            # Check if it's a margin box rule (e.g., @top-left)
            if item.lower_at_keyword in (
                "top-left-corner",
                "top-left",
                "top-center",
                "top-right",
                "top-right-corner",
                "bottom-left-corner",
                "bottom-left",
                "bottom-center",
                "bottom-right",
                "bottom-right-corner",
                "left-top",
                "left-middle",
                "left-bottom",
                "right-top",
                "right-middle",
                "right-bottom",
            ):
                margin_box_name = item.lower_at_keyword
                margin_box_style = {}
                decls = tinycss2.parse_declaration_list(
                    item.content, skip_comments=True, skip_whitespace=True
                )
                for decl in decls:
                    if isinstance(decl, tinycss2.ast.Declaration):
                        val = "".join(
                            [
                                t.serialize()
                                if hasattr(t, "serialize")
                                else str(getattr(t, "value", t))
                                for t in decl.value
                            ]
                        ).strip()
                        margin_box_style[decl.name] = val
                page_rule.margin_boxes[margin_box_name] = expand_shorthand_properties(
                    margin_box_style
                )

    page_rule.style = expand_shorthand_properties(page_rule.style)
    return page_rule


def resolve_page_style(
    page_rules: List[PageRule],
    page_index: int,
    page_name: str = "default",
    is_blank: bool = False,
) -> PageRule:
    """
    Resolves the style for a specific page.
    page_index is 0-indexed.
    """
    curr_style = PageRule()

    # Apply matching @page rules in document order:
    # base @page -> :first/:left/:right -> named page -> :blank
    for rule in page_rules:
        match = False
        if rule.selector == "":
            match = True
        elif rule.selector == ":first" and page_index == 0:
            match = True
        elif rule.selector == ":left" and page_index % 2 != 0:
            # 0 is 1st (odd/right), 1 is 2nd (even/left)
            match = True
        elif rule.selector == ":right" and page_index % 2 == 0:
            match = True
        elif rule.selector == ":blank" and is_blank:
            match = True
        elif rule.selector == page_name:
            # Named page match
            match = True

        if match:
            # Merge styles
            curr_style.style.update(rule.style)
            # Merge margin boxes
            for mb_name, mb_style in rule.margin_boxes.items():
                if mb_name not in curr_style.margin_boxes:
                    curr_style.margin_boxes[mb_name] = {}
                curr_style.margin_boxes[mb_name].update(mb_style)

    return curr_style


def get_resolved_margins(page_rules, page_index, page_name="default"):
    """
    Returns a tuple (mt, mb, ml, mr) of resolved margins for a given page.
    Caches results per (page_index, page_name) on the active DocumentContext.
    """
    if not page_rules:
        return (
            DEFAULT_MARGIN_TOP,
            DEFAULT_MARGIN_BOTTOM,
            DEFAULT_MARGIN_LEFT,
            DEFAULT_MARGIN_RIGHT,
        )

    from pypdfpatra.engine.context import get_current_context

    ctx = get_current_context()
    cache_key = (page_index, page_name)
    if ctx is not None and ctx.page_rules is page_rules:
        cached = ctx._margin_cache.get(cache_key)
        if cached is not None:
            return cached

    rule = resolve_page_style(page_rules, page_index, page_name)

    margins = (
        parse_length(rule.style.get("margin-top"), DEFAULT_MARGIN_TOP),
        parse_length(rule.style.get("margin-bottom"), DEFAULT_MARGIN_BOTTOM),
        parse_length(rule.style.get("margin-left"), DEFAULT_MARGIN_LEFT),
        parse_length(rule.style.get("margin-right"), DEFAULT_MARGIN_RIGHT),
    )

    if ctx is not None and ctx.page_rules is page_rules:
        ctx._margin_cache[cache_key] = margins

    return margins


def get_resolved_page_size(
    page_rules: List[PageRule] | None,
    page_index: int = 0,
    page_name: str = "default",
) -> tuple[float, float]:
    """Return resolved (width, height) in points for a page's ``@page { size: ... }``.

    Supports named sizes (``A4``, ``letter``, ``legal``, ``A3``, ``A5``, ``B5``),
    orientation keywords (``portrait``, ``landscape``), and explicit lengths
    (e.g. ``210mm 297mm``, ``8.5in 11in``, or a single square length).
    """
    if not page_rules:
        return PAGE_WIDTH, PAGE_HEIGHT

    rule = resolve_page_style(page_rules, page_index, page_name)
    size_val = rule.style.get("size", "").strip().lower()
    if not size_val or size_val == "auto":
        return PAGE_WIDTH, PAGE_HEIGHT

    tokens = size_val.split()
    width, height = PAGE_WIDTH, PAGE_HEIGHT
    orientation = None
    lengths: List[float] = []

    for tok in tokens:
        if tok in ("portrait", "landscape"):
            orientation = tok
        elif tok in NAMED_PAGE_SIZES:
            width, height = NAMED_PAGE_SIZES[tok]
        else:
            parsed = parse_length(tok, -1.0)
            if parsed > 0:
                lengths.append(parsed)

    if len(lengths) == 1:
        width = height = lengths[0]
    elif len(lengths) >= 2:
        width, height = lengths[0], lengths[1]

    if orientation == "landscape" and width < height:
        width, height = height, width
    elif orientation == "portrait" and width > height:
        width, height = height, width

    return width, height


# ---------------------------------------------------------------------------
# Per-Page Geometry Model & Virtual Band Tracker
# ---------------------------------------------------------------------------


class PageSpec:
    """Resolved per-page geometry and virtual vertical band for layout.

    During layout, each page ``p`` occupies a contiguous virtual Y interval
    ``[virtual_y_start, virtual_y_end)`` so formatting contexts can paginate
    across pages of varying heights (e.g., portrait A4 followed by landscape A4)
    without hardcoding a single global ``PAGE_HEIGHT``.
    """

    __slots__ = (
        "page_index",
        "page_name",
        "width",
        "height",
        "margin_top",
        "margin_bottom",
        "margin_left",
        "margin_right",
        "virtual_y_start",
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
        virtual_y_start: float,
    ) -> None:
        self.page_index = page_index
        self.page_name = page_name
        self.width = width
        self.height = height
        self.margin_top = margin_top
        self.margin_bottom = margin_bottom
        self.margin_left = margin_left
        self.margin_right = margin_right
        self.virtual_y_start = virtual_y_start

    @property
    def virtual_y_end(self) -> float:
        """Exclusive virtual Y coordinate where this page ends."""
        return self.virtual_y_start + self.height

    @property
    def content_top(self) -> float:
        """Virtual Y coordinate of the top content edge (below ``margin_top``)."""
        return self.virtual_y_start + self.margin_top

    @property
    def content_bottom(self) -> float:
        """Virtual Y coordinate of the bottom content edge (above ``margin_bottom``)."""
        return self.virtual_y_start + self.height - self.margin_bottom

    @property
    def content_width(self) -> float:
        """Usable horizontal content width inside left and right margins."""
        return self.width - self.margin_left - self.margin_right

    @property
    def content_height(self) -> float:
        """Usable vertical content height inside top and bottom margins."""
        return self.height - self.margin_top - self.margin_bottom

    @property
    def margins(self) -> tuple[float, float, float, float]:
        """Resolved ``(margin_top, margin_bottom, margin_left, margin_right)``."""
        return (
            self.margin_top,
            self.margin_bottom,
            self.margin_left,
            self.margin_right,
        )

    def __repr__(self) -> str:
        return (
            f"<PageSpec idx={self.page_index} name={self.page_name!r} "
            f"{self.width}x{self.height} "
            f"y=[{self.virtual_y_start}, {self.virtual_y_end})>"
        )


class PageGeometryTracker:
    """Tracks per-page geometry and cumulative virtual Y bands during layout.

    Uses ``bisect_right`` over ``_y_ends`` for O(log P) page lookups on large
    documents and recomputes downstream ``virtual_y_start`` offsets whenever
    a page's name/size changes.
    """

    __slots__ = ("page_rules", "page_map", "pages", "_y_ends")

    def __init__(
        self,
        page_rules: List[PageRule] | None = None,
        page_map: Dict[int, str] | None = None,
    ) -> None:
        self.page_rules: List[PageRule] = page_rules if page_rules is not None else []
        self.page_map: Dict[int, str] = (
            page_map if page_map is not None else {0: "default"}
        )
        self.pages: List[PageSpec] = []
        # Parallel monotonically increasing list of each page's virtual_y_end
        # so page_for_y() can locate a page in O(log P) via bisect_right.
        self._y_ends: List[float] = []
        self._ensure_page(0, self.page_map.get(0, "default"))

    def _build_spec(
        self, page_index: int, page_name: str, virtual_y_start: float
    ) -> PageSpec:
        """Resolve ``@page`` size and margins into a new ``PageSpec``."""
        w, h = get_resolved_page_size(self.page_rules, page_index, page_name)
        mt, mb, ml, mr = get_resolved_margins(self.page_rules, page_index, page_name)
        return PageSpec(
            page_index=page_index,
            page_name=page_name,
            width=w,
            height=h,
            margin_top=mt,
            margin_bottom=mb,
            margin_left=ml,
            margin_right=mr,
            virtual_y_start=virtual_y_start,
        )

    def _ensure_page(
        self, page_index: int, default_page_name: str = "default"
    ) -> PageSpec:
        """Lazily materialize pages ``0 .. page_index`` if not yet created."""
        if page_index < 0:
            page_index = 0
        while len(self.pages) <= page_index:
            idx = len(self.pages)
            if idx in self.page_map:
                name = self.page_map[idx]
            elif idx == page_index:
                name = default_page_name
            else:
                # Intermediate pages inherit the preceding page's active name.
                name = self.pages[-1].page_name if self.pages else default_page_name
            y_start = self._y_ends[-1] if self._y_ends else 0.0
            spec = self._build_spec(idx, name, y_start)
            self.pages.append(spec)
            self._y_ends.append(spec.virtual_y_end)
            self.page_map[idx] = name
        return self.pages[page_index]

    def get_page(self, page_index: int, page_name: str | None = None) -> PageSpec:
        """Return the ``PageSpec`` for ``page_index``.

        Uses ``page_name`` only if ``page_index`` has not been created yet so
        preliminary ``y=0`` measurements (e.g. table cells or flex items) never
        clobber an earlier page's resolved name. Call :meth:`set_page_name`
        explicitly to rename an existing page.
        """
        if page_index < 0:
            page_index = 0
        default_name = page_name if page_name is not None else "default"
        return self._ensure_page(page_index, default_name)

    def set_page_name(self, page_index: int, page_name: str) -> PageSpec:
        """Set ``page_name`` for ``page_index`` and recompute downstream Y bands."""
        if page_index < 0:
            page_index = 0
        spec = self._ensure_page(page_index, page_name)
        self.page_map[page_index] = page_name
        if spec.page_name == page_name:
            return spec

        old_height = spec.height
        new_spec = self._build_spec(page_index, page_name, spec.virtual_y_start)
        self.pages[page_index] = new_spec
        self._y_ends[page_index] = new_spec.virtual_y_end

        # If the page height changed (e.g., portrait 842pt -> landscape 595pt),
        # shift all downstream cached pages so virtual bands stay contiguous.
        if new_spec.height != old_height:
            running_y = new_spec.virtual_y_end
            for i in range(page_index + 1, len(self.pages)):
                p = self.pages[i]
                p.virtual_y_start = running_y
                running_y += p.height
                self._y_ends[i] = running_y

        return new_spec

    def next_page(
        self,
        current_page_idx: int,
        page_name: str = "default",
        force_name: bool = False,
    ) -> PageSpec:
        """Ensure ``current_page_idx + 1`` exists and return it.

        When ``force_name`` is True (explicit named ``@page`` transition),
        updates the target page's name even if it was already materialized.
        """
        target_idx = max(0, current_page_idx) + 1
        if force_name:
            return self.set_page_name(target_idx, page_name)
        return self.get_page(target_idx, page_name)

    def page_for_y(
        self, virtual_y: float, default_page_name: str = "default"
    ) -> PageSpec:
        """Return the ``PageSpec`` containing ``virtual_y`` in O(log P) time."""
        if virtual_y <= 0.0:
            return self.pages[0]

        # bisect_right treats each band as half-open [virtual_y_start, virtual_y_end),
        # so y == page[0].virtual_y_end maps cleanly to page 1.
        idx = bisect_right(self._y_ends, virtual_y)
        if idx < len(self.pages):
            return self.pages[idx]

        # Extend lazily until virtual_y falls within the last materialized band.
        while virtual_y >= self._y_ends[-1]:
            next_idx = len(self.pages)
            name = self.page_map.get(next_idx, default_page_name)
            self._ensure_page(next_idx, name)
        return self.pages[-1]


# ---------------------------------------------------------------------------
# Context-Local PageGeometryTracker Helpers
# ---------------------------------------------------------------------------

_active_page_tracker: ContextVar[PageGeometryTracker | None] = ContextVar(
    "pypdfpatra_page_tracker", default=None
)


def set_active_page_tracker(
    tracker: PageGeometryTracker | None,
) -> Token[PageGeometryTracker | None]:
    """Bind a ``PageGeometryTracker`` to the current execution context."""
    return _active_page_tracker.set(tracker)


def reset_active_page_tracker(token: Token[PageGeometryTracker | None]) -> None:
    """Restore the previous ``PageGeometryTracker`` binding."""
    _active_page_tracker.reset(token)


def get_page_tracker(
    page_rules: List[PageRule] | None = None,
    page_map: Dict[int, str] | None = None,
) -> PageGeometryTracker:
    """Return the active ``PageGeometryTracker`` or create a consistent one.

    Checks the active ``ContextVar`` first (set by ``layout_block_context`` or
    ``DocumentContext``), then ``DocumentContext.page_tracker``, falling back
    to a fresh tracker when called completely standalone.
    """
    active = _active_page_tracker.get()
    if active is not None:
        return active

    from pypdfpatra.engine.context import get_current_context

    ctx = get_current_context()
    if ctx is not None:
        if ctx.page_tracker is not None:
            return ctx.page_tracker
        tracker = PageGeometryTracker(
            page_rules=page_rules if page_rules is not None else ctx.page_rules,
            page_map=page_map if page_map is not None else ctx.page_map,
        )
        ctx.page_tracker = tracker
        return tracker

    return PageGeometryTracker(page_rules=page_rules, page_map=page_map)
