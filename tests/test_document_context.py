import re
from concurrent.futures import ThreadPoolExecutor

import pytest

from pypdfpatra import HTML
from pypdfpatra.engine.context import (
    DocumentContext,
    get_current_context,
    get_page_dimensions,
)
from pypdfpatra.engine.font_metrics import FontMetrics
from pypdfpatra.engine.page import PageRule, get_resolved_page_size


def test_document_context_isolates_font_metrics_and_dimensions():
    assert get_current_context() is None

    with DocumentContext(page_width=612.0, page_height=792.0) as ctx1:
        assert get_current_context() is ctx1
        assert get_page_dimensions() == (612.0, 792.0)
        fm1 = FontMetrics.get_instance()
        assert fm1 is ctx1.font_metrics

        with DocumentContext(page_width=842.0, page_height=595.0) as ctx2:
            assert get_current_context() is ctx2
            assert get_page_dimensions() == (842.0, 595.0)
            fm2 = FontMetrics.get_instance()
            assert fm2 is ctx2.font_metrics
            assert fm2 is not fm1

        assert get_current_context() is ctx1
        assert get_page_dimensions() == (612.0, 792.0)

    assert get_current_context() is None


def test_resolved_page_size_keywords_and_dimensions():
    letter = PageRule("")
    letter.style = {"size": "letter"}
    assert get_resolved_page_size([letter]) == (612.0, 792.0)

    a4_landscape = PageRule("")
    a4_landscape.style = {"size": "A4 landscape"}
    assert get_resolved_page_size([a4_landscape]) == (842.0, 595.0)

    custom = PageRule("")
    custom.style = {"size": "200pt 300pt"}
    assert get_resolved_page_size([custom]) == (200.0, 300.0)

    square = PageRule("")
    square.style = {"size": "5in"}
    assert get_resolved_page_size([square]) == pytest.approx((360.0, 360.0))


def test_page_size_css_applied_to_pdf_mediabox():
    html = """
    <html>
      <head>
        <style>@page { size: A4 landscape; margin: 40pt; }</style>
      </head>
      <body><h1>Landscape Document</h1></body>
    </html>
    """
    pdf_bytes = HTML(string=html).write_pdf()
    assert pdf_bytes is not None

    match = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([0-9.]+)\s+([0-9.]+)\s*\]", pdf_bytes)
    assert match is not None
    width, height = float(match.group(1)), float(match.group(2))
    assert width == pytest.approx(842.0, abs=1.0)
    assert height == pytest.approx(595.0, abs=1.0)


def test_concurrent_write_pdf_is_thread_safe():
    def render_one(idx: int) -> bytes:
        size = "letter" if idx % 2 == 0 else "A4 landscape"
        html = (
            f"<html><head><style>@page {{ size: {size}; }}</style></head>"
            f"<body><h1>Doc {idx}</h1><p>Concurrent rendering test {idx}.</p></body></html>"
        )
        out = HTML(string=html).write_pdf()
        assert out is not None
        return out

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(render_one, range(8)))

    assert len(results) == 8
    for idx, data in enumerate(results):
        assert data.startswith(b"%PDF-") and b"%%EOF" in data
        match = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([0-9.]+)\s+([0-9.]+)\s*\]", data)
        assert match is not None
        w = float(match.group(1))
        expected_w = 612.0 if idx % 2 == 0 else 842.0
        assert w == pytest.approx(expected_w, abs=1.0)
