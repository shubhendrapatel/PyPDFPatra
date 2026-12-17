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
