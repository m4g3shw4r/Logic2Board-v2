# Logic2Board CLI Reference

The `l2b` command-line interface provides draft design, synthesis, and engineering inspection commands. Public fabrication packaging is unavailable pending qualification of the final design and manufacturing artifacts.

## General Options
Commands with `--json` can output machine-readable data on stdout. Refused build and release commands also fail with `--json`: they write an actionable message to stderr, exit 2, and emit no successful payload.

---

## Core Streamlined Workflow (7 Commands)

### 1. `l2b build [SPEC_OR_POR] -o DIR [--vin V] [--vout V] [--iout A] [--fab FAB] [--author AUTH] [--name NAME] [--board-size WxH]`
Unavailable pending final-artifact qualification. Text input, POR-file input,
flags-only input, and `--json` all refuse before input inspection, generation, or
output-directory creation. The command writes the shared refusal reason to stderr
and exits 2. Existing arguments remain accepted; no flag enables release.

Use the separate `plan`, `emit`, or `por` commands for unqualified engineering
inspection. Their outputs do not grant release approval.

### 2. `l2b plan [TEXT_SPEC] [-o POR_PATH] [--vin V] [--vout V] [--iout A] [--fab FAB]`
Compiles and validates multi-block system architectures (Plan of Record) with automatic power budgeting and interface checking.
- `TEXT_SPEC`: Engineering text description
- `-o, --output`: Optional output path to save `por.yaml`
- **Validation:** Enforces >= 20% power headroom margin, UART TX/RX crossover collision detection, and I2C pullup requirements.

### 3. `l2b check PCB_PATH [--sch SCH_PATH] [--fab FAB] [--domain DOMAIN] [--only GATE]`
Unified 4-gate verification scorecard for any KiCad PCB layout.
- `PCB_PATH`: Path to `.kicad_pcb`
- `--sch`: Optional schematic path (auto-detected if alongside PCB)
- `--fab`: Target manufacturer profile (default: `jlcpcb`)
- `--only`: Restrict check to `all`, `outline`, `reconcile`, `fab`, or `review`

### 4. `l2b release PCB_PATH -o DIR [--author AUTH] [--name NAME]`
Unavailable pending final-artifact qualification. The command writes the shared
refusal reason to stderr and exits 2, including with `--json`. It does not inspect
the input, change the output directory, run exporters, or print a release checklist.

Neither a legacy `all_passed` result, provenance check, checklist, caller approval,
nor successful native export authorizes release. There is no approval switch.

### 5. `l2b lib <SUBCOMMAND>`
Grouped component library management:
- `l2b lib acquire MPN [--source easyeda]`: Acquire symbol, footprint, and datasheet
- `l2b lib list`: List all components in `library/index.db`
- `l2b lib show MPN`: Inspect component metadata, pinout, and geometry
- `l2b lib search QUERY`: Full-text search across library components
- `l2b lib verify MPN`: Verify IPC-7351 geometry conformance
- `l2b lib remove MPN`: Remove part from local library
- `l2b lib export MPN -o DIR`: Export KiCad symbol and footprint
- `l2b lib rebuild-index`: Rebuild SQLite library index
- `l2b lib source QUERY`: Search live distributor pricing and inventory
- `l2b lib convert LCSC_CODE -o DIR`: Convert EasyEDA part to KiCad assets

### 6. `l2b kb <SUBCOMMAND>`
Grouped literature knowledge base queries and ingestion:
- `l2b kb search QUERY [--limit N]`: Hybrid FTS5 + Vec retrieval across textbook chunks
- `l2b kb books`: List ingested textbooks and reference documents
- `l2b kb update [--books DIR]`: Incrementally ingest PDF textbooks into SQLite DB
- `l2b kb list`: List registered knowledge base sources
- `l2b kb remove SOURCE`: Remove source from knowledge base
- `l2b kb conflicts`: Detect conflicting literature rules
- `l2b kb info`: Knowledge base statistics and index counts

### 7. `l2b fab <SUBCOMMAND>`
Grouped manufacturer capability checks:
- `l2b fab list`: List supported PCB manufacturers (JLCPCB, PCBWay, OSHPark, Aisler, Seeed, MacroFab)
- `l2b fab show FAB`: Display design constraints and assembly capabilities
- `l2b fab check PCB_PATH [--fab FAB]`: Validate physical board against fab constraints
- `l2b fab compare PCB_PATH`: Compare cost, turnaround, and DRC feasibility across all fabs

---

## Backward-Compatible Legacy Commands

All existing 36 flat commands remain fully supported for backward compatibility:
- `l2b info`: Shows system capabilities, tool versions, and Freerouting availability
- `l2b lookup QUERY`: Direct literature search alias
- `l2b books`: List ingested books
- `l2b source KEYWORDS`: Multi-distributor component search. Its exact-MPN route preserves separate offers and rejects substitutions; see [exact comparison and caller behavior](exact-mpn-lookup.md).
- `l2b convert LCSC_CODE`: EasyEDA part converter
- `l2b drc PCB_PATH`: Standalone KiCad DRC
- `l2b erc SCH_PATH`: Standalone KiCad ERC
- `l2b netlist SCH_PATH`: Netlist export
- `l2b reconcile CIRCUIT_PATH`: Schematic-to-PCB net parity verification
- `l2b outline PCB_PATH`: Edge.Cuts topological closure validation
- `l2b traces PCB_PATH`: Track lengths and layer utilization
- `l2b diff-pairs PCB_PATH`: Differential pair skew and coupling
- `l2b autoroute PCB_PATH`: Automated routing orchestration via Freerouting
- `l2b bom PCB_PATH`: Live pricing BOM generation
- `l2b propose`: Design alternative proposal engine
- `l2b review PCB_PATH`: Deterministic board review
- `l2b emit`: Flat circuit and layout emitter
- `l2b por POR_PATH`: Flat multi-block system synthesizer

## Format conversion and release authority

`l2b-convert fab INPUT -o DIR` returns a failed result without inspecting input,
resolving paths, running export steps, or writing a conversion report. The CLI exits
1 and writes the shared refusal reason to stderr, including with `-q/--quiet`.

Individual `l2b-convert export` commands, import, mechanical conversion, and document
knowledge commands remain available. Raw conversion success means only that the
operation completed. It does not mean the design or manufacturing output is
fabrication-qualified, and no raw command grants release approval.

R1 establishes an application release-authority refusal boundary only. It does not
prevent manual external-tool use or private Python calls. It does not establish
correct electronics, verified sourcing, complete provenance, qualified exports, or
physical validation. A legacy checklist is not manufacturing qualification.
