import sys

from pypdfpatra.api import build_tree
from pypdfpatra.engine import (
    AnonymousBlockBox,
    BlockBox,
    Box,
    LineBox,
    StyledBox,
    TextBox,
    apply_styles,
    generate_box_tree,
    layout_block_context,
    resolve_styles,
)


def test_resolve_styles_interns_identical_sibling_style_dicts():
    html = (
        "<html><body><ul>"
        "<li>Item 1</li>"
        "<li>Item 2</li>"
        "<li>Item 3</li>"
        "</ul></body></html>"
    )
    root = build_tree(html)
    apply_styles(root, [])
    resolve_styles(root)

    ul = root.children[0].children[0]
    li1, li2, li3 = ul.children
    assert li1.style is li2.style
    assert li2.style is li3.style


def test_inline_layout_coalesces_adjacent_same_node_text_runs():
    html = (
        "<html><body>"
        '<div style="width: 400px;">Hello world from PyPDFPatra layout engine</div>'
        "</body></html>"
    )
    root = build_tree(html)
    apply_styles(root, [])
    resolve_styles(root)
    root_box = generate_box_tree(root)
    layout_block_context(root_box, 0.0, 0.0, 500.0)

    div_box = root_box.children[0].children[0]
    anon = div_box.children[0]
    assert isinstance(anon, AnonymousBlockBox)
    assert len(anon.children) == 1
    line = anon.children[0]
    assert isinstance(line, LineBox)
    # Entire single-node line should be coalesced into 1 TextBox instead of 11+
    assert len(line.children) == 1
    assert isinstance(line.children[0], TextBox)
    assert line.children[0].text_content == "Hello world from PyPDFPatra layout engine"


def test_inline_layout_preserves_separate_runs_for_different_inline_nodes():
    html = (
        "<html><body>"
        '<div style="width: 400px;">Normal <b>Bold</b> Normal</div>'
        "</body></html>"
    )
    root = build_tree(html)
    apply_styles(root, [])
    resolve_styles(root)
    root_box = generate_box_tree(root)
    layout_block_context(root_box, 0.0, 0.0, 500.0)

    div_box = root_box.children[0].children[0]
    line = div_box.children[0].children[0]
    # 3 distinct DOM text nodes: "Normal ", "Bold", " Normal"
    assert len(line.children) >= 3


def test_lean_cython_box_hierarchy_footprint():
    tb = TextBox("hello")
    lb = LineBox()
    bb = BlockBox()

    assert isinstance(tb, Box) and not isinstance(tb, StyledBox)
    assert isinstance(lb, Box) and not isinstance(lb, StyledBox)
    assert isinstance(bb, StyledBox)
    assert tb.children is None
    assert sys.getsizeof(tb) < sys.getsizeof(bb)
    assert sys.getsizeof(lb) < sys.getsizeof(bb)


def test_ttf_word_unit_cache_and_char_translation_match_fpdf():
    import os

    import fpdf

    from pypdfpatra.engine.context import DocumentContext
    from pypdfpatra.rendering.text import _TTFCharTable

    ttf_path = os.path.join(
        os.path.dirname(__file__),
        "..",
        "example",
        "weasyprint-samples-main",
        "book",
        "fonts",
        "SourceSerifPro-Regular.ttf",
    )

    # Arrange
    with DocumentContext() as ctx:
        fm = ctx.font_metrics
        fm.register_font("TestSerif", "", ttf_path)

        # Act: direct word unit cache must be active (not disabled by bound method)
        unit_cache = fm.get_word_unit_cache("TestSerif", "")
        assert unit_cache is not None
        assert unit_cache._is_ttf is True

        sample = "Hello, “World” — (test) \\escape\\ 123!"
        fast_w = unit_cache[sample] * (12.0 * 0.001)
        fm.set_font_safe(fm._pdf, "TestSerif", 12.0, "")
        ref_w = fm._pdf.get_string_width(sample)
        assert abs(fast_w - ref_w) < 1e-6

    # Verify _TTFCharTable produces byte-identical PDF literal strings to fpdf2
    pdf = fpdf.FPDF()
    pdf.add_font("TestSerif", fname=ttf_path)
    pdf.set_font("TestSerif", size=12)
    tbl = _TTFCharTable(pdf.current_font.subset)
    assert f"({sample.translate(tbl)}) Tj" == pdf.current_font.encode_text(sample)

