# `src/library` — Autonomous Component Library Manager

The `src/library` module implements the autonomous component library acquisition, generation, indexing, and verification engine for KiCad.

---

## Tiered Acquisition Architecture

When given an MPN or LCSC part number, Logic2Board executes a deterministic tiered fallback hierarchy:

```
Acquire Request (MPN or LCSC ID)
              │
              ▼
    [Tier 1: EasyEDA API] ───────► 100% complete symbol & footprint AST (85-95% coverage)
              │ (fallback if absent)
              ▼
    [Tier 2: Datasheet Extraction] ──► PDF download + pin-table parser + IPC-7351 footprint formulas
              │ (fallback if extraction fails)
              ▼
    [Tier 3: Skeleton Fallback] ──► Valid placeholder symbol/footprint labeled "skeleton"
```

---

## Components

1. **Acquisition Pipeline (`acquire.py`)**:
   - Resolves MPN to LCSC codes (`_resolve_lcsc_code()`).
   - Downloads PDF datasheet with browser headers (`datasheet.py`).
   - Fetches EasyEDA CAD assets and converts them via `src.kicad.easyeda_converter`.
   - On fallback, generates symbols from pin tables (`symbol_gen.py`) and footprints from IPC-7351 standards (`footprint_gen.py`, `ipc7351.json`).

2. **Library Manager (`manager.py`)**:
   - Maintains a fast SQLite index (`library/index.db`) and human-readable manifest (`library/manifest.json`).
   - Commands: `lib-acquire`, `lib-list`, `lib-show`, `lib-search`, `lib-verify`, `lib-remove`, `lib-export`, `lib-rebuild-index`.

3. **Provenance Tracking**:
   - Every entry records an auditable `provenance` tag:
     - `easyeda`: Native EasyEDA CAD conversion.
     - `ipc7351`: Mathematically generated from standard land patterns.
     - `datasheet_parsed`: Extracted from datasheet pin tables.
     - `skeleton`: Placeholder requiring human review.
     - `manual`: User-provided.

---

## On-Disk Library Layout

```
library/
├── symbols/<Manufacturer>/<MPN>.kicad_sym
├── footprints/<PackageFamily>.pretty/<package>.kicad_mod
├── datasheets/<MPN>.pdf
├── extracted/<MPN>.json
├── skeletons/<MPN>.kicad_sym
├── index.db              (SQLite, gitignored)
└── manifest.json         (tracked in git)
```
