"""Query the fact store by DesignContext."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from src.knowledge.facts import Fact
from src.knowledge.loader import load_facts
from src.knowledge.predicate import Tri, evaluate as eval_pred


class FactStore:
    """In-memory fact store. Load once, query many times."""

    def __init__(self, facts: list[Fact]):
        self._facts = facts

    @classmethod
    def from_yaml(cls, path: Path) -> "FactStore":
        return cls(load_facts(path))

    def __len__(self) -> int:
        return len(self._facts)

    def __iter__(self):
        return iter(self._facts)

    def applicable(
        self,
        ctx: dict[str, Any],
        *,
        domain: str | None = None,
    ) -> tuple[list[Fact], list[Fact], list[Fact]]:
        """Return (matched, unmatched, undetermined) facts.

        - matched: applicability evaluated TRUE
        - unmatched: applicability evaluated FALSE
        - undetermined: applicability evaluated UNKNOWN (missing field)
        """
        matched: list[Fact] = []
        unmatched: list[Fact] = []
        undetermined: list[Fact] = []

        for f in self._facts:
            if domain and domain not in {d.value for d in f.domain}:
                continue
            verdict = eval_pred(f.applicability, ctx)
            if verdict is Tri.TRUE:
                matched.append(f)
            elif verdict is Tri.FALSE:
                unmatched.append(f)
            else:
                undetermined.append(f)

        return matched, unmatched, undetermined

    def by_id(self, fact_id: str) -> Fact | None:
        for f in self._facts:
            if f.id == fact_id:
                return f
        return None
