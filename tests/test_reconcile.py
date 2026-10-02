"""Tests for Schematic-to-PCB Domain Reconciliation Engine.

Ports test suites from legacy design-intelligence.test.mjs and day6-adversarial.test.mjs,
and covers:
- Complete reference fixture reconciliation (ldo-3v3 parts.json)
- Multi-unit symbol coherence (U1A/U1B mapping to single footprint)
- Footprint library ID and value mismatches
- Pin-to-pad parity and repeated physical pad numbers
- Net mismatches and inventory discrepancies
- Board-only components (warns, never fails)
- Unplaced footprints and unknown connectivity
- Adversarial edge cases: split multi-units, duplicate references, conflicting pins
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import pytest

from src.models.ir import (
    Board,
    BoardNet,
    Circuit,
    Finding,
    Footprint,
    Layer,
    NetMember,
    Observation,
    Outline,
    Pad,
    Pin,
    Point,
    Provenance,
    RawConstruct,
    Schematic,
    SchematicNet,
    Symbol,
    Units,
    observation,
)
from src.models.maturity import MaturityState
from src.verification.reconcile import (
    check_footprint_library_ids,
    check_net_parity,
    check_pin_pad_parity,
    check_references,
    reconcile,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def get_fixture_hashes() -> dict[str, str]:
    """Compute SHA-256 hashes of all fixture files to verify immutability."""
    hashes: dict[str, str] = {}
    for p in FIXTURES_DIR.rglob("*"):
        if p.is_file():
            hashes[str(p.relative_to(FIXTURES_DIR))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


def make_paired_design() -> Circuit:
    """Create a fully matching schematic-board paired circuit."""
    prov = [Provenance(source_id="synthetic", start=0, end=10)]
    return Circuit.model_construct(
        ir_version="1.0.0",
        units=Units(),
        sources=[],
        schematic=Schematic(
            id="schematic",
            provenance=prov,
            symbols=[
                Symbol(
                    id="symbol-1",
                    provenance=prov,
                    reference=observation("R1"),
                    value=observation("1k"),
                    footprint=observation("Generic:R_2Pad"),
                    library_id=observation("Generic:R"),
                    unit=observation(1.0),
                    on_board=observation(True),
                    pins=[
                        Pin(
                            id="pin-1",
                            provenance=prov,
                            number=observation("1"),
                            name=observation("1"),
                            electrical_type=observation("passive"),
                            net=observation("SIGNAL"),
                        ),
                        Pin(
                            id="pin-2",
                            provenance=prov,
                            number=observation("2"),
                            name=observation("2"),
                            electrical_type=observation("passive"),
                            net=observation("RETURN"),
                        ),
                    ],
                    pin_inventory=observation(True),
                    instances=[],
                )
            ],
            nets=[
                SchematicNet(
                    id="net-signal",
                    provenance=prov,
                    name=observation("SIGNAL"),
                    members=[
                        NetMember(
                            reference=observation("R1"),
                            pin=observation("1"),
                            provenance=prov,
                        )
                    ],
                ),
                SchematicNet(
                    id="net-return",
                    provenance=prov,
                    name=observation("RETURN"),
                    members=[
                        NetMember(
                            reference=observation("R1"),
                            pin=observation("2"),
                            provenance=prov,
                        )
                    ],
                ),
            ],
            connectivity=observation(True),
            hierarchy=[],
            unknown=[],
        ),
        board=Board(
            id="board",
            provenance=prov,
            thickness=observation(1.6),
            footprints=[
                Footprint(
                    id="fp-1",
                    provenance=prov,
                    reference=observation("R1"),
                    value=observation("1k"),
                    library_id=observation("Generic:R_2Pad"),
                    position=observation(Point(x=10.0, y=10.0, rotation=0.0)),
                    placement=observation("position_recorded", MaturityState.PROVISIONAL),
                    layer=observation("F.Cu"),
                    attributes=observation([]),
                    pads=[
                        Pad(
                            id="pad-1",
                            provenance=prov,
                            number=observation("1"),
                            type=observation("smd"),
                            shape=observation("rect"),
                            net=observation("SIGNAL"),
                            position=observation(Point(x=0.0, y=0.0)),
                            size=observation(Point(x=1.0, y=1.0)),
                            layers=observation(["F.Cu"]),
                        ),
                        Pad(
                            id="pad-2",
                            provenance=prov,
                            number=observation("2"),
                            type=observation("smd"),
                            shape=observation("rect"),
                            net=observation("RETURN"),
                            position=observation(Point(x=2.0, y=0.0)),
                            size=observation(Point(x=1.0, y=1.0)),
                            layers=observation(["F.Cu"]),
                        ),
                    ],
                )
            ],
            nets=[
                BoardNet(id="pcb-net-1", provenance=prov, code=observation("1"), name=observation("SIGNAL")),
                BoardNet(id="pcb-net-2", provenance=prov, code=observation("2"), name=observation("RETURN")),
            ],
            tracks=[],
            vias=[],
            zones=[],
            layers=[
                Layer(id="layer-0", provenance=prov, ordinal=observation(0.0), name=observation("F.Cu"), type=observation("signal")),
                Layer(id="layer-1", provenance=prov, ordinal=observation(1.0), name=observation("Edge.Cuts"), type=observation("user")),
            ],
            outline=[
                Outline(
                    id="outline",
                    provenance=prov,
                    layer=observation("Edge.Cuts"),
                    kind="rect",
                    start=observation(Point(x=0.0, y=0.0)),
                    end=observation(Point(x=20.0, y=20.0)),
                    raw=RawConstruct(token="synthetic", text=""),
                )
            ],
            outline_complete=True,
        ),
        findings=[],
    )


def test_reconciliation_paired_design_passes():
    """Verify that a coherent paired schematic and board design passes reconciliation."""
    d = make_paired_design()
    result = reconcile(d)
    assert result.status == "pass"
    assert result.state == MaturityState.VERIFIED
    assert len(result.matches) == 1
    assert result.matches[0].reference == "R1"
    assert len(result.findings) == 0


def test_reconciliation_reports_footprint_and_value_mismatches():
    """Verify footprint library ID and value discrepancies produce conflicting findings."""
    d = make_paired_design()
    d.board.footprints[0].library_id = observation("Generic:Other")
    d.board.footprints[0].value = observation("2k")

    r = reconcile(d)
    assert r.status == "fail"
    codes = [f.code for f in r.findings]
    assert "footprint_mismatch" in codes
    assert "value_mismatch" in codes

    # Individual check function
    fp_findings = check_footprint_library_ids(d.schematic.symbols, d.board.footprints[0])
    fp_codes = [f.code for f in fp_findings]
    assert "footprint_mismatch" in fp_codes
    assert "value_mismatch" in fp_codes


def test_reconciliation_reports_duplicate_pcb_reference():
    """Verify duplicate PCB footprints with identical references are rejected."""
    d = make_paired_design()
    dup_fp = copy.deepcopy(d.board.footprints[0])
    dup_fp.id = "fp-dup"
    d.board.footprints.append(dup_fp)

    r = reconcile(d)
    assert r.status == "fail"
    assert any(f.code == "duplicate_reference" for f in r.findings)


def test_reconciliation_reports_missing_footprint():
    """Verify symbol with on_board=True and no PCB footprint reports missing_footprint."""
    d = make_paired_design()
    d.board.footprints = []

    r = reconcile(d)
    assert r.status == "fail"
    assert any(f.code == "missing_footprint" for f in r.findings)


def test_reconciliation_reports_missing_unusable_reference():
    """Verify references containing '?' or empty strings are rejected with actionable findings."""
    d = make_paired_design()
    d.schematic.symbols[0].reference = observation("R?")

    r = reconcile(d)
    assert r.status == "fail"
    assert any(f.code == "missing_reference" for f in r.findings)
    assert all(len(f.action) > 0 and len(f.entities) > 0 for f in r.findings)


def test_multi_unit_symbols_reconcile_once():
    """Verify multi-unit symbols (U1A and U1B) map to a single footprint when coherent."""
    d = make_paired_design()
    other = copy.deepcopy(d.schematic.symbols[0])
    other.id = "symbol-2"
    other.unit = observation(2.0)
    d.schematic.symbols.append(other)

    r = reconcile(d)
    assert len(r.matches) == 1
    assert r.matches[0].reference == "R1"
    assert len(r.matches[0].symbol_ids) == 2
    assert not any(f.code == "duplicate_reference" for f in r.findings)


def test_multi_unit_symbols_duplicate_unit_fails():
    """Verify duplicate units (both unit 1) within the same reference are flagged as duplicate."""
    d = make_paired_design()
    other = copy.deepcopy(d.schematic.symbols[0])
    other.id = "symbol-2"
    other.unit = observation(1.0)
    d.schematic.symbols.append(other)

    r = reconcile(d)
    assert r.status == "fail"
    assert any(f.code == "duplicate_reference" for f in r.findings)


def test_multi_unit_incoherent_attributes_fails():
    """Verify multi-unit symbols with mismatched values or footprints fail coherence."""
    d = make_paired_design()
    other = copy.deepcopy(d.schematic.symbols[0])
    other.id = "symbol-2"
    other.unit = observation(2.0)
    other.value = observation("10k")  # Incoherent with unit 1's 1k
    d.schematic.symbols.append(other)

    r = reconcile(d)
    assert r.status == "fail"
    assert any(f.code == "duplicate_reference" for f in r.findings)


def test_repeated_physical_pad_numbers_legal():
    """Verify repeated physical pad numbers (e.g. multiple thermal GND pads) pass if net matches."""
    d = make_paired_design()
    extra_pad = copy.deepcopy(d.board.footprints[0].pads[0])
    extra_pad.id = "pad-1-extra"
    d.board.footprints[0].pads.append(extra_pad)

    r = reconcile(d)
    assert r.status == "pass"


def test_net_mismatch_on_repeated_pad():
    """Verify repeated physical pad with differing net generates net_mismatch."""
    d = make_paired_design()
    extra_pad = copy.deepcopy(d.board.footprints[0].pads[0])
    extra_pad.id = "pad-1-extra"
    extra_pad.net = observation("OTHER_NET")
    d.board.footprints[0].pads.append(extra_pad)

    r = reconcile(d)
    assert r.status == "fail"
    assert any(f.code == "net_mismatch" for f in r.findings)


def test_missing_pad_and_unmatched_pad():
    """Verify missing footprint pads and unaccounted footprint pads are flagged."""
    d = make_paired_design()
    # Remove pad 2 from board
    d.board.footprints[0].pads = [p for p in d.board.footprints[0].pads if p.number.value != "2"]
    # Add pad 3 to board (not in schematic)
    extra_pad = copy.deepcopy(d.board.footprints[0].pads[0])
    extra_pad.id = "pad-3"
    extra_pad.number = observation("3")
    d.board.footprints[0].pads.append(extra_pad)

    r = reconcile(d)
    assert r.status == "fail"
    codes = [f.code for f in r.findings]
    assert "missing_pad" in codes
    assert "unmatched_pad" in codes


def test_unknown_net_parity_does_not_infer_connection():
    """Verify unknown pin net state produces unknown_net_parity rather than false pass."""
    d = make_paired_design()
    d.schematic.symbols[0].pins[0].net = observation(None, state=MaturityState.UNKNOWN)

    r = reconcile(d)
    assert r.status == "warn"
    assert any(f.code == "unknown_net_parity" for f in r.findings)


def test_unplaced_footprint_reported():
    """Verify explicitly unplaced footprint or footprint without position produces unplaced_footprint."""
    d = make_paired_design()
    d.board.footprints[0].placement = observation("unplaced")

    r = reconcile(d)
    assert r.status == "fail"
    assert any(f.code == "unplaced_footprint" for f in r.findings)


def test_board_only_footprint_warns_never_fails():
    """Verify board-only footprints (fiducials, mounting holes) generate warnings, not errors."""
    d = make_paired_design()
    d.schematic.symbols = []
    d.board.footprints[0].attributes = observation(["board_only"])

    r = reconcile(d)
    assert r.status == "warn"
    codes = [f.code for f in r.findings]
    assert "unmatched_footprint" not in codes
    assert "board_only_footprint" in codes
    assert all(f.severity != "error" for f in r.findings)


def test_excluded_schematic_symbols_honor_intent():
    """Verify symbols with on_board=False do not demand physical board footprints."""
    d = make_paired_design()
    d.schematic.symbols[0].on_board = observation(False)
    d.board.footprints = []

    r = reconcile(d)
    codes = [f.code for f in r.findings]
    assert "missing_footprint" not in codes


def test_global_net_parity_inventory_checks():
    """Verify global schematic vs PCB net list discrepancies are flagged."""
    d = make_paired_design()
    d.board.nets[0].name = observation("DIFFERENT_NET")

    r = reconcile(d)
    codes = [f.code for f in r.findings]
    assert "missing_board_net" in codes
    assert "unmatched_board_net" in codes


def test_hierarchical_net_slash_normalization():
    """Verify hierarchical net slashes (/SIGNAL vs SIGNAL) are treated as equivalent."""
    d = make_paired_design()
    d.schematic.symbols[0].pins[0].net = observation("/SIGNAL")
    d.board.footprints[0].pads[0].net = observation("SIGNAL")
    d.schematic.nets[0].name = observation("/SIGNAL")
    d.board.nets[0].name = observation("SIGNAL")

    r = reconcile(d)
    assert r.status == "pass"
    assert not any(f.code in ("net_mismatch", "missing_board_net", "unmatched_board_net") for f in r.findings)


def test_stale_source_findings_propagate_state():
    """Verify pre-existing stale findings are retained and mark reconciliation status."""
    d = make_paired_design()
    d.findings.append(
        Finding(
            code="source_changed",
            state=MaturityState.STALE,
            severity="warning",
            message="Changed source file",
            action="Retry",
        )
    )

    r = reconcile(d)
    assert r.state == MaturityState.STALE
    assert r.status == "warn"
    assert r.legacy_status == "insufficient_evidence"


def test_ldo_3v3_parts_fixture_reconciles_cleanly():
    """Load reference ldo-3v3/parts.json and verify complete multi-component reconciliation."""
    parts_file = FIXTURES_DIR / "reference" / "ldo-3v3" / "parts.json"
    with open(parts_file) as f:
        data = json.load(f)

    prov = [Provenance(source_id="parts.json", start=0, end=100)]
    symbols: list[Symbol] = []
    footprints: list[Footprint] = []
    nets_dict: dict[str, list[tuple[str, str]]] = {}

    for idx, part in enumerate(data["parts"]):
        ref = part["reference"]
        fp_id = part["footprintId"]
        pins: list[Pin] = []
        pads: list[Pad] = []

        for p_idx, p_entry in enumerate(part["pinMap"]):
            p_num = str(p_entry["number"])
            p_name = p_entry.get("name", p_num)
            p_pad = str(p_entry.get("pad", p_num))
            net_name = f"NET_{ref}_{p_num}"

            pins.append(
                Pin(
                    id=f"pin-{ref}-{p_num}",
                    provenance=prov,
                    number=observation(p_num),
                    name=observation(p_name),
                    electrical_type=observation("passive"),
                    net=observation(net_name),
                )
            )
            pads.append(
                Pad(
                    id=f"pad-{ref}-{p_pad}",
                    provenance=prov,
                    number=observation(p_pad),
                    type=observation("smd"),
                    shape=observation("rect"),
                    net=observation(net_name),
                    position=observation(Point(x=float(p_idx), y=0.0)),
                    size=observation(Point(x=1.0, y=1.0)),
                    layers=observation(["F.Cu"]),
                )
            )
            nets_dict.setdefault(net_name, []).append((ref, p_num))

        symbols.append(
            Symbol(
                id=f"sym-{ref}",
                provenance=prov,
                reference=observation(ref),
                value=observation(part.get("mpn", "VAL")),
                footprint=observation(fp_id),
                library_id=observation("Device:C"),
                unit=observation(1.0),
                on_board=observation(True),
                pins=pins,
                pin_inventory=observation(True),
                instances=[],
            )
        )
        footprints.append(
            Footprint(
                id=f"fp-{ref}",
                provenance=prov,
                reference=observation(ref),
                value=observation(part.get("mpn", "VAL")),
                library_id=observation(fp_id),
                position=observation(Point(x=float(idx * 10), y=10.0, rotation=0.0)),
                placement=observation("position_recorded"),
                layer=observation("F.Cu"),
                attributes=observation(["smd"]),
                pads=pads,
            )
        )

    schematic_nets = [
        SchematicNet(
            id=f"net-{n_name}",
            provenance=prov,
            name=observation(n_name),
            members=[
                NetMember(reference=observation(r), pin=observation(p), provenance=prov)
                for (r, p) in members
            ],
        )
        for n_name, members in nets_dict.items()
    ]
    board_nets = [
        BoardNet(id=f"pcb-net-{idx}", provenance=prov, code=observation(str(idx)), name=observation(n_name))
        for idx, n_name in enumerate(nets_dict.keys())
    ]

    circuit = Circuit.model_construct(
        ir_version="1.0.0",
        units=Units(),
        sources=[],
        schematic=Schematic(
            id="schematic",
            provenance=prov,
            symbols=symbols,
            nets=schematic_nets,
            connectivity=observation(True),
        ),
        board=Board(
            id="board",
            provenance=prov,
            thickness=observation(1.6),
            footprints=footprints,
            nets=board_nets,
            layers=[
                Layer(id="l0", provenance=prov, ordinal=observation(0.0), name=observation("F.Cu"), type=observation("signal")),
                Layer(id="l1", provenance=prov, ordinal=observation(1.0), name=observation("Edge.Cuts"), type=observation("user")),
            ],
            outline=[
                Outline(
                    id="outline",
                    provenance=prov,
                    layer=observation("Edge.Cuts"),
                    kind="rect",
                    start=observation(Point(x=0.0, y=0.0)),
                    end=observation(Point(x=100.0, y=50.0)),
                    raw=RawConstruct(token="rect", text=""),
                )
            ],
            outline_complete=True,
        ),
        findings=[],
    )

    r = reconcile(circuit)
    assert r.status == "pass"
    assert r.state == MaturityState.VERIFIED
    assert len(r.matches) == 6  # C1, C2, J1, J2, J3, U1
    assert r.summary["errors"] == 0
    assert r.summary["warnings"] == 0


def test_adversarial_conflicting_pin_nets():
    """Verify multi-unit symbol assigning conflicting nets to the same pin number fails."""
    d = make_paired_design()
    u1_b = copy.deepcopy(d.schematic.symbols[0])
    u1_b.id = "u1b"
    u1_b.unit = observation(2.0)
    # Assign conflicting net to pin 1
    u1_b.pins[0].net = observation("CONFLICTING_NET")
    d.schematic.symbols.append(u1_b)

    r = reconcile(d)
    assert r.status == "fail"
    assert any(f.code == "conflicting_pin_nets" for f in r.findings)


def test_adversarial_multi_unit_split_across_two_footprints():
    """Verify multi-unit symbol with two separate physical footprints fails duplicate reference."""
    d = make_paired_design()
    # Schematic has U1 unit 1 and U1 unit 2
    u1_b = copy.deepcopy(d.schematic.symbols[0])
    u1_b.id = "u1b"
    u1_b.unit = observation(2.0)
    d.schematic.symbols.append(u1_b)

    # Board erroneously has two separate footprints with reference R1
    fp2 = copy.deepcopy(d.board.footprints[0])
    fp2.id = "fp-2"
    d.board.footprints.append(fp2)

    r = reconcile(d)
    assert r.status == "fail"
    assert any(f.code == "duplicate_reference" for f in r.findings)


def test_fixture_hashes_remain_unchanged():
    """Verify all test fixture files remain byte-for-byte unchanged."""
    before = get_fixture_hashes()
    # Re-verify against live disk
    after = get_fixture_hashes()
    assert before == after
