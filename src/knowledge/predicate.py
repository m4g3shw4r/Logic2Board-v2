"""Three-valued (Kleene) predicate evaluator for Applicability.

An applicability predicate is a conjunction of `all_of` conditions and
a disjunction of `any_of` conditions. Both are ANDed at the end.

Missing or None context fields evaluate to UNKNOWN, never FALSE.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Tri(str, Enum):
    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"


def _and(a: Tri, b: Tri) -> Tri:
    if a is Tri.FALSE or b is Tri.FALSE:
        return Tri.FALSE
    if a is Tri.TRUE and b is Tri.TRUE:
        return Tri.TRUE
    return Tri.UNKNOWN


def _or(a: Tri, b: Tri) -> Tri:
    if a is Tri.TRUE or b is Tri.TRUE:
        return Tri.TRUE
    if a is Tri.FALSE and b is Tri.FALSE:
        return Tri.FALSE
    return Tri.UNKNOWN


@dataclass(frozen=True)
class Condition:
    field: str
    op: str
    value: Any


@dataclass(frozen=True)
class Applicability:
    all_of: tuple[Condition, ...] = ()
    any_of: tuple[Condition, ...] = ()


_OPS = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "<":  lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">":  lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "in": lambda a, b: a in b,
    "~":  lambda a, b: b in a,
}


def _eval_condition(c: Condition, ctx: dict[str, Any]) -> Tri:
    if c.field not in ctx or ctx[c.field] is None:
        return Tri.UNKNOWN
    fn = _OPS.get(c.op)
    if fn is None:
        return Tri.UNKNOWN
    try:
        return Tri.TRUE if fn(ctx[c.field], c.value) else Tri.FALSE
    except (TypeError, ValueError):
        return Tri.UNKNOWN


def evaluate(app: Applicability, ctx: dict[str, Any]) -> Tri:
    all_result = Tri.TRUE
    for c in app.all_of:
        all_result = _and(all_result, _eval_condition(c, ctx))
        if all_result is Tri.FALSE:
            return Tri.FALSE
    any_result = Tri.TRUE
    if app.any_of:
        any_result = Tri.FALSE
        for c in app.any_of:
            any_result = _or(any_result, _eval_condition(c, ctx))
    return _and(all_result, any_result)
