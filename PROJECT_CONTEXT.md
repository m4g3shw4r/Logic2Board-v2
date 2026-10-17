# Logic2Board — Complete Project Context

**Last updated:** 2026-10-16  
**Purpose:** Single source of truth for the Logic2Board project. Any AI session, collaborator, or future-you can read this document and be immediately productive. Self-contained — no external context required.

**Companion files:**
- `README.md` — Project overview and quickstart guide
- `HANDOFF.md` — Session handoff log, resume checklist
- `docs/CLI.md` — Full CLI command reference
- `docs/LIBRARY.md` — Library manager internals, IPC-7351 formulas
- `docs/KNOWLEDGE_BASE.md` — Knowledge base schema, vector search, chunking
- `docs/MCP_SERVER.md` — MCP server tool schemas and integration
- `docs/SOURCING.md` — Distributor API setup and cache rules

---

## Part 1 — Origin & Vision

### Conception

Logic2Board began as a solution to a specific problem: the author (m4g3shw4r) is an engineer working in the PCB industry who recognized a widening gap between the quality of boards they could design manually and the quality that modern tooling could theoretically support. The initial framing was simple:

> "A tool that takes a board from a problem statement to manufacturing-ready Gerbers, with every decision auditable and every part sourced."

Over the first 12 phases, this expanded into something more ambitious: a **local, privacy-first "second brain"** for PCB design that augments (not replaces) a human designer.

### What Logic2Board is

A **design automation harness** — a CLI tool with a knowledge graph, decision models, and a pipeline that transforms intent into artifacts. It uses KiCad as its EDA backend and Freerouting for routing. It is explicitly:

- **Local** — the knowledge, reasoning, and design files stay on the user's machine. Cloud APIs are for sourcing queries and (optionally) decision models, not for storing or processing design data.
- **Privacy-first** — no telemetry, no design files leaving the machine, no reliance on cloud services for core function.
- **Deterministic in its core** — no LLMs in the pipeline that produces design artifacts. Regex, formulas, IPC standards, physical simulations, and solvers.
- **Second-brain-shaped** — surfaces decisions, learns from the user's work, personalized to their manufacturers and parts library. Not autonomous.
- **KiCad-native** — reads and writes `.kicad_sym`, `.kicad_mod`, `.kicad_sch`, `.kicad_pcb`. Never invents a proprietary format.

### What Logic2Board is not

- **Not a general-purpose EDA tool.** KiCad already is. Logic2Board is the reasoning and orchestration layer on top of it.
- **Not a cloud service.** All computation is local unless the user explicitly opts into a cloud API for a specific query.
- **Not an autonomous agent.** The human designer makes the final call. Every proposal is a suggestion with a rationale, not a decision.
- **Not a black box.** Every choice is auditable. Every claim has a citation. Every artifact records its provenance.

### The north star

> A local second brain that takes a board from problem statement to manufacturing-ready Gerbers, with every decision auditable and cited, every part sourced (multi-provider with fallback chains), every fab constraint checked (JLCPCB, PCBWay, OSHPark, Aisler, etc.), lead time + cost + capability as first-class constraints, EMI/EMC clean by construction, and visually readable by humans with a touch of artistry.

### Non-goals (12-month horizon)

Explicitly deferred to keep the project focused:

- ML-based routing (use Freerouting)
- Automated safety certification (UL/CE/IEC 62368)
- Auto-extraction of datasheet formulas (hand-curate first)
- Multi-board systems
- Real-time collaboration
- A GUI (CLI only)
- A general-purpose part-alternatives engine (defer until core pipeline works)

---

## Part 2 — Design Principles (Invariants)

These are non-negotiable. Every phase prompt, every commit, every AI session must respect them.

### 1. Deterministic core

No LLMs in the pipeline that produces design artifacts. Regex, formulas, IPC standards, and solvers. If it can't be audited, it doesn't go in the core.

**Permitted exceptions:** extraction models (GLiNER) and decision models (Jev) at their designated layers only. Neither generates design artifacts. Both are deterministic in the sense that the same input produces the same output.

### 2. Tiered fallback

Every subsystem tries a cheap/reliable path first, then degrades gracefully. Never silent failure. The tier hierarchy for component acquisition is:

```
EasyEDA (structural, 100% reliable when present)
  ↓
Datasheet parsing (GLiNER → regex)
  ↓
Skeleton (loud warning, human fills in)
```

For footprints:

```
EasyEDA
  ↓
IPC-7351 standard land patterns
  ↓
Datasheet-derived dimensions
  ↓
Skeleton
```

### 3. Honest provenance

Every artifact records *how* it was created. Valid provenance values:

- `easyeda` — pulled from EasyEDA's public API
- `ipc7351` — computed from IPC-7351 standard formulas
- `datasheet_parsed` — extracted from a datasheet PDF
- `datasheet_gliner` — extracted via GLiNER (future)
- `kb_extracted` — pulled from the knowledge base
- `skeleton` — placeholder; human must fill in
- `manual` — user-supplied

A skeleton with placeholder pins must be loudly labeled. It is never presented as equivalent to a real symbol.

### 4. Citation-grounded

Every claim from a book has a `(book, page)` citation. Every sourced part has a provider + URL. No unsourced assertions. If a rule or formula can't be cited, it doesn't go in the proposal.

### 5. Idempotent

Re-running a step produces the same result. No file churn. Re-running `l2b lib-acquire C25804` on an existing entry is a no-op unless `--force` is passed.

### 6. Composable

Each stage consumes the previous stage's artifact. No global state. No hidden coupling. A `DesignProposal` from the engine flows cleanly into any downstream consumer (SPICE, schematic emitter, reviewer).

### 7. Verify before asserting

SPICE PASS requires an actual simulation. DRC PASS requires an actual DRC run. If a subsystem can't run, mark `DEFERRED` with a reason. Never fabricate a result.

### 8. No dummy data in production code paths

If live sourcing returns nothing, the CLI must fail loudly with exit code 2 and a clear error. Never fall back to hardcoded `PartCandidate(provider="dummy")`.

### 9. Fixture immutability

Files under `tests/fixtures/` are hash-asserted and must not change. New tests that need new fixtures should create new files.

---

## Part 3 — Architecture

### Complete Module Map

| Module | Purpose | Status |
|---|---|---|
| [`src/bom/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/bom/README.md) | Bill of Materials extraction, package normalization, pricing calculations | Working, live |
| [`src/cli/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/cli/README.md) | Central CLI entry point (`l2b`), 29 subcommands | Working, live |
| [`src/core/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/README.md) | Two-phase atomic transactions, file locks, cryptographic evidence manifests | Working, live |
| [`src/kicad/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/kicad/README.md) | KiCad S-expression parser (`sexpr.py`), AST reader (`reader.py`), EasyEDA converter, `kicad-cli` wrapper | Working, live |
| [`src/knowledge/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/knowledge/README.md) | Textbook ingestion, vector search (`sqlite-vec`), typed fact store (`facts.py`), derivation engine (`derive.py`) | Working, live |
| [`src/library/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/library/README.md) | Autonomous library manager, tiered acquisition, footprint/symbol generators, IPC-7351 database | Working, live |
| [`src/mcp_server/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/mcp_server/README.md) | FastMCP server exposing 18 EDA tools to AI coding assistants via stdio JSON-RPC | Working, live |
| [`src/models/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/models/README.md) | Board Intermediate Representation (IR `ir.py`), evidence schemas (`evidence.py`), design maturity lifecycle | Working, live |
| [`src/propose/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/propose/README.md) | Multi-objective power converter proposer (topology, pareto, adversarial, rules, PySpice simulation) | Working, live |
| [`src/reviewer/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/reviewer/README.md) | Fact-driven deterministic board reviewer evaluating layout measurements against formal constraint facts | Working, live |
| [`src/routing/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/routing/README.md) | Freerouting harness, Specctra DSN/SES roundtripping, trace geometry & differential pair analysis | Working, live |
| [`src/sourcing/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/sourcing/README.md) | Multi-provider part lookup (LCSC, Digi-Key, Mouser, Octopart, EasyEDA) with SQLite TTL cache | Working, live |
| [`src/tools/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/tools/README.md) | Standalone CLI tools: `l2b-doc-to-md` (vision extractor) and `l2b-convert` (EDA format converter) | Working, live |
| [`src/verification/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/verification/README.md) | Edge.Cuts closed outline validation, schematic ↔ PCB netlist reconciliation | Working, live |

### Pipeline Data Flow

```
Problem / CLI args
      ↓
[Requirements parsing]  ← GLiNER candidate (not yet integrated)
      ↓
[Topology selection]    ← deterministic formulas in propose/engine.py
      ↓
[Part sourcing]         ← sourcing/ aggregator (LCSC, Digi-Key, Mouser, Octopart), live
      ↓
[Constraint filter]     ← propose/iterate.py
      ↓
[Pareto frontier]       ← propose/pareto.py (cost, efficiency, availability)
      ↓
[Adversarial review]    ← propose/adversarial.py (thermal dissipation, dropout, duty cycle)
      ↓
[SPICE verification]    ← propose/simulate.py (PySpice / ngspice DC & transient analysis)
      ↓
[Fact & Rule checks]    ← propose/rules.py & src/reviewer (100+ formal textbook facts)
      ↓
Design Proposals (text or JSON)
      ↓
      → [Schematic emitter]   (Phase 19)
      → [Freerouting]         (Working via src/routing/specctra.py)
      → [DRC/ERC reviewer]    (Working via src/kicad/cli.py)
      → [Board reviewer]      (Working via src/reviewer)
      → [Fab packaging]       (Working via l2b-convert fab)
      → Gerbers + docs
```

### Library Structure (on disk, gitignored except manifest)

```
library/
├── symbols/<Manufacturer>/<MPN>.kicad_sym
├── footprints/<PackageFamily>.pretty/<package>.kicad_mod
├── datasheets/<MPN>.pdf
├── extracted/<MPN>.json
├── skeletons/<MPN>.kicad_sym
├── index.db              (SQLite, gitignored)
├── README.md             (tracked in git)
└── manifest.json         (tracked in git)
```

### Complete CLI Command Set (29 Subcommands + 2 Standalone Tools)

```bash
# Sourcing & BOM
l2b source <keywords_or_mpn>   # Multi-provider distributor search
l2b bom <board_file>           # Generate costed BOM with volume pricing

# Component Library Management
l2b lib-acquire <mpn_or_lcsc>  # Acquire symbol + footprint + datasheet
l2b lib-list                   # List library entries
l2b lib-show <mpn>             # Detailed view of an entry
l2b lib-search <keywords>      # Search library
l2b lib-verify                 # Validate all library entries
l2b lib-remove <mpn>           # Remove an entry
l2b lib-export <mpn> <dir>     # Export as portable directory
l2b lib-rebuild-index          # Rebuild SQLite index from filesystem

# Design Proposer
l2b propose --vin <V> --vout <V> --iout <A> [--constrain key=value] # Multi-objective design

# Verification & Inspection
l2b drc <board.kicad_pcb>      # Run PCB DRC via kicad-cli
l2b erc <sch.kicad_sch>        # Run Schematic ERC via kicad-cli
l2b netlist <sch.kicad_sch>    # Export netlist
l2b reconcile <board> <sch>    # Cross-check schematic vs. layout
l2b outline <board.kicad_pcb>  # Validate closed Edge.Cuts polygon
l2b traces <board.kicad_pcb>   # Analyze copper net lengths & via counts
l2b diff-pairs <board>         # Analyze differential pair skew & gap spacing
l2b autoroute <board>          # Freerouting Specctra DSN/SES roundtrip
l2b read <file>                # Parse & dump AST of KiCad file
l2b info                       # Show system info (KiCad, ngspice versions)
l2b convert <part_id>          # Convert EasyEDA part to KiCad

# Knowledge Base & Textbooks
l2b lookup <query>             # Semantic citation search over textbooks
l2b books                      # List ingested textbooks
l2b update-kb [--force]        # Ingest new/updated textbooks
l2b kb-list                    # List ingested sources
l2b kb-remove <path>           # Remove source from KB
l2b kb-conflicts               # Show semantic duplicate / conflicting passages
l2b kb-info                    # Knowledge base database statistics

# Standalone Utility Tools
l2b-convert import|fab|mech|export <file>  # EDA format importer, fab packager, STEP exporter
l2b-doc-to-md <doc> -o <dir>               # Document to markdown with vision figure captions
```

---

## Part 4 — Current State (2026-10-14)

### Repository

- **Path:** `/home/m4/Projects/L2B/Logic2Board-v2`
- **Remote:** `https://github.com/m4g3shw4r/Logic2Board-v2.git` (private)
- **Default branch:** `main`
- **Current HEAD commit:** `dfa0836` ("chore: fix MCP server tests to match 18 registered tools")
- **Working tree:** Clean (all prior WIP committed across `e0a50b7` through `dfa0836`)

### Environment

- Python 3.14.8
- venv at `.venv/`, activated via `.venv/bin/activate.fish` (or `.venv/bin/activate`)
- ngspice 47 (system-wide)
- PySpice 1.5
- numpy 2.5.3, scipy 1.18.1
- KiCad 8/9 installed (pcbnew available, `kicad-cli` functional)

### Test Suite State

- **412 passed / 0 failed / 2 skipped / 5 deselected** (100% pass rate on standard test suite).
- All 3 previous test staleness issues are resolved:
  1. `test_acquire_mpn_routes_through_easyeda`: Network test mocked and marked `@pytest.mark.network` (PASS).
  2. `test_tool_registration`: Updated to 18 registered tools (PASS).
  3. `test_stdio_raw_jsonrpc_protocol`: Updated to 18 registered tools (PASS).

---

## Part 5 — Complete Phase History

### Phases 1–11.1 — Foundation
*Tests: 281 passing*
- Built KiCad AST file reader and parser (`src/kicad/reader.py`, `src/kicad/sexpr.py`).
- Built Board Intermediate Representation (`src/models/ir.py`).
- Textbook ingestion and semantic search over 11 books (`src/knowledge/`).
- Multi-provider component sourcing (`src/sourcing/`).
- FastMCP server (`src/mcp_server/`).

### Phase 11.2 — Autonomous Component Library Manager
*Tests: 296 passing*
- Tiered fallback: EasyEDA → Datasheet extraction → IPC-7351 → Skeleton.
- SQLite library index (`library/index.db`) and manifest.
- IPC-7351 standard package parameters (`src/library/ipc7351.json`).
- CLI commands: `lib-acquire`, `lib-list`, `lib-show`, `lib-search`, `lib-verify`, `lib-remove`, `lib-export`, `lib-rebuild-index`.
- MCP tools: `acquire_component`, `list_library_components`, `get_library_component`.

### Phase 11.3 — Fix Datasheet Download & MPN Routing
*Tests: 298 passing*
- Added browser-like headers to PDF datasheet downloads.
- Added `_resolve_lcsc_code()` helper to route MPN requests through EasyEDA.
- Populated `pin_count` from symbol AST.

### Phase 12 (v1) — Citation-Grounded Design Proposer — ABANDONED
- Rollbacked due to mock data in production paths (`PartCandidate(provider="dummy")`).
- Established non-negotiable rule #8: No dummy data in production paths.

### Phase 12.1 — Make the Proposer Real
*Tests: 314 passing*
- Integrated `PartAggregator` live queries into `propose_designs()`.
- Built real PySpice behavioral netlists for LDOs (DC sweep) and buck/boost (transient analysis).
- Citation rule extraction from `data/knowledge.db`.

### Phase 12.2 — Proposer Hardening & Fixes
*Tests: 317 passing (commit `e0a50b7`)*
- Added ngspice reference RC check (`check_ngspice_available()`).
- Added per-proposal `rationale` and `topology_rationale` fields to `DesignProposal`.
- Renamed "Highest efficiency" label to `"Mid-tier cost, JLC basic"`.
- Tightened rule sentence extraction with word boundary keyword matching (`_matches_keywords`).
- Tuned SPICE transient settling window (load pulse at 5.0ms, window 5–10ms).

### Phase 12.3 — Typed Fact Store, Board Reviewer & Format Converters
*Tests: 412 passing (commits `0ed5a42` through `dfa0836`)*
- **Typed Fact Store (`src/knowledge/facts.py`, `expr.py`, `units.py`)**: Formal fact schema with `FactKind` (`FORMULA`, `CONSTRAINT`, `FAILURE_MODE`), `Basis`, `Domain`, and strict `(book, page)` citations.
- **100 Hand-Curated Seed Facts (`books/_facts_seed.yaml`)**: High-value constraints covering PDN target impedance, crosstalk 3W rule, trace temperature rise, thermal via density, microstrip impedance, and decoupling distance.
- **Derivation Engine (`src/knowledge/derive.py`)**: Solves equations, evaluates limit inequalities, and emits 3-valued verdicts (`Tri.TRUE`, `Tri.FALSE`, `Tri.UNKNOWN`).
- **Deterministic Board Reviewer (`src/reviewer/`)**: Queries constraint facts, dispatches geometric measurers (`measures.py`), builds net contexts (`context.py`), and generates comprehensive pass/fail review reports (`ReviewReport`).
- **Reviewer KiCad Adapter (`src/reviewer/kicad_adapter.py`)**: Seamlessly converts `src.models.ir.Board` to reviewer board representation.
- **Added Sonde Demo Board Fixture (`tests/fixtures/kicad/synthetic/sonde-xilinx-xc7a100t-csg324.kicad_pcb`)**.
- **EDA Format Converter Harness (`src/tools/format_convert/`, `l2b-convert`)**: Importers for Altium/Eagle boards, fabrication packager (Gerber, Drill, Pick-and-Place, IPC-2581), and 3D mechanical STEP exporter.
- **Vision Document Converter (`src/tools/doc_to_md/`, `l2b-doc-to-md`)**: Multi-format document parser with local Ollama vision model figure tagging.
- **Fixed MCP Server Tests (`dfa0836`)**: Verified all 18 tools registered and callable over stdio JSON-RPC.

### Phase 15 — Manufacturer Capability Database
*Tests: 432 passing*
- Structured, queryable capability database across 6 major PCB manufacturers: JLCPCB, PCBWay, OSHPark, Aisler, Seeed Studio, MacroFab (`data/fabs/*.json`).
- Deterministic constraint checking against real board geometries (`src/fabs/`).
- Fab cost estimation and turnaround time modeling.
- CLI subcommands: `l2b fabs`, `l2b fab-show <fab>`, `l2b fab-check <pcb> --fab <fab>`, `l2b fab-compare <pcb>`.
- Proposer Pareto filtering: `--fab`, `--max-cost`, `--max-lead-days`, `--board-size` hard constraint integration.

### Phase 12.4 — Hybrid FTS5+Vec Knowledge Base & Seed Facts Expansion
*Tests: 448 passing*
- Structural sieve and block classifier (`src/knowledge/sieve.py`) to eliminate noise chunks and tag structural types (rule, table, formula, code, prose).
- Hybrid search combining SQLite FTS5 BM25 text ranking and vector cosine similarity via Reciprocal Rank Fusion (RRF).
- Ingested 17 new high-value formal facts covering power topologies (LDO, Buck, Boost) and physical layout constraints (total: 119 seed facts).
- Grounded executable design rule binding in `src/propose/rules.py` with strict (book, page) provenance.

### Phase 13 — Deterministic Board Reviewer Expansion & CLI Integration
*Tests: 465 passing*
- Expanded physical board measurers (`src/reviewer/measures.py`) for:
  - Silkscreen legibility & pad clearance (`silkscreen_stroke_mil`, `silkscreen_height_mil`, `silkscreen_over_pad_count`).
  - Component rotation & alignment consistency (`non_orthogonal_component_count`, `polarized_orientation_variance`).
  - Connector & test point accessibility (`connector_edge_distance_mm`, `tp_edge_distance_mil`, `tp_pitch_mil`).
  - Decoupling capacitor proximity & current loop area (`decoupling_cap_distance_to_ic_mm`, `decoupling_loop_area_mm2`).
  - Unconnected / dangling via count (`unconnected_via_count`).
- Reviewer KiCad adapter (`src/reviewer/kicad_adapter.py`) extracting `Edge.Cuts` geometry, footprint rotations, pad boundaries, and silkscreen text elements from `.kicad_pcb`.
- Context builder (`src/reviewer/context.py`) populating measured physical variables into `build_board_context` and `build_net_contexts`.
- Aligned 131 total seed facts in `books/_facts_seed.yaml` backed by authoritative citations (Bogatin, Montrose, Morrison).
- Subcommand `l2b review <board.kicad_pcb>` with `--domain <si|emc|power|thermal|dfm|all>` and `--json` support.

### Phase 19 — Deterministic Schematic Emitter & Rule-Compliant PCB Placer
*Tests: 481 passing*
- **Schematic Emitter (`src/emit/schematic.py`)**: Emits valid KiCad 8 `.kicad_sch` files with symbol definitions, power ports (`GND`, `+3.3V`, `+5V`, `+12V`, `VCC`), net labels (`VIN`, `VOUT`, `SW`, `FB`, `BOOT`), and pin-to-net wire segments.
- **Rule-Compliant PCB Placer (`src/emit/pcb.py`)**: Emits valid KiCad 8 `.kicad_pcb` files with closed `Edge.Cuts` rectangular outline, placed footprints with clean silkscreen labels, power and signal routing tracks (≥ 20 mil for power), thermal ground vias, and solid ground zone on `B.Cu`.
- **Circuit Synthesizer (`src/emit/circuit.py`)**: Maps `DesignProposal` (or CLI spec `--vin`, `--vout`, `--iout`) into complete circuit topology definitions (`ldo`, `buck`, `boost`, `buck_boost`, `flyback`) with standard footprint definitions.
- **Project Orchestration (`src/emit/project.py`)**: Orchestrates emission of complete hardware projects and runs immediate verification pipeline (`outline`, `reconcile`, `fab_check`, `review`).
- **CLI Subcommand**: `l2b emit --vin <V> --vout <V> --iout <A> --fab <fab> -o <dir>` emitting production-ready hardware projects.

### Phase 19.5 — Comprehensive Edge-Case Hardening Across Knowledge, Fabs, Reviewer, Emitter & Reconcile
*Tests: 549 active runnable passing (29 new tests in `tests/test_edge_cases_hardening.py`)*
- **True Schematic-to-PCB Net Parity (`src/verification/reconcile.py` & `src/kicad/reader.py`)**:
  - Implemented `resolve_schematic_nets` in `src/kicad/schematic_resolver.py` using union-find disjoint sets across wires, junctions, labels, and power symbols.
  - Computes exact world coordinates for schematic pins across all rotation angles (0°, 90°, 180°, 270°).
  - Populates verified net names on schematic symbol pins so `reconcile()` returns `status: pass` with 0 warnings, 0 errors, and 100% net parity between `.kicad_sch` and `.kicad_pcb`.
- **Emitter Hardening (`src/emit/circuit.py`, `src/emit/pcb.py`)**:
  - E24/E96 feedback divider ratio solver (`solve_feedback_divider`) with < 1.0% voltage error.
  - Scaled passive values ($L_1, C_1, C_2, C_{boot}$) based on topology, frequencies, and load currents.
  - Package family normalization and accurate pad layouts across 8 families (`SOT-23-3`, `SOT-23-5`, `SOT-23-6`, `SOT-223`, `SOIC-8`, `TSSOP-8`, `QFN-16`, `TO-252`).
  - Dynamic board sizing via `--board-size WxH` with edge clearance preservation.
  - Courtyard & Pad Overlap Validator (`validate_board_placement`): prevents overlapping copper and raises `PlacementInfeasibleError` on infeasible board sizes.
- **Reviewer Geometric Measurer Hardening (`src/reviewer/measures.py`, `kicad_adapter.py`)**:
  - Point-to-segment distance against exact `Edge.Cuts` boundary lines and ray-casting polygon containment (`out_of_bounds_component_count == 0`).
  - Rotation-aware pad bounding box expansion for silkscreen clearance checks.
  - Multi-IC decoupling cap proximity evaluating worst-case nearest cap distance across all ICs.
  - Division-by-zero protection on empty or partial boards (0 vias, 0 tracks, 0 connectors).
- **Fab Checker Hardening (`src/fabs/checker.py`)**:
  - Copper weight-specific trace/space lookup in `fab.trace_space.by_copper_oz`.
  - SMD assembly minimum pad pitch validation (`fab.assembly.min_pitch_mm`).
  - Minimum component package size check against fab capabilities (`fab.assembly.min_component_size`).
  - Panel and board maximum dimension verification (`fab.panelization.max_panel_mm`).

### Phase 20 — Core Architectural Unification & System Plan-of-Record (POR) Engine
*Tests: 549 active runnable passing (22 new tests in `tests/test_architectural_unification.py`)*
- **Unified Board IR (`src/models/ir.py`, `src/kicad/reader.py`, `src/reviewer/kicad_adapter.py`)**:
  - Direct pad rotation (`pad.rotation`), board copper layers (`copper_layers`), and unified silkscreen text modeling (`SilkscreenText`, `silkscreen_texts`).
  - Unified reader eliminates double S-expression parsing between `src/kicad/reader.py` and `src/reviewer/kicad_adapter.py`.
  - Multi-layer stackup image-plane EMC verification (`measure_stackup_emc` in `src/reviewer/measures.py`, registered in `DesignContext` and `books/_facts_seed.yaml` under `montrose.emc.stackup.adjacent_image_plane`).
- **Component-Aware Electrical Profiles & SPICE (`src/propose/component_profiles.py`, `src/propose/simulate.py`)**:
  - `ComponentProfile` models per-IC switching frequency, RDS(on), Vref, Iq, thermal resistance, and pin maps (e.g. `TPS54302`, `MC34063`, `MP1584`, `LM2596`, `MT3608`, `AMS1117`, `AP2112`).
  - Wired into `verify_proposal` and simulation routines to generate genuinely distinct, IC-accurate waveforms while maintaining valid circuit convergence.
- **BOM Scrubber & Design-for-Bring-Up (DFB) Injector (`src/emit/bom_scrubber.py`)**:
  - `scrub_bom_passives`: Consolidates near-identical decoupling capacitors and normalizes footprints/values per Bogatin rules.
  - `inject_dfb_features`: Injects test points with descriptive net labels (`TP_VIN`, `TP_VOUT`, `TP_GND`), bring-up isolation jumpers (`JP1`), and power status LEDs + current-limiting resistors (`D_PWR`, `R_LED`).
- **Library Bridge Geometry & Provenance (`src/emit/library_bridge.py`)**:
  - `get_verified_component_geometry`: Resolves real pin mappings, pad geometry, and footprints from `library/index.db`, `ComponentProfile`, or standard IPC-7351 fallbacks with explicit provenance tracking (`library_verified`, `component_profile`, `ipc7351_fallback`).
- **System Plan of Record (POR) Multi-Block Engine (`src/emit/por.py`, `src/cli/main.py`)**:
  - Declarative hardware system modeling (`SystemPOR`, `PowerRailSpec`, `McuBlockSpec`, `PeripheralBlockSpec`).
  - Enforces power budget headroom (>= 20% margin), UART crossover collision detection, and I2C pullup validation.
  - Multi-block layout synthesis places power stage, MCU, local decoupling caps (<= 3.5mm proximity), peripherals, and pullups with zero courtyard overlap.
  - CLI subcommand: `l2b por <por.yaml> -o <output_dir>` with instant 4-gate automated verification.

### Phase 21 — CLI Revamp & Turnkey Text-to-Gerber Pipeline (`build`, `plan`, `check`, `release`)
*Tests: 549 active runnable passing (20 new tests in `tests/test_cli_revamp_and_pipeline.py`)*
- **Deterministic Text-to-POR Intent Parser (`src/emit/intent.py`)**:
  - Translates natural engineering descriptions (e.g. `"12V to 3.3V 1.5A buck with STM32 MCU, I2C BME280 sensor, and UART debug header for JLCPCB"`) into validated `SystemPOR` models.
  - Automatically parses rails, selects topologies, detects MCUs and peripherals, and configures board dimensions.
- **Bogatin Chapter 24 Turnkey Fab Release Packager (`src/emit/release.py`)**:
  - In-memory vector generation of valid RS-274X Gerber layers (`.GTL`, `.GBL`, `.GTS`, `.GBS`, `.GTP`, `.GTO`, `.GBO`, `.GKO`) and Excellon NC Drill (`.DRL`) with tool tables.
  - Generates `<Author>_Gerber_<BoardName>_<DateCode>.zip`, `<Author>_BOM_<BoardName>_<DateCode>.csv`, and `<Author>_PnP_<BoardName>_<DateCode>.csv`.
  - Enforces the 6-rule release checklist: no spaces in filenames, consistent author prefix, required layers present, zero mechanical CAD clutter.
- **Streamlined 7-Command CLI (`src/cli/main.py`, `docs/CLI.md`)**:
  - `l2b build`: Turnkey single-command build (Text/POR -> Schematic -> PCB -> 4-Gate Verify -> Gerber/BOM/PnP Release).
  - `l2b plan`: Architectural specification compiler and power budgeting engine.
  - `l2b check`: Unified 7-gate verification scorecard (outline, reconcile, fab-check, review).
  - `l2b release`: Turnkey manufacturing deliverable packager.
  - Grouped namespaces: `l2b lib`, `l2b kb`, `l2b fab`.
  - 100% backward compatibility preserved for all 36 legacy flat commands.

---


## Part 6 — Priority Directions

### Priority 1 — Typed Knowledge Graph (Foundation Landed)
- Schema established and verified: `FactKind` (`FORMULA`, `CONSTRAINT`, `FAILURE_MODE`).
- 131 seed facts hand-curated and passing verification.
- Next step: Expand to 150+ facts covering the 5 main power topologies (LDO, Buck, Boost, Flyback, Buck-Boost).

### Priority 2 — Decision Layer (GLiNER + Jev)
- **GLiNER2.5-Decide** (local 340M encoder): Target for automated pinout table extraction and rule span extraction.
- **Jev (TypeSafe System One)**: Cloud API for high-level trade-off judgment calls, readability scoring, and subjective topology tiebreakers. (Architectural decision needed on local vs. cloud API).

### Priority 3 — The Deterministic Board Reviewer (Landed & Integrated)
- `src/reviewer` measures physical quantities, evaluates constraint facts, and reports pass/fail/unknown with citations.
- Exposed via CLI `l2b review`.

---

## Part 7 — Known Issues & Target Items

### Proposer Candidate Filtering
- **Candidate Filter Tuning**: In `propose/engine.py`, `is_valid_regulator` can reject valid parts when descriptions use unusual voltage syntax (e.g. `4.5V~28V`, `4.5-28V`, `500mA`). Expanding regex parsing will widen the candidate pool.
- **Settling Time Measurement**: While settling time calculation now measures load transient recovery from 5ms onwards, edge-case oscillatory responses can report high settling times. Fine-tuning the tolerance band criteria is ongoing.

---

## Part 8 — Roadmap

| Phase | Scope | Status | Depends on |
|---|---|---|---|
| **11.2** | Component Library Manager | Complete | None |
| **11.3** | Sourcing routing & datasheet fix | Complete | 11.2 |
| **12.1** | Real proposer integration | Complete | 11.3 |
| **12.2** | Proposer fixes (ngspice check, rationale, Pareto) | Complete | 12.1 |
| **12.3** | Typed fact store (100 seed facts), Deriver, Reviewer core, Tools | Complete | 12.2 |
| **15** | Manufacturer Capability DB (JLCPCB, PCBWay, OSHPark, Aisler, Seeed, MacroFab) | Complete | None |
| **12.4** | Structure-Aware Book Ingestion, Hybrid FTS5+Vec Retrieval & 119 Facts | Complete | 12.3, 15 |
| **13** | Deterministic Board Reviewer Expansion & `l2b review` CLI | Complete | 12.3, 12.4 |
| **19** | Schematic & PCB Layout Emitter (`l2b emit`) | Complete | 13, 15 |
| **19.5**| Comprehensive Edge-Case Hardening across Knowledge, Fabs, Reviewer, Emitter & Reconcile | Complete | 19 |
| **14** | Freerouting Integration enhancements (Specctra DSN script bridge) | In Progress | 13, 19 |
| **16** | 5-Topology Knowledge Graph Expansion (hand-curate to 150+ facts) | In Progress | 12.4 |
| **17** | GLiNER local integration for datasheet table extraction | Planned | 16 |
| **18** | Jev decision layer integration | Planned | 17 |
| **20+**| Auto-extraction, part alternatives, safety standards | Long horizon | 19 |

---

## Part 9 — Constraints for AI Assistants

1. **No LLM in the core pipeline.** Never propose using generative models to emit design files, netlists, or symbols.
2. **No fake verification.** Never emit `PASS` without running actual checks. If a tool cannot run, mark `DEFERRED` with reason.
3. **No dummy data in production paths.** If live sourcing returns nothing, fail loudly with exit code 2.
4. **Preserve module boundaries.** Do not rewrite working modules without explicit phase tasking.
5. **No new unapproved dependencies.** Check `pyproject.toml` before introducing packages.
6. **Fixture immutability.** Never modify existing files in `tests/fixtures/`.
7. **All tests must pass.** Baseline is **510 active runnable tests passing**. Run `.venv/bin/pytest` before committing.
8. **Document provenance.** Record source, book, and page citations on all engineering rules and facts.
