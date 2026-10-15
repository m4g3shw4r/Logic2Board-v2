import json
import re
from pathlib import Path
from .models import DesignSpec, DesignProposal, SpecAmbiguousError, SpecInfeasibleError
from .pareto import generate_pareto_frontier
from .adversarial import review_proposal
from .rules import extract_and_check_rules, extract_rules_for_proposal
from .simulate import verify_proposal
from .iterate import apply_constraints, SpecInfeasibleError



def select_topology(spec: DesignSpec) -> tuple[str, str]:
    if spec.topology != "auto":
        return spec.topology, f"Explicitly requested {spec.topology}"
    
    if spec.vout < spec.vin_min * 0.95:
        p_diss = (spec.vin_min - spec.vout) * spec.iout
        t_j = spec.ambient_c + p_diss * 200
        if t_j < 125 and spec.vout > 1.2:
            return "ldo", f"P_diss = ({spec.vin_min} - {spec.vout}) * {spec.iout} = {p_diss}W\nT_j = {spec.ambient_c}C + {p_diss}W * 200 = {t_j}C (under 125C). LDO selected."
        else:
            return "buck", f"LDO thermal check failed:\nP_diss = ({spec.vin_min} - {spec.vout}) * {spec.iout} = {p_diss}W\nT_j = {spec.ambient_c}C + {p_diss}W * 200C/W = {t_j}C (exceeds 125C limit)"
    elif spec.vout > spec.vin_max * 1.05:
        return "boost", "Vout > Vin_max, boost selected."
    else:
        raise SpecAmbiguousError("Vout within input range; SEPIC needed")

def propose_designs(
    spec: DesignSpec, 
    constraints: dict[str, str] = None, 
    top_n: int = 3,
    no_simulate: bool = False,
    no_rules: bool = False,
    no_adversarial: bool = False,
    history_file: str = None,
    target_fab: str = None,
    max_cost: float = None,
    max_lead_days: float = None,
    board_size: str = None,
) -> dict:
    topology, rationale = select_topology(spec)
    
    from src.sourcing.aggregator import PartAggregator
    from src.sourcing.types import PartSearchQuery
    aggregator = PartAggregator()
    
    # Topology-specific query keywords
    query_map = {
        "ldo":   f"linear regulator {spec.vout}V {spec.iout}A",
        "buck":  f"buck converter {spec.vin_max}V {spec.iout}A",
        "boost": f"boost converter {spec.vout}V {spec.iout}A",
    }
    query = PartSearchQuery(
        keywords=query_map[topology],
        max_results=50,
        min_stock=100,
    )

    result = aggregator.search_all(query)
    raw_candidates = []
    for provider, r in result.items():
        raw_candidates.extend(r.results)

    if not raw_candidates:
        raise SpecInfeasibleError(
            f"No parts found for {topology} with Vin={spec.vin_min}-{spec.vin_max}V, "
            f"Vout={spec.vout}V, Iout={spec.iout}A. "
            f"Try widening search or checking distributor credentials."
        )

    candidate_notes = {}
    filtered_candidates = []
    for c in raw_candidates:
        if c.stock < 100:
            continue

        desc = (c.description or "").lower()
        bad_types = [
            "led", "light emitting", "diode", "fuse", "connector", "header",
            "crystal", "oscillator", "inductor", "transformer",
            "headphone", "jack", "bipolar", "bjt", "transistor", "optocoupler",
            "relay", "gate", "inverter", "sensor", "amplifier", "op amp",
            "digital isolator", "analog to digital", "potentiometer"
        ]
        if any(re.search(rf"\b{bad}\b", desc) for bad in bad_types):
            continue

        params = c.parameters or {}
        has_structured_vi = False

        # Current check: Iout capacity >= iout_max * 1.2
        i_str = params.get("Output Current") or params.get("Output Current(Max)") or params.get("Iout")
        if i_str:
            has_structured_vi = True
            m_i = re.search(r"([\d\.]+)\s*(m?A)", i_str)
            if m_i:
                val = float(m_i.group(1))
                if m_i.group(2) == "mA":
                    val /= 1000.0
                if val < spec.iout * 1.19:
                    continue

        # Voltage check: Vin range covers [vin_min, vin_max]
        v_str = params.get("Operating Voltage") or params.get("Voltage - Supply") or params.get("Input Voltage")
        if v_str:
            has_structured_vi = True
            m_range = re.search(r"([\d\.]+)V?\s*[~-]\s*([\d\.]+)V?", v_str)
            if m_range:
                vmin = float(m_range.group(1))
                vmax = float(m_range.group(2))
                if vmin > spec.vin_min * 1.05 or vmax < spec.vin_max * 0.95:
                    continue

        # Output voltage check if fixed
        vout_str = params.get("Output Voltage") or params.get("Voltage - Output")
        if vout_str:
            if "adj" not in vout_str.lower() and "-" != vout_str.strip():
                m_vo = re.search(r"([\d\.]+)V?", vout_str)
                if m_vo:
                    vo_val = float(m_vo.group(1))
                    if abs(vo_val - spec.vout) / spec.vout > 0.05:
                        continue

        # Topology sanity check
        top_param = (params.get("Topology") or params.get("Function") or "").lower()
        if topology == "buck":
            if "linear" in desc and "switching" not in desc:
                continue
            if not any(k in desc for k in ["buck", "step-down", "switching", "converter", "regulator"]):
                continue
        elif topology == "ldo":
            if "switching" in desc or "step-down" in desc or "buck" in desc:
                continue
            if not any(k in desc for k in ["linear", "ldo", "regulator"]):
                continue
        elif topology == "boost":
            if "buck" in top_param or "step-down" in desc:
                continue
            if not any(k in desc for k in ["boost", "step-up", "converter", "regulator"]):
                continue

        if not has_structured_vi:
            candidate_notes[c.mpn] = f"Candidate {c.mpn} missing structured parameters; verify Vin/Iout against datasheet"

        filtered_candidates.append(c)

    seen_mpn = set()
    candidates = []
    for c in filtered_candidates:
        norm_mpn = c.mpn.strip().upper()
        if norm_mpn not in seen_mpn:
            seen_mpn.add(norm_mpn)
            candidates.append(c)

    if not candidates:
        raise SpecInfeasibleError(
            f"No parts found for {topology} with Vin={spec.vin_min}-{spec.vin_max}V, "
            f"Vout={spec.vout}V, Iout={spec.iout}A. "
            f"Try widening search or checking distributor credentials."
        )

    raw_candidate_count = len(candidates)

    binding_constraints = []
    if constraints:
        candidates, binding = apply_constraints(candidates, constraints)
        binding_constraints = binding

    proposals = generate_pareto_frontier(spec, candidates, top_n)

    # Resolve fab constraints if provided
    if target_fab is None and constraints and "fab" in constraints:
        target_fab = constraints["fab"]
    if max_cost is None and constraints and "max_cost" in constraints:
        max_cost = float(constraints["max_cost"])
    if max_lead_days is None and constraints and "max_lead_days" in constraints:
        max_lead_days = float(constraints["max_lead_days"])
    if board_size is None and constraints and "board_size" in constraints:
        board_size = constraints["board_size"]

    fab_obj = None
    board_area_cm2 = 25.0
    bw, bh = 50.0, 50.0
    if target_fab:
        from src.fabs.db import load_fab
        fab_obj = load_fab(target_fab)
        if board_size:
            parts = board_size.lower().replace("mm", "").split("x")
            if len(parts) == 2:
                try:
                    bw, bh = float(parts[0]), float(parts[1])
                except ValueError:
                    pass
        board_area_cm2 = round((bw * bh) / 100.0, 2)

    for p in proposals:
        p.topology = topology
        p.rationale = rationale
        if not hasattr(p, "notes") or p.notes is None:
            p.notes = []
        if p.primary_ic_mpn in candidate_notes:
            p.notes.append(candidate_notes[p.primary_ic_mpn])
        if not no_adversarial:
            review_proposal(p, spec)
        if not no_rules:
            extract_rules_for_proposal(p, spec)
        if not no_simulate:
            verify_proposal(p, spec)

        if fab_obj:
            p.target_fab = fab_obj.name
            violations = []
            proposal_layers = 2
            fab_cost = fab_obj.calculate_cost(layers=proposal_layers, area_cm2=board_area_cm2, qty=5)
            fab_lead = fab_obj.calculate_lead_time(layers=proposal_layers)
            p.fab_cost_usd = fab_cost
            p.fab_lead_time_days = fab_lead

            if proposal_layers not in fab_obj.layers:
                violations.append(f"Proposal layer count ({proposal_layers}) not supported by {fab_obj.name}")

            if fab_obj.panelization.max_panel_size_mm and len(fab_obj.panelization.max_panel_size_mm) == 2:
                max_w, max_h = fab_obj.panelization.max_panel_size_mm
                if (bw > max_w and bw > max_h) or (bh > max_w and bh > max_h):
                    violations.append(f"Board dimensions ({bw:.1f}x{bh:.1f}mm) exceed {fab_obj.name} max size ({max_w}x{max_h}mm)")

            total_cost = fab_cost + p.primary_ic_price + sum(e.unit_price or 0.0 for e in p.externals)
            if max_cost is not None and (total_cost > max_cost or fab_cost > max_cost):
                violations.append(f"Cost (${total_cost:.2f}) exceeds budget (${max_cost:.2f})")

            if max_lead_days is not None and fab_lead > max_lead_days:
                violations.append(f"Lead time ({fab_lead:.1f} days) exceeds deadline ({max_lead_days:.1f} days)")

            p.fab_violations = violations

    if fab_obj:
        valid_proposals = [p for p in proposals if len(p.fab_violations) == 0]
        if not valid_proposals:
            violation_details = "; ".join(f"{p.primary_ic_mpn}: {', '.join(p.fab_violations)}" for p in proposals)
            raise SpecInfeasibleError(
                f"No proposals meet the manufacturer/budget/deadline constraints for {fab_obj.name}: {violation_details}"
            )
        proposals = valid_proposals

    diff = None
    if history_file:
        hp = Path(history_file)
        if hp.exists():
            old_data = json.loads(hp.read_text())
            old_mpn = old_data[0].get("primary_ic_mpn") if old_data else "None"
            new_mpn = proposals[0].primary_ic_mpn if proposals else "None"
            diff = f"Primary IC: {old_mpn} -> {new_mpn}"
        hp.write_text(json.dumps([p.model_dump() for p in proposals], indent=2))

    return {
        "proposals": proposals,
        "diff": diff,
        "binding_constraints": binding_constraints,
        "candidate_count": raw_candidate_count,
    }

