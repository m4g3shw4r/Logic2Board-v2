import pytest

from src.knowledge.units import (
    Dim, DIMENSIONLESS, LENGTH, TIME, AREA, FREQUENCY, VOLTAGE, CURRENT,
)
from src.knowledge.context import validate_field, UnknownFieldError
from src.knowledge.expr import (
    parse, evaluate, check_dimensions, ExprError, Value,
)
from src.knowledge.predicate import (
    Tri, Condition, Applicability, evaluate as eval_pred,
)


# --- units -----------------------------------------------------------------

def test_dim_multiply():
    assert LENGTH * LENGTH == Dim(L=2)

def test_dim_divide():
    assert LENGTH / TIME == Dim(L=1, T=-1)

def test_dim_pow():
    assert LENGTH ** 2 == Dim(L=2)

def test_dimensionless():
    assert LENGTH / LENGTH == DIMENSIONLESS

def test_voltage_dimension():
    # V = kg·m²·s⁻³·A⁻¹
    assert VOLTAGE == Dim(M=1, L=2, T=-3, I=-1)

def test_resistance_dimension():
    from src.knowledge.units import RESISTANCE
    assert VOLTAGE / CURRENT == RESISTANCE


# --- context ---------------------------------------------------------------

def test_valid_field():
    validate_field("topology")

def test_invalid_field_rejected():
    with pytest.raises(UnknownFieldError):
        validate_field("bogus_field")


# --- expr parse ------------------------------------------------------------

def test_parse_simple():
    p = parse("wavelength_m / 2")
    assert p.free_vars == frozenset({"wavelength_m"})

def test_parse_rejects_attribute_access():
    with pytest.raises(ExprError):
        parse("x.__class__", allowed_vars=frozenset({"x"}))

def test_parse_rejects_comprehension():
    with pytest.raises(ExprError):
        parse("[x for x in y]", allowed_vars=frozenset({"x", "y"}))

def test_parse_rejects_unknown_func():
    with pytest.raises(ExprError):
        parse("exec('rm -rf /')")

def test_parse_rejects_misspelled_field():
    # No allowed_vars => strict against DESIGN_CONTEXT_FIELDS
    with pytest.raises(ExprError):
        parse("bogus_var * 2")

def test_parse_rejects_dunder():
    with pytest.raises(ExprError):
        parse("__import__('os')")


# --- expr eval -------------------------------------------------------------

_TWO = frozenset({"a", "b"})

def test_eval_arithmetic():
    p = parse("a + b * 2", allowed_vars=_TWO)
    r = evaluate(p, {"a": Value(1.0, DIMENSIONLESS),
                     "b": Value(3.0, DIMENSIONLESS)})
    assert r.v == 7.0

def test_eval_lambda_over_two():
    p = parse("wavelength_m / 2")
    r = evaluate(p, {"wavelength_m": Value(0.3, LENGTH)})
    assert r.v == pytest.approx(0.15)
    assert r.dim == LENGTH

def test_eval_dimension_mismatch_rejected():
    p = parse("a + b", allowed_vars=_TWO)
    with pytest.raises(ExprError):
        evaluate(p, {"a": Value(1.0, LENGTH), "b": Value(1.0, TIME)})

def test_eval_division_by_zero_rejected():
    p = parse("a / b", allowed_vars=_TWO)
    with pytest.raises(ExprError):
        evaluate(p, {"a": Value(1.0, DIMENSIONLESS),
                     "b": Value(0.0, DIMENSIONLESS)})

def test_sqrt_requires_even_exponents():
    p = parse("sqrt(a)", allowed_vars=frozenset({"a"}))
    with pytest.raises(ExprError):
        evaluate(p, {"a": Value(4.0, TIME)})

def test_sqrt_of_area():
    p = parse("sqrt(a)", allowed_vars=frozenset({"a"}))
    r = evaluate(p, {"a": Value(16.0, AREA)})
    assert r.v == 4.0
    assert r.dim == LENGTH

def test_missing_variable_rejected():
    p = parse("a + b", allowed_vars=_TWO)
    with pytest.raises(ExprError):
        evaluate(p, {"a": Value(1.0, DIMENSIONLESS)})


# --- dimension check -------------------------------------------------------

def test_check_dimensions_ok():
    p = parse("f_sw_hz * 2")
    check_dimensions(p, {"f_sw_hz": FREQUENCY}, FREQUENCY)

def test_check_dimensions_mismatch():
    p = parse("v / i", allowed_vars=frozenset({"v", "i"}))
    with pytest.raises(ExprError):
        # V/I is Ω, not A
        check_dimensions(p, {"v": VOLTAGE, "i": CURRENT}, CURRENT)

def test_check_dimensions_voltage_over_current():
    from src.knowledge.units import RESISTANCE
    p = parse("v / i", allowed_vars=frozenset({"v", "i"}))
    check_dimensions(p, {"v": VOLTAGE, "i": CURRENT}, RESISTANCE)

# --- predicate -------------------------------------------------------------

def test_predicate_true():
    app = Applicability(all_of=(Condition("topology", "==", "buck"),))
    assert eval_pred(app, {"topology": "buck"}) is Tri.TRUE

def test_predicate_false():
    app = Applicability(all_of=(Condition("topology", "==", "buck"),))
    assert eval_pred(app, {"topology": "boost"}) is Tri.FALSE

def test_predicate_unknown_missing_field():
    app = Applicability(all_of=(Condition("topology", "==", "buck"),))
    assert eval_pred(app, {}) is Tri.UNKNOWN

def test_predicate_unknown_none_value():
    app = Applicability(all_of=(Condition("topology", "==", "buck"),))
    assert eval_pred(app, {"topology": None}) is Tri.UNKNOWN

def test_predicate_and_false_dominates_unknown():
    app = Applicability(all_of=(
        Condition("topology", "==", "buck"),
        Condition("f_sw_hz", "<=", 1e6),
    ))
    assert eval_pred(app, {"topology": "boost"}) is Tri.FALSE

def test_predicate_or_unknown():
    app = Applicability(any_of=(
        Condition("topology", "==", "buck"),
        Condition("topology", "==", "boost"),
    ))
    assert eval_pred(app, {}) is Tri.UNKNOWN

def test_predicate_empty_is_true():
    assert eval_pred(Applicability(), {}) is Tri.TRUE

def test_predicate_any_of_true_dominates():
    app = Applicability(any_of=(
        Condition("topology", "==", "buck"),
        Condition("f_sw_hz", "<=", 1e6),
    ))
    assert eval_pred(app, {"topology": "buck"}) is Tri.TRUE
