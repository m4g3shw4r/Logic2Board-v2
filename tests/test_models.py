"""Unit tests for Logic2Board-v2 models (IR, Evidence, Maturity)."""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import pytest

from src.models.evidence import (
    DatasheetCitation,
    EvidenceValidationResult,
    PartEvidence,
    PartEvidenceManifest,
    Requirements,
    ReviewerSignoff,
    SupplierClaim,
    check_evidence_freshness,
    validate_evidence,
)
from src.models.ir import (
    Board,
    Circuit,
    Component,
    DrcFinding,
    Finding,
    Footprint,
    Net,
    NetMember,
    Observation,
    Pad,
    Pin,
    Point,
    Provenance,
    Schematic,
    SchematicNet,
    Source,
    Symbol,
    Units,
    observation,
)
from src.models.maturity import (
    MaturityLevel,
    MaturityState,
    MaturityTransitionError,
    aggregate_state,
    can_transition,
    validate_transition,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "reference" / "ldo-3v3"
SCHEMA_PATH = Path(__file__).parent.parent / "src" / "models" / "ir-v1.schema.json"


def sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


FOOTPRINT_BYTES = '(footprint "test" (pad "1" smd rect) (pad "2" smd rect))'


def make_sample_circuit() -> Circuit:
    """Create a valid sample Circuit matching IR 1.0.0."""
    prov = [Provenance(source_id="src-1", start=0, end=100)]
    return Circuit(
        ir_version="1.0.0",
        units=Units(length="mm", angle="deg"),
        sources=[
            Source(
                id="src-1",
                sha256="a" * 64,
                format="kicad_sch",
                format_version="20260306",
                adapter={"id": "kicad-file-adapter"},
            )
        ],
        schematic=Schematic(
            id="schematic",
            provenance=prov,
            symbols=[
                Symbol(
                    id="sym-1",
                    provenance=prov,
                    reference=observation("R1"),
                    value=observation("1k"),
                    footprint=observation("Resistor_SMD:R_0805"),
                    library_id=observation("Device:R"),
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
                    library_id=observation("Resistor_SMD:R_0805"),
                    layer=observation("F.Cu"),
                    position=observation(Point(x=10.0, y=10.0, rotation=0.0)),
                    placement=observation("position_recorded"),
                    attributes=observation(["smd"]),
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
        ),
        findings=[],
    )


def make_evidence_fixture() -> dict:
    """Create a valid synthetic evidence input bundle."""
    pins = [
        {"number": "1", "name": "A", "pad": "1"},
        {"number": "2", "name": "B", "pad": "2"},
    ]
    return {
        "requirementsHash": sha256("100mA"),
        "parts": {
            "schemaVersion": 1,
            "requirementsHash": sha256("100mA"),
            "parts": [
                {
                    "reference": "C1",
                    "manufacturer": "Example manufacturer",
                    "mpn": "EXACT-123",
                    "package": {"code": "1206", "pinCount": 2},
                    "footprintId": "Capacitor_SMD:C_1206_3216Metric",
                    "footprintHash": sha256(FOOTPRINT_BYTES),
                    "pinMap": pins,
                    "sources": [
                        {
                            "id": "datasheet",
                            "url": "https://example.com/datasheet.pdf",
                            "retrievedAt": "2026-09-09",
                            "locator": "page 1, pins and package",
                            "claims": {"packageCode": "1206", "pinCount": 2},
                        }
                    ],
                    "sourceReview": {
                        "reviewer": "fixture reviewer",
                        "reviewedAt": "2026-09-09",
                        "sourceIds": ["datasheet"],
                        "state": "reviewed",
                        "scope": "pin and package mapping",
                    },
                    "assessments": [
                        {
                            "id": "applicability",
                            "state": "verified",
                            "statement": "Synthetic contract fixture only.",
                        }
                    ],
                }
            ],
        },
        "design": {
            "components": [
                {
                    "reference": "C1",
                    "manufacturer": "Example manufacturer",
                    "mpn": "EXACT-123",
                    "packageCode": "1206",
                    "footprintId": "Capacitor_SMD:C_1206_3216Metric",
                    "pins": pins,
                }
            ],
            "footprintSources": {
                "Capacitor_SMD:C_1206_3216Metric": FOOTPRINT_BYTES,
            },
        },
    }


# ==============================================================================
# 1. Reference Fixtures Validation Tests
# ==============================================================================


def test_requirements_json_validation():
    """Load and validate reference requirements.json against Requirements model."""
    req_file = FIXTURES_DIR / "requirements.json"
    with open(req_file) as f:
        data = json.load(f)

    req = Requirements.model_validate(data)
    assert req.name == "ldo-3v3-reference"
    assert req.schema_version == 1
    assert req.input_voltage.value == 5.0
    assert req.output_voltage.value == 3.3
    assert req.continuous_load.value == 100.0
    assert req.ambient.minimum == 0.0
    assert req.ambient.maximum == 50.0
    assert req.board.layers == 2
    assert req.board.nominal_thickness == 1.6
    assert req.board.material == "FR-4"
    assert len(req.assumptions) == 3


def test_parts_json_validation():
    """Load and validate reference parts.json against PartEvidenceManifest model."""
    parts_file = FIXTURES_DIR / "parts.json"
    with open(parts_file) as f:
        data = json.load(f)

    manifest = PartEvidenceManifest.model_validate(data)
    assert manifest.schema_version == 1
    assert len(manifest.requirements_hash) == 64
    assert len(manifest.parts) == 6

    refs = [p.reference for p in manifest.parts]
    assert sorted(refs) == ["C1", "C2", "J1", "J2", "J3", "U1"]

    u1 = next(p for p in manifest.parts if p.reference == "U1")
    assert u1.manufacturer == "Texas Instruments"
    assert u1.mpn == "TLV75533PDBVR"
    assert u1.package.code == "SOT-23-5"
    assert u1.package.pin_count == 5
    assert len(u1.pin_map) == 5
    assert u1.source_review.state == "reviewed"
    assert u1.source_review.reviewer == "Logic2Board research review"


# ==============================================================================
# 2. Circuit & IR Schema Compatibility Tests
# ==============================================================================


def test_circuit_schema_compatibility():
    """Verify Circuit instance and schema are compatible with ir-v1.schema.json."""
    circuit = make_sample_circuit()
    dumped = circuit.model_dump(by_alias=True)

    # Load canonical ir-v1.schema.json
    with open(SCHEMA_PATH) as f:
        ir_schema = json.load(f)

    # 1. Validate dumped Circuit against the ir-v1.schema.json
    jsonschema.validate(dumped, ir_schema)

    # 2. Validate dumped Circuit against Circuit.model_json_schema()
    circuit_schema = Circuit.model_json_schema()
    assert circuit_schema["properties"]["irVersion"]["const"] == "1.0.0"
    jsonschema.validate(dumped, circuit_schema)


def test_circuit_components_property():
    """Verify Circuit.components derives unified components correctly."""
    circuit = make_sample_circuit()
    comps = circuit.components
    assert len(comps) == 1
    c1 = comps[0]
    assert c1.reference == "R1"
    assert c1.value == "1k"
    assert c1.footprint == "Resistor_SMD:R_0805"
    assert len(c1.pins) == 2


# ==============================================================================
# 3. Circuit Consistency Validators Tests
# ==============================================================================


def test_unique_component_references_validator():
    """Verify Circuit rejects duplicate component references."""
    circuit = make_sample_circuit()
    data = circuit.model_dump(by_alias=True)

    # Duplicate schematic symbol
    dup_schematic = copy.deepcopy(data)
    dup_schematic["schematic"]["symbols"].append(dup_schematic["schematic"]["symbols"][0])
    with pytest.raises(ValueError, match="Duplicate schematic component reference"):
        Circuit.model_validate(dup_schematic)

    # Duplicate board footprint
    dup_board = copy.deepcopy(data)
    dup_board["board"]["footprints"].append(dup_board["board"]["footprints"][0])
    with pytest.raises(ValueError, match="Duplicate board footprint reference"):
        Circuit.model_validate(dup_board)


def test_net_membership_consistency_validator():
    """Verify Circuit rejects net members pointing to invalid parts or pins."""
    circuit = make_sample_circuit()
    data = circuit.model_dump(by_alias=True)

    # Reference to non-existent component
    bad_ref = copy.deepcopy(data)
    bad_ref["schematic"]["nets"][0]["members"].append(
        {
            "reference": {"value": "R_GHOST", "state": "verified", "provenance": []},
            "pin": {"value": "1", "state": "verified", "provenance": []},
            "provenance": [],
        }
    )
    with pytest.raises(ValueError, match="references unknown component 'R_GHOST'"):
        Circuit.model_validate(bad_ref)

    # Reference to non-existent pin on valid component
    bad_pin = copy.deepcopy(data)
    bad_pin["schematic"]["nets"][0]["members"].append(
        {
            "reference": {"value": "R1", "state": "verified", "provenance": []},
            "pin": {"value": "99", "state": "verified", "provenance": []},
            "provenance": [],
        }
    )
    with pytest.raises(ValueError, match="references non-existent pin '99' on component 'R1'"):
        Circuit.model_validate(bad_pin)

    # Pin declared net differs from schematic net
    net_mismatch = copy.deepcopy(data)
    net_mismatch["schematic"]["symbols"][0]["pins"][0]["net"]["value"] = "DIFFERENT_NET"
    with pytest.raises(ValueError, match="does not match schematic net"):
        Circuit.model_validate(net_mismatch)


def test_pin_to_pad_parity_validator():
    """Verify Circuit rejects mismatches between symbol pins and footprint pads."""
    circuit = make_sample_circuit()
    data = circuit.model_dump(by_alias=True)

    # Missing pad (count and number mismatch)
    missing_pad = copy.deepcopy(data)
    missing_pad["board"]["footprints"][0]["pads"].pop()
    with pytest.raises(ValueError, match="Pin-to-pad parity mismatch"):
        Circuit.model_validate(missing_pad)

    # Net mismatch between pin and pad
    net_diff = copy.deepcopy(data)
    net_diff["board"]["footprints"][0]["pads"][0]["net"]["value"] = "DIFFERENT_NET"
    with pytest.raises(ValueError, match="Pin-to-pad net mismatch"):
        Circuit.model_validate(net_diff)


# ==============================================================================
# 4. Evidence Validation & Freshness Tests
# ==============================================================================


def test_validate_evidence_pass():
    """Verify complete valid part evidence passes validation and produces deterministic hash."""
    fixture = make_evidence_fixture()
    result = validate_evidence(fixture)
    assert result.status == "pass"
    assert result.mapping_status == "pass"
    assert result.evidence_hash is not None
    assert len(result.evidence_hash) == 64

    # Determinism: validating clone produces exact same hash
    result2 = validate_evidence(copy.deepcopy(fixture))
    assert result2.evidence_hash == result.evidence_hash


def test_validate_evidence_freshness_logic():
    """Test freshness checking logic for expired claims and stale requirements."""
    now = datetime(2026, 10, 2, 12, 0, 0, tzinfo=timezone.utc)

    # Expired sourcing quote
    stale_fixture = make_evidence_fixture()
    stale_fixture["parts"]["parts"][0]["sourcing"] = [
        {
            "observedAt": "2026-01-01T00:00:00Z",
            "expiresAt": "2026-06-01T00:00:00Z",
            "region": "US",
            "quantityBreak": 1,
            "currency": "USD",
            "price": 1.25,
        }
    ]
    res_stale = validate_evidence(stale_fixture, now=now)
    assert res_stale.status == "insufficient_evidence"
    assert any(f.code == "sourcing_stale" for f in res_stale.findings)

    # Fresh sourcing quote
    fresh_fixture = make_evidence_fixture()
    fresh_fixture["parts"]["parts"][0]["sourcing"] = [
        {
            "observedAt": "2026-10-01T00:00:00Z",
            "expiresAt": "2026-12-01T00:00:00Z",
            "region": "US",
            "quantityBreak": 1,
            "currency": "USD",
            "price": 1.25,
        }
    ]
    res_fresh = validate_evidence(fresh_fixture, now=now)
    assert res_fresh.status == "pass"

    # Stale requirements hash
    stale_req_fixture = make_evidence_fixture()
    stale_req_fixture["requirementsHash"] = sha256("200mA")
    res_stale_req = validate_evidence(stale_req_fixture, now=now)
    assert res_stale_req.status != "pass"
    assert any(f.code == "requirements_stale" for f in res_stale_req.findings)


def test_unreviewed_assessment_yields_insufficient_evidence():
    """Engineering assessments that are not verified cannot yield status 'pass'."""
    fixture = make_evidence_fixture()
    fixture["parts"]["parts"][0]["assessments"][0]["state"] = "provisional"
    res = validate_evidence(fixture)
    assert res.mapping_status == "pass"
    assert res.status == "insufficient_evidence"
    assert any(f.code == "assessment_unreviewed" for f in res.findings)


@pytest.mark.parametrize(
    "name,mutator,expected_code",
    [
        (
            "duplicate references",
            lambda inp: inp["parts"]["parts"].append(copy.deepcopy(inp["parts"]["parts"][0])),
            "duplicate_reference",
        ),
        (
            "missing MPN",
            lambda inp: inp["parts"]["parts"][0].pop("mpn"),
            "part_identity",
        ),
        (
            "ambiguous package",
            lambda inp: inp["parts"]["parts"][0]["package"].update({"code": "1206 or 0805"}),
            "package_ambiguous",
        ),
        (
            "missing pin in pinMap",
            lambda inp: inp["parts"]["parts"][0]["pinMap"].pop(),
            "pin_mapping",
        ),
        (
            "extra pin in pinMap",
            lambda inp: inp["parts"]["parts"][0]["pinMap"].append({"number": "3", "name": "C", "pad": "3"}),
            "pin_mapping",
        ),
        (
            "duplicate pin number",
            lambda inp: inp["parts"]["parts"][0]["pinMap"][1].update({"number": "1"}),
            "pin_mapping",
        ),
        (
            "footprint hash mismatch",
            lambda inp: inp["design"]["footprintSources"].update({inp["parts"]["parts"][0]["footprintId"]: FOOTPRINT_BYTES + "\n"}),
            "footprint_hash",
        ),
        (
            "missing footprint sources",
            lambda inp: inp["design"].update({"footprintSources": {}}),
            "footprint_missing",
        ),
        (
            "conflicting sources",
            lambda inp: inp["parts"]["parts"][0]["sources"].append(
                {**inp["parts"]["parts"][0]["sources"][0], "id": "second", "claims": {"packageCode": "0805"}}
            ),
            "source_conflict",
        ),
        (
            "missing source review",
            lambda inp: inp["parts"]["parts"][0].pop("sourceReview"),
            "source_review_missing",
        ),
        (
            "changed MPN in design",
            lambda inp: inp["parts"]["parts"][0].update({"mpn": "DIFFERENT"}),
            "design_identity",
        ),
        (
            "extra design component",
            lambda inp: inp["design"]["components"].append(
                {**inp["design"]["components"][0], "reference": "C2"}
            ),
            "design_inventory",
        ),
    ],
)
def test_validate_evidence_rejections(name, mutator, expected_code):
    """Verify evidence validation rejects invalid or conflicting inputs."""
    fixture = make_evidence_fixture()
    mutator(fixture)
    res = validate_evidence(fixture)
    assert res.status != "pass"
    assert any(f.code == expected_code for f in res.findings), f"Expected finding '{expected_code}' for {name}"


def test_check_evidence_freshness_helper():
    """Verify check_evidence_freshness helper handles fresh, stale, and incomplete evidence."""
    sources = [{"id": "a", "sha256": "a" * 64}, {"id": "b", "sha256": "b" * 64}]

    # Fresh
    res_fresh = check_evidence_freshness({"sourceHashes": {"a": "a" * 64, "b": "b" * 64}}, sources)
    assert res_fresh["state"] == "verified"
    assert res_fresh["value"] is True

    # Stale (hash changed)
    res_stale = check_evidence_freshness({"sourceHashes": {"a": "wrong" + "a" * 59, "b": "b" * 64}}, sources)
    assert res_stale["state"] == "stale"
    assert res_stale["value"] is False

    # Stale (source removed)
    res_missing = check_evidence_freshness({"sourceHashes": {"a": "a" * 64, "deleted": "c" * 64}}, sources)
    assert res_missing["state"] == "stale"
    assert res_missing["value"] is False

    # Incomplete (new source added to design)
    res_incomplete = check_evidence_freshness({"sourceHashes": {"a": "a" * 64}}, sources)
    assert res_incomplete["state"] == "unknown"
    assert res_incomplete["value"] is None


# ==============================================================================
# 5. Maturity Levels & Transitions Tests
# ==============================================================================


def test_maturity_allowed_forward_transitions():
    """Verify step-by-step forward transitions are allowed."""
    assert can_transition(MaturityLevel.DRAFT, MaturityLevel.SIMULATED)
    assert can_transition(MaturityLevel.SIMULATED, MaturityLevel.VERIFIED)
    assert can_transition(MaturityLevel.VERIFIED, MaturityLevel.MANUFACTURABLE)


def test_maturity_allowed_backward_transitions():
    """Verify regression transitions back to earlier stages are allowed."""
    assert can_transition(MaturityLevel.SIMULATED, MaturityLevel.DRAFT)
    assert can_transition(MaturityLevel.VERIFIED, MaturityLevel.SIMULATED)
    assert can_transition(MaturityLevel.VERIFIED, MaturityLevel.DRAFT)
    assert can_transition(MaturityLevel.MANUFACTURABLE, MaturityLevel.VERIFIED)
    assert can_transition(MaturityLevel.MANUFACTURABLE, MaturityLevel.DRAFT)


def test_maturity_disallowed_skip_transitions():
    """Verify skipping intermediate levels is blocked."""
    assert not can_transition(MaturityLevel.DRAFT, MaturityLevel.VERIFIED)
    assert not can_transition(MaturityLevel.DRAFT, MaturityLevel.MANUFACTURABLE)
    assert not can_transition(MaturityLevel.SIMULATED, MaturityLevel.MANUFACTURABLE)

    with pytest.raises(MaturityTransitionError, match="Illegal maturity transition"):
        validate_transition(MaturityLevel.DRAFT, MaturityLevel.MANUFACTURABLE)


def test_maturity_transition_prerequisites():
    """Verify transition validation enforces engineering prerequisites."""
    # Simulation failed
    with pytest.raises(MaturityTransitionError, match="simulation failed"):
        validate_transition(
            MaturityLevel.DRAFT,
            MaturityLevel.SIMULATED,
            prerequisites={"simulation_passed": False},
        )

    # DRC errors present
    with pytest.raises(MaturityTransitionError, match="DRC errors present"):
        validate_transition(
            MaturityLevel.SIMULATED,
            MaturityLevel.VERIFIED,
            prerequisites={"drc_errors": 2, "parity_verified": True},
        )

    # Parity unverified
    with pytest.raises(MaturityTransitionError, match="pin-to-pad parity is not verified"):
        validate_transition(
            MaturityLevel.SIMULATED,
            MaturityLevel.VERIFIED,
            prerequisites={"drc_errors": 0, "parity_verified": False},
        )

    # Stale evidence
    with pytest.raises(MaturityTransitionError, match="part evidence is stale"):
        validate_transition(
            MaturityLevel.VERIFIED,
            MaturityLevel.MANUFACTURABLE,
            prerequisites={"evidence_fresh": False, "drc_errors": 0, "unconnected_items": 0},
        )

    # Clean prerequisites pass
    validate_transition(
        MaturityLevel.VERIFIED,
        MaturityLevel.MANUFACTURABLE,
        prerequisites={"evidence_fresh": True, "drc_errors": 0, "unconnected_items": 0},
    )


def test_aggregate_state_conservative_hierarchy():
    """Verify aggregate_state follows priority: blocked > conflicting > stale > unknown > provisional > verified."""
    assert aggregate_state(["verified", "provisional"]) == MaturityState.PROVISIONAL
    assert aggregate_state(["verified", "unknown"]) == MaturityState.UNKNOWN
    assert aggregate_state(["provisional", "stale"]) == MaturityState.STALE
    assert aggregate_state(["stale", "conflicting"]) == MaturityState.CONFLICTING
    assert aggregate_state(["conflicting", "blocked"]) == MaturityState.BLOCKED
    assert aggregate_state(["verified", "verified"]) == MaturityState.VERIFIED


def test_drc_finding_creation_and_inclusion():
    """Verify DrcFinding creation and inclusion in Circuit."""
    finding = DrcFinding(
        code="clearance_violation",
        state=MaturityState.BLOCKED,
        severity="error",
        message="Track to pad clearance less than 0.2mm",
        action="Increase clearance in netclass or route around pad",
        entities=["net-signal", "pad-1"],
        provenance=[Provenance(source_id="src-1", start=10, end=20)],
    )
    assert finding.code == "clearance_violation"
    assert finding.severity == "error"
    assert finding.state == MaturityState.BLOCKED

    circuit = make_sample_circuit()
    circuit.findings.append(finding)
    dumped = circuit.model_dump(by_alias=True)
    assert len(dumped["findings"]) == 1
    assert dumped["findings"][0]["code"] == "clearance_violation"

