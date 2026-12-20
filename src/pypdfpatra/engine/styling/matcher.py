"""
pypdfpatra.engine.styling.matcher
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
This module handles the CSS 'Cascade'. It matches CSS selectors
(like .class or #id) to the Cython Nodes in the tree.
"""

import re
from typing import List, Tuple

import tinycss2

from pypdfpatra.defaults import SUPPORTED_PSEUDO_ELEMENTS
from pypdfpatra.engine.tree import Node

__all__ = ["apply_styles", "PreprocessedRule"]


class PreprocessedRule:
    """
    Stores pre-calculated specificity and parsed declarations for a CSS rule.
    Prevents redundant string serialization and parsing for every node in the DOM.
    """

    __slots__ = (
        "selectors",
        "declarations",
        "id_targets",
        "class_targets",
        "tag_targets",
        "universal",
    )

    def __init__(self, rule: tinycss2.ast.QualifiedRule):
        self.selectors = []  # List of (clean_selector, specificity, pseudo_target)
        self.declarations = []  # List of (name, value, is_important)

        # Indexing buckets to speed up matching
        self.id_targets = set()
        self.class_targets = set()
        self.tag_targets = set()
        self.universal = False

        # 1. Pre-parse Selectors
        selector_prelude = "".join(
            [
                t.serialize()
                if hasattr(t, "serialize")
                else str(t.value)
                if hasattr(t, "value")
                else str(t)
                for t in rule.prelude
            ]
        ).strip()

        for selector_str in [s.strip() for s in selector_prelude.split(",")]:
            clean_selector = selector_str
            pseudo_target = "style"
            for p_name in SUPPORTED_PSEUDO_ELEMENTS:
                p_str = f"::{p_name}"
                if p_str in clean_selector:
                    pseudo_target = p_name
                    clean_selector = clean_selector.replace(p_str, "").strip()
                    break

            spec = _calculate_specificity(selector_str)
            self.selectors.append((clean_selector, spec, pseudo_target))

            # Index by rightmost compound selector to speed up rule filtering
            parts = [p for p in re.split(r"[\s>+~]+", clean_selector.strip()) if p]
            if not parts:
                self.universal = True
                continue

            last = parts[-1]
            # Strip attribute selectors and pseudo-classes for target extraction
            base = re.sub(r"\[[^\]]*\]", "", last).split(":")[0]
            if "#" in base:
                target_id = base.split("#", 1)[1].split(".")[0]
                if target_id:
                    self.id_targets.add(target_id)
                else:
                    self.universal = True
            elif "." in base:
                cls = base.split(".", 1)[1].split(".")[0]
                if cls:
                    self.class_targets.add(cls)
                else:
                    self.universal = True
            elif base and base != "*":
                self.tag_targets.add(base.lower())
            else:
                self.universal = True

        # 2. Pre-parse Declarations
        decls = tinycss2.parse_declaration_list(rule.content)
        for decl in decls:
            if isinstance(decl, tinycss2.ast.Declaration):
                val_str, important = _serialize_declaration_value(decl)
                self.declarations.append(
                    {"name": decl.name, "value": val_str, "important": important}
                )


class _RuleIndex:
    """Indexes ``PreprocessedRule`` objects by tag, class, id, and universal."""

    __slots__ = ("by_tag", "by_class", "by_id", "universal")

    def __init__(self, rules: List[PreprocessedRule]) -> None:
        self.by_tag: dict[str, list[tuple[int, PreprocessedRule]]] = {}
        self.by_class: dict[str, list[tuple[int, PreprocessedRule]]] = {}
        self.by_id: dict[str, list[tuple[int, PreprocessedRule]]] = {}
        self.universal: list[tuple[int, PreprocessedRule]] = []

        for idx, rule in enumerate(rules):
            entry = (idx, rule)
            if rule.universal:
                self.universal.append(entry)
                continue
            for tag in rule.tag_targets:
                bucket = self.by_tag.get(tag)
                if bucket is None:
                    self.by_tag[tag] = [entry]
                else:
                    bucket.append(entry)
            for cls in rule.class_targets:
                bucket = self.by_class.get(cls)
                if bucket is None:
                    self.by_class[cls] = [entry]
                else:
                    bucket.append(entry)
            for node_id in rule.id_targets:
                bucket = self.by_id.get(node_id)
                if bucket is None:
                    self.by_id[node_id] = [entry]
                else:
                    bucket.append(entry)

    def candidates_for(
        self, tag: str, node_id: str | None, classes: list[str]
    ) -> list[PreprocessedRule]:
        """Return matching candidate rules in original stylesheet source order."""
        hits: dict[int, PreprocessedRule] = {}
        if self.universal:
            for idx, rule in self.universal:
                hits[idx] = rule
        bucket = self.by_tag.get(tag)
        if bucket:
            for idx, rule in bucket:
                hits[idx] = rule
        if node_id:
            bucket = self.by_id.get(node_id)
            if bucket:
                for idx, rule in bucket:
                    hits[idx] = rule
        if classes:
            for cls in classes:
                bucket = self.by_class.get(cls)
                if bucket:
                    for idx, rule in bucket:
                        hits[idx] = rule
        if not hits:
            return []
        if len(hits) == 1:
            return list(hits.values())
        return [hits[i] for i in sorted(hits)]


def apply_styles(
    node: Node,
    rules: List[PreprocessedRule],
    ancestors: List[Node] = None,
    _rule_index: _RuleIndex | None = None,
) -> None:
    """
    Recursively matches CSS rules to a Node and its children, applying them
    according to W3C Specificity and !important rules.
    """
    if isinstance(rules, dict):
        rules = rules.get("qualified_rules", [])

    if rules and not isinstance(rules[0], PreprocessedRule):
        rules = [
            r
            if isinstance(r, PreprocessedRule)
            else PreprocessedRule(r)
            for r in rules
            if isinstance(r, (PreprocessedRule, tinycss2.ast.QualifiedRule))
        ]

    if _rule_index is None:
        _rule_index = _RuleIndex(rules)

    if ancestors is None:
        ancestors = []
        curr = node.parent
        while curr:
            ancestors.append(curr)
            curr = curr.parent

    # 1. Lookup candidate rules via O(1) index buckets (preserving source order)
    tag = getattr(node, "tag", "").lower()
    props = getattr(node, "props", {})
    node_id = props.get("id")
    class_str = props.get("class")
    classes = class_str.split() if class_str else []

    candidate_rules = _rule_index.candidates_for(tag, node_id, classes)

    # 2. Collect all matching declarations from candidate Rules
    # List of (specificity_tuple, declaration_name, value, is_important)
    matched_declarations = []

    for rule in candidate_rules:
        for clean_selector, spec, pseudo_target in rule.selectors:
            if _matches_selector(node, clean_selector, ancestors):
                for decl in rule.declarations:
                    matched_declarations.append(
                        (
                            spec,
                            decl["name"],
                            decl["value"],
                            decl["important"],
                            pseudo_target,
                        )
                    )
    # 2. Apply Normal Author declarations first
    # Sort by specificity so higher specificity overwrites lower
    normal_authors = [d for d in matched_declarations if not d[3]]
    normal_authors.sort(key=lambda d: d[0])

    for _spec, name, value, _important, target in normal_authors:
        target_dict = node.style if target == "style" else node.pseudos.get(target)
        if target != "style" and target_dict is None:
            node.pseudos[target] = {}
            target_dict = node.pseudos[target]
        target_dict[name] = value

    # 3. Apply Inline Styles (Normal)
    inline_important_props = []
    inline_style_str = props.get("style")
    if inline_style_str:
        inline_decls = tinycss2.parse_declaration_list(
            inline_style_str, skip_comments=True, skip_whitespace=True
        )
        for decl in inline_decls:
            if isinstance(decl, tinycss2.ast.Declaration):
                val_str, important = _serialize_declaration_value(decl)
                if not important:
                    node.style[decl.name] = val_str
                else:
                    inline_important_props.append((decl.name, val_str))

    # 4. Apply Author !important declarations (These override normal inline)
    important_authors = [d for d in matched_declarations if d[3]]
    important_authors.sort(key=lambda d: d[0])
    for _spec, name, value, _important, target in important_authors:
        target_dict = node.style if target == "style" else node.pseudos.get(target)
        if target_dict is not None:
            target_dict[name] = value

    # 5. Apply Inline !important (Wins everything)
    for name, val in inline_important_props:
        node.style[name] = val

    # 6. Recursively apply to children (skip #text leaf nodes)
    children = node.children
    if children:
        child_ancestors = [node] + ancestors
        for child in children:
            if child.tag != "#text":
                apply_styles(child, rules, child_ancestors, _rule_index)


def _serialize_declaration_value(
    declaration: tinycss2.ast.Declaration,
) -> Tuple[str, bool]:
    """Helper to extract value string and !important flag."""
    val = "".join(
        [
            t.serialize()
            if hasattr(t, "serialize")
            else str(t.value)
            if hasattr(t, "value")
            else str(t)
            for t in declaration.value
        ]
    ).strip()
    return val, declaration.important


def _calculate_specificity(selector: str) -> Tuple[int, int, int]:
    """
    Calculates (ids, classes/pseudos/attrs, tags/pseudo-elements)
    Following W3C Spec.
    """
    ids = selector.count("#")
    classes = selector.count(".")
    attrs = selector.count("[")
    # Count normal clones (:) and subtract pseudo-elements (::)
    pseudos = selector.count(":") - (selector.count("::") * 2)

    # Type Selectors (Tags)
    # Split by combinators and then inspect the start of each segment
    segments = selector.replace(">", " ").replace("+", " ").replace("~", " ").split()
    tags = selector.count("::")  # Pseudo-elements count as tags

    for seg in segments:
        if seg == "*":
            continue
        # A tag exists if the segment starts with an identifier
        # We check if it doesn't start with # . [ :
        if not seg.startswith(("#", ".", "[", ":")):
            tags += 1

    return (ids, classes + attrs + pseudos, tags)


def _matches_selector(node: Node, selector: str, ancestors: List[Node]) -> bool:
    """
    Supports: #id, .class, tag, descendant (a b), child (a > b),
              adjacent sibling (a + b), general sibling (a ~ b),
              :first-of-type, :last-of-type
    """
    # Split by commas for multiple selectors (e.g. h1, h2)
    for part in [s.strip() for s in selector.split(",")]:
        if _matches_single_selector(node, part, ancestors):
            return True
    return False


def _matches_single_selector(node: Node, selector: str, ancestors: List[Node]) -> bool:
    """
    Handles a single selector string (no commas).
    """
    # Handle Child Combinator (a > b)
    if ">" in selector:
        parts = [p.strip() for p in selector.split(">")]
        target = parts[-1]
        parent_sel = " ".join(parts[:-1])
        if _matches_simple_selector(node, target):
            if ancestors and _matches_single_selector(
                ancestors[0], parent_sel, ancestors[1:]
            ):
                return True
        return False

    # Handle Adjacent Sibling Combinator (a + b)
    if "+" in selector:
        parts = [p.strip() for p in selector.split("+")]
        target = parts[-1]
        prec_sel = "+".join(parts[:-1])
        if _matches_simple_selector(node, target):
            if node.parent:
                idx = node.parent.children.index(node)
                if idx > 0:
                    prev_sib = node.parent.children[idx - 1]
                    if _matches_single_selector(prev_sib, prec_sel, ancestors):
                        return True
        return False

    # Handle General Sibling Combinator (a ~ b)
    if "~" in selector:
        parts = [p.strip() for p in selector.split("~")]
        target = parts[-1]
        prec_sel = "~".join(parts[:-1])
        if _matches_simple_selector(node, target):
            if node.parent:
                idx = node.parent.children.index(node)
                # Check all preceding siblings
                for sib in node.parent.children[:idx]:
                    if _matches_single_selector(sib, prec_sel, ancestors):
                        return True
        return False

    # Handle Descendant Combinator (a b)
    parts = selector.split()
    if len(parts) > 1:
        target = parts[-1]
        ancestor_sel = " ".join(parts[:-1])
        if _matches_simple_selector(node, target):
            # Check all ancestors
            for i, anc in enumerate(ancestors):
                if _matches_single_selector(anc, ancestor_sel, ancestors[i + 1 :]):
                    return True
        return False

    return _matches_simple_selector(node, selector)


_ATTR_SELECTOR_RE = re.compile(r"\[([^\]]+)\]")
_COMPOUND_TOKEN_RE = re.compile(r"([#.][^#.]+)")


def _split_pseudo_classes(selector: str) -> tuple[str, list[str]]:
    """Split a compound selector into ``(base_selector, [pseudo_clauses])``.

    Ignores colons inside attribute selector brackets ``[attr="a:b"]``.
    """
    bracket_depth = 0
    paren_depth = 0
    first_colon = -1
    for i, ch in enumerate(selector):
        if ch == "[":
            bracket_depth += 1
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
        elif ch == "(":
            paren_depth += 1
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
        elif ch == ":" and bracket_depth == 0 and paren_depth == 0:
            first_colon = i
            break

    if first_colon == -1:
        return selector, []

    base = selector[:first_colon]
    pseudo_tail = selector[first_colon + 1 :]
    pseudos = [p.strip() for p in pseudo_tail.split(":") if p.strip()]
    return base, pseudos


def _matches_simple_selector(node: Node, selector: str) -> bool:
    """Match a W3C compound selector on a single node.

    Supports combinations of tag/universal, multiple ``#id`` / ``.class``
    selectors, ``[attr]`` / ``[attr="val"]`` attribute selectors, and chained
    pseudo-classes (e.g. ``div.chapter``, ``a[href]``, ``p.a.b:first-child``).
    """
    if not selector:
        return False

    base, pseudos = _split_pseudo_classes(selector.strip())

    # 1. Extract and check all attribute selectors ([attr], [attr="val"])
    attr_matches = _ATTR_SELECTOR_RE.findall(base)
    if attr_matches:
        for inner in attr_matches:
            if "=" in inner:
                attr, val = inner.split("=", 1)
                attr = attr.strip()
                val = val.strip().strip("'\"")
                if node.props.get(attr) != val:
                    return False
            elif inner.strip() not in node.props:
                return False
        base = _ATTR_SELECTOR_RE.sub("", base)

    # 2. Match tag, #id, and .class parts of the compound selector
    if base and base != "*":
        # Optional leading tag name before the first '#' or '.'
        first_marker = len(base)
        for ch in ("#", "."):
            pos = base.find(ch)
            if pos != -1 and pos < first_marker:
                first_marker = pos

        tag_part = base[:first_marker]
        if tag_part and tag_part != "*" and tag_part.lower() != node.tag:
            return False

        rest = base[first_marker:]
        if rest:
            node_classes: list[str] | None = None
            for tok in _COMPOUND_TOKEN_RE.findall(rest):
                if tok.startswith("#"):
                    if node.props.get("id") != tok[1:]:
                        return False
                elif tok.startswith("."):
                    if node_classes is None:
                        node_classes = node.props.get("class", "").split()
                    if tok[1:] not in node_classes:
                        return False

    # 3. Evaluate chained pseudo-classes (if any)
    for pseudo in pseudos:
        args = ""
        if "(" in pseudo and pseudo.endswith(")"):
            pseudo, args = pseudo[:-1].split("(", 1)

        if pseudo == "first-of-type":
            if not node.parent:
                continue
            siblings = [c for c in node.parent.children if c.tag == node.tag]
            if not (siblings and siblings[0] == node):
                return False
        elif pseudo == "last-of-type":
            if not node.parent:
                continue
            siblings = [c for c in node.parent.children if c.tag == node.tag]
            if not (siblings and siblings[-1] == node):
                return False
        elif pseudo == "first-child":
            if not (node.parent and node.parent.children[0] == node):
                return False
        elif pseudo == "last-child":
            if not (node.parent and node.parent.children[-1] == node):
                return False
        elif pseudo == "nth-child":
            if not (
                node.parent
                and _matches_nth(node.parent.children.index(node) + 1, args)
            ):
                return False
        elif pseudo == "nth-of-type":
            if not node.parent:
                continue
            siblings = [c for c in node.parent.children if c.tag == node.tag]
            if not (
                node in siblings and _matches_nth(siblings.index(node) + 1, args)
            ):
                return False
        else:
            return False

    return True


def _matches_nth(index: int, formula: str) -> bool:
    """
    Evaluates nth-child logic (Supports: 'odd', 'even', or a single integer).
    """
    formula = formula.strip().lower()
    if formula == "odd":
        return index % 2 != 0
    if formula == "even":
        return index % 2 == 0
    try:
        return index == int(formula)
    except ValueError:
        return False


def _inject_declarations(
    node: Node, content: List[tinycss2.ast.Node], target_style: dict
) -> None:
    """
    Parses CSS declarations and stores them in the provided style dictionary.
    """
    declarations = tinycss2.parse_declaration_list(content)
    for decl in declarations:
        if isinstance(decl, tinycss2.ast.Declaration):
            target_style[decl.name] = "".join(
                [
                    t.serialize()
                    if hasattr(t, "serialize")
                    else str(t.value)
                    if hasattr(t, "value")
                    else str(t)
                    for t in decl.value
                ]
            ).strip()
