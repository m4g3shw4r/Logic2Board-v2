"""Unit tests for S-Expression parser (src/kicad/sexpr.py)."""

from __future__ import annotations

import pytest

from src.kicad.sexpr import (
    SExprNode,
    atoms,
    child,
    children,
    format_sexpr,
    numeric,
    parse_sexpression,
    scalar,
    tag,
)


def test_parse_simple_list_and_atoms():
    """Verify basic S-expression parsing and tag extraction."""
    text = '(kicad_pcb (version 20240108) (general (thickness 1.6)))'
    root = parse_sexpression(text)

    assert root.is_list
    assert tag(root) == "kicad_pcb"
    assert scalar(root, "version") == "20240108"

    general = child(root, "general")
    assert general is not None
    assert scalar(general, "thickness") == "1.6"
    assert numeric(scalar(general, "thickness")) == 1.6


def test_character_offsets_preserved():
    """Verify that start and end character offsets precisely slice source text."""
    text = '(symbol "R1" (at 10.5 20.0 90) (value "10k"))'
    root = parse_sexpression(text)

    assert root.start == 0
    assert root.end == len(text)
    assert text[root.start : root.end] == text

    # Check child 'at' node
    at_node = child(root, "at")
    assert at_node is not None
    assert text[at_node.start : at_node.end] == "(at 10.5 20.0 90)"

    # Check atom offsets
    vals = at_node.items[1:]
    assert vals[0].value == "10.5"
    assert text[vals[0].start : vals[0].end] == "10.5"
    assert vals[1].value == "20.0"
    assert text[vals[1].start : vals[1].end] == "20.0"
    assert vals[2].value == "90"
    assert text[vals[2].start : vals[2].end] == "90"


def test_string_parsing_and_escapes():
    """Verify quoted strings with escaped characters."""
    text = r'(description "Line 1\nLine 2\tTabbed \"Quotes\" and \\backslashes\\")'
    root = parse_sexpression(text)

    desc = atoms(root)[0]
    assert desc == 'Line 1\nLine 2\tTabbed "Quotes" and \\backslashes\\'


def test_comments_and_whitespace():
    """Verify line comments (; ...) and arbitrary whitespace are skipped."""
    text = """
    ; Leading comment
    (kicad_pcb ; inline comment
      (version 20260206) ; version comment
      (layers
        (0 "F.Cu" signal)
        ; internal comment
        (31 "B.Cu" signal)
      )
    )
    ; Trailing comment
    """
    root = parse_sexpression(text)
    assert tag(root) == "kicad_pcb"
    assert scalar(root, "version") == "20260206"
    layer_node = child(root, "layers")
    assert layer_node is not None
    assert len(children(layer_node)) == 2


def test_bom_handling():
    """Verify byte order mark (\ufeff) is transparently skipped."""
    text = "\ufeff(kicad_pcb (version 20260206))"
    root = parse_sexpression(text)
    assert tag(root) == "kicad_pcb"
    assert scalar(root, "version") == "20260206"


def test_syntax_errors():
    """Verify malformed inputs raise SyntaxError."""
    # Unclosed list
    with pytest.raises(SyntaxError, match="Unclosed list"):
        parse_sexpression("(kicad_pcb (version 1)")

    # Unexpected closing paren
    with pytest.raises(SyntaxError, match="Unexpected closing parenthesis"):
        parse_sexpression("(kicad_pcb))")

    # Unterminated string
    with pytest.raises(SyntaxError, match="Unterminated string"):
        parse_sexpression('(foo "bar)')

    # List without a token
    with pytest.raises(SyntaxError, match="List requires a token"):
        parse_sexpression("()")

    # Multiple roots
    with pytest.raises(SyntaxError, match="Multiple roots"):
        parse_sexpression("(a) (b)")

    # Unsupported escape
    with pytest.raises(SyntaxError, match="Unsupported string escape"):
        parse_sexpression(r'(val "\x")')


def test_parser_limits():
    """Verify parser enforces recursion depth, node count, and character bounds."""
    # Max depth exceeded
    deep = "((((((((((a))))))))))"
    with pytest.raises(SyntaxError, match="Depth limit exceeded"):
        parse_sexpression(deep, max_depth=5)

    # Max nodes exceeded
    wide = "(root " + " ".join(f"item{i}" for i in range(100)) + ")"
    with pytest.raises(SyntaxError, match="Node limit exceeded"):
        parse_sexpression(wide, max_nodes=50)

    # Max chars exceeded
    with pytest.raises(SyntaxError, match="Input exceeds parser size limit"):
        parse_sexpression("(a)", max_chars=2)


def test_query_helpers():
    """Verify tag, children, child, atoms, scalar, and numeric helpers."""
    text = '(footprint "Generic:R_0805" (layer "F.Cu") (pad "1" smd rect) (pad "2" smd rect))'
    node = parse_sexpression(text)

    assert tag(node) == "footprint"
    assert atoms(node) == ["Generic:R_0805"]
    assert scalar(node, "layer") == "F.Cu"

    pads = children(node, "pad")
    assert len(pads) == 2
    assert atoms(pads[0]) == ["1", "smd", "rect"]
    assert atoms(pads[1]) == ["2", "smd", "rect"]

    # numeric tests
    assert numeric("123") == 123.0
    assert numeric("-45.67") == -45.67
    assert numeric("1.2e3") == 1200.0
    assert numeric("not_a_number") is None
    assert numeric(None) is None


def test_sexpr_roundtrip():
    """Verify formatting an SExprNode and re-parsing yields equivalent AST."""
    original = '(kicad_pcb (version 20260206) (layers (0 "F.Cu" signal) (44 "Edge.Cuts" user)) (footprint "Resistor:R" (at 10 20 90)))'
    ast1 = parse_sexpression(original)
    formatted = format_sexpr(ast1)
    ast2 = parse_sexpression(formatted)

    assert tag(ast1) == tag(ast2)
    assert scalar(ast1, "version") == scalar(ast2, "version")
    assert len(children(ast1)) == len(children(ast2))
    assert scalar(child(ast1, "footprint"), "at") == scalar(child(ast2, "footprint"), "at")
