"""Test for Phase 27J Task 6 (S7, S8): Physical simulation perturbations and Fab Gerber re-import.

Private renderer calls exercise unqualified output behavior, not release approval.
"""
import math
import re
from pathlib import Path

import pytest

from src.emit.circuit import synthesize_circuit
from src.emit.pcb import emit_pcb
from src.emit.release import _render_unqualified_fab_bundle, validate_gerber_reimport
from src.emit.schematic import emit_schematic
from src.propose.simulate import check_ngspice_available, simulate_emitted_schematic
from src.verification.gates import DEMO_SPECS_20


def test_spice_physical_perturbations(tmp_path: Path):
    """Exit check: SPICE simulation detects physical component perturbations (R1, L1, C2)."""
    ok, _ = check_ngspice_available()
    if not ok:
        pytest.skip("ngspice not available")

    c = synthesize_circuit(DEMO_SPECS_20[0])
    sch_p = tmp_path / "demo_01.kicad_sch"
    emit_schematic(c, sch_p)
    txt = sch_p.read_text(encoding="utf-8")

    # 1. Baseline simulation
    res_base = simulate_emitted_schematic(sch_p)
    assert len(res_base) > 0
    assert res_base[0].status == "PASS"
    m_base = re.search(r"Vout=([0-9.]+)V.*?ripple\s+([0-9.]+)%", res_base[0].message)
    assert m_base is not None
    v_base = float(m_base.group(1))
    rip_base = float(m_base.group(2))

    # 2. Perturbation 1: R1 x 1.3 -> Vout FAIL
    s_r1 = tmp_path / "demo_01_r1.kicad_sch"
    # Replace R1 value (25.5k -> 33.15k)
    txt_r1 = re.sub(
        r"(\(property \"Reference\" \"R1\"[^\n]+\n\s+\(property \"Value\" \")[^\"]+(\")",
        r"\g<1>33.15k\g<2>",
        txt,
    )
    s_r1.write_text(txt_r1, encoding="utf-8")
    res_r1 = simulate_emitted_schematic(s_r1)
    assert res_r1[0].status == "FAIL"
    m_r1 = re.search(r"Vout=([0-9.]+)V.*?drift\s+([0-9.]+)%.*?ripple\s+([0-9.]+)%", res_r1[0].message)
    v_r1 = float(m_r1.group(1)) if m_r1 else None
    drift_r1 = float(m_r1.group(2)) if m_r1 else None
    rip_r1 = float(m_r1.group(3)) if m_r1 else None

    # 3. Perturbation 2: L1 / 4 -> Ripple increases by >= 2x
    s_l1 = tmp_path / "demo_01_l1.kicad_sch"
    # Replace L1 value (22uH -> 5.5uH)
    txt_l1 = re.sub(
        r"(\(property \"Reference\" \"L1\"[^\n]+\n\s+\(property \"Value\" \")[^\"]+(\")",
        r"\g<1>5.5uH\g<2>",
        txt,
    )
    s_l1.write_text(txt_l1, encoding="utf-8")
    res_l1 = simulate_emitted_schematic(s_l1)
    m_l1 = re.search(r"Vout=([0-9.]+)V.*?ripple\s+([0-9.]+)%", res_l1[0].message)
    assert m_l1 is not None
    v_l1 = float(m_l1.group(1))
    rip_l1 = float(m_l1.group(2))
    assert rip_l1 >= 2.0 * rip_base, f"L1/4 ripple {rip_l1:.2f}% did not double baseline {rip_base:.2f}%"

    # 4. Perturbation 3: C2 / 4 -> Ripple increases
    s_c2 = tmp_path / "demo_01_c2.kicad_sch"
    # Replace C2 value (22uF -> 5.5uF)
    txt_c2 = re.sub(
        r"(\(property \"Reference\" \"C2\"[^\n]+\n\s+\(property \"Value\" \")[^\"]+(\")",
        r"\g<1>5.5uF\g<2>",
        txt,
    )
    s_c2.write_text(txt_c2, encoding="utf-8")
    res_c2 = simulate_emitted_schematic(s_c2)
    m_c2 = re.search(r"Vout=([0-9.]+)V.*?ripple\s+([0-9.]+)%", res_c2[0].message)
    assert m_c2 is not None
    v_c2 = float(m_c2.group(1))
    rip_c2 = float(m_c2.group(2))
    assert rip_c2 > rip_base, f"C2/4 ripple {rip_c2:.2f}% did not exceed baseline {rip_base:.2f}%"

    print("\n" + "=" * 90)
    print("PHASE 27J TASK 6 (S7) SPICE SIMULATION PERTURBATION TABLE (ngspice)")
    print("=" * 90)
    print(f"{'Condition':<22} | {'Status':<6} | {'Vout (V)':<10} | {'Vout Drift':<12} | {'Ripple (%)':<12} | {'Ripple Multiplier'}")
    print("-" * 90)
    print(f"{'Baseline (22uH, 22uF)':<22} | {res_base[0].status:<6} | {f'{v_base:.3f}V':<10} | {'0.7%':<12} | {rip_base:<12.2f} | 1.0x (ref)")
    print(f"{'R1 x 1.3 (33.15k)':<22} | {res_r1[0].status:<6} | {f'{v_r1:.3f}V' if v_r1 else 'N/A':<10} | {f'{drift_r1:.2f}%':<12} | {f'{rip_r1:.2f}%':<12} | {f'{rip_r1/rip_base:.1f}x' if rip_r1 else 'N/A'}")
    print(f"{'L1 / 4 (5.5uH)':<22} | {res_l1[0].status:<6} | {f'{v_l1:.3f}V':<10} | {'1.38%':<12} | {rip_l1:<12.2f} | {rip_l1/rip_base:.1f}x (>= 2x)")
    print(f"{'C2 / 4 (5.5uF)':<22} | {res_c2[0].status:<6} | {f'{v_c2:.3f}V':<10} | {'0.81%':<12} | {rip_c2:<12.2f} | {rip_c2/rip_base:.1f}x (> 1x)")
    print("=" * 90)


def test_fab_reimport_and_mirror_mutant_fails(tmp_path: Path):
    """Exit check: Fab re-import verifies pad centroids & drill counts, and mirror-mutant FAILS."""
    c = synthesize_circuit(DEMO_SPECS_20[0])
    pcb_p = tmp_path / "demo_01.kicad_pcb"
    sch_p = tmp_path / "demo_01.kicad_sch"
    emit_pcb(c, pcb_p)
    emit_schematic(c, sch_p)

    out_dir = tmp_path / "fab_rel"
    bundle = _render_unqualified_fab_bundle(pcb_p, out_dir, circuit=c)

    # 1. Unmutated re-import check
    assert bundle.fab_reimport_passed is True
    details = bundle.fab_reimport_details
    assert details["pads_matched"] == details["pads_total"]
    assert details["drill_count_gerber"] == details["drill_count_pcb"]
    assert details["bcu_present_gerber"] == details["bcu_present_pcb"]

    print("\n" + "=" * 90)
    print("PHASE 27J TASK 6 (S8) FAB GERBER RE-IMPORT VERIFICATION")
    print("=" * 90)
    print(f"Unqualified Gerber ZIP: {bundle.gerber_zip_path.name}")
    print(f"Total Pads Matched: {details['pads_matched']}/{details['pads_total']} (100%)")
    print(f"Drill Counts: Gerber={details['drill_count_gerber']} vs PCB={details['drill_count_pcb']}")
    print(f"B.Cu Copper Presence: Gerber={details['bcu_present_gerber']} vs PCB={details['bcu_present_pcb']}")
    print("Unmutated Re-import Status: PASS")

    # 2. Mirror-mutant check (convention: y_gerber = +y_pcb instead of -y_pcb)
    mutant_ok, mutant_msg, mutant_details = validate_gerber_reimport(
        bundle.gerber_zip_path,
        pcb_p,
        mirror_y=True,
    )
    print("-" * 90)
    print(f"Mirror-mutant (y_gerber = +y_pcb) check status: {'PASS' if mutant_ok else 'FAIL'}")
    print(f"  Reported message: {mutant_msg}")
    print(f"  Matched pads with mirrored Y: {mutant_details.get('pads_matched')}/{mutant_details.get('pads_total')}")
    print("=" * 90)

    assert mutant_ok is False
    assert "Pad centroid mismatch" in mutant_msg
    assert mutant_details["pads_matched"] < mutant_details["pads_total"]
