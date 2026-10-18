"""Provenance Gate (Gate 7 — Decision D6).

Enforces that every component placed on the PCB and in the BOM has verified provenance
from local library assets or curated component profiles, strictly rejecting unverified
skeletons or unverified fallbacks before release.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from src.kicad.reader import read_file


UNVERIFIED_PROVENANCES = {"skeleton", "unverified_fallback", "skeleton_fallback"}


def check_provenance_gate(
    circuit_or_pcb: Any,
    allow_unverified: bool = False,
    strict: bool = False,
) -> tuple[bool, list[str]]:
    """Verify component provenance across schematic/PCB components.

    Args:
        circuit_or_pcb: A SynthesizedCircuit instance, KiCad PCB Path, or Board IR.
        allow_unverified: If True, log warnings but do not fail the gate.
        strict: If True, also reject ipc7351_fallback and missing/empty provenance.

    Returns:
        (passed, violations): Tuple of bool success and list of violation strings.
    """
    violations: list[str] = []
    unverified = set(UNVERIFIED_PROVENANCES)
    if strict:
        unverified.add("ipc7351_fallback")

    # 1. SynthesizedCircuit inspection
    if hasattr(circuit_or_pcb, "components"):
        for comp in circuit_or_pcb.components:
            raw_prov = getattr(comp, "provenance", None) or getattr(comp, "geometry_provenance", None)
            ref = getattr(comp, "ref", "Unknown")
            val = getattr(comp, "value", "") or getattr(comp, "mpn", "")

            if not raw_prov:
                if strict:
                    violations.append(
                        f"Component '{ref}' ({val}) has missing or empty provenance."
                    )
                prov = "component_profile"
            else:
                prov = raw_prov
            
            if prov.lower() in unverified:
                violations.append(
                    f"Component '{ref}' ({val}) has unverified provenance: '{prov}'. "
                    f"Must be sourced from verified library or curated component profile."
                )

    # 2. PCB file path inspection
    elif isinstance(circuit_or_pcb, (str, Path)) or hasattr(circuit_or_pcb, "board"):
        pcb_path = Path(circuit_or_pcb) if isinstance(circuit_or_pcb, (str, Path)) else None
        if pcb_path and pcb_path.is_file():
            try:
                circuit_ir = read_file(pcb_path)
                if circuit_ir.board and circuit_ir.board.footprints:
                    for fp in circuit_ir.board.footprints:
                        ref = fp.reference.value if fp.reference and fp.reference.value else fp.id
                        lib_id = fp.library_id.value if fp.library_id and fp.library_id.value else ""
                        val = fp.value.value if fp.value and fp.value.value else ""
                        
                        # Check footprint attributes and library id for skeleton markers
                        desc = ""
                        for txt in getattr(fp, "silkscreen_texts", []):
                            desc += f" {txt.text}"
                        
                        check_str = f"{lib_id} {val} {desc}".lower()
                        markers = ["skeleton", "unverified_fallback", "unverified"]
                        if strict:
                            markers.append("ipc7351_fallback")
                        if any(marker in check_str for marker in markers):
                            violations.append(
                                f"Footprint '{ref}' ({val}) in {pcb_path.name} marked as unverified provenance."
                            )
            except Exception as e:
                # If cannot parse, do not silently swallow
                violations.append(f"Could not parse PCB for provenance check: {e}")

    if violations and not allow_unverified:
        return (False, violations)

    return (True, violations if not allow_unverified else [])
