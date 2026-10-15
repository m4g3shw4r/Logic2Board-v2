"""Project emitter coordinating schematic, PCB layout, and proposal generation.

Connects the upstream proposer to downstream verification/routing/reviewer toolchain.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from src.emit.circuit import SynthesizedCircuit, synthesize_circuit
from src.emit.pcb import emit_pcb
from src.emit.schematic import emit_schematic
from src.fabs.checker import validate_board_against_fab
from src.fabs.db import load_fab
from src.kicad.reader import read_file
from src.models.ir import Circuit
from src.reviewer.report import generate_review_report
from src.verification.geometry import validate_outline
from src.verification.reconcile import reconcile


def emit_project(
    output_dir: Path | str,
    name: str = "regulator",
    vin: float = 5.0,
    vout: float = 3.3,
    iout: float = 0.5,
    fab: str = "jlcpcb",
    topology: str = "buck",
    from_proposal: Path | str | None = None,
    board_size: tuple[float, float] = (50.0, 35.0),
) -> dict[str, Any]:
    """Emit complete project artifacts (.kicad_sch, .kicad_pcb, _proposal.json) and run verification."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    proposal_data: Any = None
    if from_proposal:
        prop_path = Path(from_proposal)
        if prop_path.exists():
            proposal_data = json.loads(prop_path.read_text(encoding="utf-8"))
            if isinstance(proposal_data, dict):
                topology = proposal_data.get("topology", topology)
                vin = float(proposal_data.get("vin", vin))
                vout = float(proposal_data.get("vout", vout))
                iout = float(proposal_data.get("iout", iout))
                fab = proposal_data.get("fab", fab)
                name = proposal_data.get("name", name)

    # Infer topology if not explicitly provided
    top = topology.lower()
    if top not in ("ldo", "buck", "boost"):
        if vin > vout:
            top = "buck"
        else:
            top = "boost"

    # 1. Synthesize circuit model
    circuit = synthesize_circuit(
        name=name,
        topology=top,
        vin=vin,
        vout=vout,
        iout=iout,
        proposal=proposal_data,
    )

    # 2. Emit .kicad_sch
    sch_file = out_dir / f"{name}.kicad_sch"
    emit_schematic(circuit, sch_file)

    # 3. Emit .kicad_pcb
    pcb_file = out_dir / f"{name}.kicad_pcb"
    emit_pcb(circuit, pcb_file, board_size=board_size)

    # 4. Emit _proposal.json
    prop_file = out_dir / f"{name}_proposal.json"
    prop_content = {
        "name": name,
        "topology": top,
        "vin": vin,
        "vout": vout,
        "iout": iout,
        "fab": fab,
        "board_size": list(board_size),
        "primary_ic_mpn": circuit.components[7].value if len(circuit.components) > 7 else "TPS54302",
        "components": [
            {
                "ref": c.ref,
                "value": c.value,
                "footprint": c.footprint,
                "description": c.description,
            }
            for c in circuit.components
        ],
    }
    prop_file.write_text(json.dumps(prop_content, indent=2), encoding="utf-8")

    # 5. Immediate downstream verification pipeline
    c_pcb = read_file(pcb_file)
    c_sch = read_file(sch_file)

    # Outline
    outline_res = validate_outline(c_pcb)

    # Reconcile
    combined = Circuit(
        ir_version="1.0.0",
        units=c_pcb.units,
        sources=c_pcb.sources + c_sch.sources,
        schematic=c_sch.schematic,
        board=c_pcb.board,
        findings=[f for f in c_pcb.findings + c_sch.findings if f.code != "missing_design_side"],
    )
    reconcile_res = reconcile(combined)

    # Fab check
    fab_obj = load_fab(fab)
    fab_res = validate_board_against_fab(pcb_file, fab_obj)

    # Review
    review_res = generate_review_report(pcb_file)

    return {
        "name": name,
        "schematic_path": str(sch_file),
        "pcb_path": str(pcb_file),
        "proposal_path": str(prop_file),
        "circuit": circuit,
        "verification": {
            "outline": {
                "status": outline_res.status,
                "valid": outline_res.valid,
            },
            "reconcile": {
                "status": reconcile_res.status,
                "matches": len(reconcile_res.matches),
                "errors": reconcile_res.summary.get("errors", 0),
            },
            "fab_check": {
                "fab": fab,
                "passed": fab_res.passed,
                "violations": len(fab_res.violations),
                "cost_usd": fab_res.cost_usd,
                "lead_time_days": fab_res.lead_time_days,
            },
            "review": {
                "status": review_res.status,
                "passed": review_res.passed_count,
                "failed": review_res.failed_count,
                "unknown": review_res.unknown_count,
            },
        },
    }
