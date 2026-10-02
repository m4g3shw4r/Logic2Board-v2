# Logic2Board Modular Engineering Skills

This document defines the specialized technical skills and execution procedures governing the agent's actions across each phase of hardware engineering.

---

## 1. Skill: `sourcing`

- **Purpose**: Identify, compare, and select physical electronic components across multi-distributor inventories with verified pricing, stock levels, and manufacturing classifications.
- **When to Invoke**: Whenever new components must be selected, out-of-stock parts replaced, or a Bill of Materials (BOM) constructed.
- **Distributor Strategy**:
  - **LCSC**: First choice for Asian/turnkey SMT manufacturing (JLCPCB), common passives, Chinese domestic ICs, and budget-critical projects.
  - **Digi-Key / Mouser**: Authoritative sources for high-reliability components, industrial ICs, tight-tolerance passives, and automotive-grade chips.
  - **Octopart**: Global aggregator used when checking cross-distributor stock breadth or identifying alternative distributors when primary sources are out of stock.
- **Selection Heuristics**:
  - **JLCPCB Basic Preference**: When targeting JLCPCB assembly, always filter for `is_jlcpcb_basic == True` to avoid extended component feeder loading fees ($3/reel) and lead times.
  - **Minimum Stock Threshold**: Require at least $10\times$ the build quantity in stock (or minimum 100 units for passives) to guard against mid-procurement stockouts.
  - **Price Breaks**: Optimize for volume tiers ($1, 10, 100$) based on user design goals.
  - **Out-of-Stock Handling**: If the primary MPN is depleted, query the same electrical package and nominal rating via `search_components`, sort by stock descending, and confirm footprint compatibility via `reconcile_circuit`.
- **Inputs**: Component keywords, target MPN, electrical parameters (voltage, tolerance, package size), minimum stock count.
- **Outputs**: Selected `PartCandidate` record with verified MPN, manufacturer, datasheet URL, price tiers, and LCSC code.
- **Constraints**: Never assume a part is in stock without querying tools; never invent MPNs.

---

## 2. Skill: `schematic_design`

- **Purpose**: Capture logical circuit topology, enforce clean net labeling, and manage component symbols and properties in KiCad 10 format.
- **When to Invoke**: When creating or modifying circuits, adding functional sub-blocks (regulators, microcontrollers, filter banks), or preparing netlists.
- **Design Heuristics**:
  - **Component Selection**: Select passives in standard EIA footprints (0402, 0603, 0805 for hand/SMT soldering). Ensure capacitor voltage derating $\ge 2\times$ the operating rail.
  - **Net Naming Conventions**:
    - Power rails: `+3V3`, `+5V`, `+12V`, `VBUS`, `GND`.
    - Active-low signals: suffix with `_N` (e.g. `RESET_N`, `CS_N`).
    - Differential pairs: suffix with `_P` and `_N` (e.g. `USB_DP_P`, `USB_DM_N`).
    - Buses: bracket notation (e.g. `DATA[0..7]`).
  - **Power Symbols**: Use dedicated global power symbols from standard libraries; do not create arbitrary nets for supply rails.
  - **Unconnected Pins**: Explicitly place `no_connect` flags on intentionally unrouted symbol pins.
- **Inputs**: Circuit requirements, input/output voltage, load current, peripheral pinouts.
- **Outputs**: Validated `.kicad_sch` file or netlist string (`export_netlist`).
- **Constraints**: All schematics must pass `run_erc` with zero unaddressed errors before layout handoff.

---

## 3. Skill: `pcb_layout`

- **Purpose**: Place footprints, define board layer stackup, establish routing design rules, and route copper traces to satisfy signal and power integrity constraints.
- **When to Invoke**: During physical PCB placement, stackup configuration, trace routing, and copper pour generation.
- **Layout Rules & Heuristics**:
  - **Layer Stackup Defaults**:
    - 2-Layer: Top (Signal/Power), Bottom (Unbroken Ground Reference Plane).
    - 4-Layer (JLC04161H / standard): Layer 1 (Signal), Layer 2 (GND plane), Layer 3 (Power / Signal), Layer 4 (Signal / GND).
  - **Trace Width Rules**:
    - Low-speed signals: $0.15\text{ mm}$ to $0.2\text{ mm}$ (6–8 mil).
    - Power traces: Minimum $0.5\text{ mm}$ per $1\text{ A}$ (calculated via IPC-2152 for $10^\circ\text{C}$ rise).
    - Copper pours: $0.25\text{ mm}$ clearance to adjacent nets.
  - **Decoupling Capacitor Placement**: Place decoupling capacitors as physically close as possible to IC power pins. Route power pin $\to$ capacitor pad $\to$ via to ground plane to ensure minimum loop inductance.
  - **Ground Plane Strategy**: Maintain an unbroken solid ground plane under high-speed traces. Never cross split planes with high-speed signals or differential pairs.
- **Inputs**: `.kicad_pcb` file, board dimensions, layer count, design rule clearances.
- **Outputs**: Physical layout with placed footprints, routed tracks, vias, and closed `Edge.Cuts` contour.
- **Constraints**: Every layout must pass `validate_outline` and `run_drc`.

---

## 4. Skill: `verification`

- **Purpose**: Systematically audit circuit files across logical, physical, topological, and geometric domains.
- **When to Invoke**: At each milestone transition (schematic complete $\to$ layout; layout complete $\to$ routing; post-routing $\to$ release).
- **Execution Checklist**:
  1. **Topological Outline Validation (`validate_outline`)**: Verify board outline contour on `Edge.Cuts` forms a single closed loop with no self-intersections or branches.
  2. **Domain Reconciliation (`reconcile_circuit`)**: Prove that all schematic references, values, and footprint library IDs match physical board footprints with no missing or duplicate references.
  3. **Electrical Rules Check (`run_erc`)**: Run KiCad ERC to detect floating inputs, conflicting drivers, or unconnected power pins.
  4. **Design Rules Check (`run_drc`)**: Run native KiCad DRC to detect clearance violations, track-to-pad collisions, micro-slivers, and unrouted airwires.
  5. **High-Speed & Trace Geometry (`analyze_net_lengths`, `analyze_differential_pairs`)**: Measure trace lengths and differential pair skew tolerances.
- **Inputs**: PCB and schematic file paths.
- **Outputs**: Comprehensive verification status (`pass` / `fail`), violation counts, and actionable remediation steps.
- **Constraints**: Never ignore DRC warnings; investigate every item in isolated staging.

---

## 5. Skill: `autorouting`

- **Purpose**: Automate the routing of multi-net PCB boards using the Freerouting Specctra DSN/SES pipeline.
- **When to Invoke**: For non-critical digital interconnects, high-density escape routing, or rapid layout feasibility prototypes.
- **Freerouting Protocol**:
  - Always export Specctra DSN from clean, placed boards with defined design rules.
  - Run Freerouting in isolated staging copy (`run_freerouting`) with specified pass count (default: 10 passes).
  - Automatically refill copper zones after SES session import to eliminate false clearance violations.
  - Always follow autorouting with `run_drc` and `analyze_net_lengths` to verify routing completeness.
  - **Manual Routing Recommendation**: Critical analog traces, switching nodes (SW in buck/boost regulators), and impedance-controlled differential pairs should be manually routed before running autorouting on remaining digital signals.
- **Inputs**: Unrouted `.kicad_pcb` path, target output path, pass count, timeout.
- **Outputs**: Routed `.kicad_pcb` file and routing metrics (success, track counts, execution time).
- **Constraints**: Never overwrite the source unrouted board directly; always produce a new target or routed board.

---

## 6. Skill: `knowledge_lookup`

- **Purpose**: Retrieve authoritative, peer-reviewed hardware engineering guidelines and layout principles from the vector knowledge base.
- **When to Invoke**: When deciding track widths, bypass filter architectures, EMI shielding, thermal dissipation, or transmission line termination.
- **Query Formulation Guidelines**:
  - Use focused, concept-specific queries (e.g. `'decoupling capacitor placement high frequency'`, `'ground plane slot return path'`, `'buck converter switch node layout'`).
  - Set `min_score` to $0.4$ for high-relevance retrieval; reduce to $0.2$ if exploring broader background context.
  - Cite the retrieved textbook title, chapter, section, and page number in engineering responses to provide an audit trail for design decisions.
- **Inputs**: Technical query string, limit, score threshold.
- **Outputs**: List of cited textbook excerpts with bibliographic metadata.
- **Constraints**: Do not hallucinate citations; only cite chunks returned by `search_knowledge_base`.

---

## 7. Skill: `evidence`

- **Purpose**: Construct tamper-evident, cryptographic evidence manifests binding design inputs, tools, intermediate plans, and final deliverables.
- **When to Invoke**: Upon completion of any design milestone, component change, or verification pass before final sign-off.
- **Manifest Requirements**:
  - Capture source and artifact SHA-256 hashes.
  - Include verification outcomes (`drc_result`, `reconcile_result`, `outline_result`).
  - Record environment parameters (KiCad version, timestamp, tool versions).
- **Inputs**: Input files, output files, tool execution results.
- **Outputs**: `EvidenceManifest` JSON document written to the project audit directory.
- **Constraints**: Manifest IDs must be cryptographically deterministic based on canonical payload hashes.


## Knowledge Base Maintenance

When the user adds files to \`books/\`, run \`l2b update-kb\` to sync.
When the user asks "what do I know about X", use \`l2b lookup\` or the
\`search_knowledge_base\` MCP tool. Report citations with book title and page.

## Component Library

Before proposing schematic work or using a part, ALWAYS use the `l2b lib-acquire` command or `acquire_component` MCP tool to download its datasheet, symbol, and footprint to the local library. Verify the provenance of generated assets.
