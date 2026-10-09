"""Tests for the KiCad → reviewer Board adapter."""
from pathlib import Path

import pytest

from src.knowledge.derive import Deriver
from src.knowledge.query import FactStore
from src.knowledge.predicate import Tri
from src.reviewer.kicad_adapter import board_from_kicad
from src.reviewer.reviewer import Reviewer


SEED = Path("books/_facts_seed.yaml")
FIXTURES = Path("tests/fixtures/kicad")


@pytest.fixture(scope="module")
def reviewer() -> Reviewer:
    return Reviewer(Deriver(FactStore.from_yaml(SEED)))


def test_adapter_loads_pair_fixture():
    board = board_from_kicad(FIXTURES / "synthetic" / "pair.kicad_pcb")
    assert len(board.nets) >= 1
    assert len(board.tracks) >= 1
    for track in board.tracks:
        # Sanity: conversion mm→mil produced plausible widths
        assert 5.0 < track.width_mil < 200.0


def test_adapter_discloses_defaults():
    board = board_from_kicad(FIXTURES / "synthetic" / "pair.kicad_pcb")
    assert "copper_oz=1.0" in board.defaults_used
    assert "epsilon_r=4.4" in board.defaults_used
    assert "fab=None" in board.defaults_used


def test_adapter_loads_empty_board():
    board = board_from_kicad(FIXTURES / "v10" / "empty-board.kicad_pcb")
    assert len(board.nets) == 0
    assert len(board.tracks) == 0
    assert len(board.vias) == 0


def test_adapter_loads_outline_only():
    board = board_from_kicad(FIXTURES / "v10" / "outline-only-board.kicad_pcb")
    assert len(board.tracks) == 0
    assert len(board.nets) == 0


def test_adapter_rejects_non_board(tmp_path: Path):
    not_a_board = tmp_path / "nope.kicad_pcb"
    not_a_board.write_text("")
    with pytest.raises(Exception):
        board_from_kicad(not_a_board)


def test_reviewer_runs_on_pair_fixture(reviewer: Reviewer):
    board = board_from_kicad(FIXTURES / "synthetic" / "pair.kicad_pcb")
    report = reviewer.review(board)
    assert report.board_summary["net_count"] >= 1
    # Report should complete; verdicts may be PASS/FAIL/UNDETERMINED
    text = report.explain()
    assert "Board review" in text


def test_reviewer_runs_on_empty_board(reviewer: Reviewer):
    board = board_from_kicad(FIXTURES / "v10" / "empty-board.kicad_pcb")
    report = reviewer.review(board)
    assert report.board_summary["net_count"] == 0
    # No failures on an empty board.
    assert report.fails == 0
    # No net-level verdicts since there are no nets.
    assert all(not nr.verdicts for nr in report.net_reviews)
    # The board-level unconnected_via check fires trivially (0 vias -> PASS).
    # TODO: distinguish trivially-satisfied checks (empty board, no vias)
    # from actively-satisfied checks. See _facts_todo.md.
    assert any(q == "unconnected_via_count" for q, _ in report.board_verdicts)

def test_reviewer_on_real_board_produces_explainable_output(reviewer: Reviewer):
    """The pair fixture has real tracks — the width check should fire
    with a citation even if the verdict is UNDETERMINED."""
    board = board_from_kicad(FIXTURES / "synthetic" / "pair.kicad_pcb")
    report = reviewer.review(board)
    text = report.explain()
    # Something must cite a book — the pipeline reached the fact store
    assert "Bogatin" in text or "PCB Design" in text or "Montrose" in text or "Morrison" in text
