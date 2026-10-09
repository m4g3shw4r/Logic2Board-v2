"""Fact schema for the typed knowledge store.

A fact is one independently checkable claim:
    (payload, applicability, citation, basis)

Six kinds, five bases, six domains. Every fact is loadable from YAML,
validatable, and queryable by DesignContext.
"""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator

from src.knowledge.expr import ExprError, ParsedExpr, parse
from src.knowledge.predicate import Applicability


class FactKind(str, Enum):
    FORMULA       = "formula"
    CONSTRAINT    = "constraint"
    FAILURE_MODE  = "failure_mode"
    PROCEDURE     = "procedure"
    REFERENCE_ROW = "reference_row"
    PRIOR_DESIGN  = "prior_design"


class Basis(str, Enum):
    SPEC         = "spec"
    EMPIRICAL    = "empirical"
    DERIVED      = "derived"
    HEURISTIC    = "heuristic"
    MANUFACTURER = "manufacturer"


class Domain(str, Enum):
    PI  = "power_integrity"
    SI  = "signal_integrity"
    EMC = "emc"
    GND = "grounding"
    THM = "thermal"
    DFM = "dfm"


class Citation(BaseModel):
    book: str
    page: int
    authority: int = Field(default=5, ge=1, le=10)


class Fact(BaseModel):
    id: str
    kind: FactKind
    basis: Basis
    domain: list[Domain]
    payload: dict[str, Any]
    applicability: Applicability = Field(default_factory=Applicability)
    citation: Citation
    qualified_by: list[str] = Field(default_factory=list)
    notes: str | None = None

    @field_validator("payload")
    @classmethod
    def _validate_payload(cls, v, info):
        kind = info.data.get("kind")

        if kind == FactKind.FORMULA:
            if "expr" not in v:
                raise ValueError("FORMULA fact requires 'expr' in payload")
            try:
                parse(v["expr"])
            except ExprError as e:
                raise ValueError(f"FORMULA payload.expr invalid: {e}")

        if kind == FactKind.CONSTRAINT:
            if "quantity" not in v or "op" not in v:
                raise ValueError(
                    "CONSTRAINT fact requires 'quantity' and 'op' in payload"
                )
            has_limit = "limit" in v
            has_limit_expr = "limit_expr" in v
            if has_limit and has_limit_expr:
                raise ValueError(
                    "CONSTRAINT fact cannot have both 'limit' and 'limit_expr'"
                )
            if not has_limit and not has_limit_expr:
                raise ValueError(
                    "CONSTRAINT fact requires exactly one of "
                    "'limit' or 'limit_expr'"
                )
            if has_limit_expr:
                try:
                    parse(v["limit_expr"])
                except ExprError as e:
                    raise ValueError(
                        f"CONSTRAINT payload.limit_expr invalid: {e}"
                    )

        return v

