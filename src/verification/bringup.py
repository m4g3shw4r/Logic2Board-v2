"""Bench Bring-Up Protocol & SPICE-to-Hardware Correlation Engine (Phase 26).

Provides ground-truth physical validation tools for bench bring-up of fabricated boards:
1. BenchMeasurement dataclass capturing continuity, Vout, ripple, Fsw, and case temperature.
2. extract_bench_targets: Extracts expected targets from physical PCB and schematic files
   using D4 analytical equations, component profiles, and SPICE simulation.
3. generate_bringup_protocol_md: Generates an end-to-end 4-stage Markdown bring-up checklist.
4. evaluate_bench_correlation: Evaluates 5 deterministic hardware-to-simulation gates:
   - unpowered_shorts_gate (VIN-GND >= 1000 ohm, VOUT-GND >= 500 ohm)
   - vout_regulation_gate (<= 3.0% error)
   - fsw_correlation_gate (<= 15.0% error)
   - ripple_limit_gate (<= max_ripple_mv_pp)
   - thermal_headroom_gate (<= 105.0 °C)

INVARIANT: Verification gates must NOT import from src.emit (Contract D9).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import logging
from pathlib import Path
from typing import Any

logging.getLogger("PySpice").setLevel(logging.ERROR)

from src.propose.component_profiles import resolve_component_profile
from src.propose.simulate import simulate_emitted_schematic
from src.reviewer.kicad_adapter import board_from_kicad
from src.reviewer.measures import (
    _parse_capacitance_f,
    _parse_inductance_h,
    _parse_resistance_ohm,
    measure_emitted_power_stage,
)


@dataclass
class BenchMeasurement:
    """Hardware measurements collected on the bench."""

    continuity_vin_gnd_ohm: float = 10000.0
    continuity_vout_gnd_ohm: float = 5000.0
    measured_vout_v: float = 3.30
    measured_ripple_mv_pp: float = 12.0
    measured_fsw_khz: float = 400.0
    measured_ic_temp_c: float = 40.0


def extract_bench_targets(pcb_path: Path | str, sch_path: Path | str | None = None) -> dict[str, Any]:
    """Extract expected targets from physical design files (PCB + Schematic)."""
    board = board_from_kicad(pcb_path)
    power_stage = measure_emitted_power_stage(board)

    comps = {c.ref: c for c in board.components}
    u1 = comps.get("U1")
    u1_val = str(u1.value or "") if u1 else ""

    top = power_stage.get("topology")
    if not top:
        if any(k in u1_val.upper() for k in ("MT3608", "SX1308", "BOOST")):
            top = "boost"
        elif any(k in u1_val.upper() for k in ("1117", "LDO", "MIC", "7805", "LP29", "TLV", "AP2112", "REG")):
            top = "ldo"
        else:
            top = "buck"

    profile = resolve_component_profile(u1_val, topology=top)
    fsw_hz = profile.fsw_hz if profile.fsw_hz > 0 else (1200e3 if top == "boost" else 400e3)
    expected_fsw_khz = fsw_hz / 1000.0

    r1 = comps.get("R1")
    r2 = comps.get("R2")
    r1_val = _parse_resistance_ohm(r1.value if r1 else None)
    r2_val = _parse_resistance_ohm(r2.value if r2 else None)

    # Standard reference voltage for feedback synthesis (Erickson & Maksimovic p. 215)
    vref = profile.vref_v if profile.vref_v > 0 else (0.6 if top == "boost" else (0.8 if top == "buck" else 1.25))

    if r1_val and r2_val and r2_val > 0:
        expected_vout_v = round(vref * (1.0 + r1_val / r2_val), 2)
    else:
        expected_vout_v = 12.0 if top == "boost" else 3.30

    # 5% limit on Vout
    max_ripple_mv_pp = round(expected_vout_v * 1000.0 * 0.05, 2)
    max_case_temp_c = 105.0

    # D4 analytical ripple estimation
    l1 = comps.get("L1")
    c2 = comps.get("C2")
    l_val = _parse_inductance_h(l1.value if l1 else None) or 10e-6
    cout_val = _parse_capacitance_f(c2.value if c2 else None) or 22e-6
    vin_nom = 12.0 if top == "buck" else (5.0 if top == "boost" else 5.0)

    if top == "buck" and fsw_hz > 0 and l_val > 0 and cout_val > 0 and vin_nom > expected_vout_v:
        delta_i_l = (expected_vout_v * (vin_nom - expected_vout_v)) / (vin_nom * fsw_hz * l_val)
        analytical_ripple_v = delta_i_l / (8.0 * fsw_hz * cout_val)
        estimated_ripple_mv_pp = round(analytical_ripple_v * 1000.0, 2)
    else:
        estimated_ripple_mv_pp = 15.0

    # SPICE summary from schematic if provided
    spice_summary = "Schematic simulation skipped (no schematic provided)"
    if sch_path:
        sch_p = Path(sch_path)
        if sch_p.is_file():
            spice_res = simulate_emitted_schematic(sch_p)
            if spice_res:
                spice_summary = "; ".join(f"{r.status}: {r.message}" for r in spice_res)
            else:
                spice_summary = "No SPICE checks returned"

    return {
        "expected_vout_v": expected_vout_v,
        "expected_fsw_khz": expected_fsw_khz,
        "max_ripple_mv_pp": max_ripple_mv_pp,
        "estimated_ripple_mv_pp": estimated_ripple_mv_pp,
        "max_case_temp_c": max_case_temp_c,
        "spice_summary": spice_summary,
        "topology": top,
        "u1_mpn": u1_val or profile.mpn_prefix,
        "power_stage_metrics": power_stage,
    }


def generate_bringup_protocol_md(
    pcb_path: Path | str,
    sch_path: Path | str | None,
    output_md: Path | str,
) -> Path:
    """Generate a complete Markdown bring-up checklist with 4 stages."""
    pcb_p = Path(pcb_path)
    sch_p = Path(sch_path) if sch_path else None
    out_p = Path(output_md)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    board = board_from_kicad(pcb_p)
    targets = extract_bench_targets(pcb_p, sch_p)

    comps = {c.ref: c for c in board.components}
    u1 = comps.get("U1")
    l1 = comps.get("L1")
    c1 = comps.get("C1")
    c2 = comps.get("C2")
    r1 = comps.get("R1")
    r2 = comps.get("R2")

    u1_str = f"{u1.ref}: {u1.value}" if u1 else "U1: (Not populated)"
    l1_str = f"{l1.ref}: {l1.value}" if l1 else "L1: (Not populated)"
    c1_str = f"{c1.ref}: {c1.value}" if c1 else "C1: (Not populated)"
    c2_str = f"{c2.ref}: {c2.value}" if c2 else "C2: (Not populated)"
    r1_str = f"{r1.ref}: {r1.value}" if r1 else "R1: (Not populated)"
    r2_str = f"{r2.ref}: {r2.value}" if r2 else "R2: (Not populated)"

    tp_refs = [c.ref for c in board.components if c.ref.startswith("TP")]
    tp_str = ", ".join(sorted(tp_refs)) if tp_refs else "TP1 (VIN), TP2 (VOUT), TP3 (GND)"

    board_name = pcb_p.stem
    sch_arg = f" --sch {sch_p}" if sch_p else ""

    md_content = f"""# {board_name} — Bench Bring-Up Protocol & SPICE-to-Hardware Correlation

Generated by Logic2Board Phase 26 Physical Validation Engine.

## Board & BOM Summary
- **PCB**: `{pcb_p.name}`
- **Schematic**: `{sch_p.name if sch_p else 'None'}`
- **Active Regulator**: {u1_str}
- **Power Stage Passives**:
  - Inductor: {l1_str}
  - Input Capacitor: {c1_str}
  - Output Capacitor: {c2_str}
  - Feedback Divider R1: {r1_str}
  - Feedback Divider R2: {r2_str}
- **Test Points**: {tp_str}
- **Expected Targets (D4 & SPICE)**:
  - Expected Vout: **{targets['expected_vout_v']:.2f} V**
  - Expected Fsw: **{targets['expected_fsw_khz']:.1f} kHz**
  - Max Permissible Vout Ripple: **{targets['max_ripple_mv_pp']:.1f} mV (pk-pk)**
  - Estimated Analytical Ripple: **{targets['estimated_ripple_mv_pp']:.1f} mV (pk-pk)**
  - Max Permissible Case Temp: **{targets['max_case_temp_c']:.1f} °C**
  - SPICE Baseline: {targets['spice_summary']}

---

## Stage 1 — Visual Inspection & Unpowered Continuity Gate
> **CRITICAL**: Do NOT connect power until all unpowered resistance checks pass!

- [ ] **Visual Inspection**:
  - Inspect under stereo microscope or 10x loupe.
  - Verify pin 1 orientation on `{u1_str}`.
  - Verify no solder bridges across adjacent IC pins or 0603/0805 passives.
  - Verify no tombstoned capacitors or dry joints.
- [ ] **Unpowered Input Continuity Gate**:
  - Measure DC resistance between `TP_VIN` (or `TP1`) and `TP_GND` (or `TP3`) with a calibrated DMM.
  - **Required**: `R(VIN, GND) >= 1000.0 Ω` (Typ: > 10 kΩ).
  - Measured Value: `________ Ω`
- [ ] **Unpowered Output Continuity Gate**:
  - Measure DC resistance between `TP_VOUT` (or `TP2`) and `TP_GND` (or `TP3`).
  - **Required**: `R(VOUT, GND) >= 500.0 Ω` (Typ: > 5 kΩ).
  - Measured Value: `________ Ω`

---

## Stage 2 — Current-Limited First Power-On
- [ ] **Bench Supply Setup**:
  - Set bench DC power supply to `12.0 V`.
  - Set current limit to `100 mA` (do not allow full supply current capability on first turn-on).
- [ ] **Power-On Verification**:
  - Turn on DC supply output.
  - Verify supply does NOT enter CC (constant current) mode.
  - Verify quiescent current draw `I_q <= 20 mA` (nominal no-load quiescent current).
- [ ] **Initial Vout Check**:
  - Measure DC voltage at `TP_VOUT` / `TP2` relative to `TP_GND`.
  - Verify output is within ±3% of target (`{targets['expected_vout_v']:.2f} V` ± 0.10 V).
- [ ] **Load Step Ramp**:
  - Increase supply current limit to `1.2 A`.
  - Connect electronic load or power resistor; step load from `0.1 A` to `1.0 A`.

---

## Stage 3 — 10x Scope Probe Ripple & Frequency Measurement
- [ ] **Oscilloscope Grounding**:
  - Connect 10x passive oscilloscope probe across `TP_VOUT` / `TP_GND`.
  - **Grounding Rule**: Use tip-and-barrel spring ground clip directly on test points. Do NOT use long alligator ground leads (avoids inductive loop pickup).
- [ ] **Bandwidth & Coupling**:
  - Set channel coupling to `AC Coupling`.
  - Set hardware bandwidth filter to `20 MHz`.
  - Set scale to `10 mV/div` or `20 mV/div`.
- [ ] **Measurements**:
  - Measure peak-to-peak switching ripple $\\Delta V_{{out,pp}}$: `________ mV` (Limit: `< {targets['max_ripple_mv_pp']:.1f} mV`).
  - Measure switching frequency $f_{{sw}}$ at `SW` node or ripple fundamental: `________ kHz` (Limit: `{targets['expected_fsw_khz']:.1f} kHz` ± 15%).
  - Measure steady-state IC case temperature after 5 minutes at full load: `________ °C` (Limit: `< {targets['max_case_temp_c']:.1f} °C`).

---

## Stage 4 — Command to Log & Correlate
Once bench measurements are completed, execute the correlation engine to evaluate all 5 gates:

```bash
l2b bringup {pcb_p.as_posix()}{sch_arg} \\
    --vout <MEASURED_VOUT_V> \\
    --ripple-mv <MEASURED_RIPPLE_MV> \\
    --fsw-khz <MEASURED_FSW_KHZ> \\
    --r-vin-gnd <MEASURED_R_VIN_OHM> \\
    --r-vout-gnd <MEASURED_R_VOUT_OHM> \\
    --temp-c <MEASURED_IC_TEMP_C>
```
"""
    out_p.write_text(md_content, encoding="utf-8")
    return out_p


def evaluate_bench_correlation(
    pcb_path: Path | str,
    sch_path: Path | str | None,
    meas: BenchMeasurement,
) -> dict[str, Any]:
    """Evaluate 5 deterministic hardware-to-simulation gates."""
    targets = extract_bench_targets(pcb_path, sch_path)
    expected_vout_v = targets["expected_vout_v"]
    expected_fsw_khz = targets["expected_fsw_khz"]
    max_ripple_mv_pp = targets["max_ripple_mv_pp"]
    max_case_temp_c = targets["max_case_temp_c"]

    # 1. Unpowered shorts gate
    gate_shorts = (
        meas.continuity_vin_gnd_ohm >= 1000.0
        and meas.continuity_vout_gnd_ohm >= 500.0
    )

    # 2. Vout regulation gate (<= 3.0% error)
    vout_error_pct = (
        abs(meas.measured_vout_v - expected_vout_v) / expected_vout_v * 100.0
        if expected_vout_v > 0
        else 0.0
    )
    gate_vout = vout_error_pct <= 3.0

    # 3. Fsw correlation gate (<= 15.0% error)
    fsw_error_pct = (
        abs(meas.measured_fsw_khz - expected_fsw_khz) / expected_fsw_khz * 100.0
        if expected_fsw_khz > 0
        else 0.0
    )
    gate_fsw = fsw_error_pct <= 15.0

    # 4. Ripple limit gate
    gate_ripple = meas.measured_ripple_mv_pp <= max_ripple_mv_pp

    # 5. Thermal headroom gate
    gate_thermal = meas.measured_ic_temp_c <= max_case_temp_c

    gates = {
        "unpowered_shorts_gate": bool(gate_shorts),
        "vout_regulation_gate": bool(gate_vout),
        "fsw_correlation_gate": bool(gate_fsw),
        "ripple_limit_gate": bool(gate_ripple),
        "thermal_headroom_gate": bool(gate_thermal),
    }

    all_passed = all(gates.values())
    status = "PASS" if all_passed else "FAIL"

    deltas = {
        "vout_error_pct": round(vout_error_pct, 2),
        "fsw_error_pct": round(fsw_error_pct, 2),
        "ripple_margin_mv": round(max_ripple_mv_pp - meas.measured_ripple_mv_pp, 2),
        "thermal_headroom_c": round(max_case_temp_c - meas.measured_ic_temp_c, 2),
    }

    return {
        "status": status,
        "all_passed": all_passed,
        "targets": targets,
        "measurements": asdict(meas),
        "deltas": deltas,
        "gates": gates,
    }
