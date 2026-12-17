"""
pypdfpatra.api
~~~~~~~~~~~~~~
The high-level Python API for PyPDFPatra.
This module handles HTML parsing and bridges it to the Cython Engine.
"""

import re
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

from pypdfpatra.engine.tree import Node

__all__ = ["PatraParser", "build_tree"]


# Tags that are self-closing by definition in HTML5 and should never be pushed
# onto the parent stack (they have no closing tag).
_VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


# Block-level tags that implicitly close an open <p> element per HTML5.
_P_CLOSING_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "div",
        "dl",
        "fieldset",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "ul",
    }
)


class PatraParser(HTMLParser):
    """
    A specialized HTML parser that generates a tree of Cython-based Nodes.
    """

    def __init__(self) -> None:
        super().__init__()
        # Initialize a root 'container' node to hold the entire document
        self.root: Node = Node("root")
        self.stack: List[Node] = [self.root]

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        """
        Triggered when a new HTML tag (e.g. <div>) is found.
        """
        tag = tag.lower()

        # Implicitly close optional-closing HTML5 elements before attaching
        if len(self.stack) > 1:
            top_tag = self.stack[-1].tag
            if top_tag == "p" and tag in _P_CLOSING_TAGS:
                self.stack.pop()
            elif top_tag == "li" and tag == "li":
                self.stack.pop()
            elif top_tag in ("td", "th") and tag in ("td", "th"):
                self.stack.pop()
            elif tag == "tr" and top_tag in ("td", "th", "tr"):
                while len(self.stack) > 1 and self.stack[-1].tag in ("td", "th"):
                    self.stack.pop()
                if len(self.stack) > 1 and self.stack[-1].tag == "tr":
                    self.stack.pop()

        # Convert list of tuples [('class', 'main')] -> {'class': 'main'}
        attr_dict: Dict[str, str] = {k.lower(): v for k, v in attrs if v is not None}

        node = Node(tag, attr_dict)

        # Attach to the current parent
        self.stack[-1].add_child(node)

        # Void elements have no children and no closing tag — do not push.
        if tag not in _VOID_ELEMENTS:
            self.stack.append(node)

    def handle_startendtag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
        """
        Triggered by XHTML-style self-closing tags (e.g. <br/>).
        """
        tag = tag.lower()
        attr_dict: Dict[str, str] = {k.lower(): v for k, v in attrs if v is not None}
        node = Node(tag, attr_dict)
        self.stack[-1].add_child(node)

    def handle_endtag(self, tag: str) -> None:
        """
        Triggered when a closing tag (e.g. </div>) is found.

        Matches the nearest open tag on the stack so unclosed inner elements
        are closed cleanly, and ignores stray closing tags that have no
        matching opener.
        """
        tag = tag.lower()
        for idx in range(len(self.stack) - 1, 0, -1):
            if self.stack[idx].tag == tag:
                del self.stack[idx:]
                return

    def handle_data(self, data: str) -> None:
        """
        Triggered when raw text content is found inside a tag.
        """
        if not self.stack:
            return

        # Check if we are inside a <pre> tag (which preserves whitespace)
        in_pre = any(node.tag == "pre" for node in self.stack)

        # Discard strings that are ONLY whitespace (like newlines between HTML tags)
        if not data.strip() and not in_pre:
            return

        if in_pre:
            cleaned = data
        else:
            # Collapse multiple spaces/tabs into one, but PRESERVE newlines
            # This allows 'pre-line' to work.
            cleaned = re.sub(r"[ \t]+", " ", data)

        text_node = Node("#text")
        text_node.style["content"] = cleaned
        self.stack[-1].add_child(text_node)


def build_tree(html_string: str) -> Node:
    """
    The main entry point to turn a raw HTML string into a Cython Node Tree.
    """
    parser = PatraParser()
    parser.feed(html_string)

    # Return the first real element from our synthetic 'root' wrapper.
    return parser.root.children[0] if parser.root.children else parser.root
