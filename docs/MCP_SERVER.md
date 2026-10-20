# Logic2Board MCP Server Guide

The Logic2Board Model Context Protocol (MCP) server exposes hardware engineering capabilities—including vector knowledge retrieval, multi-distributor sourcing, KiCad 10 automation, geometric topology verification, and autorouting orchestration—as standardized tools for Google Antigravity and any MCP-compliant AI client.

---

## 1. Quick Start & Launch

The server runs over standard I/O (stdio) transport using the official Python MCP SDK.

### Manual Launch
```bash
# Launch from the repository root
python -m src.mcp_server.server

# Or via package entrypoint
python -m src.mcp_server
```

---

## 2. Configuring in Google Antigravity

Antigravity automatically discovers and connects to MCP servers configured in `mcp_config.json`.

### Global Configuration
To make Logic2Board available across all projects, add the server to `~/.gemini/config/mcp_config.json`:

```json
{
  "mcpServers": {
    "logic2board": {
      "command": "/home/m4/Projects/L2B/Logic2Board-v2/.venv/bin/python",
      "args": [
        "-m",
        "src.mcp_server.server"
      ],
      "env": {
        "PYTHONPATH": "/home/m4/Projects/L2B/Logic2Board-v2"
      }
    }
  }
}
```

### Workspace Configuration
Alternatively, register the server within your workspace or plugin by creating `.agents/mcp_config.json` or `plugins/logic2board/mcp_config.json`:

```json
{
  "mcpServers": {
    "logic2board": {
      "command": "${workspaceFolder}/.venv/bin/python",
      "args": ["-m", "src.mcp_server.server"],
      "env": {
        "PYTHONPATH": "${workspaceFolder}"
      }
    }
  }
}
```

### Inspecting Server Status
In the Antigravity IDE:
1. Open the settings menu via **Additional Options (...) > MCP Servers**.
2. Verify that `logic2board` is displayed with status **Connected**.
3. Expand the server to view the 15 registered tools and their input schemas.

---

## 3. Tool Reference

The MCP server exposes 15 dedicated tools organized into functional domains:

### Knowledge & Guidance
| Tool | Signature | Description |
| :--- | :--- | :--- |
| `search_knowledge_base` | `(query: str, limit: int = 5, min_score: float = 0.4) -> list[dict]` | Semantic vector search over technical textbooks with page citations and scores. |
| `list_books` | `() -> list[dict]` | Returns all ingested textbooks, authors, page counts, and chunk totals. |

### Component Sourcing
| Tool | Signature | Description |
| :--- | :--- | :--- |
| `search_components` | `(keywords: str, max_results: int = 10, min_stock: int = 0) -> dict` | Multi-distributor search across LCSC, Digi-Key, Mouser, and Octopart. |
| `find_part_by_mpn` | `(mpn: str) -> list[dict]` | Exact MPN lookup preserving separate supplier offers, sorted by stock descending. See [comparison and selection rules](exact-mpn-lookup.md). |
| `fetch_and_convert_part` | `(lcsc_code: str, output_dir: str) -> dict` | Fetches EasyEDA component and generates native KiCad `.kicad_sym` and `.kicad_mod`. |

### KiCad File Operations
| Tool | Signature | Description |
| :--- | :--- | :--- |
| `read_kicad_file` | `(path: str) -> dict` | Parses `.kicad_pcb`, `.kicad_sch`, or `.net` into structured IR dictionary. |
| `run_drc` | `(pcb_path: str) -> dict` | Executes native KiCad DRC in isolated staging with zero source modification. |
| `run_erc` | `(schematic_path: str) -> dict` | Executes native KiCad ERC in isolated staging, capturing rule violations. |
| `export_netlist` | `(schematic_path: str) -> str` | Exports KiCad S-expression netlist string from a schematic. |

### Verification & Topology
| Tool | Signature | Description |
| :--- | :--- | :--- |
| `reconcile_circuit` | `(circuit_path: str) -> dict` | Reconciles schematic symbols against physical layout footprints. |
| `validate_outline` | `(pcb_path: str) -> dict` | Performs closed-loop degree-2 graph validation on board `Edge.Cuts`. |

### Trace Analysis & Autorouting
| Tool | Signature | Description |
| :--- | :--- | :--- |
| `analyze_net_lengths` | `(pcb_path: str) -> dict` | Computes routed copper lengths, via counts, and layer utilization. |
| `analyze_differential_pairs`| `(pcb_path: str, pairs: list[list[str]], tolerance_mm: float = 0.1) -> list[dict]` | Computes length matching and skew for high-speed differential pairs. |
| `run_freerouting` | `(pcb_path: str, output_path: str, passes: int = 10, timeout_seconds: int = 120) -> dict` | Full roundtrip DSN $\to$ Freerouting $\to$ SES $\to$ zone refill $\to$ DRC. |
| `design_info` | `() -> dict` | Returns tool versions, KiCad status, Freerouting availability, and KB stats. |

---

## 4. Common Workflows

### Workflow 1: New Component Sourcing & Conversion
```
1. Client calls `search_components("buck regulator 3.3V")`
2. Finds LCSC part `C12345` with high stock and JLCPCB Basic status
3. Calls `fetch_and_convert_part("C12345", "project/libs")`
4. Resulting `.kicad_sym` and `.kicad_mod` are immediately placed into schematic
```

### Workflow 2: Automated Verification Pass
```
1. Client calls `validate_outline("board.kicad_pcb")` -> checks boundary closure
2. Client calls `reconcile_circuit("board.kicad_pcb")` -> checks symbol-to-footprint parity
3. Client calls `run_erc("schematic.kicad_sch")` -> checks electrical connectivity
4. Client calls `run_drc("board.kicad_pcb")` -> checks physical clearances
5. Client calls `analyze_differential_pairs("board.kicad_pcb", [["USB_DP", "USB_DM"]])` -> checks skew
```

### Workflow 3: Design Guidance Lookup
```
1. Client calls `search_knowledge_base("ground bounce return path via", limit=3)`
2. Server returns cited excerpts from textbook literature with page citations
3. Agent grounds layout recommendation in the cited literature
```

---

## 5. Security & Boundary Confinement

- **Path Confinement**: All file-based tools validate input and output paths using `src.core.transactions.path_policy`. Attempts to traverse outside the workspace or inject null bytes are rejected.
- **Isolated Staging**: DRC, ERC, and autorouting operations run in temporary staging copies (`tempfile.TemporaryDirectory`). Input source files are strictly protected from accidental corruption.
- **Clean stdio Protocol**: All debugging, subprocess stderr, and library warnings are routed strictly to `sys.stderr`, guaranteeing JSON-RPC 2.0 framing integrity over `sys.stdin`/`sys.stdout`.
