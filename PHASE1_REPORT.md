# Phase 1: Foundation & Data Models — Migration Report

## 1. Files Created

| File | Purpose |
| :--- | :--- |
| `src/models/ir.py` | Pydantic v2 models representing Logic2Board IR 1.0.0 (`Circuit`, `Component`, `Symbol`, `Pin`, `Net`, `Footprint`, `Pad`, `DrcFinding`, etc.). Includes structural consistency validators for unique component references, net membership consistency, and pin-to-pad parity. |
| `src/models/evidence.py` | Pydantic v2 models and deterministic validation logic ported from legacy `part-evidence.mjs` (`PartEvidence`, `SupplierClaim`, `FootprintHash`, `DatasheetCitation`, `ReviewerSignoff`, `PartEvidenceManifest`, `Requirements`, and `validate_evidence()`). Produces bit-for-bit identical canonical JSON hashes. |
| `src/models/maturity.py` | Lifecycle maturity enum (`MaturityLevel`: `DRAFT`, `SIMULATED`, `VERIFIED`, `MANUFACTURABLE`), allowed direct/regression transition matrices, engineering prerequisite validations, conservative state aggregation (`aggregate_state`), and legacy `classify_maturity`. |
| `src/models/__init__.py` | Clean package exports for all IR, Evidence, and Maturity models and validation functions. |
| `tests/test_models.py` | Comprehensive test suite covering reference fixture validation (`ldo-3v3`), schema compatibility between Pydantic and `ir-v1.schema.json`, structural validators, evidence freshness/rejection edge cases, and maturity transition prerequisites. |

## 2. Test Pass Count

- **Total Tests Run**: 29
- **Passed**: 29
- **Failed**: 0
- **Duration**: ~0.60 seconds

### Test Breakdown
- **Reference Fixture Validation**:
  - `test_requirements_json_validation`: Validated against `tests/fixtures/reference/ldo-3v3/requirements.json`.
  - `test_parts_json_validation`: Validated against `tests/fixtures/reference/ldo-3v3/parts.json`.
- **IR Schema & Component Extraction**:
  - `test_circuit_schema_compatibility`: Verified structural compatibility between `Circuit.model_json_schema()` and `src/models/ir-v1.schema.json` via two-way `jsonschema.validate()`.
  - `test_circuit_components_property`: Verified dynamic derivation of unified `Component` instances.
- **Structural Consistency Validators**:
  - `test_unique_component_references_validator`: Duplicate schematic or board references correctly rejected.
  - `test_net_membership_consistency_validator`: Dangling references, non-existent pins, and net-name discrepancies rejected.
  - `test_pin_to_pad_parity_validator`: Pin vs pad mismatches and net mapping discrepancies rejected.
- **Evidence Verification & Determinism**:
  - `test_validate_evidence_pass`: Verified complete valid bundle produces a deterministic SHA-256 evidence hash (`082218cdce7cb1ad3518ff18f865853b730bdf996c0530ce623fa2d56aefa1a2`, matching Node.js output byte-for-byte).
  - `test_validate_evidence_freshness_logic`: Tested expired sourcing, fresh sourcing, and stale requirements hash.
  - `test_unreviewed_assessment_yields_insufficient_evidence`: Verified provisional engineering assumptions cannot yield `status="pass"`.
  - `test_validate_evidence_rejections`: 12 parameterized negative tests covering missing MPN, ambiguous packages, pin count/number conflicts, footprint hash/source mismatches, pad mapping mismatches, conflicting citations, and inventory/identity divergences.
  - `test_check_evidence_freshness_helper`: Verified hash-bound source freshness helper.
- **Maturity Lifecycle & Rules**:
  - `test_maturity_allowed_forward_transitions`: Step-by-step progression (`DRAFT` -> `SIMULATED` -> `VERIFIED` -> `MANUFACTURABLE`).
  - `test_maturity_allowed_backward_transitions`: Safe regression to earlier stages on design modification.
  - `test_maturity_disallowed_skip_transitions`: Blocks skipping intermediate stages.
  - `test_maturity_transition_prerequisites`: Validates simulation pass, ERC clean, DRC clean, pin-to-pad parity, and evidence freshness before advancing.
  - `test_aggregate_state_conservative_hierarchy`: Validates strict conservative state aggregation (`blocked` > `conflicting` > `stale` > `unknown` > `provisional` > `verified`).
- **DRC Findings**:
  - `test_drc_finding_creation_and_inclusion`: Verified `DrcFinding` model instantiation and attachment to `Circuit.findings`.

## 3. Deviations from Legacy Schema

1. **Pythonic Field Naming with CamelCase Aliases**:
   - Pydantic models use standard Python snake_case attribute names (`source_id`, `ir_version`, `library_id`, `package_code`, etc.) with `Field(..., alias="...")` and `ConfigDict(populate_by_name=True)`.
   - Serializing via `model_dump(by_alias=True)` outputs the exact camelCase keys expected by `ir-v1.schema.json`.
2. **Observation Scalar Coercion**:
   - `Observation[T]` includes a `@model_validator(mode="before")` pre-processor that allows passing direct scalar values (e.g. `number="1"`), which are automatically wrapped into `Observation(value="1", state=MaturityState.VERIFIED, provenance=[])`, easing programmatic construction without sacrificing the strict `{value, state, provenance}` schema.
3. **Maturity Lifecycle Formalization**:
   - The legacy Node codebase tracked granular observation confidence states (`verified`, `provisional`, `unknown`, `conflicting`, `stale`, `blocked`) and informal design stages. Phase 1 introduces `MaturityLevel` (`DRAFT`, `SIMULATED`, `VERIFIED`, `MANUFACTURABLE`) as an explicit state machine with prerequisite guards.

## 4. Open Questions

1. **SKiDL / PySpice Integration Point**:
   - In subsequent phases, should SKiDL's pythonic netlist representation construct `Circuit` directly, or should SKiDL emit native KiCad schematic netlists to be ingested by the file adapter?
2. **Sourcing API Direct Population**:
   - When live distributor APIs (LCSC, JLCPCB, Nexar) are ported in Phase 2/3, should quotes directly populate `PartEvidence.sourcing` records with automated TTL-based `expiresAt` timestamps?
3. **Waiver Tracking in DRC / Evidence**:
   - Should `DrcFinding` support human waiver annotations (e.g. `waiver: Optional[WaiverRecord]`) to permit promotion from `VERIFIED` to `MANUFACTURABLE` when minor non-critical DRC warnings are intentionally accepted?
