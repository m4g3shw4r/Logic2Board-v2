# `src/cli` — Logic2Board Command-Line Interface (`l2b`)

The `src/cli` module contains the central CLI entry point for Logic2Board, dispatching subcommands to their respective domain subsystems.

---

## Command Reference

The `l2b` CLI organizes capabilities into logical groups:

### 1. Knowledge Base & Textbooks
- `l2b lookup <query>`: Semantic search with citations, similarity scores, and cross-source related chunk linking.
- `l2b books`: Lists all ingested textbooks, total pages, and chunk counts.
- `l2b update-kb [--force]`: Incrementally ingests new/modified documents from `books/` into `data/knowledge.db`.
- `l2b kb-list`: Displays ingested sources, SHAs, and authority levels.
- `l2b kb-conflicts`: Displays detected duplicate or conflicting passages.
- `l2b kb-info`: Prints database storage metrics and vector index status.

### 2. Component Sourcing & BOM
- `l2b source <keywords_or_mpn>`: Queries distributors (LCSC, Digi-Key, Mouser, Octopart) for live stock and volume pricing.
- `l2b bom <board_file> [--quantity N] [--format json|table]`: Generates an itemized, costed BOM from a `.kicad_pcb` layout.

### 3. Component Library Management
- `l2b lib-acquire <mpn_or_lcsc>`: Acquires symbol, footprint, and datasheet via tiered fallback (EasyEDA → Datasheet → Skeleton).
- `l2b lib-list`: Lists all components in local library.
- `l2b lib-show <mpn>`: Displays detailed metadata, pinouts, and provenance.
- `l2b lib-search <query>`: Keyword search over local library index.
- `l2b lib-verify`: Integrity audit verifying that all symbol and footprint files exist and parse cleanly.
- `l2b lib-remove <mpn>`: Removes an entry from the library.
- `l2b lib-export <mpn> <dir>`: Exports assets into a standalone directory.
- `l2b lib-rebuild-index`: Re-indexes the SQLite database from the filesystem.

### 4. Design Proposer
- `l2b propose --vin <V> --vout <V> --iout <A> [--constrain key=value]`: Runs multi-objective topology selection, real IC sourcing, passive sizing, PySpice simulation, and Pareto optimization.

### 5. Verification & KiCad Integration
- `l2b drc <board.kicad_pcb>`: Headless DRC execution via `kicad-cli`.
- `l2b erc <schematic.kicad_sch>`: Headless ERC execution via `kicad-cli`.
- `l2b netlist <schematic.kicad_sch>`: Exports netlist.
- `l2b outline <board.kicad_pcb>`: Validates that the board outline is a closed, non-self-intersecting loop.
- `l2b reconcile <board.kicad_pcb> <schematic.kicad_sch>`: Checks 1-to-1 consistency between schematic and layout.
- `l2b traces <board.kicad_pcb>`: Computes track lengths and via counts.
- `l2b diff-pairs <board.kicad_pcb>`: Analyzes length skew and gap spacing on differential pairs.
- `l2b autoroute <board.kicad_pcb>`: Roundtrip routing via Freerouting and Specctra DSN/SES.
- `l2b convert <part_id>`: Converts an EasyEDA component into KiCad assets.
- `l2b read <file>`: Inspects and dumps AST of any KiCad file.
- `l2b info`: Displays system diagnostics, KiCad version, and ngspice status.
