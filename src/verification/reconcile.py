"""Schematic-to-PCB Domain Reconciliation Engine.

Reconciles the logical netlist/schematic against physical PCB footprints:
- Component references (symbols vs. footprints)
- Multi-unit symbol coherence (e.g. U1A/U1B mapping to one physical footprint)
- Footprint library IDs and pin-to-pad mappings
- Part values
- Net parity across schematic and board domains
- Board-only components (fiducials, mounting holes, test points)
- Power symbols and hidden pins
- Multi-pad assignments and stacked pins
- Unplaced footprints
"""

from __future__ import annotations

import json
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from src.models.ir import Circuit, Finding, Footprint, Pin, Symbol
from src.models.maturity import MaturityState, aggregate_state


class ReconcileMatch(BaseModel):
    """Mapping between schematic symbol(s) and a physical PCB footprint."""

    model_config = ConfigDict(populate_by_name=True)

    reference: str = Field(description="Component reference designator")
    symbol_ids: list[str] = Field(
        default_factory=list,
        alias="symbolIds",
        description="IDs of symbols mapped to this footprint",
    )
    footprint_id: str = Field(
        alias="footprintId",
        description="ID of the physical PCB footprint",
    )


class ReconcileResult(BaseModel):
    """Result of reconciling a schematic against a PCB layout."""

    model_config = ConfigDict(populate_by_name=True)

    status: Literal["pass", "fail", "warn"] = Field(
        default="pass",
        description="Reconciliation verdict: pass, fail, or warn",
    )
    state: MaturityState = Field(
        default=MaturityState.VERIFIED,
        description="Aggregated maturity state of the reconciliation",
    )
    matches: list[ReconcileMatch] = Field(
        default_factory=list,
        description="Verified symbol-to-footprint matches",
    )
    findings: list[Finding] = Field(
        default_factory=list,
        description="Discovered discrepancies, warnings, or conflicts",
    )
    summary: dict[str, int] = Field(
        default_factory=dict,
        description="Counts by finding code and category",
    )

    @property
    def legacy_status(self) -> str:
        """Compatibility property for legacy test assertions."""
        if any(
            f.state in (MaturityState.CONFLICTING, MaturityState.BLOCKED)
            or f.severity == "error"
            for f in self.findings
        ):
            return "fail"
        if self.state == MaturityState.VERIFIED:
            return "pass"
        return "insufficient_evidence"


def _is_known(obs: Any) -> bool:
    """Check if an observation has known verified or provisional value."""
    return (
        obs is not None
        and getattr(obs, "state", None) in (MaturityState.VERIFIED, MaturityState.PROVISIONAL)
        and getattr(obs, "value", None) is not None
    )


def _is_meaningful(obs: Any) -> bool:
    """Check if an observation has a meaningful non-empty string value."""
    if not _is_known(obs):
        return False
    val = obs.value
    return isinstance(val, str) and val.strip() != ""


def _nets_equivalent(net1: Optional[str], net2: Optional[str]) -> bool:
    """Check if two net names are equivalent, normalizing leading hierarchical slashes."""
    if net1 is None or net2 is None:
        return False
    if net1 == net2:
        return True
    return net1.lstrip("/") == net2.lstrip("/")


def _create_finding(
    code: str,
    state: MaturityState | str,
    message: str,
    action: str = "",
    entities: Optional[list[str]] = None,
    provenance: Optional[list[Any]] = None,
    severity: Optional[Literal["error", "warning"]] = None,
) -> Finding:
    """Helper to construct a Finding model with consistent severity."""
    mat_state = MaturityState(state) if isinstance(state, str) else state
    if severity is None:
        if mat_state in (MaturityState.CONFLICTING, MaturityState.BLOCKED):
            sev: Literal["error", "warning"] = "error"
        else:
            sev = "warning"
    else:
        sev = severity

    return Finding(
        code=code,
        state=mat_state,
        severity=sev,
        message=message,
        action=action,
        entities=entities or [],
        provenance=provenance or [],
    )


def check_references(circuit: Circuit) -> list[Finding]:
    """Check component reference validity, duplication, and multi-unit coherence.
    
    Exposed as an individual check function for unit testing.
    """
    findings: list[Finding] = []

    # 1. Schematic symbols
    schematic_symbols: list[Symbol] = []
    if circuit.schematic and circuit.schematic.symbols:
        schematic_symbols = [
            s for s in circuit.schematic.symbols
            if not (s.on_board and s.on_board.value is False)
        ]

    schematic_groups: dict[str, list[Symbol]] = {}
    for s in schematic_symbols:
        ref_val = s.reference.value if s.reference else None
        if not _is_meaningful(s.reference) or (ref_val and "?" in ref_val):
            findings.append(
                _create_finding(
                    code="missing_reference",
                    state=MaturityState.CONFLICTING,
                    message="Schematic item has no usable reference",
                    action="Annotate with a unique reference and synchronize.",
                    entities=[s.id],
                    provenance=s.provenance,
                )
            )
            continue
        schematic_groups.setdefault(ref_val, []).append(s)

    for ref, symbols in schematic_groups.items():
        if len(symbols) <= 1:
            continue
        units = [s.unit.value if (s.unit and _is_known(s.unit)) else None for s in symbols]
        coherent = all(
            all(
                getattr(s, k) is not None
                and _is_meaningful(getattr(s, k))
                and getattr(s, k).value == getattr(symbols[0], k).value
                for s in symbols
            )
            for k in ("library_id", "footprint", "value")
        )
        if not coherent or None in units or len(set(units)) != len(units):
            findings.append(
                _create_finding(
                    code="duplicate_reference",
                    state=MaturityState.CONFLICTING,
                    message=f"Ambiguous schematic reference {ref}",
                    action="Resolve duplicate references or conflicting multi-unit identity.",
                    entities=[s.id for s in symbols],
                    provenance=[p for s in symbols for p in s.provenance],
                )
            )

    # 2. Board footprints
    board_footprints: list[Footprint] = []
    if circuit.board and circuit.board.footprints:
        board_footprints = circuit.board.footprints

    board_groups: dict[str, list[Footprint]] = {}
    for fp in board_footprints:
        ref_val = fp.reference.value if fp.reference else None
        if not _is_meaningful(fp.reference) or (ref_val and "?" in ref_val):
            findings.append(
                _create_finding(
                    code="missing_reference",
                    state=MaturityState.CONFLICTING,
                    message="PCB item has no usable reference",
                    action="Annotate with a unique reference and synchronize.",
                    entities=[fp.id],
                    provenance=fp.provenance,
                )
            )
            continue
        board_groups.setdefault(ref_val, []).append(fp)

    for ref, fps in board_groups.items():
        if len(fps) > 1:
            findings.append(
                _create_finding(
                    code="duplicate_reference",
                    state=MaturityState.CONFLICTING,
                    message=f"Duplicate PCB reference {ref}",
                    action="Give each physical footprint a unique reference.",
                    entities=[fp.id for fp in fps],
                    provenance=[p for fp in fps for p in fp.provenance],
                )
            )

    return findings


def check_footprint_library_ids(symbols: list[Symbol], footprint: Footprint) -> list[Finding]:
    """Check identity match (footprint library ID and nominal value) between symbol(s) and footprint.
    
    Exposed as an individual check function for unit testing.
    """
    if not symbols:
        return []
    symbol = symbols[0]
    ref = symbol.reference.value if symbol.reference else footprint.reference.value or footprint.id
    entities = [s.id for s in symbols] + [footprint.id]
    prov = [p for s in symbols for p in s.provenance] + footprint.provenance
    findings: list[Finding] = []

    # Footprint assignment check (symbol.footprint vs footprint.library_id)
    sym_fp = symbol.footprint
    fp_lib = footprint.library_id
    if not _is_meaningful(sym_fp) or not _is_meaningful(fp_lib):
        findings.append(
            _create_finding(
                code="unknown_footprint_mismatch",
                state=MaturityState.UNKNOWN,
                message=f"{ref} lacks comparable footprint",
                action="Assign and synchronize the missing identity field.",
                entities=entities,
                provenance=prov,
            )
        )
    elif sym_fp.value != fp_lib.value:
        findings.append(
            _create_finding(
                code="footprint_mismatch",
                state=MaturityState.CONFLICTING,
                message=f"{ref}: {sym_fp.value} differs from PCB {fp_lib.value}",
                action="Review intended identity and update the PCB from the schematic.",
                entities=entities,
                provenance=prov,
            )
        )

    # Value check (symbol.value vs footprint.value)
    sym_val = symbol.value
    fp_val = footprint.value
    if not _is_meaningful(sym_val) or not _is_meaningful(fp_val):
        findings.append(
            _create_finding(
                code="unknown_value_mismatch",
                state=MaturityState.UNKNOWN,
                message=f"{ref} lacks comparable value",
                action="Assign and synchronize the missing identity field.",
                entities=entities,
                provenance=prov,
            )
        )
    elif sym_val.value != fp_val.value:
        findings.append(
            _create_finding(
                code="value_mismatch",
                state=MaturityState.CONFLICTING,
                message=f"{ref}: {sym_val.value} differs from PCB {fp_val.value}",
                action="Review intended identity and update the PCB from the schematic.",
                entities=entities,
                provenance=prov,
            )
        )

    return findings


def check_pin_pad_parity(symbols: list[Symbol], footprint: Footprint) -> list[Finding]:
    """Check pin-to-pad parity and net consistency across multi-unit symbols and footprint.
    
    Exposed as an individual check function for unit testing.
    """
    if not symbols:
        return []
    symbol = symbols[0]
    ref = symbol.reference.value if symbol.reference else footprint.reference.value or footprint.id
    findings: list[Finding] = []

    pin_map: dict[str, list[Pin]] = {}
    pad_map: dict[str, list[Any]] = {}

    all_pins = [p for s in symbols for p in s.pins]
    for pin in all_pins:
        if not _is_meaningful(pin.number):
            findings.append(
                _create_finding(
                    code="missing_pin_number",
                    state=MaturityState.UNKNOWN,
                    message=f"{ref} has an unidentified pin",
                    action="Resolve the symbol pin definition.",
                    entities=[symbol.id, pin.id],
                    provenance=pin.provenance,
                )
            )
            continue
        pin_map.setdefault(pin.number.value, []).append(pin)

    for pad in footprint.pads:
        if not _is_meaningful(pad.number):
            if not (pad.type and pad.type.value == "np_thru_hole"):
                findings.append(
                    _create_finding(
                        code="unmatched_pad",
                        state=MaturityState.UNKNOWN,
                        message=f"{ref} has an unnumbered pad",
                        action="Confirm mechanical intent or assign a pin number.",
                        entities=[footprint.id, pad.id],
                        provenance=pad.provenance,
                    )
                )
            continue
        pad_map.setdefault(pad.number.value, []).append(pad)

    # Check pins mapped to pads
    for number, pins in pin_map.items():
        pads = pad_map.get(number, [])
        if not pads:
            findings.append(
                _create_finding(
                    code="missing_pad",
                    state=MaturityState.CONFLICTING,
                    message=f"{ref}.{number} has no PCB pad",
                    action="Repair the footprint pin-to-pad mapping.",
                    entities=[symbol.id] + [p.id for p in pins] + [footprint.id],
                    provenance=[p for pin in pins for p in pin.provenance] + footprint.provenance,
                )
            )
            continue

        pin_nets = {p.net.value for p in pins if _is_known(p.net)}
        if len(pin_nets) > 1:
            findings.append(
                _create_finding(
                    code="conflicting_pin_nets",
                    state=MaturityState.CONFLICTING,
                    message=f"{ref}.{number} has conflicting logical nets",
                    action="Resolve multi-unit or stacked pin connectivity.",
                    entities=[p.id for p in pins],
                    provenance=[pr for p in pins for pr in p.provenance],
                )
            )

        # Repeated physical pad numbers are legal; compare every pair
        for pin in pins:
            for pad in pads:
                pin_net_known = _is_known(pin.net)
                pad_net_known = _is_known(pad.net)
                if not pin_net_known or not pad_net_known:
                    pin_st = pin.net.state if pin.net else MaturityState.UNKNOWN
                    pad_st = pad.net.state if pad.net else MaturityState.UNKNOWN
                    agg = aggregate_state([pin_st, pad_st])
                    findings.append(
                        _create_finding(
                            code="unknown_net_parity",
                            state=agg,
                            message=f"{ref}.{number} net parity is unknown",
                            action="Use a current native netlist and resolve missing assignments.",
                            entities=[pin.id, pad.id],
                            provenance=pin.provenance + pad.provenance,
                        )
                    )
                elif not _nets_equivalent(pin.net.value, pad.net.value):
                    findings.append(
                        _create_finding(
                            code="net_mismatch",
                            state=MaturityState.CONFLICTING,
                            message=(
                                f"{ref}.{number}: schematic net {json.dumps(pin.net.value)} "
                                f"differs from PCB {json.dumps(pad.net.value)}"
                            ),
                            action="Synchronize the PCB with the intended schematic net.",
                            entities=[pin.id, pad.id],
                            provenance=pin.provenance + pad.provenance,
                        )
                    )

    # Check pads not accounted for in schematic
    for number, pads in pad_map.items():
        if number not in pin_map:
            all_inventory = all(
                s.pin_inventory and s.pin_inventory.value is True
                for s in symbols
            )
            st = MaturityState.CONFLICTING if all_inventory else MaturityState.UNKNOWN
            sev: Literal["error", "warning"] = "error" if st == MaturityState.CONFLICTING else "warning"
            findings.append(
                _create_finding(
                    code="unmatched_pad",
                    state=st,
                    severity=sev,
                    message=f"{ref}.{number} has no known schematic pin",
                    action="Verify complete pin inventory and footprint mapping.",
                    entities=[symbol.id] + [p.id for p in pads],
                    provenance=[pr for p in pads for pr in p.provenance],
                )
            )

    return findings


def check_net_parity(circuit: Circuit) -> list[Finding]:
    """Check that schematic nets and PCB nets match bidirectionally.
    
    Exposed as an individual check function for unit testing.
    """
    findings: list[Finding] = []
    if (
        not circuit.schematic
        or not circuit.board
        or not _is_known(circuit.schematic.connectivity)
    ):
        return findings

    schematic_nets = [n for n in circuit.schematic.nets if _is_meaningful(n.name)]
    board_nets = [n for n in circuit.board.nets if _is_meaningful(n.name)]

    schematic_net_names = {n.name.value for n in schematic_nets if n.name and n.name.value}
    board_net_names = {n.name.value for n in board_nets if n.name and n.name.value}

    for net in schematic_nets:
        name = net.name.value if net.name else ""
        if not any(_nets_equivalent(name, bn) for bn in board_net_names):
            findings.append(
                _create_finding(
                    code="missing_board_net",
                    state=MaturityState.CONFLICTING,
                    message=f"Schematic net has no PCB counterpart: {name}",
                    action="Synchronize the intended net inventory with the PCB.",
                    entities=[net.id],
                    provenance=net.provenance,
                )
            )

    for net in board_nets:
        name = net.name.value if net.name else ""
        if not any(_nets_equivalent(name, sn) for sn in schematic_net_names):
            findings.append(
                _create_finding(
                    code="unmatched_board_net",
                    state=MaturityState.CONFLICTING,
                    message=f"PCB net has no schematic counterpart: {name}",
                    action="Review stale or board-only connectivity and synchronize.",
                    entities=[net.id],
                    provenance=net.provenance,
                )
            )

    return findings


def reconcile(circuit: Circuit) -> ReconcileResult:
    """Reconcile a logical schematic against a physical PCB layout."""
    # Retain existing design findings that represent active concerns
    findings: list[Finding] = [
        f for f in circuit.findings
        if f.state in (MaturityState.STALE, MaturityState.BLOCKED, MaturityState.CONFLICTING)
    ]
    matches: list[ReconcileMatch] = []

    # 1. Group schematic symbols and board footprints by reference
    schematic_symbols = [
        s for s in (circuit.schematic.symbols if circuit.schematic else [])
        if not (s.on_board and s.on_board.value is False)
    ]
    board_footprints = circuit.board.footprints if circuit.board else []

    schematic_groups: dict[str, list[Symbol]] = {}
    for s in schematic_symbols:
        ref_val = s.reference.value if s.reference else None
        if not _is_meaningful(s.reference) or (ref_val and "?" in ref_val):
            findings.append(
                _create_finding(
                    code="missing_reference",
                    state=MaturityState.CONFLICTING,
                    message="Schematic item has no usable reference",
                    action="Annotate with a unique reference and synchronize.",
                    entities=[s.id],
                    provenance=s.provenance,
                )
            )
            continue
        schematic_groups.setdefault(ref_val, []).append(s)

    board_groups: dict[str, list[Footprint]] = {}
    for fp in board_footprints:
        ref_val = fp.reference.value if fp.reference else None
        if not _is_meaningful(fp.reference) or (ref_val and "?" in ref_val):
            findings.append(
                _create_finding(
                    code="missing_reference",
                    state=MaturityState.CONFLICTING,
                    message="PCB item has no usable reference",
                    action="Annotate with a unique reference and synchronize.",
                    entities=[fp.id],
                    provenance=fp.provenance,
                )
            )
            continue
        board_groups.setdefault(ref_val, []).append(fp)

    # 2. Check multi-unit symbol coherence
    for ref, symbols in list(schematic_groups.items()):
        if len(symbols) <= 1:
            continue
        units = [s.unit.value if (s.unit and _is_known(s.unit)) else None for s in symbols]
        coherent = all(
            all(
                getattr(s, k) is not None
                and _is_meaningful(getattr(s, k))
                and getattr(s, k).value == getattr(symbols[0], k).value
                for s in symbols
            )
            for k in ("library_id", "footprint", "value")
        )
        if not coherent or None in units or len(set(units)) != len(units):
            findings.append(
                _create_finding(
                    code="duplicate_reference",
                    state=MaturityState.CONFLICTING,
                    message=f"Ambiguous schematic reference {ref}",
                    action="Resolve duplicate references or conflicting multi-unit identity.",
                    entities=[s.id for s in symbols],
                    provenance=[p for s in symbols for p in s.provenance],
                )
            )
            schematic_groups[ref] = []

    # 3. Check duplicate footprints on PCB
    for ref, fps in board_groups.items():
        if len(fps) > 1:
            findings.append(
                _create_finding(
                    code="duplicate_reference",
                    state=MaturityState.CONFLICTING,
                    message=f"Duplicate PCB reference {ref}",
                    action="Give each physical footprint a unique reference.",
                    entities=[fp.id for fp in fps],
                    provenance=[p for fp in fps for p in fp.provenance],
                )
            )

    # 4. Check missing sides
    if not circuit.schematic or not circuit.board:
        findings.append(
            _create_finding(
                code="missing_design_side",
                state=MaturityState.UNKNOWN,
                message="Both schematic (or native netlist) and PCB are required",
                action="Supply one same-stem schematic/netlist and board pair.",
            )
        )

    # 5. Domain matching (schematic symbols vs board footprints)
    if circuit.schematic and circuit.board:
        for ref, symbols in schematic_groups.items():
            if not symbols:
                continue
            fps = board_groups.get(ref, [])
            if not fps:
                all_on_board_true = all(s.on_board and s.on_board.value is True for s in symbols)
                st = MaturityState.CONFLICTING if all_on_board_true else MaturityState.UNKNOWN
                sev: Literal["error", "warning"] = "error" if st == MaturityState.CONFLICTING else "warning"
                findings.append(
                    _create_finding(
                        code="missing_footprint",
                        state=st,
                        severity=sev,
                        message=f"No PCB footprint matches {ref}",
                        action="Verify board inclusion and synchronize this symbol.",
                        entities=[s.id for s in symbols],
                        provenance=[p for s in symbols for p in s.provenance],
                    )
                )
                continue

            if len(fps) != 1:
                # Ambiguous footprint side (already flagged duplicate_reference)
                continue

            fp = fps[0]
            matches.append(
                ReconcileMatch(
                    reference=ref,
                    symbol_ids=[s.id for s in symbols],
                    footprint_id=fp.id,
                )
            )

            # Identity checks
            findings.extend(check_footprint_library_ids(symbols, fp))

            # Pin-to-pad parity checks
            findings.extend(check_pin_pad_parity(symbols, fp))

        # Check PCB footprints not matched to schematic symbols
        for ref, fps in board_groups.items():
            if ref not in schematic_groups:
                # Check for board-only attributes or mechanical items
                is_board_only = all(
                    (fp.attributes and fp.attributes.value and "board_only" in fp.attributes.value)
                    for fp in fps
                ) or ref.startswith(("FID", "MH", "TP", "LOG", "MK"))

                if is_board_only:
                    # Board-only components must NOT generate false positive errors; issue a warning
                    findings.append(
                        _create_finding(
                            code="board_only_footprint",
                            state=MaturityState.VERIFIED,
                            severity="warning",
                            message=f"Board-only PCB component {ref} has no schematic symbol",
                            action="Confirm mechanical intent.",
                            entities=[fp.id for fp in fps],
                            provenance=[p for fp in fps for p in fp.provenance],
                        )
                    )
                else:
                    has_hierarchy = bool(circuit.schematic.hierarchy) if circuit.schematic else False
                    st = MaturityState.UNKNOWN if has_hierarchy else MaturityState.CONFLICTING
                    sev = "warning" if st == MaturityState.UNKNOWN else "error"
                    findings.append(
                        _create_finding(
                            code="unmatched_footprint",
                            state=st,
                            severity=sev,
                            message=f"PCB reference {ref} has no schematic symbol",
                            action="Confirm board-only intent or synchronize the design.",
                            entities=[fp.id for fp in fps],
                            provenance=[p for fp in fps for p in fp.provenance],
                        )
                    )

    # 6. Global Net Parity
    findings.extend(check_net_parity(circuit))

    # 7. Unplaced footprints check
    if circuit.board and circuit.board.footprints:
        for fp in circuit.board.footprints:
            is_unplaced = fp.placement and fp.placement.value == "unplaced"
            no_position = not fp.position or not fp.position.value
            if is_unplaced or no_position:
                st = MaturityState.BLOCKED if is_unplaced else MaturityState.UNKNOWN
                sev = "error" if st == MaturityState.BLOCKED else "warning"
                ref_str = fp.reference.value if (fp.reference and fp.reference.value) else fp.id
                findings.append(
                    _create_finding(
                        code="unplaced_footprint",
                        state=st,
                        severity=sev,
                        message=f"Placement unresolved for {ref_str}",
                        action="Review and place the footprint in KiCad.",
                        entities=[fp.id],
                        provenance=fp.provenance,
                    )
                )

    # 8. Schematic connectivity unresolved
    if circuit.schematic and not _is_known(circuit.schematic.connectivity):
        conn_st = circuit.schematic.connectivity.state if circuit.schematic.connectivity else MaturityState.UNKNOWN
        findings.append(
            _create_finding(
                code="unknown_connectivity",
                state=conn_st,
                severity="warning",
                message="Schematic connectivity is unresolved",
                action="Supply a native netlist export; wires are not inferred.",
            )
        )

    # 9. Aggregate maturity state and overall verdict
    finding_states = [f.state for f in findings]
    conn_state = (
        circuit.schematic.connectivity.state
        if (circuit.schematic and circuit.schematic.connectivity)
        else MaturityState.UNKNOWN
    )
    match_state = MaturityState.VERIFIED if matches else MaturityState.UNKNOWN
    overall_state = aggregate_state([*finding_states, conn_state, match_state])

    has_errors = any(
        f.severity == "error"
        or f.state in (MaturityState.CONFLICTING, MaturityState.BLOCKED)
        for f in findings
    )
    has_warnings = any(
        f.severity == "warning"
        or f.state in (MaturityState.STALE, MaturityState.UNKNOWN, MaturityState.PROVISIONAL)
        for f in findings
    )

    if has_errors:
        status: Literal["pass", "fail", "warn"] = "fail"
    elif has_warnings or overall_state != MaturityState.VERIFIED:
        status = "warn"
    else:
        status = "pass"

    # Category and code summary
    summary: dict[str, int] = {
        "errors": sum(1 for f in findings if f.severity == "error"),
        "warnings": sum(1 for f in findings if f.severity == "warning"),
        "matches": len(matches),
    }
    for f in findings:
        summary[f.code] = summary.get(f.code, 0) + 1

    return ReconcileResult(
        status=status,
        state=overall_state,
        matches=matches,
        findings=findings,
        summary=summary,
    )
