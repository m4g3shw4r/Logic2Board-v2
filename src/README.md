# `src` — Logic2Board Source Code Architecture

`src/` contains the core implementation of Logic2Board — a deterministic, privacy-first design automation harness and second-brain engine for PCB engineering built on top of KiCad.

---

## Package Directory Map

| Directory | Subsystem / Purpose | Primary Artifacts & Interfaces |
|---|---|---|
| [`src/bom/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/bom/README.md) | Bill of Materials (BOM) Generation | `generate_bom()`, `BomReport`, `BomLineItem` |
| [`src/cli/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/cli/README.md) | Central Command-Line Interface (`l2b`) | `main()`, 29 subcommands |
| [`src/core/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/README.md) | Atomic Transactions & Cryptographic Evidence | `FileMutation`, `TransactionPlan`, `EvidenceManifest` |
| [`src/kicad/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/kicad/README.md) | KiCad S-Expression I/O & `kicad-cli` | `read_file()`, `parse_sexpression()`, `run_pcb_drc()` |
| [`src/knowledge/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/knowledge/README.md) | Engineering KB, Vector Search & Typed Fact Store | `Deriver`, `Fact`, `search()`, `ingest_single_book()` |
| [`src/library/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/library/README.md) | Autonomous Component Library Manager | `acquire_component()`, `LibraryManager`, `ipc7351.json` |
| [`src/mcp_server/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/mcp_server/README.md) | Model Context Protocol (MCP) Server | FastMCP stdio server exposing 18 EDA tools |
| [`src/models/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/models/README.md) | Board Intermediate Representation (IR) & Contracts | `Board`, `Circuit`, `PartEvidence`, `MaturityLevel` |
| [`src/propose/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/propose/README.md) | Design Proposal Engine & Pareto Optimizer | `propose_designs()`, `generate_pareto_frontier()`, PySpice |
| [`src/reviewer/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/reviewer/README.md) | Fact-Driven Board Reviewer | `review_board()`, `ReviewReport`, geometric measurers |
| [`src/routing/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/routing/README.md) | Autorouting & Trace Geometry Analysis | `roundtrip_routing()`, `analyze_differential_pairs()` |
| [`src/sourcing/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/sourcing/README.md) | Multi-Distributor Sourcing Aggregator | `PartAggregator`, `LcscClient`, `SourcingCache` |
| [`src/tools/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/tools/README.md) | Auxiliary Tools & Format Converters | `l2b-doc-to-md` (vision extractor), `l2b-convert` (EDA I/O) |
| [`src/verification/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/verification/README.md) | Outline & Schematic-PCB Reconciliation | `validate_outline()`, `reconcile()` |

---

## Architectural Invariants

1. **Deterministic Core**: All hardware generation, calculation, and verification relies on mathematical formulas, physical equations, IPC standards, and deterministic solvers. LLMs are never used to synthesize design artifacts.
2. **KiCad-Native**: All schematics and layouts use standard KiCad S-expression formats (`.kicad_sch`, `.kicad_pcb`, `.kicad_sym`, `.kicad_mod`).
3. **No Dummy Fallbacks**: When live sourcing, verification, or simulation encounters an issue, it fails loudly or flags `DEFERRED` with clear rationale — never emitting hardcoded mock data in production paths.
4. **Local & Privacy-First**: Design files, netlists, and local knowledge graphs never leave the user's workstation.
