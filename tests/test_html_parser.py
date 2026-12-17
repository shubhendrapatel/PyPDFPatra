from pypdfpatra.api import build_tree


def test_html_parser_ignores_stray_closing_tags():
    html = "<html><body><div></span><p>Keep me</p></div></body></html>"

    root = build_tree(html)

    body = root.children[0]
    assert body.tag == "body"
    div = body.children[0]
    assert div.tag == "div"
    assert len(div.children) == 1
    assert div.children[0].tag == "p"


def test_html_parser_closes_unclosed_inner_tags_on_ancestor_close():
    html = (
        "<html><body><div><p>Paragraph without close</div><p>Next</p></body></html>"
    )

    root = build_tree(html)

    body = root.children[0]
    assert [c.tag for c in body.children] == ["div", "p"]
    assert body.children[0].children[0].tag == "p"


def test_html_parser_auto_closes_optional_p_li_td_elements():
    html = (
        "<html><body>"
        "<p>First<div>Block closes p</div>"
        "<ul><li>One<li>Two</ul>"
        "<table><tr><td>A<td>B<tr><td>C</table>"
        "</body></html>"
    )

    root = build_tree(html)

    body = root.children[0]
    assert [c.tag for c in body.children] == ["p", "div", "ul", "table"]

    ul = body.children[2]
    assert [c.tag for c in ul.children] == ["li", "li"]

    table = body.children[3]
    assert [c.tag for c in table.children] == ["tr", "tr"]
    assert [c.tag for c in table.children[0].children] == ["td", "td"]
    assert [c.tag for c in table.children[1].children] == ["td"]
