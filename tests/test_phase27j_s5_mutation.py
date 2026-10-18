"""Test for Phase 27J Task 4 (S5): Mutation harness with control, attribution, and ablation."""
from pathlib import Path
import pytest

from src.propose.models import DesignSpec
from src.emit.circuit import synthesize_circuit
from src.emit.pcb import emit_pcb
from src.emit.schematic import emit_schematic
from src.verification.gates import run_all_gates
from src.verification.mutation import FAULT_CLASSES, run_mutation_suite


def test_mutation_suite_control_and_attribution(tmp_path: Path):
    """Verify unmutated control passes, designated gates attribute caught defects, and ablation drops caught < 20%."""
    spec = DesignSpec(vin_min=10.0, vin_max=14.0, vout=3.3, iout=1.0, topology="buck")
    circuit = synthesize_circuit(spec)

    pcb_p = tmp_path / "base.kicad_pcb"
    sch_p = tmp_path / "base.kicad_sch"
    emit_pcb(circuit, pcb_p)
    emit_schematic(circuit, sch_p)

    # Route baseline so unmutated control passes all 7 gates cleanly
    ctrl_route = run_all_gates(pcb_path=pcb_p, sch_path=sch_p, circuit=circuit, route_if_unrouted=True)
    assert ctrl_route["all_passed"] is True, f"Routing failed: {ctrl_route}"

    res = run_mutation_suite(pcb_p, sch_p, trials_per_class=5)

    print("\n" + "=" * 90)
    print("PHASE 27J TASK 4 (S5) EXIT VERIFICATION: MUTATION HARNESS WITH CONTROL & ATTRIBUTION")
    print("=" * 90)
    print(f"Control Result: all_passed={res['control_result']['all_passed']}")
    for g, st in res["control_result"]["gates"].items():
        print(f"  {g}: {st}")

    print("\n" + "-" * 90)
    print(f"{'Fault Class':<22} | {'Unique Hashes':<14} | {'Designated':<12} | {'Incidental':<12} | {'Ablated':<10}")
    print("-" * 90)

    for fc in FAULT_CLASSES:
        info = res["classes"][fc]
        print(
            f"{fc:<22} | {info['unique_mutants']:<14} | {info['designated_caught']:<12} | "
            f"{info['incidental']:<12} | {info['ablated_caught']:<10}"
        )
        assert info["unique_mutants"] == 5, f"{fc} had non-unique hashes"
        assert info["designated_caught"] == 5, f"{fc} designated detection {info['designated_caught']} < 5"
        assert (info["ablated_caught"] / 5) < 0.20, f"{fc} ablation did not drop < 20%"

    print("-" * 90)
    assert res["all_passed"] is True


def test_mutation_suite_control_failure_aborts(tmp_path: Path):
    """Verify that if the unmutated control fails, run_mutation_suite aborts with 'baseline fails:'."""
    # Write a broken PCB
    bad_pcb = tmp_path / "bad.kicad_pcb"
    bad_pcb.write_text('(kicad_pcb (version 20240108) (generator "bad"))', encoding="utf-8")

    with pytest.raises(RuntimeError, match="baseline fails:"):
        run_mutation_suite(bad_pcb, trials_per_class=1)
