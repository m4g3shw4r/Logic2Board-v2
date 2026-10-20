# Logic2Board (L2B)

> **A local, privacy-first second brain for PCB engineering.**  
> Supports draft PCB engineering and inspection. Public fabrication packaging is unavailable pending qualification of the final design and manufacturing artifacts.

Logic2Board is a design automation harness and reasoning layer built on top of **KiCad** and **Freerouting**. It augments human electrical engineers by combining a deterministic design pipeline, multi-distributor sourcing, multi-objective Pareto optimization, physical SPICE simulation, and a typed engineering fact store with formal physical derivation.

---

## Key Capabilities

- **Deterministic Design Proposer (`l2b propose`)**: Converts electrical specs ($V_{in}, V_{out}, I_{out}$) into viable converter topologies (LDO, Buck, Boost), sources physical distributor parts, calculates passive components, and verifies ripple/settling physics via PySpice.
- **Autonomous Component Library (`l2b lib-acquire`)**: Automatically downloads datasheets, parses pin tables, converts EasyEDA symbols and footprints to native KiCad assets, or generates standard land patterns via IPC-7351 equations.
- **Fact-Driven Board Reviewer (`src/reviewer`)**: Evaluates board layouts against 100+ formal physical and manufacturing constraints derived directly from authoritative textbooks.
- **Multi-Provider Part Sourcing (`l2b source`, `l2b bom`)**: Aggregates stock and volume price breaks across LCSC / JLCPCB, Digi-Key, Mouser, and Octopart with smart TTL caching.
- **Automated Verification Pipeline (`l2b drc`, `l2b erc`, `l2b reconcile`, `l2b outline`)**: Headless DRC/ERC execution, Edge.Cuts continuity verification, and 1-to-1 schematic ↔ layout reconciliation.
- **Autorouting Harness (`l2b autoroute`)**: Lossless Specctra DSN/SES export, Freerouting execution, and trace geometry analysis (net lengths, differential pair skew).
- **Model Context Protocol (MCP) Server**: Exposes 18 EDA tools to AI coding assistants via standard stdio JSON-RPC.
- **Format Converter (`l2b-convert`)**: Imports third-party CAD files (Altium, Eagle) and performs raw format conversions and mechanical exports (STEP). Fabrication packaging is unavailable pending final-artifact qualification.
- **Document to Markdown (`l2b-doc-to-md`)**: Converts datasheets and textbooks into Markdown while extracting and captioning diagrams via local vision models.

---

## Core Invariants

1. **Deterministic Core**: No generative LLMs in the critical path synthesizing design files. All component selections, math formulas, and layout decisions use deterministic rules, IPC standards, and verified solvers.
2. **Honest Provenance**: Every artifact records its exact origin (`easyeda`, `ipc7351`, `datasheet_parsed`, `skeleton`, `manual`). Skeletons are loudly flagged.
3. **Citation-Grounded**: Every design rule and physical limit cites an exact `(book, page)`.
4. **No Dummy Data in Production Paths**: If live distributor sourcing or verification fails, the system fails loudly rather than emitting dummy fallback candidates.
5. **Local & Privacy-First**: All computation, design files, and knowledge databases remain local to the designer's workstation.

---

## System Architecture

```
Problem Statement / CLI Arguments
               ↓
     [Topology Selection]         ── Sizing formulas & thermal limits
               ↓
        [Part Sourcing]           ── Multi-distributor aggregator (LCSC, Digi-Key, Mouser)
               ↓
      [Constraint Filter]         ── Package, cost, and JLCPCB basic part filtering
               ↓
      [Pareto Optimization]       ── Cost vs. efficiency vs. availability trade-offs
               ↓
      [Adversarial Review]        ── Thermal junction & dropout validation
               ↓
      [SPICE Verification]        ── PySpice / ngspice transient & DC simulation
               ↓
       [Typed Fact Review]        ── Constraints evaluated via formal deriver
               ↓
       Design Proposals
               ↓
    ┌──────────┴──────────┐
    ▼                     ▼
[KiCad File I/O]     [Deterministic Reviewer]
    ↓                     ↓
[Freerouting]        [DRC / ERC / Reconciliation]
    ↓                     ↓
Manufacturing Gerbers + 3D Models + Costed BOM
```

---

## Directory Overview

- [`src/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/README.md) — Core Python implementation packages:
  - [`bom/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/bom/README.md) — Bill of Materials generation and price optimization.
  - [`cli/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/cli/README.md) — `l2b` command-line interface (29 subcommands).
  - [`core/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/README.md) — Two-phase atomic transactions, file locking, and cryptographic evidence manifests.
  - [`kicad/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/kicad/README.md) — S-expression parser, KiCad AST reader, and `kicad-cli` wrapper.
  - [`knowledge/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/knowledge/README.md) — Engineering textbook ingestion, vector search (`sqlite-vec`), and typed fact deriver.
  - [`library/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/library/README.md) — Autonomous component library manager and footprint generators.
  - [`mcp_server/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/mcp_server/README.md) — FastMCP server exposing 18 EDA tools to AI assistants.
  - [`models/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/models/README.md) — Intermediate Representation (IR), evidence, and maturity state models.
  - [`propose/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/propose/README.md) — Power converter design engine, Pareto frontier, and PySpice simulation.
  - [`reviewer/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/reviewer/README.md) — Fact-driven deterministic board reviewer.
  - [`routing/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/routing/README.md) — Freerouting Specctra DSN/SES integration and trace geometry analysis.
  - [`sourcing/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/sourcing/README.md) — Multi-distributor sourcing aggregator with TTL caching.
  - [`tools/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/tools/README.md) — `l2b-convert` (EDA format converter) and `l2b-doc-to-md` (vision extractor).
  - [`verification/`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/verification/README.md) — Edge.Cuts outline validation and schematic-PCB reconciliation.
- [`books/`](file:///home/m4/Projects/L2B/Logic2Board-v2/books/README.md) — Ingested textbooks, `_manifest.json`, and 100 hand-curated engineering facts (`_facts_seed.yaml`).
- [`docs/`](file:///home/m4/Projects/L2B/Logic2Board-v2/docs/README.md) — Detailed technical guides for CLI, Library, Knowledge Base, Sourcing, and MCP server.
- [`library/`](file:///home/m4/Projects/L2B/Logic2Board-v2/library/README.md) — Local symbol, footprint, and datasheet component repository.
- [`tests/`](file:///home/m4/Projects/L2B/Logic2Board-v2/tests/README.md) — Test suite containing unit, integration, and golden fixture tests.

---

## Quickstart

### Environment Setup

For reproducible Windows development through K6, see [Windows setup and verification](docs/windows-development.md).

```bash
# Clone repository
git clone https://github.com/m4g3shw4r/Logic2Board-v2.git
cd Logic2Board-v2

# Activate virtual environment
source .venv/bin/activate.fish   # or .venv/bin/activate in bash

# Verify test suite
pytest
```

### Essential CLI Workflows

```bash
# 1. Propose a power supply design (5V -> 3.3V @ 500mA)
l2b propose --vin 5 --vout 3.3 --iout 0.5

# 2. Acquire a component by MPN or LCSC code
l2b lib-acquire C25804

# 3. Generate a priced BOM from a KiCad board
l2b bom my_board.kicad_pcb --quantity 100

# 4. Search engineering textbooks with citations
l2b lookup "decoupling capacitor placement loop inductance"

# 5. Export unqualified raw Gerbers and mechanical models for inspection
l2b-convert export my_board.kicad_pcb --to gerbers -o ./dist/raw-gerbers/
l2b-convert mech my_board.kicad_pcb -o ./dist/mech/
```

Public `l2b build`, `l2b release`, and `l2b-convert fab` refuse without writing
artifacts. There is no release profile or override. Separate draft commands
(`plan`, `emit`, `por`) and raw conversions remain available for inspection.
Conversion success means only that the operation completed; it does not mean the
design or manufacturing output is fabrication-qualified. No raw command grants
release approval.

R1 establishes refusal behavior only. It does not establish correct electronics,
verified sourcing, complete provenance, qualified exports, or physical validation.
See [the R1 review handoff](R1-HANDOFF.md).
