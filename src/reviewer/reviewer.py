"""Deterministic board reviewer.

Queries the fact store for every quantity referenced by a constraint,
dispatches each quantity to a measurer, and evaluates the measured value
through the existing Deriver. The check list is derived from the facts —
add a fact, get a check.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from src.knowledge.derive import Deriver, Verdict
from src.knowledge.facts import FactKind
from src.knowledge.predicate import Tri

from .board_ir import Board
from .context import board_context, context_for_net
from .measures import BOARD_MEASURERS, NET_MEASURERS


@dataclass
class NetReview:
    net_name: str
    verdicts: list[tuple[str, Verdict]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


@dataclass
class ReviewReport:
    board_summary: dict
    board_verdicts: list[tuple[str, Verdict]] = field(default_factory=list)
    board_skipped: list[str] = field(default_factory=list)
    net_reviews: list[NetReview] = field(default_factory=list)

    @property
    def passes(self) -> int:
        count = sum(1 for _, v in self.board_verdicts if v.result is Tri.TRUE)
        for nr in self.net_reviews:
            count += sum(1 for _, v in nr.verdicts if v.result is Tri.TRUE)
        return count

    @property
    def fails(self) -> int:
        count = sum(1 for _, v in self.board_verdicts if v.result is Tri.FALSE)
        for nr in self.net_reviews:
            count += sum(1 for _, v in nr.verdicts if v.result is Tri.FALSE)
        return count

    @property
    def undetermined(self) -> int:
        count = sum(1 for _, v in self.board_verdicts if v.result is Tri.UNKNOWN)
        for nr in self.net_reviews:
            count += sum(1 for _, v in nr.verdicts if v.result is Tri.UNKNOWN)
        return count

    def explain(self) -> str:
        lines = [
            f"Board review: {self.board_summary.get('net_count', 0)} nets, "
            f"{self.board_summary.get('track_count', 0)} tracks, "
            f"{self.board_summary.get('via_count', 0)} vias",
            f"  PASS: {self.passes}   FAIL: {self.fails}   UNDETERMINED: {self.undetermined}",
            "",
        ]
        if self.board_verdicts:
            lines.append("Board-level:")
            for quantity, v in self.board_verdicts:
                lines.extend(_format_verdict(quantity, v, indent="  "))
            lines.append("")
        for nr in self.net_reviews:
            if not nr.verdicts:
                continue
            lines.append(f"Net: {nr.net_name}")
            for quantity, v in nr.verdicts:
                lines.extend(_format_verdict(quantity, v, indent="  "))
            lines.append("")
        return "\n".join(lines)


def _format_verdict(quantity: str, v: Verdict, indent: str) -> list[str]:
    marker = {"true": "PASS", "false": "FAIL", "unknown": "??  "}[v.result.value]
    lines = [f"{indent}[{marker}] {quantity} = {v.value!r}"]
    for fact, _tri, margin in v.per_fact:
        m = f"  margin {margin:+.4g}" if margin is not None else ""
        lines.append(
            f"{indent}      {fact.id}  "
            f"({fact.basis.value}, {fact.citation.book} p.{fact.citation.page}){m}"
        )
    for fact in v.unbound:
        lines.append(f"{indent}      {fact.id}  (unresolved limit_expr)")
    return lines


class Reviewer:
    def __init__(self, deriver: Deriver):
        self.deriver = deriver
        self._quantities: set[str] = self._collect_quantities()

    def _collect_quantities(self) -> set[str]:
        quantities: set[str] = set()
        for f in self.deriver.store:
            if f.kind is FactKind.CONSTRAINT:
                q = f.payload.get("quantity")
                if q:
                    quantities.add(q)
        return quantities

    def review(self, board: Board) -> ReviewReport:
        report = ReviewReport(
            board_summary={
                "net_count": len(board.nets),
                "track_count": len(board.tracks),
                "via_count": len(board.vias),
                "component_count": len(board.components),
            }
        )

        # Board-level checks
        board_ctx = board_context(board)
        for quantity in sorted(self._quantities):
            measurer = BOARD_MEASURERS.get(quantity)
            if measurer is None:
                continue
            try:
                value = measurer(board)
            except Exception as e:
                report.board_skipped.append(f"{quantity} (measurer error: {e})")
                continue
            if value is None:
                report.board_skipped.append(f"{quantity} (unmeasurable)")
                continue
            verdict = self.deriver.check(board_ctx, quantity, value)
            if verdict.per_fact or verdict.unbound:
                report.board_verdicts.append((quantity, verdict))

        # Net-level checks
        for net_name, net in board.nets.items():
            ctx = context_for_net(board, net)
            nr = NetReview(net_name=net_name)
            for quantity in sorted(self._quantities):
                if quantity in BOARD_MEASURERS:
                    continue
                measurer = NET_MEASURERS.get(quantity)
                if measurer is None:
                    continue
                try:
                    value = measurer(board, net)
                except Exception as e:
                    nr.skipped.append(f"{quantity} (measurer error: {e})")
                    continue
                if value is None:
                    nr.skipped.append(f"{quantity} (unmeasurable)")
                    continue
                verdict = self.deriver.check(ctx, quantity, value)
                if verdict.per_fact or verdict.unbound:
                    nr.verdicts.append((quantity, verdict))
            report.net_reviews.append(nr)

        return report
