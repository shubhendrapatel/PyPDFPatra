"""
Tests for layout-time page fragmentation (PageBox tree), PageGeometryTracker,
mixed portrait/landscape @page sizes, repeating <thead> materialization,
and position: fixed header/footer text rendering.
"""

from __future__ import annotations

import re
import zlib

import pytest

from pypdfpatra import HTML
from pypdfpatra.api import build_tree
from pypdfpatra.engine import (
    PageBox,
    apply_styles,
    generate_box_tree,
    layout_block_context,
    paginate_box_tree,
    parse_stylesheets,
    resolve_styles,
)
from pypdfpatra.engine.constants import BOX_TYPE_TABLE, BOX_TYPE_TEXT
from pypdfpatra.engine.context import DocumentContext
from pypdfpatra.engine.page import (
    PageGeometryTracker,
    PageRule,
    get_resolved_margins,
    get_resolved_page_size,
)
from pypdfpatra.engine.tree import Box, TableRowBox


def _paginate_html(html: str) -> list[PageBox]:
    """Run parse -> style -> box -> layout -> paginate_box_tree."""
    with DocumentContext() as ctx:
        root_node = build_tree(html)
        css_data = parse_stylesheets(root_node, "")
        qualified_rules = css_data["qualified_rules"]
        page_rules = css_data["page_rules"]
        ctx.page_rules = page_rules
        ctx.page_width, ctx.page_height = get_resolved_page_size(
            page_rules, 0, "default"
        )

        apply_styles(root_node, qualified_rules)
        resolve_styles(root_node)
        root_box = generate_box_tree(root_node, "")

        tracker = PageGeometryTracker(page_rules=page_rules, page_map=ctx.page_map)
        ctx.page_tracker = tracker

        mt, _mb, ml, mr = get_resolved_margins(page_rules, 0, "default")
        layout_block_context(
            root_box,
            ml,
            mt,
            ctx.page_width - ml - mr,
            page_map=ctx.page_map,
            page_rules=page_rules,
            is_root=True,
            page_tracker=tracker,
        )
        return paginate_box_tree(root_box, page_rules=page_rules, page_tracker=tracker)


def _collect_text(boxes: list[Box]) -> list[str]:
    texts: list[str] = []
    stack = list(reversed(boxes))
    while stack:
        b = stack.pop()
        if b is None:
            continue
        if b.box_type == BOX_TYPE_TEXT:
            texts.append(b.text_content)
        children = getattr(b, "children", None)
        if children:
            stack.extend(reversed(children))
    return texts


def _extract_pdf_streams(pdf_bytes: bytes) -> list[bytes]:
    raw_streams = re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.S)
    decoded: list[bytes] = []
    for s in raw_streams:
        try:
            decoded.append(zlib.decompress(s))
        except Exception:
            decoded.append(s)
    return decoded


def test_page_geometry_tracker_bisect_and_downstream_recompute():
    base = PageRule("")
    base.style = {"size": "A4"}
    land = PageRule("landscape")
    land.style = {"size": "A4 landscape"}

    tracker = PageGeometryTracker(page_rules=[base, land])
    # Materialize 5 portrait pages
    p4 = tracker.get_page(4)
    assert p4.virtual_y_start == pytest.approx(4 * 842.0)
    assert tracker.page_for_y(0.0).page_index == 0
    assert tracker.page_for_y(841.9).page_index == 0
    assert tracker.page_for_y(842.0).page_index == 1
    assert tracker.page_for_y(3 * 842.0 + 10.0).page_index == 3

    # Switch page 1 to landscape (height 595.0 instead of 842.0)
    p1 = tracker.set_page_name(1, "landscape")
    assert (p1.width, p1.height) == pytest.approx((842.0, 595.0))
    assert p1.virtual_y_start == pytest.approx(842.0)
    assert p1.virtual_y_end == pytest.approx(842.0 + 595.0)

    # Downstream pages 2, 3, 4 must have recomputed virtual_y_start without gaps
    p2 = tracker.get_page(2)
    assert p2.virtual_y_start == pytest.approx(842.0 + 595.0)
    assert tracker.page_for_y(842.0 + 594.9).page_index == 1
    assert tracker.page_for_y(842.0 + 595.0).page_index == 2


def test_pagebox_local_coordinates_and_open_split_borders():
    paragraphs = "".join(
        f"<p>Line {i}: Layout-time fragmentation keeps lines intact.</p>"
        for i in range(45)
    )
    html = f"""
    <html>
      <head>
        <style>
          @page {{ size: A4; margin: 50pt; }}
          .wrapper {{ border: 2pt solid #333; padding: 10pt; }}
        </style>
      </head>
      <body style="margin: 0; padding: 0;">
        <div class="wrapper">{paragraphs}</div>
      </body>
    </html>
    """
    pages = _paginate_html(html)
    assert len(pages) >= 2

    for idx, page in enumerate(pages):
        assert page.page_index == idx
        assert page.page_name == "default"
        assert (page.width, page.height) == pytest.approx((595.0, 842.0))
        assert page.margins == pytest.approx((50.0, 50.0, 50.0, 50.0))

        # Every box on this page must have page-local coordinates within [0, height]
        stack = list(page.children)
        while stack:
            b = stack.pop()
            if b is None:
                continue
            assert 0.0 <= b.y <= page.height + 1.0
            if b.children:
                stack.extend(b.children)

    # First page wrapper fragment keeps border_top and drops border_bottom;
    # last page wrapper fragment drops border_top and keeps border_bottom.
    first_wrapper = pages[0].children[0].children[0].children[0]
    last_wrapper = pages[-1].children[0].children[0].children[0]
    assert first_wrapper.border_top == pytest.approx(2.0)
    assert first_wrapper.border_bottom == pytest.approx(0.0)
    assert last_wrapper.border_top == pytest.approx(0.0)
    assert last_wrapper.border_bottom == pytest.approx(2.0)


def test_table_pagination_materializes_repeating_thead_in_pagebox():
    rows = "".join(f"<tr><td>Item {i}</td><td>{i * 100}</td></tr>" for i in range(55))
    html = f"""
    <html>
      <head>
        <style>
          @page {{ size: A4; margin: 50pt; }}
          table {{ width: 100%; }}
          th, td {{ border: 1pt solid #999; padding: 4pt; }}
        </style>
      </head>
      <body style="margin: 0; padding: 0;">
        <table>
          <thead><tr><th>Column A</th><th>Column B</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
      </body>
    </html>
    """
    pages = _paginate_html(html)
    assert len(pages) >= 2

    # Every page containing the table must contain the repeated header text
    # directly inside its PageBox children (with independent Box instances).
    seen_row_ids: set[int] = set()
    for page in pages:
        texts = " ".join(_collect_text(page.children))
        assert "Column A" in texts
        assert "Column B" in texts

        # Find TableBox fragment on this page
        table_boxes: list[Box] = []
        stack = list(page.children)
        while stack:
            b = stack.pop()
            if b.box_type == BOX_TYPE_TABLE:
                table_boxes.append(b)
            elif b.children:
                stack.extend(b.children)
        assert len(table_boxes) == 1
        first_child = table_boxes[0].children[0]
        if isinstance(first_child, TableRowBox):
            assert id(first_child) not in seen_row_ids
            seen_row_ids.add(id(first_child))


def test_fixed_header_and_footer_text_present_and_rendered_on_every_page():
    html = """
    <html>
      <head>
        <style>
          @page { size: A4; margin: 60pt; }
          .fixed-hdr {
            position: fixed;
            top: 10pt;
            left: 50pt;
            height: 20pt;
          }
          .fixed-ftr {
            position: fixed;
            bottom: 10pt;
            left: 50pt;
            height: 20pt;
          }
          .page-block {
            height: 600pt;
            page-break-after: always;
          }
        </style>
      </head>
      <body style="margin: 0; padding: 0;">
        <div class="fixed-hdr">GLOBAL HEADER TEXT</div>
        <div class="fixed-ftr">GLOBAL FOOTER TEXT</div>
        <div class="page-block">Body Page 1</div>
        <div style="height: 200pt;">Body Page 2</div>
      </body>
    </html>
    """
    pages = _paginate_html(html)
    assert len(pages) == 2

    # Fixed header & footer text must be present in PageBox.fixed_children on every page
    # with independent Box instances per page.
    page0_ids: set[int] = set()
    for idx, page in enumerate(pages):
        assert len(page.fixed_children) == 2
        fixed_text = " ".join(_collect_text(page.fixed_children))
        assert "GLOBAL HEADER TEXT" in fixed_text
        assert "GLOBAL FOOTER TEXT" in fixed_text
        if idx == 0:
            page0_ids = {id(b) for b in page.fixed_children}
        else:
            assert page0_ids.isdisjoint({id(b) for b in page.fixed_children})

    # Verify the rendered PDF streams actually emit header & footer text on both pages
    pdf_bytes = HTML(string=html).write_pdf()
    assert pdf_bytes is not None
    streams = _extract_pdf_streams(pdf_bytes)
    header_hits = sum(1 for s in streams if b"GLOBAL HEADER TEXT" in s)
    footer_hits = sum(1 for s in streams if b"GLOBAL FOOTER TEXT" in s)
    assert header_hits == 2
    assert footer_hits == 2


def test_mixed_portrait_and_landscape_named_pages():
    html = """
    <html>
      <head>
        <style>
          @page {
            size: A4 portrait;
            margin: 50pt;
          }
          @page wide-land {
            size: A4 landscape;
            margin: 40pt;
          }
          .landscape-section {
            page: wide-land;
          }
          .portrait-return {
            page: default;
          }
        </style>
      </head>
      <body style="margin: 0; padding: 0;">
        <div class="p1">Portrait Page 1</div>
        <div class="landscape-section">Landscape Page 2</div>
        <div class="portrait-return">Portrait Page 3</div>
      </body>
    </html>
    """
    pages = _paginate_html(html)
    assert len(pages) == 3

    # Page 0: A4 portrait (595 x 842)
    assert pages[0].page_name == "default"
    assert (pages[0].width, pages[0].height) == pytest.approx((595.0, 842.0))
    assert pages[0].content_width == pytest.approx(495.0)

    # Page 1: A4 landscape (842 x 595) with wider content width
    assert pages[1].page_name == "wide-land"
    assert (pages[1].width, pages[1].height) == pytest.approx((842.0, 595.0))
    assert pages[1].content_width == pytest.approx(762.0)

    # Page 2: back to A4 portrait (595 x 842)
    assert pages[2].page_name == "default"
    assert (pages[2].width, pages[2].height) == pytest.approx((595.0, 842.0))

    # Generated PDF must contain distinct portrait and landscape /MediaBox entries
    pdf_bytes = HTML(string=html).write_pdf()
    assert pdf_bytes is not None
    mediaboxes = [
        (float(w), float(h))
        for w, h in re.findall(
            rb"/MediaBox\s*\[\s*0\s+0\s+([0-9.]+)\s+([0-9.]+)\s*\]", pdf_bytes
        )
    ]
    assert any(abs(w - 595.0) < 1.0 and abs(h - 842.0) < 1.0 for w, h in mediaboxes)
    assert any(abs(w - 842.0) < 1.0 and abs(h - 595.0) < 1.0 for w, h in mediaboxes)


def test_anchors_counters_and_string_set_across_fragmented_pages():
    html = """
    <html>
      <head>
        <style>
          @page {
            size: A4;
            margin: 50pt;
            @top-center { content: "Chapter: " string(ch); }
            @bottom-right { content: "Page " counter(page) " of " counter(pages); }
          }
          h2 { string-set: ch content(); }
          .break { page-break-before: always; }
        </style>
      </head>
      <body>
        <p><a href="#chap2">Jump to Chapter 2 (page target-counter(#chap2, page))</a></p>
        <h2>Intro</h2>
        <div class="break">
          <h2 id="chap2">Details</h2>
          <p>Chapter 2 body.</p>
        </div>
      </body>
    </html>
    """
    pdf_bytes = HTML(string=html).write_pdf()
    assert pdf_bytes is not None
    assert len(re.findall(rb"/Type\s*/Page\b", pdf_bytes)) == 2
    assert len(re.findall(rb"/Subtype\s*/Link\b", pdf_bytes)) >= 1

    streams = _extract_pdf_streams(pdf_bytes)
    joined = b"\n".join(streams)
    normalized = re.sub(rb"\s+", b" ", joined)
    assert b"Jump to Chapter 2 \\(page 2\\)" in normalized
    assert b"Page 1 of 2" in normalized
    assert b"Page 2 of 2" in normalized
    assert b"Chapter: Intro" in normalized
    assert b"Chapter: Details" in normalized
