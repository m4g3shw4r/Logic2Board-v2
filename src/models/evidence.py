"""Part evidence, sourcing validation, and deterministic artifact binding for Logic2Board-v2.

Ports /home/m4/Projects/L2B/Logic2Board/packages/project-model/src/part-evidence.mjs.
Includes:
- PartEvidence, SupplierClaim, FootprintHash, DatasheetCitation, ReviewerSignoff
- Freshness-checking logic (expired claims, unreviewed parts, stale requirements)
- validate_evidence() function
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Optional, Union
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from src.models.maturity import MaturityState

HEX_PATTERN = re.compile(r"^[a-f0-9]{64}$", re.IGNORECASE)
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}(?:T.*)?$")
PAD_PATTERN = re.compile(r'\(pad\s+"([^"]+)"(?:\s+|\))([\s\S]*?)(?=\(pad\s+"|$)')

FootprintHash = Annotated[
    str,
    StringConstraints(pattern=r"^[a-f0-9]{64}$"),
    Field(description="SHA-256 digest of footprint source bytes"),
]


def sha256_hex(value: str | bytes) -> str:
    """Calculate SHA-256 hex digest of string or bytes."""
    data = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(data).hexdigest()


def canonical_json(value: Any) -> str:
    """Produce deterministic canonical JSON identical to legacy JS canonical()."""
    if isinstance(value, BaseModel):
        value = value.model_dump(by_alias=True, exclude_none=True)
    elif isinstance(value, (list, tuple)):
        return f"[{','.join(canonical_json(v) for v in value)}]"
    elif isinstance(value, dict):
        items = []
        for k in sorted(value.keys()):
            items.append(f"{json.dumps(str(k))}:{canonical_json(value[k])}")
        return f"{{{','.join(items)}}}"
    return json.dumps(value, separators=(",", ":"))


def parse_pads_from_footprint(source: str) -> list[str]:
    """Extract pad identifiers from KiCad footprint S-expression source."""
    return [match.group(1) for match in PAD_PATTERN.finditer(source)]


class SupplierClaim(BaseModel):
    """Supplier claims extracted from datasheets or catalog entries."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    package_code: Optional[str] = Field(
        default=None,
        alias="packageCode",
        description="Declared package code (e.g. SOT-23-5, 1206)",
    )
    pin_count: Optional[int] = Field(
        default=None,
        alias="pinCount",
        description="Declared physical pin count",
    )
    pin_assignment: Optional[str] = Field(
        default=None,
        alias="pinAssignment",
        description="Pinout mapping description",
    )
    nominal_capacitance: Optional[str] = Field(
        default=None,
        alias="nominalCapacitance",
        description="Nominal capacitance rating",
    )


class DatasheetCitation(BaseModel):
    """Citation linking part claims to a datasheet or product specification."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    id: str = Field(description="Unique citation identifier")
    url: Optional[str] = Field(default=None, description="Datasheet or web locator URL")
    retrieved_at: str = Field(
        alias="retrievedAt",
        description="ISO date string of citation retrieval",
    )
    locator: str = Field(
        description="Specific page, section, or diagram reference in document",
    )
    claims: Optional[SupplierClaim | dict[str, Any]] = Field(
        default=None,
        description="Verified or claimed component attributes",
    )


class ReviewerSignoff(BaseModel):
    """Human or verified agent signoff on part evidence completeness."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    reviewer: str = Field(description="Identifier or name of human or automated reviewer")
    reviewed_at: str = Field(
        alias="reviewedAt",
        description="Date or timestamp of review signoff",
    )
    source_ids: list[str] = Field(
        alias="sourceIds",
        description="Identifiers of sources reviewed and confirmed",
    )
    state: Literal["reviewed", "unreviewed", "provisional"] = Field(
        default="reviewed",
        description="Review approval state",
    )
    scope: Optional[str] = Field(
        default=None,
        description="Review scope (e.g. pin assignment and operating envelope)",
    )


class PackageInfo(BaseModel):
    """Physical package designation and pin count."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    code: str = Field(description="Package code (e.g. SOT-23-5, 1206)")
    pin_count: int = Field(
        alias="pinCount",
        description="Explicit integer pin count",
    )


class PinMapping(BaseModel):
    """Mapping between logical schematic symbol pin and physical footprint pad."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    number: str = Field(description="Symbol pin number")
    name: str = Field(description="Symbol pin name")
    pad: str = Field(description="Footprint pad designator")


class EngineeringAssessment(BaseModel):
    """Engineering rationale or qualification statement."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    id: str = Field(description="Assessment identifier")
    state: str = Field(
        default="verified",
        description="Maturity state (verified, provisional, unknown, conflicting, stale, blocked)",
    )
    statement: str = Field(description="Engineering qualification statement")


class SourcingObservation(BaseModel):
    """Commercial availability and distributor quote evidence."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    observed_at: str = Field(
        alias="observedAt",
        description="Timestamp observation was recorded",
    )
    expires_at: Optional[str] = Field(
        default=None,
        alias="expiresAt",
        description="Timestamp when quote/availability expires",
    )
    region: Optional[str] = Field(default=None, description="Distributor region")
    quantity_break: Optional[int] = Field(
        default=None,
        alias="quantityBreak",
        description="Price tier quantity",
    )
    currency: Optional[str] = Field(default=None, description="Currency code (e.g. USD, INR)")
    price: Optional[float] = Field(default=None, description="Unit price at quantity break")
    stock_state: Optional[str] = Field(
        default=None,
        alias="stockState",
        description="Distributor stock availability state",
    )
    lead_time_state: Optional[str] = Field(
        default=None,
        alias="leadTimeState",
        description="Distributor lead time state",
    )
    source: Optional[str] = Field(default=None, description="Sourcing URL or distributor API")


class PartEvidence(BaseModel):
    """Complete evidence record for an individual electronic component."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    reference: str = Field(description="Component reference designator (e.g. U1, C1)")
    manufacturer: str = Field(description="Part manufacturer name")
    mpn: str = Field(description="Manufacturer Part Number")
    package: PackageInfo = Field(description="Physical package specifications")
    footprint_id: str = Field(
        alias="footprintId",
        description="Target footprint library identifier",
    )
    footprint_hash: str = Field(
        alias="footprintHash",
        description="SHA-256 digest of footprint geometry source bytes",
    )
    pin_map: list[PinMapping] = Field(
        alias="pinMap",
        description="Explicit mapping between symbol pins and footprint pads",
    )
    sources: list[DatasheetCitation] = Field(
        default_factory=list,
        description="Citations and evidence sources",
    )
    source_review: ReviewerSignoff = Field(
        alias="sourceReview",
        description="Verified reviewer signoff",
    )
    assessments: list[EngineeringAssessment] = Field(
        default_factory=list,
        description="Engineering qualification assessments",
    )
    sourcing: list[SourcingObservation] = Field(
        default_factory=list,
        description="Commercial sourcing observations",
    )


class PartEvidenceManifest(BaseModel):
    """Parts manifest matching tests/fixtures/reference/ldo-3v3/parts.json."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    schema_version: int = Field(default=1, alias="schemaVersion")
    requirements_hash: str = Field(
        alias="requirementsHash",
        description="SHA-256 hash binding parts evidence to requirements.json",
    )
    parts: list[PartEvidence] = Field(
        default_factory=list,
        description="List of part evidence records",
    )


# Alias
PartsManifest = PartEvidenceManifest


class ValueUnit(BaseModel):
    """Numeric value with measurement unit."""

    value: float
    unit: str


class AmbientRange(BaseModel):
    """Ambient temperature operating range."""

    minimum: float
    maximum: float
    unit: str


class BoardSpecs(BaseModel):
    """Physical board boundary requirements."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    width: float
    height: float
    unit: str
    layers: int
    nominal_thickness: float = Field(alias="nominalThickness")
    material: str


class Requirements(BaseModel):
    """Design requirements matching tests/fixtures/reference/ldo-3v3/requirements.json."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    schema_version: int = Field(default=1, alias="schemaVersion")
    name: str
    input_voltage: ValueUnit = Field(alias="inputVoltage")
    output_voltage: ValueUnit = Field(alias="outputVoltage")
    continuous_load: ValueUnit = Field(alias="continuousLoad")
    ambient: AmbientRange
    board: BoardSpecs
    assumptions: list[str] = Field(default_factory=list)


# Alias
DesignRequirements = Requirements


class EvidenceFinding(BaseModel):
    """Finding produced during part evidence validation."""

    model_config = ConfigDict(populate_by_name=True)

    code: str
    state: str
    severity: Literal["error", "warning"]
    message: str
    entities: list[str] = Field(default_factory=list)


class EvidenceValidationResult(BaseModel):
    """Outcome of validating a part evidence bundle."""

    model_config = ConfigDict(populate_by_name=True)

    status: Literal["pass", "insufficient_evidence", "error"]
    mapping_status: Literal["pass", "error"] = Field(alias="mappingStatus")
    findings: list[EvidenceFinding] = Field(default_factory=list)
    evidence_hash: Optional[str] = Field(default=None, alias="evidenceHash")


def _finding(
    code: str,
    state: str,
    message: str,
    entities: Optional[list[str]] = None,
) -> EvidenceFinding:
    severity = "warning" if state == "verified" else "error"
    return EvidenceFinding(
        code=code,
        state=state,
        severity=severity,
        message=message,
        entities=entities or [],
    )


def _fail(
    findings: list[EvidenceFinding],
    code: str,
    message: str,
    entities: Optional[list[str]] = None,
) -> None:
    findings.append(_finding(code, "blocked", message, entities))


def _valid_dict(value: Any) -> bool:
    return isinstance(value, dict) and not isinstance(value, list)


def _source_claims(
    part: dict[str, Any],
    sources: list[dict[str, Any]],
    findings: list[EvidenceFinding],
) -> None:
    claims = [s.get("claims") or {} for s in sources if _valid_dict(s)]
    ref = part.get("reference") or "unknown"
    for field in ["packageCode", "pinCount"]:
        values = list({c[field] for c in claims if field in c and c[field] is not None})
        if len(values) > 1:
            _fail(findings, "source_conflict", f"Sources disagree on {field}", [ref])


def _validate_single_part(
    part: Any,
    input_data: dict[str, Any],
    findings: list[EvidenceFinding],
    now: datetime,
) -> None:
    if not _valid_dict(part):
        _fail(findings, "part_invalid", "Part record must be an object")
        return

    ref = part.get("reference") or "unknown"
    required_fields = [
        "reference",
        "manufacturer",
        "mpn",
        "package",
        "footprintId",
        "footprintHash",
        "pinMap",
        "sources",
        "sourceReview",
        "assessments",
    ]
    for field in required_fields:
        if field not in part:
            _fail(findings, "part_identity", f"Part is missing {field}", [ref])

    if not part.get("reference") or not part.get("manufacturer") or not part.get("mpn"):
        _fail(findings, "part_identity", "Manufacturer, MPN and reference are required", [ref])

    pkg = part.get("package")
    if not _valid_dict(pkg) or not isinstance(pkg.get("code"), str) or not isinstance(pkg.get("pinCount"), int) or isinstance(pkg.get("pinCount"), bool):
        _fail(findings, "package_ambiguous", "Package code and pin count must be explicit", [ref])
    elif re.search(r"[?/,]|\bor\b", pkg.get("code", ""), re.IGNORECASE):
        _fail(findings, "package_ambiguous", "Package code is ambiguous", [ref])

    fp_hash = part.get("footprintHash", "")
    if not isinstance(fp_hash, str) or not HEX_PATTERN.match(fp_hash):
        _fail(findings, "footprint_hash", "Footprint hash must be a SHA-256 digest", [ref])

    pin_map = part.get("pinMap") if isinstance(part.get("pinMap"), list) else []
    sources = part.get("sources") if isinstance(part.get("sources"), list) else []
    assessments = part.get("assessments") if isinstance(part.get("assessments"), list) else []
    sourcing = part.get("sourcing") if isinstance(part.get("sourcing"), list) else []

    if "pinMap" in part and not isinstance(part["pinMap"], list):
        _fail(findings, "pin_mapping", "Pin mapping must be an array", [ref])
    if "sources" in part and not isinstance(part["sources"], list):
        _fail(findings, "source_invalid", "Sources must be an array", [ref])
    if "assessments" in part and not isinstance(part["assessments"], list):
        _fail(findings, "assessment_invalid", "Assessments must be an array", [ref])
    if "sourcing" in part and not isinstance(part["sourcing"], list):
        _fail(findings, "sourcing_invalid", "Sourcing observations must be an array", [ref])

    expected_pin_count = pkg.get("pinCount", -1) if _valid_dict(pkg) else -1
    if not isinstance(part.get("pinMap"), list) or len(pin_map) != expected_pin_count:
        _fail(findings, "pin_mapping", "Pin mapping count does not match package pin count", [ref])

    pin_keys: set[str] = set()
    pin_numbers: set[str] = set()
    pad_numbers: set[str] = set()
    for pin in pin_map:
        if (
            not _valid_dict(pin)
            or "number" not in pin
            or "name" not in pin
            or "pad" not in pin
            or not pin["number"]
            or not pin["name"]
            or not pin["pad"]
            or f"{pin.get('number')}:{pin.get('pad')}" in pin_keys
            or str(pin.get("number")) in pin_numbers
            or str(pin.get("pad")) in pad_numbers
        ):
            _fail(findings, "pin_mapping", "Pin mapping entries must have unique number and pad fields", [ref])
        if _valid_dict(pin):
            pin_keys.add(f"{pin.get('number')}:{pin.get('pad')}")
            pin_numbers.add(str(pin.get("number")))
            pad_numbers.add(str(pin.get("pad")))

    if len(sources) == 0:
        _fail(findings, "source_invalid", "At least one source is required", [ref])
    else:
        for source in sources:
            if (
                not _valid_dict(source)
                or not source.get("id")
                or not source.get("locator")
                or not ISO_DATE_PATTERN.match(str(source.get("retrievedAt", "")))
            ):
                _fail(findings, "source_invalid", "Sources require an ID, retrieval date and locator", [ref])
        _source_claims(part, sources, findings)

    source_ids = {s.get("id") for s in sources if _valid_dict(s) and s.get("id")}
    review = part.get("sourceReview")
    reviewed_source_ids = review.get("sourceIds") if _valid_dict(review) and isinstance(review.get("sourceIds"), list) else None

    if (
        not _valid_dict(review)
        or review.get("state") != "reviewed"
        or not review.get("reviewer")
        or not review.get("reviewedAt")
        or not isinstance(reviewed_source_ids, list)
        or len(reviewed_source_ids) == 0
        or any(sid not in source_ids for sid in reviewed_source_ids)
    ):
        _fail(findings, "source_review_missing", "Source review must identify a reviewer and reviewed state", [ref])

    footprint_sources = input_data.get("design", {}).get("footprintSources", {}) if _valid_dict(input_data.get("design")) else {}
    footprint_id = part.get("footprintId")
    footprint_text = footprint_sources.get(footprint_id) if isinstance(footprint_sources, dict) else None

    if not isinstance(footprint_text, str):
        _fail(findings, "footprint_missing", "Referenced footprint source bytes are missing", [ref])
    else:
        if sha256_hex(footprint_text) != fp_hash:
            _fail(findings, "footprint_hash", "Footprint source bytes do not match the recorded hash", [ref])
        pads = parse_pads_from_footprint(footprint_text)
        mapped_pads = {str(pin.get("pad")) for pin in pin_map if _valid_dict(pin)}
        if len(pads) != len(mapped_pads) or any(str(pad) not in mapped_pads for pad in pads):
            _fail(findings, "pad_mapping", "Footprint pads do not match the declared pin mapping", [ref])

    for obs in sourcing:
        if _valid_dict(obs) and obs.get("expiresAt"):
            try:
                exp_str = str(obs["expiresAt"]).replace("Z", "+00:00")
                exp_dt = datetime.fromisoformat(exp_str)
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if exp_dt < now:
                    _fail(findings, "sourcing_stale", "Commercial evidence is expired", [ref])
            except (ValueError, TypeError):
                _fail(findings, "sourcing_stale", "Commercial evidence has invalid expiration format", [ref])

    for assessment in assessments:
        if not _valid_dict(assessment) or assessment.get("state") not in [
            "verified", "provisional", "unknown", "conflicting", "stale", "blocked"
        ]:
            _fail(findings, "assessment_invalid", "Engineering assessments require a valid maturity state", [ref])
        elif assessment.get("state") != "verified":
            findings.append(_finding(
                "assessment_unreviewed",
                assessment.get("state", "provisional"),
                "Engineering assessment is not verified",
                [ref],
            ))


def validate_evidence(
    input_data: Any,
    now: Optional[datetime] = None,
) -> EvidenceValidationResult:
    """Validate full part evidence input against design records.

    Matches validatePartEvidence from legacy part-evidence.mjs.
    """
    if now is None:
        now = datetime.now(timezone.utc)

    # Convert Pydantic models to dict if needed
    if isinstance(input_data, BaseModel):
        data = input_data.model_dump(by_alias=True)
    elif isinstance(input_data, dict):
        data = input_data
    else:
        return EvidenceValidationResult(
            status="error",
            mappingStatus="error",
            findings=[_finding("input_invalid", "blocked", "Part evidence input must include parts and design records")],
            evidenceHash=None,
        )

    findings: list[EvidenceFinding] = []

    parts_obj = data.get("parts")
    design_obj = data.get("design")

    if (
        not _valid_dict(data)
        or not _valid_dict(parts_obj)
        or not isinstance(parts_obj.get("parts"), list)
        or not _valid_dict(design_obj)
        or not isinstance(design_obj.get("components"), list)
        or not isinstance(design_obj.get("footprintSources"), dict)
    ):
        _fail(findings, "input_invalid", "Part evidence input must include parts and design records")
        return EvidenceValidationResult(
            status="error",
            mappingStatus="error",
            findings=findings,
            evidenceHash=None,
        )

    parts: list[Any] = parts_obj["parts"]
    references: set[str] = set()

    for part in parts:
        if _valid_dict(part) and part.get("reference"):
            pref = part["reference"]
            if pref in references:
                _fail(findings, "duplicate_reference", "Part references must be unique", [pref])
            references.add(pref)
        _validate_single_part(part, data, findings, now)

    components: list[Any] = design_obj["components"]
    component_refs = [
        c.get("reference")
        for c in components
        if _valid_dict(c) and c.get("reference")
    ]
    component_refs_set = set(component_refs)

    if (
        len(component_refs_set) != len(components)
        or len(component_refs_set) != len(references)
        or any(ref not in component_refs_set for ref in references)
    ):
        _fail(findings, "design_inventory", "Part and design component inventories differ")

    for component in components:
        if not _valid_dict(component):
            continue
        c_ref = component.get("reference")
        part = next((p for p in parts if _valid_dict(p) and p.get("reference") == c_ref), None)
        if not part:
            continue

        for part_field, comp_field in [
            ("mpn", "mpn"),
            ("manufacturer", "manufacturer"),
            ("footprintId", "footprintId"),
        ]:
            if part.get(part_field) != component.get(comp_field):
                _fail(
                    findings,
                    "design_identity",
                    f"{c_ref} design identity differs from part evidence",
                    [c_ref],
                )

        part_pkg_code = part.get("package", {}).get("code") if _valid_dict(part.get("package")) else None
        comp_pkg_code = component.get("packageCode")
        if part_pkg_code != comp_pkg_code:
            _fail(findings, "design_identity", f"{c_ref} package differs from part evidence", [c_ref])

        part_pin_map = part.get("pinMap") or []
        comp_pins = component.get("pins") or []
        if canonical_json(part_pin_map) != canonical_json(comp_pins):
            _fail(findings, "pin_mapping", f"{c_ref} design pins differ from part evidence", [c_ref])

    req_hash = data.get("requirementsHash", "")
    parts_req_hash = parts_obj.get("requirementsHash", "")
    if not isinstance(req_hash, str) or not HEX_PATTERN.match(req_hash) or req_hash != parts_req_hash:
        _fail(findings, "requirements_stale", "Part evidence is not bound to the current requirements hash")

    evidence_hash = sha256_hex(
        canonical_json({
            "requirementsHash": req_hash,
            "parts": parts_obj,
            "design": design_obj,
        })
    )

    mapping_error_codes = {
        "part_identity",
        "package_ambiguous",
        "pin_mapping",
        "footprint_hash",
        "footprint_missing",
        "pad_mapping",
        "design_identity",
        "design_inventory",
        "input_invalid",
    }
    mapping_status: Literal["pass", "error"] = (
        "error" if any(f.code in mapping_error_codes for f in findings) else "pass"
    )

    if len(findings) == 0:
        status: Literal["pass", "insufficient_evidence", "error"] = "pass"
    elif mapping_status == "pass" and all(
        f.code in {"sourcing_stale", "requirements_stale", "assessment_unreviewed"}
        for f in findings
    ):
        status = "insufficient_evidence"
    else:
        status = "insufficient_evidence"

    return EvidenceValidationResult(
        status=status,
        mappingStatus=mapping_status,
        findings=findings,
        evidenceHash=evidence_hash,
    )


# Alias
validate_part_evidence = validate_evidence


def check_evidence_freshness(
    manifest: PartEvidenceManifest | dict[str, Any],
    sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """Check hash-bound evidence freshness against current design sources."""
    if isinstance(manifest, PartEvidenceManifest):
        source_hashes = getattr(manifest, "source_hashes", {})
    else:
        source_hashes = manifest.get("sourceHashes", {})

    if not source_hashes:
        return {"value": None, "state": "unknown"}

    current = {s.get("id"): s.get("sha256") for s in sources if _valid_dict(s)}
    if any(sid not in current for sid in source_hashes):
        return {"value": False, "state": "stale"}
    if any(s.get("id") not in source_hashes for s in sources if _valid_dict(s)):
        return {"value": None, "state": "unknown"}

    fresh = all(current.get(sid) == shash for sid, shash in source_hashes.items())
    return {"value": fresh, "state": "verified" if fresh else "stale"}
