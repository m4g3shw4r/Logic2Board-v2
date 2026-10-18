"""Phase 26: Bench Bring-Up Protocol & SPICE-to-Hardware Correlation Engine Tests.

Verifies:
1. extract_bench_targets extracts expected Vout (~3.3V), Fsw (400kHz), and SPICE summary from emitted buck.
2. generate_bringup_protocol_md creates complete 4-stage bringup checklist markdown.
3. evaluate_bench_correlation passes on nominal bench measurements (all 5 gates True).
4. evaluate_bench_correlation fails on unpowered power short (R(VIN, GND) = 12 ohm).
5. evaluate_bench_correlation fails on Vout drift (Vout = 2.75V, > 3% error).
6. evaluate_bench_correlation fails on excessive ripple (220 mV pp).
7. evaluate_bench_correlation fails on switching frequency mismatch (150 kHz vs 400 kHz).
8. l2b bringup CLI end-to-end integration (protocol generation + correlation evaluation).
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from src.emit.circuit import synthesize_circuit
from src.emit.pcb import emit_pcb
from src.emit.schematic import emit_schematic
from src.propose.models import DesignSpec
from src.verification.bringup import (
    BenchMeasurement,
    evaluate_bench_correlation,
    extract_bench_targets,
    generate_bringup_protocol_md,
)


@pytest.fixture
def emitted_buck_board(tmp_path: Path) -> tuple[Path, Path]:
    """Emit a reference 12V to 3.3V 1A buck converter board and schematic."""
    spec = DesignSpec(vin_min=10.0, vin_max=14.0, vout=3.3, iout=1.0, topology="buck")
    circuit = synthesize_circuit(spec)
    pcb_p = tmp_path / "test_buck.kicad_pcb"
    sch_p = tmp_path / "test_buck.kicad_sch"
    emit_pcb(circuit, pcb_p)
    emit_schematic(circuit, sch_p)
    return pcb_p, sch_p


def test_extract_bench_targets_buck_3v3(emitted_buck_board: tuple[Path, Path]):
    """Verifies expected Vout ~ 3.3V, Fsw = 400kHz, and SPICE summary extraction."""
    pcb_p, sch_p = emitted_buck_board
    targets = extract_bench_targets(pcb_p, sch_p)

    assert abs(targets["expected_vout_v"] - 3.3) < 0.1
    assert targets["expected_fsw_khz"] == 400.0
    assert targets["max_case_temp_c"] == 105.0
    assert targets["max_ripple_mv_pp"] > 0.0
    assert "PASS" in targets["spice_summary"]


def test_generate_bringup_protocol_md(emitted_buck_board: tuple[Path, Path], tmp_path: Path):
    """Verifies BRINGUP_PROTOCOL.md is created and contains all 4 bring-up stages and expected targets."""
    pcb_p, sch_p = emitted_buck_board
    out_md = tmp_path / "BRINGUP_PROTOCOL.md"
    result_path = generate_bringup_protocol_md(pcb_p, sch_p, out_md)

    assert result_path.is_file()
    content = result_path.read_text(encoding="utf-8")
    assert "Board & BOM Summary" in content
    assert "Stage 1 — Visual Inspection & Unpowered Continuity Gate" in content
    assert "Stage 2 — Current-Limited First Power-On" in content
    assert "Stage 3 — 10x Scope Probe Ripple & Frequency Measurement" in content
    assert "Stage 4 — Command to Log & Correlate" in content
    assert "Expected Vout:" in content
    assert "3.28 V" in content or "3.30 V" in content or "3.3" in content
    assert "400.0 kHz" in content


def test_bench_correlation_pass_nominal(emitted_buck_board: tuple[Path, Path]):
    """Verifies nominal bench measurements return status == 'PASS' and all_passed is True."""
    pcb_p, sch_p = emitted_buck_board
    meas = BenchMeasurement(
        continuity_vin_gnd_ohm=15000.0,
        continuity_vout_gnd_ohm=6000.0,
        measured_vout_v=3.31,
        measured_ripple_mv_pp=11.5,
        measured_fsw_khz=396.0,
        measured_ic_temp_c=44.0,
    )
    result = evaluate_bench_correlation(pcb_p, sch_p, meas)

    assert result["status"] == "PASS"
    assert result["all_passed"] is True
    assert all(result["gates"].values())
    assert result["deltas"]["vout_error_pct"] < 3.0
    assert result["deltas"]["fsw_error_pct"] < 15.0


def test_bench_correlation_fails_power_short(emitted_buck_board: tuple[Path, Path]):
    """Verifies continuity_vin_gnd_ohm=12.0 fails unpowered_shorts_gate."""
    pcb_p, sch_p = emitted_buck_board
    meas = BenchMeasurement(
        continuity_vin_gnd_ohm=12.0,
        continuity_vout_gnd_ohm=5000.0,
        measured_vout_v=3.30,
    )
    result = evaluate_bench_correlation(pcb_p, sch_p, meas)

    assert result["status"] == "FAIL"
    assert result["all_passed"] is False
    assert result["gates"]["unpowered_shorts_gate"] is False


def test_bench_correlation_fails_vout_drift(emitted_buck_board: tuple[Path, Path]):
    """Verifies measured_vout_v=2.75 (> 3% error) fails vout_regulation_gate."""
    pcb_p, sch_p = emitted_buck_board
    meas = BenchMeasurement(
        continuity_vin_gnd_ohm=10000.0,
        continuity_vout_gnd_ohm=5000.0,
        measured_vout_v=2.75,
    )
    result = evaluate_bench_correlation(pcb_p, sch_p, meas)

    assert result["status"] == "FAIL"
    assert result["all_passed"] is False
    assert result["gates"]["vout_regulation_gate"] is False


def test_bench_correlation_fails_excessive_ripple(emitted_buck_board: tuple[Path, Path]):
    """Verifies measured_ripple_mv_pp=220.0 fails ripple_limit_gate."""
    pcb_p, sch_p = emitted_buck_board
    meas = BenchMeasurement(
        continuity_vin_gnd_ohm=10000.0,
        continuity_vout_gnd_ohm=5000.0,
        measured_vout_v=3.30,
        measured_ripple_mv_pp=220.0,
    )
    result = evaluate_bench_correlation(pcb_p, sch_p, meas)

    assert result["status"] == "FAIL"
    assert result["all_passed"] is False
    assert result["gates"]["ripple_limit_gate"] is False


def test_bench_correlation_fails_fsw_mismatch(emitted_buck_board: tuple[Path, Path]):
    """Verifies measured_fsw_khz=150.0 on a 400kHz TPS54302 board fails fsw_correlation_gate."""
    pcb_p, sch_p = emitted_buck_board
    meas = BenchMeasurement(
        continuity_vin_gnd_ohm=10000.0,
        continuity_vout_gnd_ohm=5000.0,
        measured_vout_v=3.30,
        measured_fsw_khz=150.0,
    )
    result = evaluate_bench_correlation(pcb_p, sch_p, meas)

    assert result["status"] == "FAIL"
    assert result["all_passed"] is False
    assert result["gates"]["fsw_correlation_gate"] is False


def test_cli_bringup_protocol_and_correlation_end_to_end(tmp_path: Path):
    """Exercises l2b build -> l2b bringup <pcb> (protocol) -> l2b bringup <pcb> --vout ... (exit code 0)."""
    build_dir = tmp_path / "cli_buck_build"
    # 1. Build turnkey release
    proc_build = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.cli.main",
            "build",
            "12V to 3.3V 1A buck converter for JLCPCB",
            "-o",
            str(build_dir),
            "--author",
            "M4",
            "--name",
            "cli_test_buck",
        ],
        capture_output=True,
        text=True,
    )
    assert proc_build.returncode == 0, f"l2b build failed: {proc_build.stderr}"

    pcb_path = build_dir / "cli_test_buck.kicad_pcb"
    assert pcb_path.is_file(), "Built PCB file not found"

    # 2. Protocol generation mode
    proc_protocol = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.cli.main",
            "bringup",
            str(pcb_path),
        ],
        capture_output=True,
        text=True,
    )
    assert proc_protocol.returncode == 0, f"bringup protocol failed: {proc_protocol.stderr}"
    protocol_md = build_dir / "cli_test_buck_BRINGUP_PROTOCOL.md"
    assert protocol_md.is_file(), "Bringup protocol markdown not generated"

    # 3. Correlation evaluation mode
    proc_corr = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.cli.main",
            "bringup",
            str(pcb_path),
            "--vout",
            "3.31",
            "--ripple-mv",
            "12.0",
            "--fsw-khz",
            "398.0",
            "--temp-c",
            "42.0",
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    assert proc_corr.returncode == 0, f"bringup correlation failed: {proc_corr.stderr}"
    data = json.loads(proc_corr.stdout)
    assert data["status"] == "PASS"
    assert data["all_passed"] is True
    assert data["gates"]["vout_regulation_gate"] is True
