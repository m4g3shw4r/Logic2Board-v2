"""Deterministic board reviewer.

Queries the fact store for every quantity referenced by a constraint,
dispatches each quantity to a measurer, and evaluates the measured value
through the existing Deriver. The check list is derived from the facts —
add a fact, get a check.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.knowledge.derive import Deriver, Verdict
from src.knowledge.facts import FactKind
from src.knowledge.predicate import Tri

import json

from .board_ir import Board
from .context import board_context, context_for_net
from .measures import BOARD_MEASURERS, NET_MEASURERS


DOMAIN_ALIASES: dict[str, set[str]] = {
    "si": {"signal_integrity", "si"},
    "emc": {"emc", "emi"},
    "power": {"power", "power_integrity", "pdn", "grounding"},
    "thermal": {"thermal"},
    "dfm": {"dfm", "manufacturing"},
}


def _matches_domain(fact_domains: list[str], target_domain: str) -> bool:
    if not target_domain or target_domain.lower() == "all":
        return True
    allowed = DOMAIN_ALIASES.get(target_domain.lower(), {target_domain.lower()})
    return any(d.lower() in allowed for d in fact_domains)


@dataclass
class ReviewResultItem:
    fact_id: str
    verdict: str  # "PASS" | "FAIL" | "UNKNOWN"
    quantity: str
    measured_value: Any
    limit: Any
    op: str
    message: str
    citation: str = ""
    domain: list[str] = field(default_factory=list)
    target_type: str = "board"  # "board" | "net"
    target_name: str = "board"

    @property
    def passed(self) -> bool:
        return self.verdict == "PASS"

    @property
    def description(self) -> str:
        return self.message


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
    results: list[ReviewResultItem] = field(default_factory=list)
    domain: str = "all"
    max_unknown_allowed: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def passed_count(self) -> int:
        return self.passes

    @property
    def failed_count(self) -> int:
        return self.fails

    @property
    def unknown_count(self) -> int:
        return self.undetermined

    @property
    def unknown_fact_ids(self) -> list[str]:
        return [r.fact_id for r in self.results if r.verdict == "UNKNOWN"]

    @property
    def unknown_by_domain(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for r in self.results:
            if r.verdict == "UNKNOWN":
                doms = r.domain if isinstance(r.domain, list) else [str(r.domain)]
                for d in (doms or ["unknown"]):
                    counts[d] = counts.get(d, 0) + 1
        return counts

    @property
    def status(self) -> str:
        if self.fails > 0:
            return "FAIL"
        if self.unknown_count > self.max_unknown_allowed:
            return "UNKNOWN"
        return "PASS" if self.passes > 0 else "UNKNOWN"

    @property
    def passes(self) -> int:
        return sum(1 for r in self.results if r.verdict == "PASS")

    @property
    def fails(self) -> int:
        return sum(1 for r in self.results if r.verdict == "FAIL")

    @property
    def undetermined(self) -> int:
        return sum(1 for r in self.results if r.verdict == "UNKNOWN")

    def model_dump(self) -> dict:
        return {
            "board_summary": self.board_summary,
            "status": self.status,
            "domain": self.domain,
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "unknown_count": self.unknown_count,
            "unknown_fact_ids": self.unknown_fact_ids,
            "unknown_by_domain": self.unknown_by_domain,
            "max_unknown_allowed": self.max_unknown_allowed,
            "results": [
                {
                    "fact_id": r.fact_id,
                    "verdict": r.verdict,
                    "quantity": r.quantity,
                    "measured_value": r.measured_value,
                    "limit": r.limit,
                    "op": r.op,
                    "message": r.message,
                    "citation": r.citation,
                    "domain": r.domain,
                    "target_type": r.target_type,
                    "target_name": r.target_name,
                }
                for r in self.results
            ],
            "board_skipped": self.board_skipped,
        }

    def model_dump_json(self, indent: int = 2) -> str:
        return json.dumps(self.model_dump(), indent=indent)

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

    def review(self, board: Board, domain: str = "all") -> ReviewReport:
        report = ReviewReport(
            board_summary={
                "footprint_count": len(board.components),
                "component_count": len(board.components),
                "net_count": len(board.nets),
                "track_count": len(board.tracks),
                "via_count": len(board.vias),
            },
            domain=domain,
        )

        def _record_result(quantity: str, v: Verdict, target_type: str, target_name: str) -> None:
            for fact, tri, margin in v.per_fact:
                if not _matches_domain(fact.domain, domain):
                    continue
                v_str = "PASS" if tri is Tri.TRUE else ("FAIL" if tri is Tri.FALSE else "UNKNOWN")
                op = fact.payload.get("op", "")
                lim = fact.payload.get("limit", fact.payload.get("limit_expr", ""))
                msg = f"{quantity} = {v.value!r} (limit: {op} {lim})"
                cit = f"{fact.citation.book} p.{fact.citation.page}"
                report.results.append(ReviewResultItem(
                    fact_id=fact.id,
                    verdict=v_str,
                    quantity=quantity,
                    measured_value=v.value,
                    limit=lim,
                    op=op,
                    message=msg,
                    citation=cit,
                    domain=list(fact.domain),
                    target_type=target_type,
                    target_name=target_name,
                ))
            for fact in v.unbound:
                if not _matches_domain(fact.domain, domain):
                    continue
                report.results.append(ReviewResultItem(
                    fact_id=fact.id,
                    verdict="UNKNOWN",
                    quantity=quantity,
                    measured_value=v.value,
                    limit=fact.payload.get("limit_expr", ""),
                    op=fact.payload.get("op", ""),
                    message=f"{quantity} = {v.value!r} (unresolved limit_expr)",
                    citation=f"{fact.citation.book} p.{fact.citation.page}",
                    domain=list(fact.domain),
                    target_type=target_type,
                    target_name=target_name,
                ))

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
                # Filter per-fact by domain if needed
                if domain != "all":
                    matching_pf = [t for t in verdict.per_fact if _matches_domain(t[0].domain, domain)]
                    matching_ub = [f for f in verdict.unbound if _matches_domain(f.domain, domain)]
                    if matching_pf or matching_ub:
                        report.board_verdicts.append((quantity, verdict))
                else:
                    report.board_verdicts.append((quantity, verdict))
                _record_result(quantity, verdict, "board", "board")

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
                    if domain != "all":
                        matching_pf = [t for t in verdict.per_fact if _matches_domain(t[0].domain, domain)]
                        matching_ub = [f for f in verdict.unbound if _matches_domain(f.domain, domain)]
                        if matching_pf or matching_ub:
                            nr.verdicts.append((quantity, verdict))
                    else:
                        nr.verdicts.append((quantity, verdict))
                    _record_result(quantity, verdict, "net", net_name)
            report.net_reviews.append(nr)

        return report
