"""Ground-Truth Independent Oracles, Recomputed Power Physics, Provenance/UNKNOWN Gates,
Mutation Testing Harness & Import Contracts Tests (Phases 22–25 — Decisions D1–D10).

Private renderer calls exercise unqualified output behavior, not release approval.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from src.emit.circuit import synthesize_circuit
from src.emit.pcb import emit_pcb
from src.emit.por import (
    McuBlockSpec,
    PeripheralBlockSpec,
    PowerRailSpec,
    SystemPOR,
    synthesize_por_circuit,
)
from src.emit.release import _render_unqualified_fab_bundle
from src.emit.schematic import emit_schematic
from src.models.ir import Board, Component
from src.propose.models import DesignSpec
from src.propose.simulate import simulate_emitted_schematic
from src.reviewer.measures import measure_emitted_power_stage
from src.reviewer.report import generate_review_report
from src.tools.doc_sync import sync_docs
from src.verification.gates import DEMO_SPECS_20, run_all_gates
from src.verification.import_contracts import check_import_contracts
from src.verification.mutation import run_mutation_suite
from src.verification.provenance import check_provenance_gate
from src.verification.sweep import run_parametric_sweep

POR_DEMO_MAP = {
    "demo_12_por_stm32_i2c": SystemPOR(
        project_name="demo_12_por_stm32_i2c",
        rails=[PowerRailSpec(name="3V3", vin_v=12.0, vout_v=3.3, max_current_a=1.0)],
        mcu=McuBlockSpec(ref="U_MCU", mpn="STM32F103", package="SOIC-8", vcc_rail="3V3", current_draw_a=0.15),
        peripherals=[PeripheralBlockSpec(ref="U_SENS", name="BME280", interface="I2C", package="SOT-23-6", vcc_rail="3V3", current_draw_a=0.02)],
        inject_i2c_pullups=True,
    ),
    "demo_13_por_stm32_uart": SystemPOR(
        project_name="demo_13_por_stm32_uart",
        rails=[PowerRailSpec(name="3V3", vin_v=12.0, vout_v=3.3, max_current_a=1.0)],
        mcu=McuBlockSpec(ref="U_MCU", mpn="STM32F103", package="SOIC-8", vcc_rail="3V3", current_draw_a=0.15),
        peripherals=[PeripheralBlockSpec(ref="U_UART", name="DEBUG_UART", interface="UART", package="SOT-23-6", vcc_rail="3V3", current_draw_a=0.01, connections={"TX": "MCU_RX", "RX": "MCU_TX"})],
    ),
    "demo_14_por_stm32_i2c_uart": SystemPOR(
        project_name="demo_14_por_stm32_i2c_uart",
        rails=[PowerRailSpec(name="3V3", vin_v=12.0, vout_v=3.3, max_current_a=1.5)],
        mcu=McuBlockSpec(ref="U_MCU", mpn="STM32F103", package="SOIC-8", vcc_rail="3V3", current_draw_a=0.15),
        peripherals=[
            PeripheralBlockSpec(ref="U_SENS", name="BME280", interface="I2C", package="SOT-23-6", vcc_rail="3V3", current_draw_a=0.02),
            PeripheralBlockSpec(ref="U_UART", name="DEBUG_UART", interface="UART", package="SOT-23-6", vcc_rail="3V3", current_draw_a=0.01, connections={"TX": "MCU_RX", "RX": "MCU_TX"}),
        ],
        inject_i2c_pullups=True,
    ),
    "demo_15_por_esp32_i2c": SystemPOR(
        project_name="demo_15_por_esp32_i2c",
        rails=[PowerRailSpec(name="3V3", vin_v=5.0, vout_v=3.3, max_current_a=1.5)],
        mcu=McuBlockSpec(ref="U_MCU", mpn="ESP32-WROOM", package="SOIC-8", vcc_rail="3V3", current_draw_a=0.25),
        peripherals=[PeripheralBlockSpec(ref="U_SENS", name="BME280", interface="I2C", package="SOT-23-6", vcc_rail="3V3", current_draw_a=0.02)],
        inject_i2c_pullups=True,
    ),
    "demo_16_por_rp2040_i2c_uart": SystemPOR(
        project_name="demo_16_por_rp2040_i2c_uart",
        rails=[PowerRailSpec(name="3V3", vin_v=12.0, vout_v=3.3, max_current_a=1.0)],
        mcu=McuBlockSpec(ref="U_MCU", mpn="RP2040", package="SOIC-8", vcc_rail="3V3", current_draw_a=0.10),
        peripherals=[
            PeripheralBlockSpec(ref="U_SENS", name="BME280", interface="I2C", package="SOT-23-6", vcc_rail="3V3", current_draw_a=0.02),
            PeripheralBlockSpec(ref="U_UART", name="DEBUG_UART", interface="UART", package="SOT-23-6", vcc_rail="3V3", current_draw_a=0.01, connections={"TX": "MCU_RX", "RX": "MCU_TX"}),
        ],
        inject_i2c_pullups=True,
    ),
}


# =============================================================================
# 1. Decision D1: Independent kicad-cli DRC & ERC Oracles across 20 Demo Specs
# =============================================================================


def test_d1_kicad_cli_erc_20_demo_specs(tmp_path: Path):
    """Verify that all 20 fixed demo specs pass kicad-cli sch erc with 0 errors."""
    kicad_bin = shutil.which("kicad-cli")
    if not kicad_bin:
        pytest.skip("kicad-cli not found on PATH")

    for idx, item in enumerate(DEMO_SPECS_20):
        name = item["name"]
        if item.get("is_por"):
            c = synthesize_por_circuit(POR_DEMO_MAP[name])
        else:
            spec = DesignSpec(
                vin_min=item["vin"] * 0.95,
                vin_max=item["vin"] * 1.05,
                vout=item["vout"],
                iout=item["iout"],
                topology=item["topology"],
            )
            c = synthesize_circuit(spec)

        sch_p = tmp_path / f"{name}.kicad_sch"
        emit_schematic(c, sch_p)

        erc_json = tmp_path / f"{name}_erc.json"
        cmd = [kicad_bin, "sch", "erc", "--format", "json", "-o", str(erc_json), str(sch_p)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert erc_json.is_file(), f"ERC JSON was not generated for {name}"

        erc_data = json.loads(erc_json.read_text(encoding="utf-8"))
        errors = [v for v in erc_data.get("violations", []) if v.get("severity") == "error"]
        assert len(errors) == 0, f"Demo spec {name} failed ERC with {len(errors)} errors: {errors}"


def test_d1_kicad_cli_pcb_drc_demo_specs(tmp_path: Path, routed_baseline: dict[str, Any]):
    """Verify representative demo specs pass 7-gate pipeline including kicad-cli pcb drc with 0 errors and 0 unconnected."""
    kicad_bin = shutil.which("kicad-cli")
    if not kicad_bin:
        pytest.skip("kicad-cli not found on PATH")

    pcb_p = tmp_path / "buck_demo.kicad_pcb"
    sch_p = tmp_path / "buck_demo.kicad_sch"
    shutil.copy2(routed_baseline["pcb"], pcb_p)
    shutil.copy2(routed_baseline["sch"], sch_p)
    circuit = routed_baseline["circuit"]

    rep = run_all_gates(pcb_p, sch_p, circuit=circuit, route_if_unrouted=False)
    assert rep["all_passed"] is True, f"7-gate check failed: {rep['gates']}"

    g6 = rep["gates"]["gate_6_kicad_drc"]
    assert g6["status"] == "PASS"
    assert g6["drc_errors_count"] == 0
    assert g6["unconnected_count"] == 0


# =============================================================================
# 2. Decision D1: KiCad Gerber Export + Cross-Check & Emitted Netlist SPICE
# =============================================================================


def test_d1_unqualified_renderer_cross_check_and_spice(tmp_path: Path, emitted_baselines: dict[str, Any]):
    """Verify _render_unqualified_fab_bundle uses kicad-cli export + cross-check (<1um) and simulate_emitted_schematic simulates schematic."""
    base = emitted_baselines["buck"]
    pcb_p = tmp_path / "release_test.kicad_pcb"
    sch_p = tmp_path / "release_test.kicad_sch"
    shutil.copy2(base["pcb"], pcb_p)
    shutil.copy2(base["sch"], sch_p)

    out_dir = tmp_path / "fab_release_out"
    bundle = _render_unqualified_fab_bundle(pcb_p, output_dir=out_dir)

    assert bundle.gerber_exporter_source == "kicad-cli+crosscheck"
    assert bundle.outline_tolerance_mm is not None
    assert bundle.outline_tolerance_mm < 0.001  # < 1 um outline cross-check tolerance
    assert bundle.drill_hole_counts_match is True
    assert bundle.gerber_zip_path.is_file()

    # SPICE Oracle verification from emitted schematic
    spice_res = simulate_emitted_schematic(sch_p)
    assert len(spice_res) > 0
    assert all(s.status == "PASS" for s in spice_res)


# =============================================================================
# 3. Decision D2: Fault-Injection Mutation Testing Harness
# =============================================================================


def test_d2_mutation_testing_harness(tmp_path: Path, routed_baseline: dict[str, Any]):
    """Verify that run_mutation_suite achieves c_gate >= 0.95 across all 7 fault classes."""
    pcb_p = tmp_path / "mut_base.kicad_pcb"
    sch_p = tmp_path / "mut_base.kicad_sch"
    shutil.copy2(routed_baseline["pcb"], pcb_p)
    shutil.copy2(routed_baseline["sch"], sch_p)

    res = run_mutation_suite(pcb_p, sch_p, trials_per_class=5)
    assert res["all_passed"] is True, f"Mutation harness failed threshold: {res['classes']}"
    assert res["overall_c_gate"] >= 0.95

    for fault_class, info in res["classes"].items():
        assert info["c_gate"] >= 0.95, f"Fault class '{fault_class}' detection {info['c_gate']} < 0.95"


# =============================================================================
# 4. Decision D3: Parametric Sweep
# =============================================================================


def test_d3_25_case_parametric_sweep():
    """Verify run_parametric_sweep passes 25/25 fast sweep with 0 invariant failures."""
    res = run_parametric_sweep(n_cases=25, drc_sample_size=5)
    assert res["all_passed"] is True, f"Sweep failed {res['failed_count']} cases: {res['failures'][:5]}"
    assert res["passed_count"] == 25
    assert res["failed_count"] == 0
    assert res["sampled_erc_all_passed"] is True


@pytest.mark.slow
def test_d3_500_case_parametric_sweep():
    """Verify run_parametric_sweep passes 500/500 cases with 0 invariant failures."""
    res = run_parametric_sweep(n_cases=500, drc_sample_size=10)
    assert res["all_passed"] is True, f"Sweep failed {res['failed_count']} cases: {res['failures'][:5]}"
    assert res["passed_count"] == 500
    assert res["failed_count"] == 0
    assert res["sampled_erc_all_passed"] is True


# =============================================================================
# 5. Decision D4: Recomputed Power Stage Physics from Emitted BOM Values
# =============================================================================


def test_d4_recomputed_power_stage_physics(tmp_path: Path):
    """Verify reviewer recomputes delta_IL, Isat, Cout, Cin, Tj and catches corrupted BOM values."""
    spec = DesignSpec(vin_min=10.0, vin_max=14.0, vout=3.3, iout=1.0, topology="buck")
    circuit = synthesize_circuit(spec)

    pcb_p = tmp_path / "power_d4.kicad_pcb"
    emit_pcb(circuit, pcb_p)

    # Valid board passes review with 0 failed and 0 unknown
    rep = generate_review_report(pcb_p, domain="all")
    assert rep.status == "PASS"
    assert rep.failed_count == 0
    assert rep.unknown_count == 0

    # Corrupt L1 to 0.01uH on PCB -> should trigger power.emitted.ripple_ratio_max violation
    pcb_txt = pcb_p.read_text(encoding="utf-8")
    import re
    corrupted_txt = re.sub(r'(\(fp_text\s+value\s+)"[0-9.]+uH"', r'\1"0.01uH"', pcb_txt, count=1)
    pcb_corrupt = tmp_path / "power_d4_corrupted_l.kicad_pcb"
    pcb_corrupt.write_text(corrupted_txt, encoding="utf-8")

    rep_bad = generate_review_report(pcb_corrupt, domain="all")
    assert rep_bad.status == "FAIL"
    assert any(f.fact_id == "power.emitted.ripple_ratio_max" for f in rep_bad.results)


# =============================================================================
# 6. Decision D6 & D7: Provenance Gate 7 & UNKNOWN Metric Histogram
# =============================================================================


def test_d6_d7_provenance_gate_and_unknown_metric(tmp_path: Path):
    """Verify Gate 7 rejects skeleton parts and ReviewReport enforces unknown_count == 0."""
    spec = DesignSpec(vin_min=10.0, vin_max=14.0, vout=3.3, iout=1.0, topology="buck")
    circuit = synthesize_circuit(spec)

    # Provenance gate passes on valid synthesized circuit
    ok, violations = check_provenance_gate(circuit)
    assert ok is True
    assert violations == []

    # Inject skeleton provenance component
    circuit.components[0].provenance = "skeleton"
    ok_skel, violations_skel = check_provenance_gate(circuit)
    assert ok_skel is False
    assert any("skeleton" in v.lower() for v in violations_skel)

    # ReviewReport UNKNOWN tracking
    pcb_p = tmp_path / "prov_test.kicad_pcb"
    emit_pcb(circuit, pcb_p)
    rep = generate_review_report(pcb_p, domain="all")
    assert hasattr(rep, "unknown_fact_ids")
    assert hasattr(rep, "unknown_by_domain")
    assert rep.unknown_count == 0


# =============================================================================
# 7. Decision D8 & D9: Doc Drift Sync & Import Boundary Contracts
# =============================================================================


def test_d8_d9_doc_sync_and_import_contracts():
    """Verify architectural AST import contracts and automated documentation sync."""
    # Boundary contracts: AST parse confirms 0 violations
    contract_violations = check_import_contracts()
    assert contract_violations == [], f"Import contract violations found: {contract_violations}"

    # Automated Doc Sync confirms 0 drift
    in_sync = sync_docs(check_only=True)
    assert in_sync is True, "Documentation metrics in PROJECT_CONTEXT.md / HANDOFF.md have drifted"
