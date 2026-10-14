# `src/bom` — Bill of Materials (BOM) Generation & Costing

The `src/bom` module parses KiCad boards or schematics, normalizes package footprints and component values, and generates auditable, costed Bills of Materials (BOM) backed by live distributor pricing.

---

## Architecture & Responsibilities

1. **Board Extraction (`generator.py`)**:
   - Parses KiCad PCB files (`.kicad_pcb`) and extracts all component footprints, values, reference designators, and package lib IDs.
   - Normalizes footprint package names (e.g., metric codes `R_0402_1005Metric` → imperial `0402`, `SOT-223-3_TabPin2` → `SOT-223`).

2. **Sourcing Resolution**:
   - Interrogates `PartAggregator` using MPNs or value/package search queries.
   - Evaluates price breaks and calculates total extended costs for target production quantities.
   - Tags JLCPCB basic / preferred parts (`is_jlcpcb_basic`) to minimize feeder setup fees.

3. **Reporting & Serialization**:
   - Produces structured Pydantic models: `BomLineItem` and `BomReport`.
   - Supports text table output or JSON serialization for downstream manufacturing integrations.

---

## Key Interfaces

- [`src.bom.generator.generate_bom`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/bom/generator.py): Primary entry point accepting a board file path, target quantity, and sourcing options.
- [`src.bom.generator.BomReport`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/bom/generator.py): Output report container with itemized line items, subtotal, and total costs.
- [`src.bom.generator.BomLineItem`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/bom/generator.py): Line item grouping identical parts by reference designators, unit price, stock, and supplier.
