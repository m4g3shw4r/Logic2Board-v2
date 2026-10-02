---
name: autoroute
description: Runs the Freerouting autorouter pipeline with Specctra DSN export, SES import, zone refill, and DRC verification
arguments:
  - name: pcb_path
    description: Path to unrouted .kicad_pcb file
    required: true
  - name: passes
    description: Maximum autorouting passes (default: 10)
    required: false
  - name: output_path
    description: Destination path for routed .kicad_pcb (optional, defaults to <stem>.routed.kicad_pcb)
    required: false
---

# Workflow: `/autoroute`

## Purpose
Execute an automated PCB routing cycle using Freerouting and KiCad's Specctra bridge. The workflow guarantees that source boards are never modified in place, exports clean DSN geometries, runs the multi-pass autorouter in isolated staging, imports the resulting SES session, refills copper pours, and performs post-routing DRC.

## Arguments
- `pcb_path`: Path to input `.kicad_pcb` board with placed components and ratsnest.
- `passes`: Number of routing optimization passes (default: 10).
- `output_path`: Optional destination path for routed board.

## Step-by-Step Instructions

1. **Pre-Routing Validation**:
   - Check system info and verify Freerouting availability:
     `design_info()`
   - Validate board outline topology:
     `validate_outline(pcb_path="<pcb_path>")`
   - If outline is invalid, stop and alert user before launching routing.

2. **Execute Autorouting Pipeline**:
   - Launch isolated roundtrip routing:
     `run_freerouting(pcb_path="<pcb_path>", output_path="<output_path>", passes=<passes>, timeout_seconds=180)`
   - The engine will:
     - Export Specctra DSN to isolated staging directory.
     - Execute Freerouting JAR with user-specified pass limit.
     - Import completed Specctra SES session back into board copy.
     - Refill all copper zones to prevent false clearance violations.
     - Run KiCad DRC on the routed board.

3. **Analyze Post-Routing Geometry**:
   - Measure routed copper length and per-layer distribution:
     `analyze_net_lengths(pcb_path="<output_path>")`
   - Run post-routing DRC check:
     `run_drc(pcb_path="<output_path>")`

4. **Report Routing Results**:
   - Present summary of routed nets, total track length, via count, and DRC clearance status.

## Tool Calls
- `design_info`
- `validate_outline`
- `run_freerouting`
- `analyze_net_lengths`
- `run_drc`

## Success Criteria
- Routing completed within timeout.
- Valid output `.kicad_pcb` generated at destination path.
- 0 unrouted nets / airwires remaining.
- DRC reports 0 clearance violations.

## Failure Handling
- **Freerouting Not Installed**: If `freerouting_available` is False, provide installation instructions (`~/tools/freerouting/freerouting.jar`).
- **Unrouted Airwires Remaining**: Recommend increasing `passes`, relaxing clearance rules, or manually escaping dense BGA/QFN pins.
- **Process Timeout**: Advise reducing pass count or breaking the board into hierarchical routing passes.
