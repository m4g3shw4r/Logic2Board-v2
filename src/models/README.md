# `src/models` — Logic2Board Intermediate Representation (IR) & Data Contracts

The `src/models` module defines the canonical domain models, intermediate representations (IR), evidence schemas, and maturity transition states for Logic2Board.

---

## Architecture & Responsibilities

1. **Board Intermediate Representation (`ir.py`, `ir-v1.schema.json`)**:
   - Represents KiCad schematics and printed circuit boards as structured Python dataclasses / Pydantic models.
   - Includes geometric and topological entities: `Board`, `Circuit`, `Component`, `Symbol`, `Pin`, `Footprint`, `Pad`, `Track`, `Via`, `Zone`, `Layer`, `Outline`, and `Point`.
   - Models connectivity via `Net`, `SchematicNet`, and `BoardNet`.
   - Represents verification findings and DRC violations (`DrcFinding`, `Finding`, `Observation`).
   - Accompanied by JSON Schema definition `ir-v1.schema.json`.

2. **Evidence Contracts (`evidence.py`)**:
   - Models design requirements (`Requirements`, `DesignRequirements`).
   - Represents part sourcing claims and evidence (`PartEvidence`, `SupplierClaim`, `FootprintHash`, `DatasheetCitation`).
   - Implements validation routines (`validate_evidence()`, `validate_part_evidence()`, `check_evidence_freshness()`).

3. **Maturity Lifecycle Management (`maturity.py`)**:
   - Governs the progression of a board through standardized design stages (`DESIGN_STAGES`) and maturity levels (`MATURITY_STATES`).
   - Enforces transition gates (`can_transition()`, `validate_transition()`, `aggregate_state()`), ensuring no design advances without required proofs and signoffs.

---

## Key Data Types

- [`src.models.ir.Board`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/models/ir.py): In-memory intermediate representation of a routed or unrouted PCB layout.
- [`src.models.ir.Circuit`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/models/ir.py): Logical schematic representation of interconnected components.
- [`src.models.evidence.PartEvidence`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/models/evidence.py): Sourcing evidence tying an MPN to its datasheet, supplier pricing, and footprint verification hash.
- [`src.models.maturity.MaturityLevel`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/models/maturity.py): Formal design state (e.g., conceptual, sourced, placed, routed, verified, manufacturing-ready).
