"""
Regression tests locking in critical layout, pagination, flex, and paged-media
invariants so future refactors cannot silently reintroduce past bugs.
"""

import re

import pytest

from pypdfpatra import HTML
from pypdfpatra.api import build_tree
from pypdfpatra.defaults import PAGE_HEIGHT, PAGE_WIDTH
from pypdfpatra.engine import (
    apply_styles,
    generate_box_tree,
    layout_block_context,
    parse_stylesheets,
    resolve_styles,
)
from pypdfpatra.engine.page import get_resolved_margins


def _layout_html(html: str):
    """Run parse -> style -> box -> layout using resolved page-0 @page margins."""
    root_node = build_tree(html)
    css_data = parse_stylesheets(root_node, "")
    qualified_rules = css_data["qualified_rules"]
    page_rules = css_data["page_rules"]

    apply_styles(root_node, qualified_rules)
    resolve_styles(root_node)

    root_box = generate_box_tree(root_node, "")
    mt, _mb, ml, mr = get_resolved_margins(page_rules, 0, "default")
    page_map = {0: "default"}

    layout_block_context(
        root_box,
        ml,
        mt,
        PAGE_WIDTH - ml - mr,
        page_map=page_map,
        page_rules=page_rules,
        is_root=True,
    )
    return root_box


def test_root_layout_respects_at_page_margins():
    html = """
    <html>
      <head><style>@page { margin: 60pt; }</style></head>
      <body style="margin: 0; padding: 0;">
        <div id="content">Hello Paged Media</div>
      </body>
    </html>
    """
    root_box = _layout_html(html)
    body_box = root_box.children[0]

    assert body_box.x == pytest.approx(60.0)
    assert body_box.y == pytest.approx(60.0)
    assert body_box.w == pytest.approx(PAGE_WIDTH - 120.0)


def test_nested_container_preserves_horizontal_inset_across_page_break():
    spacer_h = PAGE_HEIGHT - 125.0
    html = f"""
    <html>
      <head><style>@page {{ margin: 60pt; }}</style></head>
      <body style="margin: 0; padding: 0;">
        <div style="padding-left: 10pt;">
          <div style="padding-left: 15pt;">
            <div style="height: {spacer_h}pt;">Spacer on page 1</div>
            <p id="after-break">Paragraph pushed onto page 2</p>
          </div>
        </div>
      </body>
    </html>
    """
    root_box = _layout_html(html)
    outer = root_box.children[0].children[0]
    inner = outer.children[0]
    p_box = inner.children[1]

    # Paragraph must land on page 2 AND keep 60 + 10 + 15 = 85pt left inset
    assert p_box.y >= PAGE_HEIGHT
    assert p_box.x == pytest.approx(85.0)


def test_flex_row_align_items_center_and_flex_end_stay_inside_container():
    html = """
    <html>
      <body style="margin: 0; padding: 0;">
        <div style="display: flex; align-items: center; height: 100px;">
          <div style="width: 50px; height: 50px;"></div>
        </div>
        <div style="display: flex; align-items: flex-end; height: 100px;">
          <div style="width: 50px; height: 50px;"></div>
          <div style="width: 50px; height: 30px;"></div>
        </div>
      </body>
    </html>
    """
    root_box = _layout_html(html)
    body_box = root_box.children[0]
    center_row, end_row = body_box.children[0], body_box.children[1]

    # 100px at 96 DPI = 75pt; 50px = 37.5pt; 30px = 22.5pt
    assert center_row.h == pytest.approx(75.0)
    center_item = center_row.children[0]
    assert center_item.y == pytest.approx(center_row.y + (75.0 - 37.5) / 2.0)

    assert end_row.h == pytest.approx(75.0)
    end_item_1, end_item_2 = end_row.children[0], end_row.children[1]
    assert end_item_1.y + end_item_1.h == pytest.approx(end_row.y + end_row.h)
    assert end_item_2.y + end_item_2.h == pytest.approx(end_row.y + end_row.h)


def test_flex_column_across_page_break_does_not_overlap_or_inflate():
    spacer_h = PAGE_HEIGHT - 120.0
    html = f"""
    <html>
      <head><style>@page {{ margin: 50pt; }}</style></head>
      <body style="margin: 0; padding: 0;">
        <div style="height: {spacer_h}pt;">Spacer</div>
        <div style="display: flex; flex-direction: column;">
          <div style="padding: 5pt;">Col 1</div>
          <div style="padding: 5pt;">Col 2</div>
          <div style="padding: 5pt;">Col 3</div>
        </div>
      </body>
    </html>
    """
    root_box = _layout_html(html)
    flex_col = root_box.children[0].children[1]
    c1, c2, c3 = flex_col.children

    # No item should inflate across a page break or overlap the next sibling
    assert c1.h < 60.0
    assert c2.h < 60.0
    assert c3.h < 60.0
    assert c2.y >= c1.y + c1.h
    assert c3.y >= c2.y + c2.h


def test_multipage_table_and_paged_media_end_to_end():
    rows = "".join(
        f"<tr><td>Row {i}</td><td>Value {i * 10}</td></tr>" for i in range(60)
    )
    html = f"""
    <html>
      <head>
        <style>
          @page {{
            size: A4;
            margin: 50pt;
            border: 1pt solid #333;
            @top-center {{ content: "Regression Report"; font-size: 9pt; }}
            @bottom-right {{ content: "Page " counter(page) " of " counter(pages); }}
          }}
          .fixed-bar {{ position: fixed; top: 5pt; left: 50pt; height: 20pt; }}
          table {{ width: 100%; }}
          th, td {{ border: 1px solid #999; padding: 4pt; }}
        </style>
      </head>
      <body>
        <div class="fixed-bar">Header</div>
        <div style="transform: translate(10px, 5px);">Translated Intro</div>
        <table>
          <thead><tr><th>Item</th><th>Value</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
      </body>
    </html>
    """
    pdf_bytes = HTML(string=html).write_pdf()
    assert pdf_bytes is not None
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"%%EOF" in pdf_bytes

    pages = len(re.findall(rb"/Type\s*/Page\b", pdf_bytes))
    assert pages >= 2


def test_inline_block_form_controls_stay_inside_box():
    """InlineBlockBox children must not be clamped to @page content_top."""
    from pypdfpatra.engine.context import DocumentContext

    html = """
    <html>
      <head>
        <style>
          @page { size: A4; margin: 50pt; }
          body { margin: 0; padding: 0; }
        </style>
      </head>
      <body>
        <form>
          <input type="text" value="Text input value" style="border: 1px solid blue;">
          <button style="background-color: #004d99; color: white; padding: 5px 10px; border: none;">Action</button>
          <textarea style="width: 100%; height: 50px; border: 1px solid gray;">Multi-line textarea content.</textarea>
        </form>
      </body>
    </html>
    """
    with DocumentContext() as ctx:
        root = build_tree(html)
        css = parse_stylesheets(root, "")
        ctx.page_rules = css["page_rules"]
        apply_styles(root, css["qualified_rules"])
        resolve_styles(root)
        root_box = generate_box_tree(root, "")
        layout_block_context(
            root_box, 50.0, 50.0, 495.0, page_rules=css["page_rules"], is_root=True
        )

        controls = {}
        stack = [root_box]
        while stack:
            b = stack.pop()
            tag = getattr(getattr(b, "node", None), "tag", None)
            if tag in ("input", "button", "textarea"):
                controls[tag] = b
            for c in getattr(b, "children", None) or []:
                stack.append(c)

        for tag in ("input", "button", "textarea"):
            ctrl = controls[tag]
            assert ctrl.children, f"{tag} should have child text line"
            child = ctrl.children[0]
            # Text child must start at the top of the control's content box,
            # not shifted down by the page's 50pt top margin.
            assert abs(child.y - ctrl.y) < 1.0, (
                f"{tag} child.y={child.y} drifted from ctrl.y={ctrl.y}"
            )
            assert child.y + child.h <= ctrl.y + ctrl.h + 1.0


def test_headerless_table_rowspan_breaks_cleanly_to_next_page():
    """Rows in tables without <thead> break at content_bottom with rowspan intact."""
    spacer = "".join(f"<p>Line {i}</p>" for i in range(28))
    html = f"""
    <html>
      <head>
        <style>
          @page {{ size: A4; margin: 60pt; }}
          body {{ margin: 0; padding: 0; }}
          p {{ margin: 0; line-height: 24pt; }}
          td {{ border: 1pt solid #999; padding: 6pt; }}
        </style>
      </head>
      <body>
        {spacer}
        <table>
          <tr><td>Top A</td><td>Top B</td></tr>
          <tr><td rowspan="2">Span 2</td><td>Mid B</td></tr>
          <tr><td>Bot B</td></tr>
        </table>
      </body>
    </html>
    """
    from pypdfpatra.engine import paginate_box_tree
    from pypdfpatra.engine.context import DocumentContext
    from pypdfpatra.engine.page import PageGeometryTracker

    with DocumentContext() as ctx:
        root = build_tree(html)
        css = parse_stylesheets(root, "")
        ctx.page_rules = css["page_rules"]
        apply_styles(root, css["qualified_rules"])
        resolve_styles(root)
        root_box = generate_box_tree(root, "")
        tracker = PageGeometryTracker(page_rules=ctx.page_rules, page_map=ctx.page_map)
        ctx.page_tracker = tracker
        layout_block_context(
            root_box,
            60.0,
            60.0,
            475.0,
            page_map=ctx.page_map,
            page_rules=ctx.page_rules,
            is_root=True,
            page_tracker=tracker,
        )
        pages = paginate_box_tree(
            root_box, page_rules=ctx.page_rules, page_tracker=tracker
        )
        assert len(pages) >= 2

        for page in pages:
            limit = page.height - page.margin_bottom
            stack = list(page.children)
            while stack:
                b = stack.pop()
                if b.__class__.__name__ == "TableCellBox":
                    bottom = b.y + b.h + b.padding_bottom + b.border_bottom
                    assert bottom <= limit + 0.5, (
                        f"TableCellBox overflowed page {page.page_index + 1}: "
                        f"bottom={bottom:.2f} > limit={limit:.2f}"
                    )
                for c in getattr(b, "children", None) or []:
                    stack.append(c)


def test_headings_generate_pdf_bookmarks_and_clamp_skipped_levels():
    # Arrange: headings with nested inline markup and a skipped h2 -> h4 jump
    html = """
    <html>
      <body>
        <h2><em>Chapter</em> 1</h2>
        <h4>Skipped Subheading</h4>
        <h1>Top Level</h1>
      </body>
    </html>
    """

    # Act
    pdf_bytes = HTML(string=html).write_pdf()

    # Assert
    assert b"/Type /Outlines" in pdf_bytes
    titles = re.findall(rb"/Title \(([^)]*)\)", pdf_bytes)
    assert titles == [b"Chapter 1", b"Skipped Subheading", b"Top Level"]


def test_empty_and_nested_inline_anchors_resolve_internal_links():
    # Arrange: TOC links targeting empty, plain, and nested inline <a> anchors
    html = """
    <html>
      <body>
        <p><a href="#empty-anchor">To Empty</a></p>
        <p><a href="#plain-anchor">To Plain</a></p>
        <p><a href="#nested-anchor">To Nested</a></p>
        <p><a id="empty-anchor"><!-- anchor --></a></p>
        <p><a id="plain-anchor">Plain Target</a></p>
        <p><a id="nested-anchor"><b>Nested Target</b></a></p>
      </body>
    </html>
    """

    # Act
    pdf_bytes = HTML(string=html).write_pdf()

    # Assert
    assert len(re.findall(rb"/Subtype\s*/Link", pdf_bytes)) == 3
    assert len(re.findall(rb"/Dest\s*\[[^\]]+\]", pdf_bytes)) == 3



