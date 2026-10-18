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
        # Swap net assignments on different nets/pads based on trial_index
        swap_pairs = [
            ('"VIN"', '"GND"'),
            ('"SW"', '"GND"'),
            ('"FB"', '"GND"'),
            ('"VOUT"', '"GND"'),
            ('"BOOT"', '"SW"'),
        ]
        n1, n2 = swap_pairs[trial_index % len(swap_pairs)]
        if n1 in m_pcb and n2 in m_pcb:
            tmp = f'"__SWAP_TMP_{trial_index}__"'
            m_pcb = m_pcb.replace(n1, tmp, 1)
            m_pcb = m_pcb.replace(n2, n1, 1)
            m_pcb = m_pcb.replace(tmp, n2, 1)
        else:
            m_pcb = m_pcb.replace('"GND"', f'"__PIN_SWAP_{trial_index}__"', 1)

    elif fault_class == "cap_moved_10mm":
        # Shift decoupling capacitor C1 or C2 by +(10.0 + trial_index * 1.25) mm
        target_ref = "C1" if (trial_index % 2 == 0) else "C2"
        shift_mm = 10.0 + trial_index * 1.25
        parts = m_pcb.split("(footprint ")
        new_parts = []
        modified = False
        for part in parts:
            if not modified and f'reference "{target_ref}"' in part:
                m = re.search(r'(\(at\s+)([0-9.]+)(\s+[0-9.]+\s+[0-9.]+\))', part)
                if m:
                    orig_x = float(m.group(2))
                    new_x = orig_x + shift_mm
                    part = part[:m.start(2)] + f"{new_x:.3f}" + part[m.end(2):]
                    modified = True
            new_parts.append(part)
        m_pcb = "(footprint ".join(new_parts)

    elif fault_class == "net_renamed":
        # Rename net on pad in .kicad_pcb with unique net name per trial
        net_name = f"MUT_NET_{trial_index}"
        targets = ['(net 2 "VIN")', '(net 3 "SW")', '(net 4 "FB")', '(net 5 "VOUT")', '(net 1 "GND")']
        t = targets[trial_index % len(targets)]
        if t in m_pcb:
            m_pcb = m_pcb.replace(t, f'(net 99 "{net_name}")', 1)
        else:
            m_pcb = m_pcb.replace('"VIN"', f'"{net_name}"', 1)

    elif fault_class == "track_width_halved":
        # Reduce a track width below fab min (0.127 mm) with varying width per trial
        new_w = f"{0.040 + (trial_index % 6) * 0.010:.3f}"
        if '(width 1.05)' in m_pcb:
            m_pcb = m_pcb.replace('(width 1.05)', f'(width {new_w})', 1)
        elif '(width 0.3)' in m_pcb:
            m_pcb = m_pcb.replace('(width 0.3)', f'(width {new_w})', 1)
        else:
            m_pcb = re.sub(r'\(width\s+[0-9.]+\)', f'(width {new_w})', m_pcb, count=1)

    elif fault_class == "via_drill_below_min":
        # Reduce via drill below fab min (0.30 mm) with varying drill per trial
        new_d = f"{0.100 + (trial_index % 6) * 0.010:.3f}"
        if '(drill 0.65)' in m_pcb:
            m_pcb = m_pcb.replace('(drill 0.65)', f'(drill {new_d})', 1)
        else:
            m_pcb = re.sub(r'\(drill\s+[0-9.]+\)', f'(drill {new_d})', m_pcb, count=1)

    elif fault_class == "edge_cuts_gap":
        # Shift one endpoint of Edge.Cuts by 2.0 + trial_index * 0.5 mm to open polygon
        shift = 2.0 + trial_index * 0.5
        new_y = 35.0 + shift
        m_pcb = re.sub(r'(\(gr_line\s+\(start\s+[0-9.]+\s+[0-9.]+\)\s+\(end\s+0)(\s+35(?:\.[0-9]+)?)', rf'\1 {new_y:.2f}', m_pcb, count=1)

    elif fault_class == "power_bom_corrupted":
        # Corrupt L1 or R1 value with varying corrupted values per trial
        l_vals = ["0.01uH", "0.02uH", "0.05uH", "0.08uH", "0.12uH", "0.15uH"]
        r_vals = ["999k", "1200k", "850k", "750k", "600k", "500k"]
        if trial_index % 2 == 0:
            c_val = l_vals[(trial_index // 2) % len(l_vals)]
            m_pcb = re.sub(r'(\(fp_text\s+value\s+)"[0-9.]+uH"', rf'\1"{c_val}"', m_pcb, count=1)
            if m_sch:
                m_sch = re.sub(r'(\(property\s+"Value"\s+)"[0-9.]+uH"', rf'\1"{c_val}"', m_sch, count=1)
        else:
            c_val = r_vals[(trial_index // 2) % len(r_vals)]
            m_pcb = re.sub(r'(\(fp_text\s+value\s+)"[0-9.]+k"', rf'\1"{c_val}"', m_pcb, count=1)
            if m_sch:
                m_sch = re.sub(r'(\(property\s+"Value"\s+)"[0-9.]+k"', rf'\1"{c_val}"', m_sch, count=1)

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
    import hashlib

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
            mutant_hashes: set[str] = set()

            for trial in range(trials_per_class):
                total_injected += 1
                mut_pcb_text, mut_sch_text = inject_fault(pcb_orig, sch_orig, f_class, trial)
                assert mut_pcb_text != pcb_orig, f"Fault class '{f_class}' trial {trial} failed to modify PCB text!"

                mut_hash = hashlib.sha256(mut_pcb_text.encode("utf-8")).hexdigest()
                mutant_hashes.add(mut_hash)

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
                "unique_mutants": len(mutant_hashes),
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
