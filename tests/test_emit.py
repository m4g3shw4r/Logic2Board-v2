"""Tests for Phase 19: Deterministic Schematic & PCB Layout Emitter."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.emit.circuit import synthesize_circuit
from src.emit.pcb import emit_pcb
from src.emit.project import emit_project
from src.emit.schematic import emit_schematic
from src.fabs.checker import validate_board_against_fab
from src.fabs.db import load_fab
from src.kicad.reader import read_file
from src.models.ir import Circuit
from src.reviewer.report import generate_review_report
from src.verification.geometry import validate_outline
from src.verification.reconcile import reconcile


# ==============================================================================
# 1. Circuit Synthesis Tests
# ==============================================================================


def test_synthesize_circuit_ldo():
    circuit = synthesize_circuit(name="ldo_demo", topology="ldo", vin=5.0, vout=3.3, iout=0.5)
    assert circuit.topology == "ldo"
    refs = {c.ref for c in circuit.components}
    assert {"J1", "J2", "TP1", "TP2", "TP3", "C1", "C2", "U1"}.issubset(refs)
    u1 = next(c for c in circuit.components if c.ref == "U1")
    assert len(u1.pins) == 3
    net_names = {n.name for n in circuit.nets}
    assert {"VIN", "VOUT", "GND"}.issubset(net_names)


def test_synthesize_circuit_buck():
    circuit = synthesize_circuit(name="buck_demo", topology="buck", vin=12.0, vout=5.0, iout=1.0)
    assert circuit.topology == "buck"
    refs = {c.ref for c in circuit.components}
    assert {"J1", "J2", "TP1", "TP2", "TP3", "C1", "C2", "U1", "L1", "C3", "R1", "R2"}.issubset(refs)
    u1 = next(c for c in circuit.components if c.ref == "U1")
    assert len(u1.pins) == 6
    net_names = {n.name for n in circuit.nets}
    assert {"VIN", "VOUT", "GND", "SW", "FB", "BOOT"}.issubset(net_names)


def test_synthesize_circuit_boost():
    circuit = synthesize_circuit(name="boost_demo", topology="boost", vin=3.7, vout=5.0, iout=0.8)
    assert circuit.topology == "boost"
    refs = {c.ref for c in circuit.components}
    assert {"J1", "J2", "TP1", "TP2", "TP3", "C1", "C2", "U1", "L1", "D1", "R1", "R2"}.issubset(refs)
    u1 = next(c for c in circuit.components if c.ref == "U1")
    assert len(u1.pins) == 6
    net_names = {n.name for n in circuit.nets}
    assert {"VIN", "VOUT", "GND", "SW", "FB"}.issubset(net_names)


# ==============================================================================
# 2. Schematic Emission & IR Reader Validation
# ==============================================================================


def test_emit_schematic_produces_valid_ast(tmp_path: Path):
    circuit = synthesize_circuit(name="sch_test", topology="buck")
    sch_file = tmp_path / "sch_test.kicad_sch"
    emit_schematic(circuit, sch_file)
    assert sch_file.exists()

    c = read_file(sch_file)
    assert c.schematic is not None
    assert len(c.schematic.symbols) == len(circuit.components)
    for sym in c.schematic.symbols:
        assert sym.pin_inventory is not None and sym.pin_inventory.value is True
        assert len(sym.pins) > 0


# ==============================================================================
# 3. PCB Emission & IR Reader Validation
# ==============================================================================


def test_emit_pcb_produces_valid_ast(tmp_path: Path):
    circuit = synthesize_circuit(name="pcb_test", topology="buck")
    pcb_file = tmp_path / "pcb_test.kicad_pcb"
    emit_pcb(circuit, pcb_file)
    assert pcb_file.exists()

    c = read_file(pcb_file)
    assert c.board is not None
    assert len(c.board.footprints) == len(circuit.components)
    assert len(c.board.tracks) >= 8
    assert len(c.board.vias) >= 2
    assert len(c.board.outline) == 4


# ==============================================================================
# 4. Topological Outline Validation
# ==============================================================================


def test_outline_validation_passes(tmp_path: Path):
    circuit = synthesize_circuit(name="outline_test", topology="buck")
    pcb_file = tmp_path / "outline_test.kicad_pcb"
    emit_pcb(circuit, pcb_file)

    c = read_file(pcb_file)
    res = validate_outline(c)
    assert res.status == "closed"
    assert res.valid is True


# ==============================================================================
# 5. Reconciliation Parity (0 Errors / Mismatches)
# ==============================================================================


def test_reconcile_emitted_board_and_sch(tmp_path: Path):
    circuit = synthesize_circuit(name="reconcile_test", topology="buck")
    sch_file = tmp_path / "reconcile_test.kicad_sch"
    pcb_file = tmp_path / "reconcile_test.kicad_pcb"
    emit_schematic(circuit, sch_file)
    emit_pcb(circuit, pcb_file)

    c_sch = read_file(sch_file)
    c_pcb = read_file(pcb_file)

    combined = Circuit(
        ir_version="1.0.0",
        units=c_pcb.units,
        sources=c_pcb.sources + c_sch.sources,
        schematic=c_sch.schematic,
        board=c_pcb.board,
        findings=[f for f in c_pcb.findings + c_sch.findings if f.code != "missing_design_side"],
    )
    res = reconcile(combined)
    assert len(res.matches) == len(circuit.components)
    assert res.summary.get("errors", 0) == 0


# ==============================================================================
# 6. Manufacturer Capability DB Fab Check
# ==============================================================================


def test_fab_check_jlcpcb_passes(tmp_path: Path):
    circuit = synthesize_circuit(name="fab_test", topology="buck")
    pcb_file = tmp_path / "fab_test.kicad_pcb"
    emit_pcb(circuit, pcb_file)

    fab = load_fab("jlcpcb")
    res = validate_board_against_fab(pcb_file, fab)
    assert res.passed is True
    assert len(res.violations) == 0
    assert res.cost_usd > 0.0


# ==============================================================================
# 7. Board Reviewer Compliance (0 FAILED, 0 UNKNOWN)
# ==============================================================================


def test_reviewer_zero_failed_zero_unknown_buck(tmp_path: Path):
    circuit = synthesize_circuit(name="rev_buck", topology="buck")
    pcb_file = tmp_path / "rev_buck.kicad_pcb"
    emit_pcb(circuit, pcb_file)

    report = generate_review_report(pcb_file, domain="all")
    assert report.status == "PASS"
    assert report.failed_count == 0
    assert report.unknown_count == 0
    assert report.passed_count >= 14


def test_reviewer_zero_failed_zero_unknown_ldo(tmp_path: Path):
    circuit = synthesize_circuit(name="rev_ldo", topology="ldo")
    pcb_file = tmp_path / "rev_ldo.kicad_pcb"
    emit_pcb(circuit, pcb_file)

    report = generate_review_report(pcb_file, domain="all")
    assert report.status == "PASS"
    assert report.failed_count == 0
    assert report.unknown_count == 0
    assert report.passed_count >= 13


def test_reviewer_zero_failed_zero_unknown_boost(tmp_path: Path):
    circuit = synthesize_circuit(name="rev_boost", topology="boost")
    pcb_file = tmp_path / "rev_boost.kicad_pcb"
    emit_pcb(circuit, pcb_file)

    report = generate_review_report(pcb_file, domain="all")
    assert report.status == "PASS"
    assert report.failed_count == 0
    assert report.unknown_count == 0
    assert report.passed_count >= 14


# ==============================================================================
# 8. Project Orchestration & Downstream Verification
# ==============================================================================


def test_emit_project_generates_all_files(tmp_path: Path):
    out_dir = tmp_path / "my_project"
    res = emit_project(
        output_dir=out_dir,
        name="pwr_5v_to_3v3",
        vin=5.0,
        vout=3.3,
        iout=0.5,
        fab="jlcpcb",
    )
    assert Path(res["schematic_path"]).exists()
    assert Path(res["pcb_path"]).exists()
    assert Path(res["proposal_path"]).exists()

    v = res["verification"]
    assert v["outline"]["valid"] is True
    assert v["reconcile"]["errors"] == 0
    assert v["fab_check"]["passed"] is True
    assert v["review"]["status"] == "PASS"
    assert v["review"]["failed"] == 0
    assert v["review"]["unknown"] == 0


# ==============================================================================
# 9. CLI End-to-End Tests
# ==============================================================================


def test_cli_emit_command(tmp_path: Path):
    out_dir = tmp_path / "cli_demo"
    cmd = [
        sys.executable,
        "-m",
        "src.cli.main",
        "emit",
        "--vin",
        "5.0",
        "--vout",
        "3.3",
        "--iout",
        "0.5",
        "--fab",
        "jlcpcb",
        "-o",
        str(out_dir),
        "--name",
        "test_cli_buck",
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0
    assert "EMITTED HARDWARE PROJECT: test_cli_buck" in p.stdout
    assert "Outline:    [CLOSED]" in p.stdout
    assert "Reconcile:  [WARN]" in p.stdout
    assert "Fab Check:  [PASS]" in p.stdout
    assert "Review:     [PASS]" in p.stdout
    assert (out_dir / "test_cli_buck.kicad_sch").exists()
    assert (out_dir / "test_cli_buck.kicad_pcb").exists()
    assert (out_dir / "test_cli_buck_proposal.json").exists()


def test_cli_reconcile_dual_arguments(tmp_path: Path):
    circuit = synthesize_circuit(name="rec_cli", topology="buck")
    sch_file = tmp_path / "rec_cli.kicad_sch"
    pcb_file = tmp_path / "rec_cli.kicad_pcb"
    emit_schematic(circuit, sch_file)
    emit_pcb(circuit, pcb_file)

    cmd = [
        sys.executable,
        "-m",
        "src.cli.main",
        "reconcile",
        str(pcb_file),
        str(sch_file),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0
    assert "status: warn" in p.stdout


def test_cli_review_emitted_board(tmp_path: Path):
    circuit = synthesize_circuit(name="rev_cli", topology="buck")
    pcb_file = tmp_path / "rev_cli.kicad_pcb"
    emit_pcb(circuit, pcb_file)

    cmd = [
        sys.executable,
        "-m",
        "src.cli.main",
        "review",
        str(pcb_file),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0
    assert "0 FAILED, 0 UNKNOWN" in p.stdout
    assert "Overall Status: PASS" in p.stdout


def test_cli_fab_check_emitted_board(tmp_path: Path):
    circuit = synthesize_circuit(name="fab_cli", topology="buck")
    pcb_file = tmp_path / "fab_cli.kicad_pcb"
    emit_pcb(circuit, pcb_file)

    cmd = [
        sys.executable,
        "-m",
        "src.cli.main",
        "fab-check",
        str(pcb_file),
        "--fab",
        "jlcpcb",
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0
    assert "FAB VERIFICATION: JLCPCB [PASS]" in p.stdout
