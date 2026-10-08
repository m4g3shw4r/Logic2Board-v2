"""Restricted expression AST for constraint right-hand sides.

Whitelisted syntax only. Every variable must be a DesignContext field.
Literals are dimensionless numbers; variables carry dimensions supplied
by the caller. Evaluation propagates dimensions and rejects mismatches.
"""
from __future__ import annotations

import ast
import math
from dataclasses import dataclass
from typing import Any, Callable

from .context import validate_field
from .units import Dim, DIMENSIONLESS


class ExprError(ValueError):
    """Raised on parse, whitelist, or dimension errors."""


_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
    ast.Name, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow,
    ast.USub, ast.UAdd, ast.Call,
)

_UNARY_FUNCS: dict[str, Callable[[float], float]] = {
    "exp": math.exp, "ln": math.log, "abs": abs,
}
_BINARY_FUNCS: dict[str, Callable[[float, float], float]] = {
    "min": min, "max": max,
}


@dataclass(frozen=True)
class ParsedExpr:
    source: str
    tree: ast.Expression
    free_vars: frozenset[str]


def parse(
    source: str,
    *,
    allowed_vars: frozenset[str] | None = None,
) -> ParsedExpr:
    """Parse a restricted expression.

    `allowed_vars` is the set of variable names the expression may
    reference. If None, defaults to DESIGN_CONTEXT_FIELDS — production
    facts get strict validation; tests and analysis can pass their own.
    """
    from src.knowledge.context import DESIGN_CONTEXT_FIELDS

    valid = allowed_vars if allowed_vars is not None else DESIGN_CONTEXT_FIELDS

    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as e:
        raise ExprError(f"syntax error: {e}") from e

    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ExprError(f"disallowed node {type(node).__name__}")

    free_vars: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if node.id in _UNARY_FUNCS or node.id in _BINARY_FUNCS or node.id in ("sqrt", "table"):
                continue
            if node.id not in valid:
                raise ExprError(
                    f"unknown variable {node.id!r}; "
                    f"allowed: {sorted(valid)}"
                )
            free_vars.add(node.id)
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise ExprError("only direct function calls allowed")
            name = node.func.id
            if name in _UNARY_FUNCS or name == "sqrt":
                if len(node.args) != 1:
                    raise ExprError(f"{name} takes 1 arg")
            elif name in _BINARY_FUNCS:
                if len(node.args) != 2:
                    raise ExprError(f"{name} takes 2 args")
            elif name == "table":
                if len(node.args) != 2:
                    raise ExprError("table takes 2 args")
            else:
                raise ExprError(f"unknown function {name!r}")
    return ParsedExpr(source, tree, frozenset(free_vars))

@dataclass(frozen=True)
class Value:
    v: float
    dim: Dim


def _binop(op: ast.operator, a: Value, b: Value) -> Value:
    if isinstance(op, (ast.Add, ast.Sub)):
        if a.dim != b.dim:
            raise ExprError(f"dimension mismatch: {a.dim} vs {b.dim}")
        return Value(a.v + b.v if isinstance(op, ast.Add) else a.v - b.v, a.dim)
    if isinstance(op, ast.Mult):
        return Value(a.v * b.v, a.dim * b.dim)
    if isinstance(op, ast.Div):
        if b.v == 0.0:
            raise ExprError("division by zero")
        return Value(a.v / b.v, a.dim / b.dim)
    if isinstance(op, ast.Pow):
        if not b.dim.is_dimensionless():
            raise ExprError("exponent must be dimensionless")
        if not float(b.v).is_integer():
            raise ExprError("only integer exponents supported")
        n = int(b.v)
        return Value(a.v ** n, a.dim ** n)
    raise ExprError(f"unsupported operator {type(op).__name__}")


def _call(name: str, args: list[Value]) -> Value:
    if name == "exp":
        if not args[0].dim.is_dimensionless():
            raise ExprError("exp requires dimensionless argument")
        return Value(math.exp(args[0].v), DIMENSIONLESS)
    if name == "ln":
        if not args[0].dim.is_dimensionless():
            raise ExprError("ln requires dimensionless argument")
        return Value(math.log(args[0].v), DIMENSIONLESS)
    if name == "abs":
        return Value(abs(args[0].v), args[0].dim)
    if name == "sqrt":
        d = args[0].dim
        if any(e % 2 != 0 for e in d):
            raise ExprError(f"sqrt of {d} has non-integer exponents")
        return Value(math.sqrt(args[0].v), Dim(*(e // 2 for e in d)))
    if name == "min" or name == "max":
        if args[0].dim != args[1].dim:
            raise ExprError(f"{name}: dimension mismatch")
        f = min if name == "min" else max
        return Value(f(args[0].v, args[1].v), args[0].dim)
    raise ExprError(f"unknown function {name!r}")


class _Evaluator(ast.NodeVisitor):
    def __init__(self, env: dict[str, Value]):
        self.env = env

    def visit_Expression(self, node: ast.Expression) -> Value:
        return self.visit(node.body)

    def visit_Constant(self, node: ast.Constant) -> Value:
        if not isinstance(node.value, (int, float)) or isinstance(node.value, bool):
            raise ExprError(f"only numeric literals allowed, got {node.value!r}")
        return Value(float(node.value), DIMENSIONLESS)

    def visit_Name(self, node: ast.Name) -> Value:
        if node.id not in self.env:
            raise ExprError(f"unbound variable {node.id!r}")
        return self.env[node.id]

    def visit_BinOp(self, node: ast.BinOp) -> Value:
        return _binop(node.op, self.visit(node.left), self.visit(node.right))

    def visit_UnaryOp(self, node: ast.UnaryOp) -> Value:
        v = self.visit(node.operand)
        if isinstance(node.op, ast.USub):
            return Value(-v.v, v.dim)
        return v

    def visit_Call(self, node: ast.Call) -> Value:
        if not isinstance(node.func, ast.Name):
            raise ExprError("only direct function calls allowed")
        name = node.func.id
        if name == "table":
            raise ExprError("table() lookup not yet implemented")
        return _call(name, [self.visit(a) for a in node.args])


def evaluate(parsed: ParsedExpr, env: dict[str, Value]) -> Value:
    missing = parsed.free_vars - env.keys()
    if missing:
        raise ExprError(f"missing variables: {sorted(missing)}")
    return _Evaluator(env).visit(parsed.tree)


def check_dimensions(
    parsed: ParsedExpr,
    var_dims: dict[str, Dim],
    expected_dim: Dim,
) -> None:
    """Static dimension check with synthetic unit values."""
    missing = parsed.free_vars - var_dims.keys()
    if missing:
        raise ExprError(f"missing variable dims: {sorted(missing)}")
    synthetic = {n: Value(1.0, var_dims[n]) for n in parsed.free_vars}
    try:
        result = _Evaluator(synthetic).visit(parsed.tree)
    except ExprError:
        raise
    except ZeroDivisionError:
        # Synthetic eval can hit 1/0 only if the expression literally
        # divides by zero; treat as a real error.
        raise ExprError("expression contains division by zero at unit scale")
    if result.dim != expected_dim:
        raise ExprError(
            f"expression {parsed.source!r} has dimension {result.dim}, "
            f"expected {expected_dim}"
        )
