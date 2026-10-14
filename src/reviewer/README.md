# `src/reviewer` — Fact-Driven Board Reviewer

The `src/reviewer` module implements the deterministic PCB design reviewer (Phase 12.3 / Phase 13). It bridges KiCad board geometries to the typed fact store, measuring physical layout characteristics and verifying them against formal engineering constraints.

---

## Architecture & Subsystems

```
KiCad Layout (.kicad_pcb) / Board IR
              │
              ▼
   [src.reviewer.kicad_adapter]  ── Adapts KiCad AST / IR to Reviewer Board IR
              │
              ▼
   [src.reviewer.context]        ── Generates Board-level & Net-level DesignContext
              │
              ▼
   [src.reviewer.measures]       ── Dispatches measurers (widths, clearances, vias, lengths)
              │
              ▼
   [src.knowledge.derive]        ── Evaluates measured values against typed Fact store
              │
              ▼
   [ReviewReport]                ── Verdicts: PASS / FAIL / UNDETERMINED with citations
```

---

## Components

1. **Deterministic Review Engine (`reviewer.py`)**:
   - Queries the typed fact store (`src.knowledge.facts.FactKind.CONSTRAINT`).
   - Dispatches each required quantity to a registered measurer in `measures.py`.
   - Passes measurements and contextual variables to `Deriver.evaluate_constraint()`.
   - Aggregates verdicts into a comprehensive `ReviewReport`.

2. **KiCad Adapter (`kicad_adapter.py`)**:
   - Ingests `src.models.ir.Board` instances or parses `.kicad_pcb` files directly.
   - Extracts netlists, tracks, pad locations, via coordinates, and keepout areas into the reviewer's internal representation.

3. **Geometric Measurers (`measures.py`)**:
   - Registered measurers for board-level and net-level quantities:
     - Track widths and clearances.
     - Via drill and annular ring dimensions.
     - Net trace lengths and stub lengths.
     - Decoupling capacitor placement proximity.
     - Silkscreen clearance over exposed copper.

4. **Context Builder (`context.py`)**:
   - Enriches net measurements with domain-specific metadata (e.g., power vs. signal, high-speed clock, differential pair).

---

## Key Interfaces

- [`src.reviewer.reviewer.review_board`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/reviewer/reviewer.py): Primary entry point accepting a `Board` and fact list, returning a `ReviewReport`.
- [`src.reviewer.kicad_adapter.board_from_ir`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/reviewer/kicad_adapter.py): Converts `src.models.ir.Board` into `reviewer.board_ir.Board`.
- [`src.reviewer.reviewer.ReviewReport`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/reviewer/reviewer.py): Dataclass containing `board_verdicts`, `net_reviews`, pass/fail counters, and an `.explain()` diagnostic formatter.
