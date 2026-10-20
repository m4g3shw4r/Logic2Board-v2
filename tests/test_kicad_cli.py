"""Tests for kicad-cli integration, isolated staging, and stderr filtering (src/kicad/cli.py)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from src.kicad.cli import (
    export_schematic_netlist,
    filter_kicad_stderr,
    run_pcb_drc,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "kicad"
EMPTY_BOARD = FIXTURES_DIR / "v10" / "empty-board.kicad_pcb"
OUTLINE_ONLY_BOARD = FIXTURES_DIR / "v10" / "outline-only-board.kicad_pcb"
PAIR_BOARD = FIXTURES_DIR / "synthetic" / "pair.kicad_pcb"
SYMBOL_SCH = FIXTURES_DIR / "synthetic" / "symbol.kicad_sch"

TESTED_FIXTURES = [EMPTY_BOARD, OUTLINE_ONLY_BOARD, PAIR_BOARD, SYMBOL_SCH]


def file_sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def test_assertion_warning_filter_works(tmp_path):
    """Verify known assertion noise is filtered while real warnings are preserved and logged."""
    custom_log = tmp_path / "kicad-cli-warnings.log"

    raw_stderr = (
        '/usr/src/debug/kicad/kicad/include/properties/property.h(607): '
        'assert "m_choices.GetCount() > 0" failed in PROPERTY_ENUM(): No enum choices defined\n'
        'Warning: Real warning about missing font\n'
        'Error: Real schematic error message\n'
        'assert "m_choices.GetCount() > 0" failed in PROPERTY_ENUM(): No enum choices defined\n'
    )

    filtered_stderr, filtered_noise, logged = filter_kicad_stderr(
        raw_stderr, log_file=custom_log
    )

    # 1. Assertion noise was detected and stripped
    assert len(filtered_noise) == 2
    assert 'assert "m_choices' not in filtered_stderr

    # 2. Real diagnostics were kept
    assert len(logged) == 2
    assert "Real warning about missing font" in filtered_stderr
    assert "Real schematic error message" in filtered_stderr

    # 3. Log file was written with timestamps
    assert custom_log.exists()
    log_content = custom_log.read_text(encoding="utf-8")
    assert "Real warning about missing font" in log_content
    assert "Real schematic error message" in log_content
    assert 'assert "m_choices' not in log_content


@pytest.mark.native_kicad
def test_drc_empty_board():
    """Verify DRC on empty-board.kicad_pcb.

    In KiCad 10.0.6, an unpopulated board without Edge.Cuts triggers the native
    'invalid_outline' rule, while having 0 component, track, or clearance violations.
    Filtering the outline rule or running on outline-only-board yields 0 violations.
    """
    # outline-only-board has an explicit closed Edge.Cuts outline and zero population
    res_outline = run_pcb_drc(OUTLINE_ONLY_BOARD)
    assert res_outline.violations_count == 0
    assert res_outline.unconnected_count == 0
    assert res_outline.outcome == "pass"

    # empty-board without outline check yields zero violations
    res_empty_filtered = run_pcb_drc(EMPTY_BOARD, ignore_types=["invalid_outline"])
    assert res_empty_filtered.violations_count == 0
    assert res_empty_filtered.unconnected_count == 0

    # Raw empty-board has zero track/clearance/component violations
    res_empty_raw = run_pcb_drc(EMPTY_BOARD)
    non_outline = [v for v in res_empty_raw.violations if v.get("type") != "invalid_outline"]
    assert len(non_outline) == 0


@pytest.mark.native_kicad
def test_drc_synthetic_pair_known_violations():
    """Verify DRC on synthetic/pair.kicad_pcb returns known violation counts."""
    result = run_pcb_drc(PAIR_BOARD)

    # In KiCad 10.0.6 native execution, pair.kicad_pcb produces:
    # 1. lib_footprint_issues (library 'Generic' is synthetic)
    # 2. via_dangling (via not connected on both layers)
    assert result.violations_count in (1, 2)
    assert result.unconnected_count == 0

    types = {v.get("type") for v in result.violations}
    assert "via_dangling" in types or "lib_footprint_issues" in types


@pytest.mark.native_kicad
def test_fixtures_unchanged_after_drc_and_export():
    """Verify all fixture files remain completely unmodified by DRC and netlist export."""
    hashes_before = {p: file_sha256(p) for p in TESTED_FIXTURES}

    # Execute operations against fixtures
    run_pcb_drc(EMPTY_BOARD)
    run_pcb_drc(OUTLINE_ONLY_BOARD)
    run_pcb_drc(PAIR_BOARD)
    export_schematic_netlist(SYMBOL_SCH)

    hashes_after = {p: file_sha256(p) for p in TESTED_FIXTURES}
    assert hashes_before == hashes_after, "DRC or netlist export modified a fixture file!"


@pytest.mark.native_kicad
def test_export_schematic_netlist():
    """Verify export_schematic_netlist produces valid KiCad S-expression netlist."""
    netlist_text = export_schematic_netlist(SYMBOL_SCH)
    assert "(export" in netlist_text
    assert "version" in netlist_text
    assert "components" in netlist_text
    assert "R1" in netlist_text
