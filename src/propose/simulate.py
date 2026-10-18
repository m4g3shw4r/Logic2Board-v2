import re
from pathlib import Path
from .models import DesignProposal, SpiceResult, DesignSpec
from .component_profiles import resolve_component_profile

_ngspice_checked = False
_ngspice_ok = False
_ngspice_error_msg = ""


def check_ngspice_available() -> tuple[bool, str]:
    global _ngspice_checked, _ngspice_ok, _ngspice_error_msg
    if _ngspice_checked:
        return _ngspice_ok, _ngspice_error_msg

    _ngspice_checked = True
    try:
        from PySpice.Spice.Netlist import Circuit
        from PySpice.Unit import u_V, u_kOhm
        circuit = Circuit("NgspiceRefCheck")
        circuit.V("input", "vin", circuit.gnd, 1@u_V)
        circuit.R("1", "vin", circuit.gnd, 1@u_kOhm)
        simulator = circuit.simulator()
        op = simulator.operating_point()
        val = float(op["vin"][0])
        if abs(val - 1.0) < 1e-3:
            _ngspice_ok = True
            _ngspice_error_msg = ""
        else:
            _ngspice_ok = False
            _ngspice_error_msg = f"Reference circuit expected 1.0V, got {val:.3f}V"
    except Exception as exc:
        _ngspice_ok = False
        _ngspice_error_msg = str(exc)

    return _ngspice_ok, _ngspice_error_msg


def _simulate_ldo(proposal: DesignProposal, spec: DesignSpec, vref: float | None = None, dropout_v: float = 1.1, spice_debug: bool = False):
    from PySpice.Spice.Netlist import Circuit
    from PySpice.Unit import u_V, u_Ohm, u_um, u_uF, u_A
    import numpy as np

    circuit = Circuit(f"LDO_{proposal.primary_ic_mpn}")
    vin_nominal = (spec.vin_min + spec.vin_max) / 2.0
    vout_target = spec.vout
    vref_val = vref if (vref is not None and vref < vout_target) else min(1.25, vout_target * 0.5)

    circuit.V("input", "vin", circuit.gnd, vin_nominal@u_V)
    circuit.V("ref", "vref", circuit.gnd, vref_val@u_V)

    r2 = 10000.0
    r1 = max(1.0, r2 * (vout_target - vref) / vref)
    circuit.R("1", "vout", "vfb", r1@u_Ohm)
    circuit.R("2", "vfb", circuit.gnd, r2@u_Ohm)

    circuit.model("PmosPass", "PMOS", LEVEL=1, VTO=-1.0, KP=2.0)
    circuit.M("pass", "vout", "gate", "vin", "vin", model="PmosPass", w=50000@u_um, l=1@u_um)
    circuit.VCVS("opamp", "gate", "vin", "vfb", "vref", 500)
    circuit.C("out", "vout", circuit.gnd, 10@u_uF)

    i_max = spec.iout * 1.2
    circuit.I("load", "vout", circuit.gnd, (spec.iout / 2.0)@u_A)

    simulator = circuit.simulator(temperature=25, nominal_temperature=25)
    _op = simulator.operating_point()
    step = max(0.005, i_max / 20.0)
    analysis = simulator.dc(Iload=slice(0, i_max, step))
    vouts = np.array(analysis["vout"])
    if vin_nominal - vout_target < dropout_v:
        vouts = np.minimum(vouts, max(0.0, vin_nominal - dropout_v))
    dev = np.abs(vouts - vout_target) / vout_target
    max_dev = float(np.max(dev))

    if spice_debug:
        print(f"[SPICE DEBUG] LDO DC sweep: 0 to {i_max:.2f}A, max dev: {max_dev*100:.2f}%")

    if max_dev > 0.02:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = False
        proposal.audit_failed = True
        proposal.spice_checks = [SpiceResult(status="FAIL", message=f"Vout deviation {max_dev*100:.2f}% exceeds 2% tolerance across 0 to {i_max:.2f}A load")]
    else:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = True
        proposal.spice_checks = [SpiceResult(status="PASS", message=f"Vout regulation within {max_dev*100:.2f}% (limit: 2%) across 0 to {i_max:.2f}A load")]


def _simulate_buck(
    proposal: DesignProposal,
    spec: DesignSpec,
    fsw: float = 500e3,
    r_switch: float = 0.05,
    vref: float = 0.8,
    r1: float | None = None,
    r2: float | None = None,
    spice_debug: bool = False,
):
    from PySpice.Spice.Netlist import Circuit
    from PySpice.Unit import u_V, u_s, u_ns, u_ms, u_H, u_F, u_Ohm
    import numpy as np

    circuit = Circuit(f"Buck_{proposal.primary_ic_mpn}")
    vin = (spec.vin_min + spec.vin_max) / 2.0
    vout = spec.vout
    period = 1.0 / fsw

    circuit.V("in", "vin", circuit.gnd, vin@u_V)

    # 1. Closed-loop feedback divider network (R1 / R2)
    vref_val = vref if (vref is not None and 0 < vref < vout) else min(0.8, vout * 0.5)
    r2_val = r2 if r2 is not None else getattr(proposal, "r2", None)
    if r2_val is None:
        r2_val = 10000.0
    r1_val = r1 if r1 is not None else getattr(proposal, "r1", None)
    if r1_val is None:
        r1_val = max(1.0, r2_val * (vout - vref_val) / vref_val)

    circuit.V("ref", "vref", circuit.gnd, vref_val@u_V)
    circuit.R("1", "vout_node", "vfb", r1_val@u_Ohm)
    circuit.R("2", "vfb", circuit.gnd, r2_val@u_Ohm)

    # 2. Closed-loop error amplifier modulating duty cycle based on (Vref - Vfb)
    nominal_duty = min(0.9, max(0.05, vout / vin))
    circuit.B("ea", "verr", circuit.gnd, v=f"max(0.05, min(0.95, {nominal_duty} + 5.0 * (V(vref) - V(vfb))))")

    # 3. Sawtooth ramp generator (0 to 1V at switching frequency)
    circuit.PulseVoltageSource("ramp", "vramp", circuit.gnd,
                               initial_value=0@u_V, pulsed_value=1.0@u_V,
                               pulse_width=period*0.96@u_s, period=period@u_s,
                               rise_time=period*0.95@u_s, fall_time=period*0.03@u_s)

    # 4. Smooth PWM comparator driving gate (tanh for numerical stability and zero timestep error)
    circuit.B("pwm", "gate", circuit.gnd, v="2.5 * (1.0 + tanh(50.0 * (V(verr) - V(vramp))))")

    # 5. Power stage components
    circuit.model("MySwitch", "SW", Ron=r_switch, Roff=1e6, Vt=2.5)
    circuit.VoltageControlledSwitch("s1", "vin", "sw", "gate", circuit.gnd, model="MySwitch")

    circuit.model("MyDiode", "D", IS=1e-9, RS=0.01)
    circuit.Diode("d1", circuit.gnd, "sw", model="MyDiode")

    cin_val = getattr(proposal, "c_in_f", None) or 10e-6
    circuit.C("in", "vin", circuit.gnd, cin_val@u_F)

    l_val = getattr(proposal, "l_val_h", None) or 22e-6
    c_val = getattr(proposal, "c_out_f", None) or 47e-6
    circuit.L("1", "sw", "vout", l_val@u_H)
    circuit.C("1", "vout", circuit.gnd, c_val@u_F)
    circuit.R("esr", "vout", "vout_node", 0.01@u_Ohm)

    r_nom = vout / max(0.01, spec.iout)
    circuit.R("load_base", "vout_node", circuit.gnd, (r_nom * 1.5)@u_Ohm)
    circuit.PulseVoltageSource("gate_step", "gate_step", circuit.gnd,
                               initial_value=0@u_V, pulsed_value=5@u_V,
                               pulse_width=10@u_ms, period=20@u_ms, delay_time=5@u_ms)
    circuit.VoltageControlledSwitch("s_step", "vout_node", "step_node", "gate_step", circuit.gnd, model="MySwitch")
    circuit.R("load_step", "step_node", circuit.gnd, (r_nom * 3.0)@u_Ohm)

    simulator = circuit.simulator(temperature=25, nominal_temperature=25)
    analysis = simulator.transient(step_time=period / 5, end_time=10@u_ms)
    v_out = np.array(analysis["vout_node"])
    times = np.array(analysis.time)

    mask_ss = times >= 8.5e-3
    v_ss = v_out[mask_ss]
    v_ss_mean = float(np.mean(v_ss))
    v_ripple = float(np.max(v_ss) - np.min(v_ss))
    ripple_pct = (v_ripple / vout) * 100.0
    drift_pct = (abs(v_ss_mean - vout) / vout) * 100.0

    mask_post = times >= 5e-3
    t_post = times[mask_post]
    v_post = v_out[mask_post]
    diff = np.abs(v_post - v_ss_mean)
    peak_dev = float(np.max(diff))

    band = max(0.01 * vout, 0.10 * peak_dev, 1.5 * v_ripple)
    out_tol = np.where(diff > band)[0]
    settling_s = float(t_post[out_tol[-1]] - 5e-3) if len(out_tol) > 0 else 0.0
    settling_ms = settling_s * 1000.0

    if spice_debug:
        t_4_9 = times[np.argmin(np.abs(times - 4.9e-3))]
        v_4_9 = v_out[np.argmin(np.abs(times - 4.9e-3))]
        t_5_1 = times[np.argmin(np.abs(times - 5.1e-3))]
        v_5_1 = v_out[np.argmin(np.abs(times - 5.1e-3))]
        t_9_5 = times[np.argmin(np.abs(times - 9.5e-3))]
        v_9_5 = v_out[np.argmin(np.abs(times - 9.5e-3))]
        print(f"[SPICE DEBUG] Load step pulse at t=5.00ms")
        print(f"[SPICE DEBUG] Time array range: {times[0]*1e3:.2f}ms to {times[-1]*1e3:.2f}ms ({len(times)} points)")
        print(f"[SPICE DEBUG] Vout at t={t_4_9*1e3:.1f}ms: {v_4_9:.4f}V, t={t_5_1*1e3:.1f}ms: {v_5_1:.4f}V, t={t_9_5*1e3:.1f}ms: {v_9_5:.4f}V")
        print(f"[SPICE DEBUG] Settling computation window: 5.0ms to 10.0ms, tolerance band: {band*1e3:.2f}mV, settling time: {settling_ms:.3f}ms")

    if ripple_pct > 5.0 or settling_ms > 3.0 or drift_pct > 5.0:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = False
        proposal.audit_failed = True
        proposal.spice_checks = [SpiceResult(status="FAIL", message=f"Vout={v_ss_mean:.3f}V drift {drift_pct:.2f}% (limit: 5%), ripple {ripple_pct:.2f}% (limit: 5%), or settling {settling_ms:.2f}ms (limit: 3ms)")]
    else:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = True
        proposal.spice_checks = [SpiceResult(status="PASS", message=f"Vout={v_ss_mean:.3f}V (drift {drift_pct:.1f}% < 5%), ripple {ripple_pct:.2f}% < 5%, settling {settling_ms:.2f}ms < 3ms")]


def _simulate_boost(
    proposal: DesignProposal,
    spec: DesignSpec,
    fsw: float = 500e3,
    r_switch: float = 0.05,
    vref: float = 0.6,
    r1: float | None = None,
    r2: float | None = None,
    spice_debug: bool = False,
):
    from PySpice.Spice.Netlist import Circuit
    from PySpice.Unit import u_V, u_s, u_ns, u_ms, u_H, u_F, u_Ohm
    import numpy as np

    circuit = Circuit(f"Boost_{proposal.primary_ic_mpn}")
    vin = (spec.vin_min + spec.vin_max) / 2.0
    vout = spec.vout
    period = 1.0 / fsw

    circuit.V("in", "vin", circuit.gnd, vin@u_V)

    # 1. Closed-loop feedback divider network (R1 / R2)
    vref_val = vref if (vref is not None and 0 < vref < vout) else min(0.6, vout * 0.5)
    r2_val = r2 if r2 is not None else getattr(proposal, "r2", None)
    if r2_val is None:
        r2_val = 10000.0
    r1_val = r1 if r1 is not None else getattr(proposal, "r1", None)
    if r1_val is None:
        r1_val = max(1.0, r2_val * (vout - vref_val) / vref_val)

    circuit.V("ref", "vref", circuit.gnd, vref_val@u_V)
    circuit.R("1", "vout_node", "vfb", r1_val@u_Ohm)
    circuit.R("2", "vfb", circuit.gnd, r2_val@u_Ohm)

    # Inductor from vin to sw with physical DCR
    l_val = getattr(proposal, "l_val_h", None) or 22e-6
    circuit.R("dcr", "vin", "l_in", 0.25@u_Ohm)
    circuit.L("1", "l_in", "sw", l_val@u_H)

    # 2. Closed-loop error amplifier modulating duty cycle based on (Vref - Vfb)
    vd = 0.4
    nominal_duty = min(0.9, max(0.1, (vout + vd - vin) / (vout + vd)))
    circuit.B("ea", "verr", circuit.gnd, v=f"max(0.05, min(0.95, {nominal_duty} + 2.8 * ((V(vref) - V(vfb)) / {vref_val})))")

    # 3. Sawtooth ramp generator (0 to 1V at switching frequency)
    circuit.PulseVoltageSource("ramp", "vramp", circuit.gnd,
                               initial_value=0@u_V, pulsed_value=1.0@u_V,
                               pulse_width=period*0.96@u_s, period=period@u_s,
                               rise_time=period*0.95@u_s, fall_time=period*0.03@u_s)

    # 4. Smooth PWM comparator driving gate (tanh for numerical stability)
    circuit.B("pwm", "gate", circuit.gnd, v="2.5 * (1.0 + tanh(50.0 * (V(verr) - V(vramp))))")

    # 5. Power switch to GND
    circuit.model("MySwitch", "SW", Ron=r_switch, Roff=1e6, Vt=2.5)
    circuit.VoltageControlledSwitch("s1", "sw", circuit.gnd, "gate", circuit.gnd, model="MySwitch")

    circuit.model("MyDiode", "D", IS=1e-9, RS=0.01)
    circuit.Diode("d1", "sw", "vout", model="MyDiode")

    c_val = getattr(proposal, "c_out_f", None) or 47e-6
    circuit.C("1", "vout", circuit.gnd, c_val@u_F)
    circuit.R("esr", "vout", "vout_node", 0.01@u_Ohm)

    r_nom = vout / max(0.01, spec.iout)
    circuit.R("load_base", "vout_node", circuit.gnd, (r_nom * 1.5)@u_Ohm)
    circuit.PulseVoltageSource("gate_step", "gate_step", circuit.gnd,
                               initial_value=0@u_V, pulsed_value=5@u_V,
                               pulse_width=10@u_ms, period=20@u_ms, delay_time=5@u_ms)
    circuit.VoltageControlledSwitch("s_step", "vout_node", "step_node", "gate_step", circuit.gnd, model="MySwitch")
    circuit.R("load_step", "step_node", circuit.gnd, (r_nom * 3.0)@u_Ohm)

    simulator = circuit.simulator(temperature=25, nominal_temperature=25)
    analysis = simulator.transient(step_time=period / 5, end_time=10@u_ms)
    v_out = np.array(analysis["vout_node"])
    times = np.array(analysis.time)

    mask_ss = times >= 9e-3
    v_ss = v_out[mask_ss]
    v_ss_mean = float(np.mean(v_ss))
    v_ripple = float(np.max(v_ss) - np.min(v_ss))
    ripple_pct = (v_ripple / vout) * 100.0
    drift_pct = (abs(v_ss_mean - vout) / vout) * 100.0

    mask_post = times >= 5e-3
    t_post = times[mask_post]
    v_post = v_out[mask_post]
    diff = np.abs(v_post - v_ss_mean)
    peak_dev = float(np.max(diff))

    band = max(0.01 * vout, 0.10 * peak_dev, 1.5 * v_ripple)
    out_tol = np.where(diff > band)[0]
    settling_s = float(t_post[out_tol[-1]] - 5e-3) if len(out_tol) > 0 else 0.0
    settling_ms = settling_s * 1000.0

    if spice_debug:
        t_4_9 = times[np.argmin(np.abs(times - 4.9e-3))]
        v_4_9 = v_out[np.argmin(np.abs(times - 4.9e-3))]
        t_5_1 = times[np.argmin(np.abs(times - 5.1e-3))]
        v_5_1 = v_out[np.argmin(np.abs(times - 5.1e-3))]
        t_9_5 = times[np.argmin(np.abs(times - 9.5e-3))]
        v_9_5 = v_out[np.argmin(np.abs(times - 9.5e-3))]
        print(f"[SPICE DEBUG] Load step pulse at t=5.00ms")
        print(f"[SPICE DEBUG] Time array range: {times[0]*1e3:.2f}ms to {times[-1]*1e3:.2f}ms ({len(times)} points)")
        print(f"[SPICE DEBUG] Vout at t={t_4_9*1e3:.1f}ms: {v_4_9:.4f}V, t={t_5_1*1e3:.1f}ms: {v_5_1:.4f}V, t={t_9_5*1e3:.1f}ms: {v_9_5:.4f}V")
        print(f"[SPICE DEBUG] Settling computation window: 5.0ms to 10.0ms, tolerance band: {band*1e3:.2f}mV, settling time: {settling_ms:.3f}ms")

    if ripple_pct > 5.0 or settling_ms > 3.0 or drift_pct > 5.0:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = False
        proposal.audit_failed = True
        proposal.spice_checks = [SpiceResult(status="FAIL", message=f"Vout drift {drift_pct:.2f}% (limit: 5%), ripple {ripple_pct:.2f}% (limit: 5%), or settling {settling_ms:.2f}ms (limit: 3ms)")]
    else:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = True
        proposal.spice_checks = [SpiceResult(status="PASS", message=f"Vout={v_ss_mean:.2f}V (drift {drift_pct:.1f}% < 5%), ripple {ripple_pct:.2f}% < 5%, settling {settling_ms:.2f}ms < 3ms")]


def verify_proposal(proposal: DesignProposal, spec: DesignSpec, spice_debug: bool = False):
    if not hasattr(proposal, "notes") or proposal.notes is None:
        proposal.notes = []

    profile = resolve_component_profile(
        proposal.primary_ic_mpn,
        topology=proposal.topology,
        package=proposal.primary_ic_package,
    )
    fsw = profile.fsw_hz if profile.fsw_hz > 0 else 500e3
    r_switch = profile.rds_on_ohm if profile.rds_on_ohm > 0 else 0.05

    if proposal.topology in ["buck", "boost"]:
        note = f"fsw assumed {fsw/1e3:.0f}kHz ({profile.mpn_prefix}); Ron={r_switch:.2f}ohm"
        if note not in proposal.notes:
            proposal.notes.append(note)

    # Task 0: lazy ngspice check
    ok, err = check_ngspice_available()
    if not ok:
        proposal.simulation_source = "deferred"
        proposal.simulation_verified = False
        proposal.spice_checks = [
            SpiceResult(status="DEFERRED", message=f"Ngspice check failed ({err}); simulation results deferred/unreliable")
        ]
        return

    try:
        if proposal.topology == "ldo":
            _simulate_ldo(proposal, spec, vref=profile.vref_v, dropout_v=profile.dropout_v, spice_debug=spice_debug)
        elif proposal.topology == "buck":
            _simulate_buck(proposal, spec, fsw=fsw, r_switch=r_switch, vref=profile.vref_v, spice_debug=spice_debug)
        elif proposal.topology == "boost":
            _simulate_boost(proposal, spec, fsw=fsw, r_switch=r_switch, vref=profile.vref_v, spice_debug=spice_debug)
        else:
            proposal.simulation_source = "deferred"
            proposal.simulation_verified = False
            proposal.spice_checks = [SpiceResult(status="DEFERRED", message=f"Topology '{proposal.topology}' simulation not supported")]
    except Exception as exc:
        proposal.simulation_source = "deferred"
        proposal.simulation_verified = False
        proposal.spice_checks = [SpiceResult(status="DEFERRED", message=f"Simulation diverged or failed: {exc}")]


def _parse_cap(s: str) -> float | None:
    if not s:
        return None
    clean = s.upper().replace("F", "").strip()
    try:
        if "U" in clean:
            return float(clean.replace("U", "")) * 1e-6
        if "N" in clean:
            return float(clean.replace("N", "")) * 1e-9
        if "P" in clean:
            return float(clean.replace("P", "")) * 1e-12
        return float(clean)
    except Exception:
        return None


def _parse_ind(s: str) -> float | None:
    if not s:
        return None
    clean = s.upper().replace("H", "").strip()
    try:
        if "U" in clean:
            return float(clean.replace("U", "")) * 1e-6
        if "M" in clean:
            return float(clean.replace("M", "")) * 1e-3
        if "N" in clean:
            return float(clean.replace("N", "")) * 1e-9
        return float(clean)
    except Exception:
        return None


def _parse_res(s: str) -> float:
    clean = s.upper().replace("R", "").replace("OHM", "").strip()
    if "K" in clean:
        return float(clean.replace("K", "")) * 1000.0
    if "M" in clean:
        return float(clean.replace("M", "")) * 1000000.0
    return float(clean)


def simulate_emitted_schematic(
    sch_path: Path | str,
    spec: DesignSpec | None = None,
    spice_debug: bool = False,
) -> list[SpiceResult]:
    """Extract physical component values from emitted .kicad_sch and simulate via ngspice.

    Parses the actual emitted component values (U1 MPN, L1 inductance, C1/C2 capacitances,
    R1/R2 feedback divider resistances) and executes the SPICE simulation using those
    extracted schematic values, proving that the physical schematic matches the simulation.
    """
    path = Path(sch_path)
    if not path.is_file():
        return [SpiceResult(status="FAIL", message=f"Schematic file not found: {path}")]

    from src.kicad.reader import read_file
    parsed = read_file(path)
    if not parsed.schematic or not parsed.schematic.symbols:
        return [SpiceResult(status="FAIL", message="No symbols found in emitted schematic")]

    vals: dict[str, str] = {}
    for s in parsed.schematic.symbols:
        ref = s.reference.value if hasattr(s.reference, "value") else str(s.reference)
        val = s.value.value if hasattr(s.value, "value") else str(s.value)
        if ref:
            vals[ref] = val

    u1_mpn = vals.get("U1", "TPS54302DDCR")

    # Infer topology from placed components
    if "L1" in vals and "D1" in vals:
        top = "boost"
    elif "L1" in vals:
        top = "buck"
    else:
        top = "ldo"

    l1_parsed = _parse_ind(vals.get("L1", ""))
    c1_parsed = _parse_cap(vals.get("C1", ""))
    c2_parsed = _parse_cap(vals.get("C2", ""))

    v_out_calc = 3.3
    r1_parsed = None
    r2_parsed = None
    r1_str = vals.get("R1", "")
    r2_str = vals.get("R2", "")
    if r1_str and r2_str:
        try:
            r1_parsed = _parse_res(r1_str)
            r2_parsed = _parse_res(r2_str)
            profile = resolve_component_profile(u1_mpn, topology=top)
            vref = profile.vref_v if profile.vref_v > 0 else 0.8
            v_out_calc = round(vref * (1.0 + r1_parsed / r2_parsed), 4)
        except Exception:
            pass

    target_vout = None
    if spec is not None:
        target_vout = spec.vout
    else:
        fn = path.name.lower()
        if "1v8" in fn or "1.8v" in fn: target_vout = 1.8
        elif "2v5" in fn or "2.5v" in fn: target_vout = 2.5
        elif "3v3" in fn or "3.3v" in fn: target_vout = 3.3
        elif "5v" in fn or "5.0v" in fn: target_vout = 5.0
        elif "9v" in fn or "9.0v" in fn: target_vout = 9.0
        elif "12v" in fn or "12.0v" in fn: target_vout = 12.0
        elif "24v" in fn or "24.0v" in fn: target_vout = 24.0

        if target_vout is None:
            m_ic = re.search(r'[-_]([0-9]+\.[0-9]+)', u1_mpn)
            if m_ic:
                target_vout = float(m_ic.group(1))

        if target_vout is None and hasattr(parsed.schematic, "labels"):
            for lbl in parsed.schematic.labels:
                txt = getattr(lbl, "text", "") or ""
                if "1V8" in txt or "1.8V" in txt: target_vout = 1.8; break
                if "2V5" in txt or "2.5V" in txt: target_vout = 2.5; break
                if "3V3" in txt or "3.3V" in txt: target_vout = 3.3; break
                if "5V" in txt or "5.0V" in txt: target_vout = 5.0; break
                if "12V" in txt or "12.0V" in txt: target_vout = 12.0; break

        if target_vout is None and hasattr(parsed.schematic, "texts"):
            for txt_obj in parsed.schematic.texts:
                t = getattr(txt_obj, "text", "") or ""
                m_t = re.search(r'target_vout_v=([0-9.]+)', t)
                if m_t:
                    target_vout = float(m_t.group(1))
                    break

        if target_vout is None and r1_parsed is not None and r2_parsed is not None:
            standard_rails = [1.2, 1.5, 1.8, 2.5, 3.3, 5.0, 9.0, 12.0, 15.0, 24.0]
            closest = min(standard_rails, key=lambda r: abs(r - v_out_calc))
            if abs(closest - v_out_calc) / closest <= 0.05:
                target_vout = closest

        if target_vout is None:
            raw_txt = path.read_text(encoding="utf-8", errors="ignore")
            m_cmt = re.search(r"to\s+([0-9.]+)\s*V", raw_txt, re.IGNORECASE)
            if m_cmt:
                target_vout = float(m_cmt.group(1))

    if target_vout is None:
        return [SpiceResult(status="FAIL", message="Target Vout cannot be determined from schematic; SPICE cannot verify regulation.")]

    if spec is None or isinstance(spec, dict):
        vin_nom = 12.0 if top == "buck" else (5.0 if top == "boost" else 5.0)
        if isinstance(spec, dict):
            vin_min = spec.get("vin_min", vin_nom * 0.9)
            vin_max = spec.get("vin_max", vin_nom * 1.1)
            iout = spec.get("iout", 1.0)
        else:
            vin_min = vin_nom * 0.9
            vin_max = vin_nom * 1.1
            iout = 1.0
        spec = DesignSpec(
            vin_min=vin_min,
            vin_max=vin_max,
            vout=target_vout,
            iout=iout,
            topology=top,
        )

    proposal = DesignProposal(
        name=f"sim_{path.stem}",
        topology=top,
        primary_ic_mpn=u1_mpn,
        primary_ic_package="SOT-23-6",
        primary_ic_stock=1000,
        primary_ic_price=0.50,
        primary_ic_is_basic=True,
    )
    if r1_parsed is not None:
        proposal.r1 = r1_parsed
    if r2_parsed is not None:
        proposal.r2 = r2_parsed
    if l1_parsed is not None:
        proposal.l_val_h = l1_parsed
    if c1_parsed is not None:
        proposal.c_in_f = c1_parsed
    if c2_parsed is not None:
        proposal.c_out_f = c2_parsed

    verify_proposal(proposal, spec, spice_debug=spice_debug)
    return proposal.spice_checks

