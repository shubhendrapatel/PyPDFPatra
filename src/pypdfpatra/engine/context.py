"""
pypdfpatra.engine.context
~~~~~~~~~~~~~~~~~~~~~~~~~
Per-render document context for thread-safe, isolated PDF generation.

Holds mutable per-document state (page dimensions, @page rules, page map,
and isolated FontMetrics) and binds it to a ``contextvars.ContextVar`` so
concurrent ``HTML(...).write_pdf()`` calls never share or corrupt state.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import TYPE_CHECKING

from pypdfpatra.defaults import DEFAULT_FONT_SIZE, PAGE_HEIGHT, PAGE_WIDTH

if TYPE_CHECKING:
    from pypdfpatra.engine.font_metrics import FontMetrics

_current_context: ContextVar[DocumentContext | None] = ContextVar(
    "pypdfpatra_document_context", default=None
)


def get_current_context() -> DocumentContext | None:
    """Return the active DocumentContext for the current thread/task, if any."""
    return _current_context.get()


def get_page_dimensions() -> tuple[float, float]:
    """Return (page_width, page_height) from the active context or defaults."""
    ctx = _current_context.get()
    if ctx is not None:
        return ctx.page_width, ctx.page_height
    return PAGE_WIDTH, PAGE_HEIGHT


class DocumentContext:
    """Per-render state container bound via ``contextvars`` for thread safety."""

    __slots__ = (
        "base_url",
        "page_width",
        "page_height",
        "page_rules",
        "page_map",
        "page_tracker",
        "font_metrics",
        "root_font_size",
        "_margin_cache",
        "_token",
    )

    def __init__(
        self,
        base_url: str = "",
        page_width: float = PAGE_WIDTH,
        page_height: float = PAGE_HEIGHT,
        page_rules: list | None = None,
        root_font_size: float = DEFAULT_FONT_SIZE,
    ) -> None:
        from pypdfpatra.engine.font_metrics import FontMetrics

        self.base_url = base_url
        self.page_width = page_width
        self.page_height = page_height
        self.page_rules = page_rules if page_rules is not None else []
        self.page_map: dict[int, str] = {0: "default"}
        self.page_tracker = None
        self.font_metrics: FontMetrics = FontMetrics()
        self.root_font_size = root_font_size
        self._margin_cache: dict[
            tuple[int, str], tuple[float, float, float, float]
        ] = {}
        self._token: Token[DocumentContext | None] | None = None

    def __enter__(self) -> DocumentContext:
        self._token = _current_context.set(self)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._token is not None:
            _current_context.reset(self._token)
            self._token = None
