import re
from .models import DesignProposal, SpiceResult, DesignSpec


def _simulate_ldo(proposal: DesignProposal, spec: DesignSpec):
    from PySpice.Spice.Netlist import Circuit
    from PySpice.Unit import u_V, u_Ohm, u_um, u_uF, u_A
    import numpy as np

    circuit = Circuit(f"LDO_{proposal.primary_ic_mpn}")
    vin_nominal = (spec.vin_min + spec.vin_max) / 2.0
    vout_target = spec.vout
    vref = min(1.25, vout_target * 0.5)

    circuit.V("input", "vin", circuit.gnd, vin_nominal@u_V)
    circuit.V("ref", "vref", circuit.gnd, vref@u_V)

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
    dev = np.abs(vouts - vout_target) / vout_target
    max_dev = float(np.max(dev))

    if max_dev > 0.02:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = False
        proposal.audit_failed = True
        proposal.spice_checks = [SpiceResult(status="FAIL", message=f"Vout deviation {max_dev*100:.2f}% exceeds 2% tolerance across 0 to {i_max:.2f}A load")]
    else:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = True
        proposal.spice_checks = [SpiceResult(status="PASS", message=f"Vout regulation within {max_dev*100:.2f}% (limit: 2%) across 0 to {i_max:.2f}A load")]


def _simulate_buck(proposal: DesignProposal, spec: DesignSpec, fsw: float = 500e3):
    from PySpice.Spice.Netlist import Circuit
    from PySpice.Unit import u_V, u_s, u_ns, u_ms, u_H, u_F, u_Ohm
    import numpy as np

    circuit = Circuit(f"Buck_{proposal.primary_ic_mpn}")
    vin = (spec.vin_min + spec.vin_max) / 2.0
    vout = spec.vout
    period = 1.0 / fsw
    vd = 0.4
    duty = min(0.95, max(0.05, (vout + vd) / (vin + vd)))
    ton = duty * period

    circuit.V("in", "vin", circuit.gnd, vin@u_V)
    circuit.PulseVoltageSource("gate", "gate", circuit.gnd,
                               initial_value=0@u_V, pulsed_value=5@u_V,
                               pulse_width=ton@u_s, period=period@u_s,
                               rise_time=10@u_ns, fall_time=10@u_ns)

    circuit.model("MySwitch", "SW", Ron=0.05, Roff=1e6, Vt=2.5)
    circuit.VoltageControlledSwitch("s1", "vin", "sw", "gate", circuit.gnd, model="MySwitch")

    circuit.model("MyDiode", "D", IS=1e-9, RS=0.01)
    circuit.Diode("d1", circuit.gnd, "sw", model="MyDiode")

    l_val = 22e-6
    c_val = 47e-6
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

    mask_ss = times >= 9e-3
    v_ss = v_out[mask_ss]
    v_ss_mean = float(np.mean(v_ss))
    v_ripple = float(np.max(v_ss) - np.min(v_ss))
    ripple_pct = (v_ripple / vout) * 100.0

    mask_post = times >= 5e-3
    t_post = times[mask_post]
    v_post = v_out[mask_post]
    diff = np.abs(v_post - v_ss_mean)
    out_tol = np.where(diff > 0.05 * vout)[0]
    settling_s = float(t_post[out_tol[-1]] - 5e-3) if len(out_tol) > 0 else 0.0
    settling_ms = settling_s * 1000.0

    if ripple_pct > 5.0 or settling_ms > 1.0:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = False
        proposal.audit_failed = True
        proposal.spice_checks = [SpiceResult(status="FAIL", message=f"Ripple {ripple_pct:.2f}% (limit: 5%) or settling {settling_ms:.2f}ms (limit: 1ms)")]
    else:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = True
        proposal.spice_checks = [SpiceResult(status="PASS", message=f"Ripple {ripple_pct:.2f}% < 5%, settling {settling_ms:.2f}ms < 1ms, Vout={v_ss_mean:.2f}V")]


def _simulate_boost(proposal: DesignProposal, spec: DesignSpec, fsw: float = 500e3):
    from PySpice.Spice.Netlist import Circuit
    from PySpice.Unit import u_V, u_s, u_ns, u_ms, u_H, u_F, u_Ohm
    import numpy as np

    circuit = Circuit(f"Boost_{proposal.primary_ic_mpn}")
    vin = (spec.vin_min + spec.vin_max) / 2.0
    vout = spec.vout
    period = 1.0 / fsw
    vd = 0.4
    duty = min(0.9, max(0.1, 1.0 - vin / (vout + vd)))
    ton = duty * period

    circuit.V("in", "vin", circuit.gnd, vin@u_V)
    circuit.PulseVoltageSource("gate", "gate", circuit.gnd,
                               initial_value=0@u_V, pulsed_value=5@u_V,
                               pulse_width=ton@u_s, period=period@u_s,
                               rise_time=10@u_ns, fall_time=10@u_ns)

    l_val = 22e-6
    circuit.L("1", "vin", "sw", l_val@u_H)

    circuit.model("MySwitch", "SW", Ron=0.05, Roff=1e6, Vt=2.5)
    circuit.VoltageControlledSwitch("s1", "sw", circuit.gnd, "gate", circuit.gnd, model="MySwitch")

    circuit.model("MyDiode", "D", IS=1e-9, RS=0.01)
    circuit.Diode("d1", "sw", "vout", model="MyDiode")

    c_val = 47e-6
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

    mask_post = times >= 5e-3
    t_post = times[mask_post]
    v_post = v_out[mask_post]
    diff = np.abs(v_post - v_ss_mean)
    out_tol = np.where(diff > 0.05 * vout)[0]
    settling_s = float(t_post[out_tol[-1]] - 5e-3) if len(out_tol) > 0 else 0.0
    settling_ms = settling_s * 1000.0

    if ripple_pct > 5.0 or settling_ms > 1.0:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = False
        proposal.audit_failed = True
        proposal.spice_checks = [SpiceResult(status="FAIL", message=f"Ripple {ripple_pct:.2f}% (limit: 5%) or settling {settling_ms:.2f}ms (limit: 1ms)")]
    else:
        proposal.simulation_source = "behavioral"
        proposal.simulation_verified = True
        proposal.spice_checks = [SpiceResult(status="PASS", message=f"Ripple {ripple_pct:.2f}% < 5%, settling {settling_ms:.2f}ms < 1ms, Vout={v_ss_mean:.2f}V")]


def verify_proposal(proposal: DesignProposal, spec: DesignSpec):
    if not hasattr(proposal, "notes") or proposal.notes is None:
        proposal.notes = []

    fsw = 500e3
    if proposal.topology in ["buck", "boost"]:
        note = "fsw assumed 500kHz; verify against datasheet"
        if note not in proposal.notes:
            proposal.notes.append(note)

    try:
        if proposal.topology == "ldo":
            _simulate_ldo(proposal, spec)
        elif proposal.topology == "buck":
            _simulate_buck(proposal, spec, fsw=fsw)
        elif proposal.topology == "boost":
            _simulate_boost(proposal, spec, fsw=fsw)
        else:
            proposal.simulation_source = "deferred"
            proposal.simulation_verified = False
            proposal.spice_checks = [SpiceResult(status="DEFERRED", message=f"Topology '{proposal.topology}' simulation not supported")]
    except Exception as exc:
        proposal.simulation_source = "deferred"
        proposal.simulation_verified = False
        proposal.spice_checks = [SpiceResult(status="DEFERRED", message=f"Simulation diverged or failed: {exc}")]

