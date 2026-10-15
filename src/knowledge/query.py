"""Query the fact store by DesignContext."""
from __future__ import annotations

import functools
from pathlib import Path
from typing import Any

from src.knowledge.facts import Fact
from src.knowledge.loader import load_facts
from src.knowledge.predicate import Tri, evaluate as eval_pred


@functools.lru_cache(maxsize=32)
def _load_cached_facts_tuple(path_str: str) -> tuple[Fact, ...]:
    """LRU cache helper loading facts once from disk."""
    return tuple(load_facts(Path(path_str)))


class FactStore:
    """In-memory fact store with LRU caching. Load once, query many times."""

    def __init__(self, facts: list[Fact]):
        self._facts = facts
        self._cache: dict[tuple, tuple[list[Fact], list[Fact], list[Fact]]] = {}

    @classmethod
    def from_yaml(cls, path: Path | str, use_cache: bool = True) -> "FactStore":
        path_obj = Path(path).resolve()
        if use_cache:
            facts = list(_load_cached_facts_tuple(str(path_obj)))
            return cls(facts)
        return cls(load_facts(path_obj))

    @staticmethod
    def clear_all_caches() -> None:
        """Clear disk loading LRU cache."""
        _load_cached_facts_tuple.cache_clear()

    def clear_query_cache(self) -> None:
        """Clear instance query evaluation cache."""
        self._cache.clear()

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
        # Create hashable key for query cache if possible
        try:
            cache_key = (tuple(sorted((k, v) for k, v in ctx.items() if not isinstance(v, (list, dict, set)))), domain)
        except Exception:
            cache_key = None

        if cache_key is not None and cache_key in self._cache:
            m, u, und = self._cache[cache_key]
            return list(m), list(u), list(und)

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

        if cache_key is not None:
            self._cache[cache_key] = (matched, unmatched, undetermined)

        return matched, unmatched, undetermined

    def by_id(self, fact_id: str) -> Fact | None:
        for f in self._facts:
            if f.id == fact_id:
                return f
        return None
