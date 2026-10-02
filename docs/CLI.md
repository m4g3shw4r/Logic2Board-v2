# Logic2Board CLI Reference

The `l2b` command-line interface provides access to Logic2Board's features directly from the terminal.

## General Options
All commands support `--json` to output machine-readable JSON data on stdout.

## Commands

### `l2b info`
Shows system capabilities, tool versions, Freerouting availability, and knowledge base stats.
**Exit codes:** `0` (Success), `2` (Internal error)

### `l2b lookup QUERY [--limit N] [--min-score F] [--db PATH]`
Searches the knowledge base for the given query.
- `--limit N`: Max results (default: 5)
- `--min-score F`: Minimum match score (default: 0.4)
- `--db PATH`: Database file (default: `data/knowledge.db`)
**Exit codes:** `0` (Success), `1` (User error), `2` (Internal error)

### `l2b books [--db PATH]`
Lists all ingested textbooks and reference documents in the knowledge base.
**Exit codes:** `0` (Success), `1` (User error), `2` (Internal error)

### `l2b source KEYWORDS [--limit N] [--min-stock N] [--provider NAME]`
Searches for electronic components across configured distributors. 
- `--limit N`: Max results per provider (default: 10)
- `--min-stock N`: Minimum stock required (default: 0)
- `--provider NAME`: Filter by specific provider (lcsc, mouser, etc.)
**Exit codes:** `0` (Success), `1` (User error), `2` (Internal error)

### `l2b convert LCSC_CODE --out DIR`
Fetches a component from EasyEDA and converts it to native KiCad symbol and footprint.
- `--out DIR`: Directory to create `symbols/` and `footprints/` subdirectories.
**Exit codes:** `0` (Success), `1` (User error), `2` (Internal error)

### `l2b drc PCB_PATH`
Runs a standalone KiCad Design Rules Check (DRC) on the given `.kicad_pcb` file.
**Exit codes:** `0` (Success, no errors - warnings may exist), `1` (DRC errors found or bad path), `2` (Internal error)

### `l2b erc SCH_PATH`
Runs a standalone KiCad Electrical Rules Check (ERC) on the given `.kicad_sch` file.
**Exit codes:** `0` (Success, no errors - warnings may exist), `1` (ERC errors found or bad path), `2` (Internal error)

### `l2b netlist SCH_PATH [--output PATH]`
Exports an S-expression netlist from a schematic.
- `--output PATH`: Optional output file path. Prints to stdout if omitted.
**Exit codes:** `0` (Success), `1` (User error), `2` (Internal error)

### `l2b reconcile CIRCUIT_PATH`
Reconciles layout and schematic footprints/nets to detect inconsistencies.
**Exit codes:** `0` (Pass or Warn), `1` (Fail), `2` (Internal error)

### `l2b outline PCB_PATH`
Validates the board edge outline.
**Exit codes:** `0` (Success), `1` (User error), `2` (Internal error)

### `l2b traces PCB_PATH`
Analyzes track lengths, via counts, and layer utilization per net.
**Exit codes:** `0` (Success), `1` (User error), `2` (Internal error)

### `l2b diff-pairs PCB_PATH POS NEG [--tolerance MM]`
Analyzes differential pair matching and skew.
- `POS`: Positive net name
- `NEG`: Negative net name
- `--tolerance MM`: Allowed length skew in mm (default: 0.1)
**Exit codes:** `0` (Success), `1` (User error), `2` (Internal error)

### `l2b autoroute PCB_PATH [-o OUTPUT] [--passes N] [--timeout S]`
Runs the Freerouting autorouter on the layout.
- `-o OUTPUT`: Destination path (default: `<stem>-routed.kicad_pcb`)
- `--passes N`: Max routing passes (default: 10)
- `--timeout S`: Process timeout (default: 120s)
**Exit codes:** `0` (Success), `1` (User error), `2` (Internal error)

### `l2b read PCB_PATH`
Reads a KiCad file into the Logic2Board IR and prints summary counts.
**Exit codes:** `0` (Success), `1` (User error), `2` (Internal error)

### `l2b bom PCB_PATH [--quantity N] [--format FORMAT] [--output PATH]`
Generates a priced Bill of Materials (BOM) with live stock data.
- `--quantity N`: Quantity of boards to price (default: 1)
- `--no-prefer-jlcpcb`: Do not prefer JLCPCB Basic parts
- `--cache-only`: Use cached pricing only; skip live network calls
- `--strict`: Exit with error if any part is missing an MPN
- `--format FORMAT`: Output format: `table`, `markdown`, `csv`, or `json` (default: `table`)
- `--output PATH`: File to write the BOM instead of stdout
**Exit codes:** `0` (Success), `1` (Strict mode failed or User error), `2` (Internal error)
