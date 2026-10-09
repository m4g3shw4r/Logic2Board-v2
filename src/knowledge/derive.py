"""Derivation engine — composes facts into recommendations and verdicts.

Level 2 layer. Level 1 made chunks into facts. This turns facts into
reasoning: given a design context and a target quantity, produce a
recommendation or a verdict with a derivation chain and citations.

    store = FactStore.from_yaml(SEED)
    d = Deriver(store)

    rec = d.recommend(
        ctx={"net_kind": "power", "iout_a": 0.5},
        quantity="power_trace_width_mil",
    )
    print(rec.explain())

    v = d.check(
        ctx={"net_kind": "power"},
        quantity="power_trace_width_mil",
        value=6,
    )
    print(v.explain())
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.knowledge.facts import Basis, Fact, FactKind
from src.knowledge.predicate import Tri, evaluate as eval_pred
from src.knowledge.query import FactStore


# Empirical beats spec beats derived beats heuristic. Higher wins.
BASIS_RANK: dict[Basis, int] = {
    Basis.EMPIRICAL: 5,
    Basis.SPEC: 4,
    Basis.MANUFACTURER: 4,
    Basis.DERIVED: 3,
    Basis.HEURISTIC: 2,
}


@dataclass
class Bound:
    op: str
    value: Any
    fact: Fact

    def describe(self) -> str:
        return f"{self.op} {self.value}"


@dataclass
class Conflict:
    quantity: str
    facts: list[Fact]
    reason: str


@dataclass
class Step:
    fact_id: str
    description: str
    book: str
    page: int
    authority: int


@dataclass
class Derivation:
    target: str
    context: dict
    matched: list[Fact]
    unmatched: list[Fact]
    undetermined: list[Fact]
    bounds: list[Bound]
    recommended: Any
    chain: list[Step] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)

    def explain(self) -> str:
        lines = [f"Target:      {self.target}"]
        lines.append(f"Recommended: {self.recommended!r}")
        lines.append("")
        lines.append(f"Applicable constraints ({len(self.matched)}):")
        if not self.bounds:
            lines.append("  (none)")
        for b in self.bounds:
            c = b.fact.citation
            lines.append(
                f"  {b.op:<3} {b.value!r:<12} [{b.fact.id}]"
                f"  {c.book} p.{c.page} (auth={c.authority}, basis={b.fact.basis.value})"
            )
        if self.conflicts:
            lines.append("")
            lines.append(f"Conflicts ({len(self.conflicts)}):")
            for cf in self.conflicts:
                lines.append(f"  {cf.reason}")
                for f in cf.facts:
                    lines.append(f"    - {f.id} ({f.basis.value})")
        if self.undetermined:
            lines.append("")
            lines.append(
                f"Undetermined ({len(self.undetermined)}): "
                f"context missing fields"
            )
            for f in self.undetermined:
                lines.append(f"  - {f.id}")
        if self.unmatched:
            lines.append("")
            lines.append(
                f"Not applicable ({len(self.unmatched)}): "
                f"predicate false for this context"
            )
        return "\n".join(lines)


@dataclass
class Verdict:
    target: str
    value: Any
    result: Tri
    per_fact: list[tuple[Fact, Tri, float | None]]
    chain: list[Step] = field(default_factory=list)

    def explain(self) -> str:
        verdict_label = {
            Tri.TRUE: "PASS",
            Tri.FALSE: "FAIL",
            Tri.UNKNOWN: "UNDETERMINED",
        }[self.result]
        lines = [f"Check:  {self.target} = {self.value!r}"]
        lines.append(f"Result: {verdict_label}")
        lines.append("")
        for fact, tri, margin in self.per_fact:
            c = fact.citation
            m = f"  margin {margin:+.4g}" if margin is not None else ""
            lines.append(
                f"  [{tri.value:>7}] {fact.id:<48}{m}"
            )
            lines.append(
                f"           {c.book} p.{c.page} "
                f"(auth={c.authority}, basis={fact.basis.value})"
            )
        if not self.per_fact:
            lines.append("  (no applicable constraints)")
        return "\n".join(lines)


class Deriver:
    """Composes facts into recommendations and verdicts."""

    def __init__(self, store: FactStore):
        self.store = store

    # ------------------------------------------------------------------ api

    def recommend(self, ctx: dict, quantity: str) -> Derivation:
        """Collect applicable constraints on `quantity` and combine them."""
        matched, unmatched, undetermined = self._applicable_constraints(ctx, quantity)
        bounds = [b for b in (self._bound_from(f) for f in matched) if b is not None]
        recommended = self._combine_bounds(bounds)
        conflicts = self._detect_conflicts(quantity, matched)
        chain = [
            Step(
                fact_id=b.fact.id,
                description=b.describe(),
                book=b.fact.citation.book,
                page=b.fact.citation.page,
                authority=b.fact.citation.authority,
            )
            for b in bounds
        ]
        return Derivation(
            target=quantity,
            context=ctx,
            matched=matched,
            unmatched=unmatched,
            undetermined=undetermined,
            bounds=bounds,
            recommended=recommended,
            chain=chain,
            conflicts=conflicts,
        )

    def check(self, ctx: dict, quantity: str, value: Any) -> Verdict:
        """Evaluate `value` against every applicable constraint on `quantity`."""
        matched, _, undetermined = self._applicable_constraints(ctx, quantity)
        per_fact: list[tuple[Fact, Tri, float | None]] = []
        overall = Tri.TRUE
        for f in matched:
            b = self._bound_from(f)
            if b is None:
                continue
            tri, margin = self._evaluate_bound(b, value)
            per_fact.append((f, tri, margin))
            if tri is Tri.FALSE:
                overall = Tri.FALSE
            elif tri is Tri.UNKNOWN and overall is Tri.TRUE:
                overall = Tri.UNKNOWN
        if not per_fact and undetermined:
            overall = Tri.UNKNOWN
        chain = [
            Step(
                fact_id=f.id,
                description=self._bound_from(f).describe(),
                book=f.citation.book,
                page=f.citation.page,
                authority=f.citation.authority,
            )
            for f in matched
            if self._bound_from(f) is not None
        ]
        return Verdict(
            target=quantity,
            value=value,
            result=overall,
            per_fact=per_fact,
            chain=chain,
        )

    # -------------------------------------------------------------- internals

    def _applicable_constraints(
        self, ctx: dict, quantity: str
    ) -> tuple[list[Fact], list[Fact], list[Fact]]:
        relevant = [
            f
            for f in self.store
            if f.kind is FactKind.CONSTRAINT
            and f.payload.get("quantity") == quantity
        ]
        matched: list[Fact] = []
        unmatched: list[Fact] = []
        undetermined: list[Fact] = []
        for f in relevant:
            v = eval_pred(f.applicability, ctx)
            if v is Tri.TRUE:
                matched.append(f)
            elif v is Tri.FALSE:
                unmatched.append(f)
            else:
                undetermined.append(f)
        matched.sort(key=lambda f: -BASIS_RANK.get(f.basis, 0))
        return matched, unmatched, undetermined

    def _bound_from(self, f: Fact) -> Bound | None:
        op = f.payload.get("op")
        if op is None:
            return None
        if "limit" in f.payload:
            return Bound(op=op, value=f.payload["limit"], fact=f)
        if "limit_expr" in f.payload:
            return Bound(op=op, value=f.payload["limit_expr"], fact=f)
        return None

    def _evaluate_bound(
        self, b: Bound, value: Any
    ) -> tuple[Tri, float | None]:
        op, limit = b.op, b.value
        try:
            if op == ">=":
                ok = value >= limit
                m = self._margin(value, limit)
                return (Tri.TRUE if ok else Tri.FALSE, m)
            if op == ">":
                ok = value > limit
                return (Tri.TRUE if ok else Tri.FALSE, self._margin(value, limit))
            if op == "<=":
                ok = value <= limit
                m = self._margin(limit, value)
                return (Tri.TRUE if ok else Tri.FALSE, m)
            if op == "<":
                ok = value < limit
                return (Tri.TRUE if ok else Tri.FALSE, self._margin(limit, value))
            if op == "==":
                return (Tri.TRUE if value == limit else Tri.FALSE, None)
            if op == "!=":
                return (Tri.TRUE if value != limit else Tri.FALSE, None)
            if op == "in":
                return (Tri.TRUE if value in limit else Tri.FALSE, None)
            if op == "~":
                return (Tri.TRUE if limit in value else Tri.FALSE, None)
        except (TypeError, ValueError):
            return Tri.UNKNOWN, None
        return Tri.UNKNOWN, None

    @staticmethod
    def _margin(hi: Any, lo: Any) -> float | None:
        if isinstance(hi, (int, float)) and isinstance(lo, (int, float)):
            return float(hi) - float(lo)
        return None

    def _combine_bounds(self, bounds: list[Bound]) -> Any:
        """Return the tightest satisfiable value.

        Lower bounds (>=, >): the max is the recommendation.
        Exact bounds (==, in): returned directly if no numeric lower bound.
        Upper bounds only: no single recommendation — return None.
        """
        numeric_lower = [
            b.value
            for b in bounds
            if b.op in (">=", ">") and isinstance(b.value, (int, float))
        ]
        if numeric_lower:
            return max(numeric_lower)
        for b in bounds:
            if b.op in ("==", "in"):
                return b.value
        return None

    def _detect_conflicts(
        self, quantity: str, facts: list[Fact]
    ) -> list[Conflict]:
        """Two facts conflict if they bound the same quantity with the same op
        and basis but different limits."""
        seen: dict[tuple[str, str], list[Fact]] = {}
        for f in facts:
            b = self._bound_from(f)
            if b is None:
                continue
            key = (b.op, f.basis.value)
            seen.setdefault(key, []).append(f)
        conflicts: list[Conflict] = []
        for (op, basis), group in seen.items():
            if len(group) < 2:
                continue
            values = {repr(self._bound_from(f).value) for f in group}
            if len(values) > 1:
                conflicts.append(
                    Conflict(
                        quantity=quantity,
                        facts=group,
                        reason=(
                            f"same op {op!r}, same basis {basis}, "
                            f"different limits: {sorted(values)}"
                        ),
                    )
                )
        return conflicts
