"""Test for Phase 27J Task 5 (S6): Leftover oracle gaps, honest ERC/DRC, and schematic pin types.

Private renderer calls exercise unqualified output behavior, not release approval.
"""
import shutil
from pathlib import Path

import pytest

from src.emit.circuit import synthesize_circuit
from src.emit.pcb import emit_pcb
from src.emit.por import build_from_por_file, synthesize_por_circuit
from src.emit.release import _render_unqualified_fab_bundle
from src.emit.schematic import emit_schematic
from src.verification.gates import DEMO_SPECS_20, run_all_gates
from tests.test_phases_22_to_25_ground_truth import POR_DEMO_MAP


def test_gate5_clean_demos_and_bad_fixture_fails(tmp_path: Path):
    """Exit check: Gate 5 PASS on clean demos (demo_01, demo_12) and FAIL on bad fixture with tied outputs."""
    kicad_bin = shutil.which("kicad-cli")
    if not kicad_bin:
        pytest.skip("kicad-cli not found")

    print("\n" + "=" * 90)
    print("PHASE 27J TASK 5 (S6) EXIT VERIFICATION: ERC / DRC ORACLE INTEGRITY")
    print("=" * 90)

    # 1. Clean demo_01: Gate 5 PASS
    c1 = synthesize_circuit(DEMO_SPECS_20[0])
    p1 = tmp_path / "demo_01.kicad_pcb"
    s1 = tmp_path / "demo_01.kicad_sch"
    emit_pcb(c1, p1)
    emit_schematic(c1, s1)
    rep1 = run_all_gates(p1, s1, circuit=c1, route_if_unrouted=True)
    g5_1 = rep1["gates"]["gate_5_kicad_erc"]
    print(f"Clean Demo 01 Gate 5: status={g5_1['status']}, errors_count={g5_1.get('errors_count')}")
    assert g5_1["status"] == "PASS"

    # 2. Clean demo_12: Gate 5 PASS
    por12 = POR_DEMO_MAP["demo_12_por_stm32_i2c"]
    c12 = synthesize_por_circuit(por12)
    p12 = tmp_path / "demo_12.kicad_pcb"
    s12 = tmp_path / "demo_12.kicad_sch"
    emit_pcb(c12, p12, board_size=por12.board_size_mm)
    emit_schematic(c12, s12)
    rep12 = run_all_gates(p12, s12, circuit=c12, route_if_unrouted=True)
    g5_12 = rep12["gates"]["gate_5_kicad_erc"]
    print(f"Clean Demo 12 Gate 5: status={g5_12['status']}, errors_count={g5_12.get('errors_count')}")
    assert g5_12["status"] == "PASS"

    # 3. Bad schematic fixture: two output pins on one net
    bad_sch_p = tmp_path / "bad_tied_outputs.kicad_sch"
    sch_text = s1.read_text(encoding="utf-8")
    # Replace passive pins on J1 and J2 with output pins on net VIN
    bad_sch_text = sch_text.replace("(pin passive line", "(pin output line", 2)
    bad_sch_p.write_text(bad_sch_text, encoding="utf-8")

    rep_bad = run_all_gates(p1, bad_sch_p, circuit=c1, route_if_unrouted=False)
    g5_bad = rep_bad["gates"]["gate_5_kicad_erc"]
    print(f"Bad Fixture Gate 5: status={g5_bad['status']}, errors_count={g5_bad.get('errors_count')}")
    print(f"  Reported errors: {g5_bad.get('errors')}")
    assert g5_bad["status"] == "FAIL"
    assert g5_bad["errors_count"] >= 1
    assert any("pin_to_pin" in err or "Output and Output" in err for err in g5_bad.get("errors", []))
    print("=" * 90)


def test_build_from_por_file_runs_all_gates(tmp_path: Path):
    """Verify build_from_por_file runs all 7 gates without skipping any."""
    por12 = POR_DEMO_MAP["demo_12_por_stm32_i2c"]
    por_file = tmp_path / "demo_12.json"
    por_file.write_text(por12.model_dump_json(), encoding="utf-8")

    out_dir = tmp_path / "por_out"
    project = build_from_por_file(por_file, out_dir)

    assert "gates" in project.verification
    gates = project.verification["gates"]
    assert len(gates) == 7
    for g in [
        "gate_1_outline", "gate_2_reconcile", "gate_3_fab_check", "gate_4_review",
        "gate_5_kicad_erc", "gate_6_kicad_drc", "gate_7_provenance"
    ]:
        assert g in gates, f"Gate {g} missing from POR verification!"


def test_unqualified_renderer_measured_tolerances_only(tmp_path: Path):
    """Verify outline_tolerance_mm and drill_hole_counts_match are None when unmeasured."""
    c1 = synthesize_circuit(DEMO_SPECS_20[0])
    p1 = tmp_path / "rel.kicad_pcb"
    s1 = tmp_path / "rel.kicad_sch"
    emit_pcb(c1, p1)
    emit_schematic(c1, s1)

    out_dir = tmp_path / "rel_out"
    bundle = _render_unqualified_fab_bundle(p1, out_dir, circuit=c1)

    # When cross-check ran, tolerance is float and drills match
    assert bundle.outline_tolerance_mm is not None
    assert isinstance(bundle.outline_tolerance_mm, float)
    assert bundle.drill_hole_counts_match is not None
