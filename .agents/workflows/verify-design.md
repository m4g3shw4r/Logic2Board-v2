---
name: verify-design
description: Runs complete verification pipeline (ERC, DRC, reconciliation, outline validation, trace geometry) on a KiCad project
arguments:
  - name: kicad_project_dir
    description: Path to directory containing .kicad_pro, .kicad_sch, and .kicad_pcb
    required: true
---

# Workflow: `/verify-design`

## Purpose
Execute a comprehensive 5-stage verification audit across a KiCad hardware project, verifying logical schematic rules, physical design rules, schematic-to-layout domain reconciliation, board outline contour topology, and high-speed trace geometry.

## Arguments
- `kicad_project_dir`: Project directory containing project files.

## Step-by-Step Instructions

1. **Locate Design Files**:
   - Find `.kicad_pcb` and `.kicad_sch` files within the target project directory.

2. **Electrical Rules Check (ERC)**:
   - Run native KiCad ERC in isolated staging:
     `run_erc(schematic_path="<project_dir>/<project>.kicad_sch")`
   - Capture violations count, error levels, and unannotated pins.

3. **Topological Outline Validation**:
   - Validate board edge contour on `Edge.Cuts`:
     `validate_outline(pcb_path="<project_dir>/<project>.kicad_pcb")`
   - Confirm status is `"closed"` and `valid is True` (no open vertices or branches).

4. **Domain Reconciliation**:
   - Check parity between schematic and PCB layout:
     `reconcile_circuit(circuit_path="<project_dir>/<project>.kicad_pcb")`
   - Check for missing footprints, duplicate designators, value discrepancies, and unplaced symbols.

5. **Design Rules Check (DRC)**:
   - Run native KiCad DRC in isolated staging:
     `run_drc(pcb_path="<project_dir>/<project>.kicad_pcb")`
   - Analyze clearance violations, track-to-pad violations, and unrouted net items.

6. **Trace Geometry & Differential Pair Analysis**:
   - Compute trace length metrics and layer breakdown:
     `analyze_net_lengths(pcb_path="<project_dir>/<project>.kicad_pcb")`
   - If differential pairs are defined, evaluate length matching:
     `analyze_differential_pairs(pcb_path="<project_dir>/<project>.kicad_pcb", pairs=[["DP_P", "DP_N"]])`

7. **Compile Engineering Audit Report**:
   - Summarize verdicts for each stage (ERC, Outline, Reconcile, DRC, Trace Geometry).
   - If any stage fails, provide prioritized remediation instructions.

## Tool Calls
- `run_erc`
- `validate_outline`
- `reconcile_circuit`
- `run_drc`
- `analyze_net_lengths`
- `analyze_differential_pairs`

## Success Criteria
- ERC: 0 errors.
- Outline: Status `"closed"`, 0 branches, 0 self-intersections.
- Reconciliation: Status `"pass"`, 0 conflicting findings.
- DRC: Outcome `"pass"`, 0 violations, 0 unconnected items.
- All differential pairs reported as `"matched"` within tolerance.

## Failure Handling
- **DRC Clearance Violations**: Highlight offending net names and coordinates; advise track nudging or clearance rule adjustment.
- **Open Outline**: Pinpoint dangling vertex coordinates reported by `validate_outline` so the user can close the contour.
- **Reconciliation Mismatches**: Provide missing reference designator names to re-synchronize schematic to PCB via update netlist.
