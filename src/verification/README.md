# `src/verification` — Board Outline & Schematic-PCB Reconciliation

The `src/verification` module provides geometry validation of board outlines and cross-domain reconciliation between KiCad schematics (`.kicad_sch`) and PCB layouts (`.kicad_pcb`).

---

## Subsystems

1. **Board Outline Geometry Validation (`geometry.py`)**:
   - Parses graphic primitives (lines, arcs, bezier curves) on the `Edge.Cuts` layer.
   - Evaluates whether the outline forms a single closed, non-self-intersecting continuous polygon.
   - Computes board area, perimeter, bounding box dimensions, and polygon orientation.
   - Detects disconnected vertices (gap tolerance checks) and invalid overlapping segments.

2. **Schematic ↔ PCB Reconciliation (`reconcile.py`)**:
   - Asserts 1-to-1 correspondence between logical schematic instances and physical layout footprints.
   - Verifies net connectivity: ensures every net present in the schematic exists in the board with identical pin-to-pad mappings.
   - Flags discrepancies:
     - Unplaced components (symbol in schematic with no layout footprint).
     - Extraneous components (footprint on PCB with no schematic counterpart).
     - Value and footprint library ID drifts.
     - Net connectivity mismatches (missing connections or shorted pins).

---

## Key Interfaces

- [`src.verification.geometry.validate_outline`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/verification/geometry.py): Validates `Edge.Cuts` contour continuity, returning `OutlineReport` with area and status.
- [`src.verification.reconcile.reconcile`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/verification/reconcile.py): Cross-compares a schematic and PCB file, returning reconciliation findings.
