# `src/routing` — Autorouting Harness & Trace Geometry Analysis

The `src/routing` module provides integration with the Freerouting engine via Specctra DSN/SES file exchanges and implements geometric analysis of PCB copper traces.

---

## Subsystems

1. **Specctra DSN / SES Roundtrip (`specctra.py`)**:
   - Converts unrouted or partially routed `.kicad_pcb` designs into the Specctra DSN (`.dsn`) format using `kicad-cli`.
   - Executes Freerouting headless.
   - Reads the generated Specctra session (`.ses`) and merges newly routed copper tracks, arcs, and vias back into the `.kicad_pcb`.

2. **Freerouting Harness (`freerouting.py`)**:
   - Discovers local or bundled `freerouting.jar` installations (`discover_freerouting_jar`).
   - Configures router options: routing passes, rip-up effort, optimization iterations, via costs, and plane layer designations.

3. **Trace Geometry Analysis (`trace_geometry.py`)**:
   - Computes total physical length and segment breakdown for all nets on the board.
   - Differential pair analysis: identifies matched net pairs (e.g., `D+`/`D-`, `TX+`/`TX-`), checks length skew against tolerance budgets, and verifies trace-to-trace intra-pair gap spacing.
   - Detects dangling stubs and unrouted airwires.

---

## Key Interfaces

- [`src.routing.specctra.roundtrip_routing`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/routing/specctra.py): Complete roundtrip: KiCad PCB → Specctra DSN → Freerouting → SES import → KiCad PCB.
- [`src.routing.trace_geometry.analyze_net_lengths`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/routing/trace_geometry.py): Returns length metrics and via counts for specified nets.
- [`src.routing.trace_geometry.analyze_differential_pairs`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/routing/trace_geometry.py): Verifies length matching and gap consistency across differential pairs.
