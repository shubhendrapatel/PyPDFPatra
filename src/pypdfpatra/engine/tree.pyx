# src/pypdfpatra/engine/tree.pyx

"""
pypdfpatra.engine.tree
~~~~~~~~~~~~~~~~~~~~~~~
Core Cython extension types for the HTML DOM tree and PDF layout boxes.
"""

from pypdfpatra.engine.tree cimport Box, Node

from pypdfpatra.engine.constants import (
    BOX_TYPE_BLOCK,
    BOX_TYPE_INLINE,
    BOX_TYPE_TEXT,
    BOX_TYPE_LINE,
    BOX_TYPE_IMAGE,
    BOX_TYPE_TABLE,
    BOX_TYPE_TABLE_ROW_GROUP,
    BOX_TYPE_TABLE_ROW,
    BOX_TYPE_TABLE_CELL,
    BOX_TYPE_MARKER,
    BOX_TYPE_ANONYMOUS_BLOCK,
    BOX_TYPE_INLINE_BLOCK,
    BOX_TYPE_BASE
)


cdef class Box:
    """
    A Cython extension type representing the computed geometry for one
    element in the PDF layout.
    """

    def __init__(self, object node=None):
        self.node = node
        self.children = []
        
        # Position and size of the content box
        self.x = 0.0
        self.y = 0.0
        self.w = 0.0
        self.h = 0.0

        # CSS spacing (all default to 0)
        self.margin_top    = 0.0
        self.margin_right  = 0.0
        self.margin_bottom = 0.0
        self.margin_left   = 0.0

        self.padding_top    = 0.0
        self.padding_right  = 0.0
        self.padding_bottom = 0.0
        self.padding_left   = 0.0

        self.border_top    = 0.0
        self.border_right  = 0.0
        self.border_bottom = 0.0
        self.border_left   = 0.0

        # Positioning defaults (Phase 9)
        self.position = "static"
        self.top = float('nan')
        self.right = float('nan')
        self.bottom = float('nan')
        self.left = float('nan')
        self.z_index = 0
        self.page_name = "default"
        self.float_mode = "none"
        self.clear_mode = "none"
        

        # Stores PDF affine transformation matrix [a, b, c, d, e, f]
        self.transform_matrix = None
        self.computed_font = None
        self.box_type = BOX_TYPE_BASE

    cpdef void render_tree(self, object pdf, double dx, double dy, object draw_func, object state):
        """
        Recursively traverses the box tree in Cython and calls draw_func for each box.
        """
        # Call the drawing dispatcher (Python or Cython)
        draw_func(self, pdf, dx, dy, state)

        # Recurse to children
        if self.children:
            for child in self.children:
                (<Box>child).render_tree(pdf, dx, dy, draw_func, state)

cdef class BlockBox(Box):
    def __init__(self, object node=None):
        super().__init__(node)
        self.box_type = BOX_TYPE_BLOCK

cdef class AnonymousBlockBox(BlockBox):
    def __init__(self, object node=None):
        super().__init__(node)
        self.box_type = BOX_TYPE_ANONYMOUS_BLOCK

cdef class InlineBox(Box):
    def __init__(self, object node=None):
        super().__init__(node)
        self._inline_bg_regions = []
        self.box_type = BOX_TYPE_INLINE

cdef class InlineBlockBox(Box):
    def __init__(self, object node=None):
        super().__init__(node)
        self.box_type = BOX_TYPE_INLINE_BLOCK

cdef class LineBox(Box):
    def __init__(self, object node=None):
        super().__init__(node)
        self.box_type = BOX_TYPE_LINE

cdef class MarkerBox(Box):
    def __init__(self, str text_content="", object node=None):
        super().__init__(node)
        self.text_content = text_content
        self.box_type = BOX_TYPE_MARKER

cdef class TableBox(Box):
    def __init__(self, object node=None):
        super().__init__(node)
        self.thead_rows = []
        self.box_type = BOX_TYPE_TABLE

cdef class TableRowGroupBox(Box):
    def __init__(self, object node=None):
        super().__init__(node)
        self.box_type = BOX_TYPE_TABLE_ROW_GROUP

cdef class TableRowBox(Box):
    def __init__(self, object node=None):
        super().__init__(node)
        self.box_type = BOX_TYPE_TABLE_ROW

cdef class TableCellBox(Box):
    def __init__(self, object node=None):
        super().__init__(node)
        self.box_type = BOX_TYPE_TABLE_CELL

cdef class ImageBox(Box):
    def __init__(self, str img_src="", float image_w=0.0, float image_h=0.0, str alt_text="", object node=None):
        super().__init__(node)
        self.img_src = img_src
        self.image_w = image_w
        self.image_h = image_h
        self.alt_text = alt_text
        self.box_type = BOX_TYPE_IMAGE

cdef class TextBox(Box):
    def __init__(self, str text_content="", object node=None):
        super().__init__(node)
        self.text_content = text_content
        self.box_type = BOX_TYPE_TEXT


cdef class Node:
    """
    A Cython extension type representing a single element in the parsed
    HTML/DOM tree.

    Mirrors a DOM node: carries the HTML tag name, HTML attributes, computed
    CSS styles, and the list of `Box` geometry objects generated during layout.

    Args:
        tag (str): The HTML tag name (e.g. 'div', 'p', 'text').
        props (dict, optional): HTML attributes dict. Defaults to {}.
    """

    def __init__(self, str tag, dict props=None):
        self.tag      = tag
        self.props    = props or {}
        self.children = []  # Child Node objects
        self.style    = {}  # CSS property dict, e.g. {'color': 'red'}
        self.boxes    = []  # Box geometry objects created during layout
        self.pseudos  = {}  # Storage for ::before, ::after, etc.
        self.parent        = None

    def add_child(self, Node child):
        """
        Appends a child Node, building the hierarchical DOM tree.

        Args:
            child (Node): The child Node to append.
        """
        child.parent = self
        self.children.append(child)
