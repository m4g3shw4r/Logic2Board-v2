from pathlib import Path

import pytest

from src.knowledge.derive import Deriver
from src.knowledge.predicate import Tri
from src.knowledge.query import FactStore

from src.reviewer.board_ir import Board, Net, Track, Via
from src.reviewer.reviewer import Reviewer


SEED = Path("books/_facts_seed.yaml")


@pytest.fixture(scope="module")
def reviewer() -> Reviewer:
    return Reviewer(Deriver(FactStore.from_yaml(SEED)))


def _board_power(width_mil: float) -> Board:
    b = Board()
    b.nets["+5V"] = Net(name="+5V", kind="power")
    b.tracks.append(Track("+5V", (0.0, 0.0), (10.0, 0.0), width_mil, "F.Cu"))
    return b


def test_reviewer_power_net_pass(reviewer: Reviewer):
    report = reviewer.review(_board_power(20.0))
    nr = report.net_reviews[0]
    quantities = {q for q, _ in nr.verdicts}
    assert "power_trace_width_mil" in quantities
    v = next(v for q, v in nr.verdicts if q == "power_trace_width_mil")
    assert v.result is Tri.TRUE


def test_reviewer_power_net_fail(reviewer: Reviewer):
    report = reviewer.review(_board_power(6.0))
    nr = report.net_reviews[0]
    v = next(v for q, v in nr.verdicts if q == "power_trace_width_mil")
    assert v.result is Tri.FALSE
    assert "pdn.power_trace.width_20mil" in v.explain()


def test_reviewer_reports_counts(reviewer: Reviewer):
    report = reviewer.review(_board_power(6.0))
    assert report.fails >= 1


def test_reviewer_unconnected_vias_board_level(reviewer: Reviewer):
    b = Board()
    b.nets["GND"] = Net(name="GND", kind="ground")
    b.vias.append(Via(None, (5.0, 5.0), drill_mil=13.0,
                      outer_diameter_mil=25.0, layers=("F.Cu", "B.Cu")))
    report = reviewer.review(b)
    quantities = {q for q, _ in report.board_verdicts}
    assert "unconnected_via_count" in quantities
    v = next(v for q, v in report.board_verdicts if q == "unconnected_via_count")
    assert v.result is Tri.FALSE


def test_reviewer_skips_unmeasurable(reviewer: Reviewer):
    b = Board()
    b.nets["D+"] = Net(name="D+", kind="signal")
    report = reviewer.review(b)
    nr = report.net_reviews[0]
    assert any("power_trace_width_mil" in s for s in nr.skipped)


def test_reviewer_explain_contains_citations(reviewer: Reviewer):
    report = reviewer.review(_board_power(6.0))
    text = report.explain()
    assert "pdn.power_trace.width_20mil" in text
    assert "FAIL" in text
    assert "p.324" in text


def test_reviewer_via_annular_ring_pass(reviewer: Reviewer):
    b = Board()
    b.nets["+5V"] = Net(name="+5V", kind="power")
    b.vias.append(Via("+5V", (5.0, 5.0), drill_mil=13.0,
                      outer_diameter_mil=25.0, layers=("F.Cu", "B.Cu")))
    report = reviewer.review(b)
    nr = report.net_reviews[0]
    quantities = {q for q, _ in nr.verdicts}
    assert "via_annular_ring_mil" in quantities
    v = next(v for q, v in nr.verdicts if q == "via_annular_ring_mil")
    assert v.result is Tri.TRUE  # 6 mil >= 6 mil


def test_reviewer_via_annular_ring_fail(reviewer: Reviewer):
    b = Board()
    b.nets["+5V"] = Net(name="+5V", kind="power")
    b.vias.append(Via("+5V", (5.0, 5.0), drill_mil=13.0,
                      outer_diameter_mil=20.0, layers=("F.Cu", "B.Cu")))
    report = reviewer.review(b)
    nr = report.net_reviews[0]
    v = next(v for q, v in nr.verdicts if q == "via_annular_ring_mil")
    assert v.result is Tri.FALSE  # 3.5 mil < 6 mil
