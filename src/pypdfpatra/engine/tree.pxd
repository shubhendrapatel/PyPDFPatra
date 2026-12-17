# src/pypdfpatra/engine/tree.pxd

"""
Cython header file defining the core data structures for the PyPDFPatra engine.
These C-level extension types provide high-performance foundations for the
HTML DOM and CSS Box Model.

Design note:
- ``Box`` carries only minimal geometry (x, y, w, h) and dispatch metadata so
  high-volume leaf/line boxes (``TextBox``, ``LineBox``) stay compact in memory.
- ``StyledBox`` extends ``Box`` with full CSS box-model spacing, positioning,
  float/clearance, and transform fields.
- Attributes are flat ``cdef public double`` fields rather than nested C-structs
  so Python list/attribute access remains safe and fast.
"""


# Box: Lean geometry unit for high-volume boxes (TextBox, LineBox).
# All coordinates and sizes are in PDF points.
cdef class Box:
    cdef public double x
    cdef public double y
    cdef public double w
    cdef public double h

    cdef public list children
    cdef public object node  # Reference back to the DOM Node

    # Pre-calculated font metrics (family, fpdf_style, size)
    cdef public object computed_font

    # Fast dispatch type flag (1: Block, 2: Inline, 3: Text, 4: Line, 5: Image, 6: Table, etc.)
    cdef public int box_type


# StyledBox: Full CSS Box Model geometry + positioning + transforms.
cdef class StyledBox(Box):
    # CSS Box Model spacing
    cdef public double margin_top
    cdef public double margin_right
    cdef public double margin_bottom
    cdef public double margin_left

    cdef public double padding_top
    cdef public double padding_right
    cdef public double padding_bottom
    cdef public double padding_left

    cdef public double border_top
    cdef public double border_right
    cdef public double border_bottom
    cdef public double border_left

    # Positioning & Floats
    cdef public str position
    cdef public double top
    cdef public double right
    cdef public double bottom
    cdef public double left
    cdef public int z_index
    cdef public str page_name
    cdef public str float_mode
    cdef public str clear_mode

    # Stores PDF affine transformation matrix [a, b, c, d, e, f] or None
    cdef public list transform_matrix


cdef class BlockBox(StyledBox):
    pass


cdef class AnonymousBlockBox(BlockBox):
    pass


cdef class InlineBox(StyledBox):
    # List of background regions: each region is a tuple (x, y, w, h)
    # Calculated after line layout to support background-color
    cdef public list _inline_bg_regions


cdef class InlineBlockBox(StyledBox):
    pass


cdef class LineBox(Box):
    pass


cdef class MarkerBox(StyledBox):
    cdef public str text_content


cdef class TableBox(StyledBox):
    cdef public list thead_rows


cdef class TableRowGroupBox(StyledBox):
    pass


cdef class TableRowBox(StyledBox):
    pass


cdef class TableCellBox(StyledBox):
    pass


cdef class ImageBox(StyledBox):
    cdef public str img_src
    cdef public float image_w
    cdef public float image_h
    cdef public str alt_text


cdef class TextBox(Box):
    cdef public str text_content


# Node: Represents a single element in the parsed HTML/DOM tree.
cdef class Node:
    cdef public str tag
    cdef public dict props
    cdef public list children
    cdef public dict style
    cdef public list boxes   # Optional/lazy (None by default)
    cdef public dict pseudos # Maps pseudo-names (e.g. 'before') to style dicts
    cdef public object parent
