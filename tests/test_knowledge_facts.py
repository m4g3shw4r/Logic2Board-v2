from pathlib import Path

import pytest

from src.knowledge.facts import Basis, Domain, Fact, FactKind
from src.knowledge.loader import FactLoadError, load_facts
from src.knowledge.query import FactStore
from src.knowledge.predicate import Tri


SEED = Path("books/_facts_seed.yaml")
SEED_MIN_COUNT = 100   # bump on each batch commit

def test_seed_loads():
    facts = load_facts(SEED)
    assert len(facts) >= SEED_MIN_COUNT, (
        f"seed has {len(facts)} facts, expected >= {SEED_MIN_COUNT}"
    )

def test_seed_facts_have_citations():
    for f in load_facts(SEED):
        assert f.citation.book
        assert f.citation.page > 0
        assert 1 <= f.citation.authority <= 10


def test_formula_requires_expr():
    with pytest.raises(Exception):
        Fact(
            id="x", kind=FactKind.FORMULA, basis=Basis.DERIVED,
            domain=[Domain.PI], payload={},
            citation={"book": "b", "page": 1},
        )


def test_constraint_requires_quantity_and_op():
    with pytest.raises(Exception):
        Fact(
            id="x", kind=FactKind.CONSTRAINT, basis=Basis.SPEC,
            domain=[Domain.PI], payload={"quantity": "w"},
            citation={"book": "b", "page": 1},
        )


def test_duplicate_id_rejected(tmp_path: Path):
    p = tmp_path / "dup.yaml"
    p.write_text(
        "- id: a\n  kind: formula\n  basis: derived\n  domain: [power_integrity]\n"
        "  payload: {expr: '1+1'}\n  citation: {book: b, page: 1}\n"
        "- id: a\n  kind: formula\n  basis: derived\n  domain: [power_integrity]\n"
        "  payload: {expr: '1+1'}\n  citation: {book: b, page: 1}\n"
    )
    with pytest.raises(FactLoadError, match="duplicate"):
        load_facts(p)


def test_qualified_by_dangling_rejected(tmp_path: Path):
    p = tmp_path / "dangle.yaml"
    p.write_text(
        "- id: a\n  kind: formula\n  basis: derived\n  domain: [power_integrity]\n"
        "  payload: {expr: '1+1'}\n  citation: {book: b, page: 1}\n"
        "  qualified_by: [nope]\n"
    )
    with pytest.raises(FactLoadError, match="unknown qualified_by"):
        load_facts(p)


def test_query_matches_buck_context():
    store = FactStore.from_yaml(SEED)
    matched, unmatched, undetermined = store.applicable(
        {"topology": "buck", "f_sw_hz": 500_000}
    )
    ids = {f.id for f in matched}
    assert "buck.input_cap_placement.closest_to_ic" in ids
    assert "buck.switching_loop_area.max_25mm2_at_1mhz" in ids


def test_query_unknown_when_field_missing():
    store = FactStore.from_yaml(SEED)
    matched, unmatched, undetermined = store.applicable({})
    # Facts with empty applicability match trivially; ones needing
    # context fields go to undetermined.
    undetermined_ids = {f.id for f in undetermined}
    assert "buck.input_cap_placement.closest_to_ic" in undetermined_ids


def test_query_domain_filter():
    store = FactStore.from_yaml(SEED)
    matched, _, _ = store.applicable(
        {"topology": "buck", "f_sw_hz": 500_000, "purpose": "decoupling"},
        domain="power_integrity",
    )
    assert all("power_integrity" in {d.value for d in f.domain} for f in matched)

def test_constraint_requires_limit_or_limit_expr():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Fact(
            id="x", kind=FactKind.CONSTRAINT, basis=Basis.SPEC,
            domain=[Domain.PI],
            payload={"quantity": "w", "op": ">="},
            citation={"book": "b", "page": 1},
        )


def test_constraint_rejects_both_limit_and_limit_expr():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Fact(
            id="x", kind=FactKind.CONSTRAINT, basis=Basis.SPEC,
            domain=[Domain.PI],
            payload={
                "quantity": "w", "op": ">=",
                "limit": 5, "limit_expr": "f_sw_hz / 1000",
            },
            citation={"book": "b", "page": 1},
        )
