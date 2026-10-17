"""Fault-Injection Mutation Testing Harness (Phase 23 — Decision D2).

Injects synthetic defects across 7 mandatory fault classes into emitted PCB/schematic
artifacts and runs the unified 7-gate verification suite to evaluate gate detection
confidence c_gate = caught / injected (requiring c_gate >= 0.95).
"""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import tempfile
from typing import Any

from src.verification.gates import run_all_gates


FAULT_CLASSES = [
    "pin_swap",
    "cap_moved_10mm",
    "net_renamed",
    "track_width_halved",
    "via_drill_below_min",
    "edge_cuts_gap",
    "power_bom_corrupted",
]


def inject_fault(
    pcb_text: str,
    sch_text: str | None,
    fault_class: str,
    trial_index: int = 0,
) -> tuple[str, str | None]:
    """Inject a deterministic fault into PCB and/or schematic source strings.

    Returns:
        (mutated_pcb_text, mutated_sch_text)
    """
    m_pcb = pcb_text
    m_sch = sch_text

    if fault_class == "pin_swap":
        # Swap VIN and GND net assignments on U1 in PCB
        if '(net 1 "GND")' in m_pcb and '(net 2 "VIN")' in m_pcb:
            m_pcb = m_pcb.replace('(net 1 "GND")', '__SWAP_TMP__', 1)
            m_pcb = m_pcb.replace('(net 2 "VIN")', '(net 1 "GND")', 1)
            m_pcb = m_pcb.replace('__SWAP_TMP__', '(net 2 "VIN")', 1)
        elif 'GND' in m_pcb and 'VIN' in m_pcb:
            m_pcb = m_pcb.replace('"GND"', '__SWAP_TMP__', 1)
            m_pcb = m_pcb.replace('"VIN"', '"GND"', 1)
            m_pcb = m_pcb.replace('__SWAP_TMP__', '"VIN"', 1)

    elif fault_class == "cap_moved_10mm":
        # Shift decoupling capacitor C1 or C2 by +10.0mm (moving >= 11.5mm from U1)
        target_ref = "C1" if (trial_index % 2 == 0) else "C2"
        # Find (footprint ... C1 ...) (at x y rot)
        pattern = rf'(\(footprint\s+"[^"]+"\s+\(layer\s+"F\.Cu"\)\s+\(uuid\s+"[^"]+"\)\s+\(at\s+)([0-9.]+)(\s+[0-9.]+\s+[0-9.]+\)\s+[^)]*reference\s+"{target_ref}")'
        m = re.search(pattern, m_pcb)
        if m:
            orig_x = float(m.group(2))
            new_x = orig_x + 10.0
            m_pcb = m_pcb[:m.start(2)] + f"{new_x:.2f}" + m_pcb[m.end(2):]
        else:
            # Fallback simple coordinate shift on C1
            m_pcb = re.sub(r'(\(at\s+2[0-9]\.[0-9]+\s+17\.5\s+0\.0\))', r'(at 38.5 17.5 0.0)', m_pcb, count=1)

    elif fault_class == "net_renamed":
        # Rename net on one pad in .kicad_pcb
        if '(net 2 "VIN")' in m_pcb:
            m_pcb = m_pcb.replace('(net 2 "VIN")', '(net 99 "VIN_MUTATED_FAULT")', 1)
        else:
            m_pcb = m_pcb.replace('"VIN"', '"VIN_MUTATED_FAULT"', 1)

    elif fault_class == "track_width_halved":
        # Reduce a track width to 0.05 mm (2 mil, below fab min of 0.127 mm / 5 mil)
        if '(width 1.05)' in m_pcb:
            m_pcb = m_pcb.replace('(width 1.05)', '(width 0.05)', 1)
        elif '(width 0.3)' in m_pcb:
            m_pcb = m_pcb.replace('(width 0.3)', '(width 0.05)', 1)
        else:
            m_pcb = re.sub(r'\(width\s+[0-9.]+\)', '(width 0.05)', m_pcb, count=1)

    elif fault_class == "via_drill_below_min":
        # Reduce via drill to 0.10 mm (3.9 mil, below fab min of 0.30 mm / 11.8 mil)
        if '(drill 0.65)' in m_pcb:
            m_pcb = m_pcb.replace('(drill 0.65)', '(drill 0.10)', 1)
        else:
            m_pcb = re.sub(r'\(drill\s+[0-9.]+\)', '(drill 0.10)', m_pcb, count=1)

    elif fault_class == "edge_cuts_gap":
        # Shift one endpoint of Edge.Cuts by 2.0 mm to open the polygon
        # (gr_line (start 50 35) (end 0 35) (layer "Edge.Cuts") ...)
        m_pcb = re.sub(r'(\(gr_line\s+\(start\s+[0-9.]+\s+[0-9.]+\)\s+\(end\s+0)(\s+35)', r'\1 37.0', m_pcb, count=1)

    elif fault_class == "power_bom_corrupted":
        # Corrupt L1 value to 0.01uH or R1 to 999k
        if trial_index % 2 == 0:
            m_pcb = re.sub(r'(\(fp_text\s+value\s+)"[0-9.]+uH"', r'\1"0.01uH"', m_pcb, count=1)
            if m_sch:
                m_sch = re.sub(r'(\(property\s+"Value"\s+)"[0-9.]+uH"', r'\1"0.01uH"', m_sch, count=1)
        else:
            m_pcb = re.sub(r'(\(fp_text\s+value\s+)"[0-9.]+k"', r'\1"999k"', m_pcb, count=1)
            if m_sch:
                m_sch = re.sub(r'(\(property\s+"Value"\s+)"[0-9.]+k"', r'\1"999k"', m_sch, count=1)

    return (m_pcb, m_sch)


def run_mutation_suite(
    pcb_path: Path | str,
    sch_path: Path | str | None = None,
    trials_per_class: int = 20,
    fab_name: str = "jlcpcb",
) -> dict[str, Any]:
    """Execute fault-injection mutation test across all 7 fault classes.

    Args:
        pcb_path: Path to valid baseline .kicad_pcb file.
        sch_path: Optional path to valid baseline .kicad_sch file.
        trials_per_class: Number of mutation trials per fault class (default 20).
        fab_name: Target fab profile for checks (default 'jlcpcb').

    Returns:
        Summary dict containing detection count, trials, and c_gate per class.
    """
    pcb_p = Path(pcb_path)
    sch_p = Path(sch_path) if sch_path else None

    pcb_orig = pcb_p.read_text(encoding="utf-8")
    sch_orig = sch_p.read_text(encoding="utf-8") if sch_p and sch_p.is_file() else None

    results: dict[str, Any] = {}
    total_injected = 0
    total_caught = 0

    with tempfile.TemporaryDirectory(prefix="l2b_mutation_suite_") as tmp_dir:
        tmp_path = Path(tmp_dir)

        for f_class in FAULT_CLASSES:
            caught_count = 0
            gate_catch_histogram: dict[str, int] = {}

            for trial in range(trials_per_class):
                total_injected += 1
                mut_pcb_text, mut_sch_text = inject_fault(pcb_orig, sch_orig, f_class, trial)

                trial_pcb = tmp_path / f"mut_{f_class}_{trial}.kicad_pcb"
                trial_pcb.write_text(mut_pcb_text, encoding="utf-8")

                trial_sch = None
                if mut_sch_text:
                    trial_sch = tmp_path / f"mut_{f_class}_{trial}.kicad_sch"
                    trial_sch.write_text(mut_sch_text, encoding="utf-8")

                rep = run_all_gates(
                    pcb_path=trial_pcb,
                    sch_path=trial_sch,
                    fab_name=fab_name,
                    route_if_unrouted=False,  # Faults must be evaluated on mutated layout directly
                )

                # Check if defect was caught by any gate
                if not rep["all_passed"]:
                    caught_count += 1
                    total_caught += 1
                    for g_name, g_info in rep["gates"].items():
                        if g_info.get("status") == "FAIL":
                            gate_catch_histogram[g_name] = gate_catch_histogram.get(g_name, 0) + 1

            c_gate = caught_count / max(1, trials_per_class)
            results[f_class] = {
                "injected": trials_per_class,
                "caught": caught_count,
                "c_gate": round(c_gate, 4),
                "passed_threshold": bool(c_gate >= 0.95),
                "catching_gates": gate_catch_histogram,
            }

    overall_c_gate = total_caught / max(1, total_injected)
    return {
        "overall_c_gate": round(overall_c_gate, 4),
        "total_injected": total_injected,
        "total_caught": total_caught,
        "all_passed": all(r["passed_threshold"] for r in results.values()),
        "classes": results,
    }
