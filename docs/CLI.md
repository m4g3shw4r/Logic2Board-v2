# Logic2Board CLI Reference

The `l2b` command-line interface provides complete access to Logic2Board's autonomous PCB design, synthesis, verification, and manufacturing release capabilities.

## General Options
All commands support `--json` to output machine-readable JSON data on stdout.

---

## Core Streamlined Workflow (7 Commands)

### 1. `l2b build [SPEC_OR_POR] -o DIR [--vin V] [--vout V] [--iout A] [--fab FAB] [--author AUTH] [--name NAME] [--board-size WxH]`
The turnkey single-command text-to-Gerber release pipeline. Compiles natural language specifications or POR plans into verified KiCad hardware releases with Bogatin Chapter 24 manufacturing deliverables.
- `SPEC_OR_POR`: Natural language string (e.g. `"12V to 3.3V 1.5A buck with STM32 and I2C sensor"`) or path to `por.yaml`
- `-o, --output-dir`: Output directory for generated project files
- `--vin, --vout, --iout`: Voltage and current rail specifications (optional overrides)
- `--fab`: Target manufacturer (default: `jlcpcb`)
- `--author`: Author tag for release package (default: `L2B`)
- `--name`: Project base name
- `--board-size`: Explicit board dimensions `WxH` in mm (e.g. `65x45`)
- **Automated Gates:** Outline (closed), Reconcile (100% net parity), Fab Check (0 DRC violations), Review (0 failed rules), and Release Checklist (6/6 Bogatin rules).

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
Packages the three primary Bogatin Chapter 24 manufacturing deliverables:
- `<Author>_Gerber_<BoardName>_<DateCode>.zip` (RS-274X copper, soldermask, paste, silkscreen, Edge.Cuts outline, and Excellon drill)
- `<Author>_BOM_<BoardName>_<DateCode>.csv` (Part values, designators, footprints, MPNs, quantities)
- `<Author>_PnP_<BoardName>_<DateCode>.csv` (Component centroid positions, rotation, layers)
- Verifies the 6-rule release checklist (no spaces in filenames, consistent author prefix, required layers present, zero mechanical CAD bloat in zip).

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
- `l2b source KEYWORDS`: Multi-distributor component search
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
