"""YAML loader for hand-curated facts. Fails loudly on schema errors."""
from __future__ import annotations

from pathlib import Path
import yaml
from pydantic import ValidationError

from src.knowledge.facts import Fact


class FactLoadError(ValueError):
    pass


def load_facts(path: Path) -> list[Fact]:
    text = path.read_text()
    raw = yaml.safe_load(text)
    if not isinstance(raw, list):
        raise FactLoadError(f"{path}: top level must be a list of facts")
    facts: list[Fact] = []
    for i, entry in enumerate(raw):
        try:
            facts.append(Fact.model_validate(entry))
        except ValidationError as e:
            raise FactLoadError(
                f"{path}: fact #{i} (id={entry.get('id', '?')}) failed:\n{e}"
            ) from e
    _check_unique_ids(facts, path)
    _check_qualified_by(facts, path)
    return facts


def _check_unique_ids(facts: list[Fact], path: Path) -> None:
    seen: set[str] = set()
    for f in facts:
        if f.id in seen:
            raise FactLoadError(f"{path}: duplicate fact id {f.id!r}")
        seen.add(f.id)


def _check_qualified_by(facts: list[Fact], path: Path) -> None:
    ids = {f.id for f in facts}
    for f in facts:
        for qid in f.qualified_by:
            if qid not in ids:
                raise FactLoadError(
                    f"{path}: fact {f.id!r} references unknown qualified_by "
                    f"id {qid!r}"
                )
