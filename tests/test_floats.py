from pypdfpatra.engine.layout.floats import FloatManager
from pypdfpatra.engine.tree import BlockBox


def _make_float(
    float_mode: str,
    x: float,
    y: float,
    w: float,
    h: float,
    margin_bottom: float = 0.0,
) -> BlockBox:
    box = BlockBox()
    box.float_mode = float_mode
    box.x = x
    box.y = y
    box.w = w
    box.h = h
    box.margin_bottom = margin_bottom
    return box


def test_float_manager_clearance_respects_left_right_and_both():
    fm = FloatManager()
    fm.add_float(_make_float("left", x=0.0, y=10.0, w=100.0, h=50.0, margin_bottom=10.0))
    fm.add_float(_make_float("right", x=400.0, y=10.0, w=100.0, h=90.0))

    assert fm.get_clearance_y("none") == 0.0
    assert fm.get_clearance_y("left") == 70.0
    assert fm.get_clearance_y("right") == 100.0
    assert fm.get_clearance_y("both") == 100.0


def test_float_manager_narrows_line_geometry_for_intersecting_floats():
    fm = FloatManager()
    fm.add_float(_make_float("left", x=0.0, y=0.0, w=100.0, h=80.0))
    fm.add_float(_make_float("right", x=400.0, y=0.0, w=100.0, h=40.0))

    # Band overlapping both left and right floats
    line_x, line_w = fm.get_line_geometry(y=10.0, h=15.0, cb_x=0.0, cb_w=500.0)
    assert line_x == 100.0
    assert line_w == 300.0

    # Band overlapping only left float
    line_x, line_w = fm.get_line_geometry(y=50.0, h=15.0, cb_x=0.0, cb_w=500.0)
    assert line_x == 100.0
    assert line_w == 400.0

    # Band below all floats returns full container width
    line_x, line_w = fm.get_line_geometry(y=100.0, h=15.0, cb_x=0.0, cb_w=500.0)
    assert line_x == 0.0
    assert line_w == 500.0


def test_auto_width_float_uses_shrink_to_fit_width():
    """CSS 2.1 §10.3.5: float: left/right with width: auto shrinks to content."""
    from pypdfpatra.api import build_tree
    from pypdfpatra.engine import (
        apply_styles,
        generate_box_tree,
        layout_block_context,
        parse_stylesheets,
        resolve_styles,
    )
    from pypdfpatra.engine.context import DocumentContext

    html = """<!doctype html>
    <html>
      <head>
        <style>
          body { margin: 0; padding: 0; }
          .drop { float: left; font-size: 24pt; }
          .rbox { float: right; font-size: 12pt; }
        </style>
      </head>
      <body>
        <p><span class="drop">I</span>T is a truth universally acknowledged.</p>
        <div><span class="rbox">Hi</span></div>
      </body>
    </html>
    """
    with DocumentContext():
        root = build_tree(html)
        css_data = parse_stylesheets(root, "")
        apply_styles(root, css_data["qualified_rules"])
        resolve_styles(root)
        root_box = generate_box_tree(root, "")
        layout_block_context(root_box, 0.0, 0.0, 400.0, is_root=True)

        floats = []
        stack = [root_box]
        while stack:
            b = stack.pop()
            if getattr(b, "float_mode", "none") != "none":
                floats.append(b)
            for c in getattr(b, "children", None) or []:
                stack.append(c)

        left_floats = [b for b in floats if b.float_mode == "left"]
        right_floats = [b for b in floats if b.float_mode == "right"]
        assert len(left_floats) == 1
        assert len(right_floats) == 1
        # Drop-cap "I" must shrink well below the 400pt containing block
        assert 0.0 < left_floats[0].w < 40.0
        # Right-floated "Hi" shrinks and aligns to the right edge (400pt)
        assert 0.0 < right_floats[0].w < 40.0
        assert abs((right_floats[0].x + right_floats[0].w) - 400.0) < 1.0

