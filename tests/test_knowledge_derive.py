from pathlib import Path

import pytest

from src.knowledge.derive import Deriver
from src.knowledge.predicate import Tri
from src.knowledge.query import FactStore


SEED = Path("books/_facts_seed.yaml")


@pytest.fixture(scope="module")
def deriver() -> Deriver:
    return Deriver(FactStore.from_yaml(SEED))


# --- recommend -------------------------------------------------------------

def test_recommend_numeric_lower_bound(deriver: Deriver):
    d = deriver.recommend(
        {"net_kind": "power"}, "power_trace_width_mil"
    )
    assert d.recommended == 20
    assert len(d.matched) == 1
    assert d.matched[0].id == "pdn.power_trace.width_20mil"
    assert not d.conflicts


def test_recommend_returns_none_for_upper_bound_only(deriver: Deriver):
    d = deriver.recommend(
        {"topology": "buck"}, "input_cap_distance_to_ic_mm"
    )
    assert d.recommended is None
    assert len(d.bounds) == 1
    assert d.bounds[0].op == "<="
    assert d.bounds[0].value == 5


def test_recommend_categorical(deriver: Deriver):
    d = deriver.recommend({}, "unconnected_via_count")
    assert d.recommended == 0
    assert d.bounds[0].op == "=="


def test_recommend_undetermined_when_context_missing(deriver: Deriver):
    d = deriver.recommend({}, "power_trace_width_mil")
    assert d.recommended is None
    assert len(d.matched) == 0
    assert len(d.undetermined) == 1
    assert d.undetermined[0].id == "pdn.power_trace.width_20mil"


def test_recommend_unmatched_when_predicate_false(deriver: Deriver):
    d = deriver.recommend(
        {"net_kind": "signal"}, "power_trace_width_mil"
    )
    assert len(d.matched) == 0
    assert len(d.unmatched) == 1
    assert len(d.undetermined) == 0


def test_recommend_unknown_quantity_returns_empty(deriver: Deriver):
    d = deriver.recommend({"net_kind": "power"}, "no_such_quantity")
    assert d.matched == []
    assert d.bounds == []
    assert d.recommended is None


# --- check -----------------------------------------------------------------

def test_check_numeric_lower_bound_pass(deriver: Deriver):
    v = deriver.check(
        {"net_kind": "power"}, "power_trace_width_mil", 20
    )
    assert v.result is Tri.TRUE
    assert len(v.per_fact) == 1
    _, tri, margin = v.per_fact[0]
    assert tri is Tri.TRUE
    assert margin == 0


def test_check_numeric_lower_bound_fail_with_margin(deriver: Deriver):
    v = deriver.check(
        {"net_kind": "power"}, "power_trace_width_mil", 6
    )
    assert v.result is Tri.FALSE
    _, tri, margin = v.per_fact[0]
    assert tri is Tri.FALSE
    assert margin == pytest.approx(-14)


def test_check_upper_bound_pass(deriver: Deriver):
    v = deriver.check(
        {"topology": "buck"}, "input_cap_distance_to_ic_mm", 3
    )
    assert v.result is Tri.TRUE
    _, tri, margin = v.per_fact[0]
    assert margin == pytest.approx(2)


def test_check_upper_bound_fail(deriver: Deriver):
    v = deriver.check(
        {"topology": "buck"}, "input_cap_distance_to_ic_mm", 10
    )
    assert v.result is Tri.FALSE
    _, tri, margin = v.per_fact[0]
    assert margin == pytest.approx(-5)


def test_check_categorical_in_pass(deriver: Deriver):
    v = deriver.check({}, "capacitor_package_class", "mlcc_smt")
    # Only fires when purpose=decoupling; without that field, UNDETERMINED.
    assert v.result is Tri.UNKNOWN


def test_check_categorical_in_with_context(deriver: Deriver):
    v = deriver.check(
        {"purpose": "decoupling"},
        "capacitor_package_class",
        "mlcc_smt",
    )
    assert v.result is Tri.TRUE
    v2 = deriver.check(
        {"purpose": "decoupling"},
        "capacitor_package_class",
        "leaded",
    )
    assert v2.result is Tri.FALSE


def test_check_boolean_equality(deriver: Deriver):
    v_ok = deriver.check({}, "unconnected_via_count", 0)
    assert v_ok.result is Tri.TRUE
    v_bad = deriver.check({}, "unconnected_via_count", 3)
    assert v_bad.result is Tri.FALSE


def test_check_undetermined_when_context_missing(deriver: Deriver):
    v = deriver.check({}, "power_trace_width_mil", 6)
    assert v.result is Tri.UNKNOWN
    assert v.per_fact == []


def test_check_mixed_result_prefers_false(deriver: Deriver):
    # If any constraint fails, verdict is FALSE, even with undetermined ones.
    v = deriver.check(
        {"net_kind": "power"}, "power_trace_width_mil", 6
    )
    assert v.result is Tri.FALSE


# --- explain ---------------------------------------------------------------

def test_explain_includes_citation(deriver: Deriver):
    v = deriver.check(
        {"net_kind": "power"}, "power_trace_width_mil", 6
    )
    text = v.explain()
    assert "FAIL" in text
    assert "pdn.power_trace.width_20mil" in text
    assert "p.324" in text


def test_explain_recommendation(deriver: Deriver):
    d = deriver.recommend(
        {"net_kind": "power"}, "power_trace_width_mil"
    )
    text = d.explain()
    assert "Recommended: 20" in text
    assert "Applicable constraints (1)" in text

def test_check_limit_expr_evaluated(deriver: Deriver):
    # xtalk.spacing.twice_line_width_under_5pct: limit_expr = 2 * signal_line_width_mil
    v = deriver.check(
        {
            "net_kind": "digital",
            "signal_line_width_mil": 5,
        },
        "signal_to_signal_spacing_mil",
        8,  # 8 >= 2*5 = 10? No, 8 < 10 → FAIL
    )
    assert v.result is Tri.FALSE
    _, tri, margin = v.per_fact[0]
    assert margin == pytest.approx(-2)


def test_check_limit_expr_pass(deriver: Deriver):
    v = deriver.check(
        {
            "net_kind": "digital",
            "signal_line_width_mil": 5,
        },
        "signal_to_signal_spacing_mil",
        12,
    )
    assert v.result is Tri.TRUE


def test_check_limit_expr_unbound_without_context(deriver: Deriver):
    # No signal_line_width_mil in context → limit_expr cannot be evaluated
    v = deriver.check(
        {"net_kind": "digital"},
        "signal_to_signal_spacing_mil",
        8,
    )
    assert v.result is Tri.UNKNOWN
    assert len(v.unbound) == 1
    assert v.unbound[0].id == "xtalk.spacing.twice_line_width_under_5pct"


def test_recommend_limit_expr_resolved(deriver: Deriver):
    d = deriver.recommend(
        {"net_kind": "digital", "signal_line_width_mil": 5},
        "signal_to_signal_spacing_mil",
    )
    assert d.recommended == 10
    assert not d.unbound
