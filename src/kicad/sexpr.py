"""Dependency-free S-Expression parser preserving character offsets for KiCad files.

Ported from Logic2Board legacy sexpr.mjs.
Supports:
- Character offset preservation (start, end)
- Quoted strings with escapes (\\n, \\r, \\t, \\", \\\\)
- Bare atoms and comments (; ...)
- BOM handling
- Safe bounds and limits
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

NUMERIC_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$", re.IGNORECASE)


@dataclass
class SExprNode:
    """An S-Expression AST node representing either a list or an atom.

    For lists, items is a list of child SExprNode instances and value is None.
    For atoms, value is the parsed string and items is None.
    Offsets (start, end) are 0-based character offsets in the input string.
    """

    items: Optional[list[SExprNode]] = None
    value: Optional[str] = None
    start: int = 0
    end: int = 0

    @property
    def is_list(self) -> bool:
        return self.items is not None

    @property
    def is_atom(self) -> bool:
        return self.value is not None


def parse_sexpression(
    text: str,
    max_depth: int = 128,
    max_nodes: int = 500_000,
    max_chars: int = 16_000_000,
) -> SExprNode:
    """Bounded, non-evaluating S-expression parser that preserves character offsets.

    Args:
        text: Input S-expression string.
        max_depth: Maximum nested list depth.
        max_nodes: Maximum parsed nodes allowed before raising.
        max_chars: Maximum length of text string.

    Returns:
        Root SExprNode (always a list node).

    Raises:
        SyntaxError: If input is invalid, malformed, or exceeds limits.
    """
    if not isinstance(text, str) or len(text) > max_chars:
        raise SyntaxError("Input exceeds parser size limit")

    stack: list[SExprNode] = []
    root: Optional[SExprNode] = None
    count = 0
    i = 1 if text.startswith("\ufeff") else 0
    length = len(text)

    def fail(message: str) -> None:
        raise SyntaxError(f"{message} at character {i}")

    def add(node: SExprNode) -> None:
        nonlocal count, root
        count += 1
        if count > max_nodes:
            fail("Node limit exceeded")
        if stack:
            assert stack[-1].items is not None
            stack[-1].items.append(node)
        elif root is not None:
            fail("Multiple roots")
        else:
            root = node

    while i < length:
        ch = text[i]

        # Whitespace
        if ch.isspace():
            i += 1
            continue

        # Line comment
        if ch == ";":
            while i < length and text[i] != "\n":
                i += 1
            continue

        # List opening
        if ch == "(":
            if len(stack) >= max_depth:
                fail("Depth limit exceeded")
            node = SExprNode(items=[], start=i, end=0)
            i += 1
            add(node)
            stack.append(node)
            continue

        # List closing
        if ch == ")":
            if not stack:
                fail("Unexpected closing parenthesis")
            node = stack.pop()
            i += 1
            node.end = i
            if not node.items or not node.items[0].is_atom:
                fail("List requires a token")
            continue

        # Atom (quoted string or bare token)
        atom_start = i
        value = ""

        if ch == '"':
            i += 1
            closed = False
            escapes = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
            while i < length:
                c = text[i]
                i += 1
                if c == '"':
                    closed = True
                    break
                if c == "\\":
                    if i >= length:
                        fail("Unterminated escape sequence")
                    escaped = text[i]
                    i += 1
                    if escaped not in escapes:
                        fail("Unsupported string escape")
                    value += escapes[escaped]
                else:
                    value += c
            if not closed:
                fail("Unterminated string")
        else:
            while i < length and not text[i].isspace() and text[i] not in '();"':
                value += text[i]
                i += 1
            if not value:
                fail("Invalid atom")

        add(SExprNode(value=value, start=atom_start, end=i))

    if stack:
        fail("Unclosed list")
    if root is None or not root.is_list:
        fail("Expected a list root")

    return root


# Query helpers matching legacy JS API
def tag(node: Optional[SExprNode]) -> Optional[str]:
    """Return the first atom token of a list node (e.g. 'kicad_pcb')."""
    if node and node.items and node.items[0].is_atom:
        return node.items[0].value
    return None


def children(node: Optional[SExprNode], name: Optional[str] = None) -> list[SExprNode]:
    """Return child list nodes, optionally filtering by tag name."""
    if not node or not node.items:
        return []
    return [
        item for item in node.items
        if item.is_list and (name is None or tag(item) == name)
    ]


def child(node: Optional[SExprNode], name: Optional[str] = None) -> Optional[SExprNode]:
    """Return the first child list node matching name."""
    res = children(node, name)
    return res[0] if res else None


def atoms(node: Optional[SExprNode]) -> list[str]:
    """Return values of atom children after the initial tag."""
    if not node or not node.items:
        return []
    return [item.value for item in node.items[1:] if item.is_atom and item.value is not None]


def scalar(node: Optional[SExprNode], name: str) -> Optional[str]:
    """Return the first atom of child(node, name)."""
    c = child(node, name)
    if not c:
        return None
    val_atoms = atoms(c)
    return val_atoms[0] if val_atoms else None


def numeric(value: Optional[str]) -> Optional[float]:
    """Parse numeric float from string safely, returning None if invalid."""
    if not isinstance(value, str) or not NUMERIC_RE.match(value.strip()):
        return None
    try:
        val = float(value)
        return val if val == val and abs(val) != float("inf") else None
    except ValueError:
        return None


def format_sexpr(node: SExprNode) -> str:
    """Format an SExprNode back into canonical S-expression string."""
    if node.is_atom:
        val = node.value or ""
        # Quote if empty or contains delimiters / whitespace
        if not val or any(c.isspace() or c in '();"' for c in val):
            escaped = (
                val.replace("\\", "\\\\")
                .replace('"', '\\"')
                .replace("\n", "\\n")
                .replace("\r", "\\r")
                .replace("\t", "\\t")
            )
            return f'"{escaped}"'
        return val
    elif node.is_list:
        inner = " ".join(format_sexpr(item) for item in (node.items or []))
        return f"({inner})"
    return ""
