# `src/mcp_server` — Model Context Protocol (MCP) Server

The `src/mcp_server` module implements a Model Context Protocol (MCP) server that exposes Logic2Board's core design harness, sourcing engine, knowledge base, and verification pipelines directly to AI coding assistants via standard stdio JSON-RPC.

---

## Registered MCP Tools (18 Tools)

| Category | Tool Name | Description |
|---|---|---|
| **Knowledge** | `search_knowledge_base` | Semantic vector search across ingested textbooks with citations |
| | `list_books` | Lists ingested textbook titles, authors, and page counts |
| **Sourcing** | `search_components` | Parametric search across distributors (LCSC, Digi-Key, Mouser, Octopart) |
| | `find_part_by_mpn` | Direct part lookup by Manufacturer Part Number |
| | `fetch_and_convert_part` | Fetches an EasyEDA CAD part and converts to KiCad symbol/footprint |
| **Library** | `acquire_component` | Autonomous multi-tier library acquisition (EasyEDA → Datasheet → Skeleton) |
| | `list_library_components` | Lists all cached library components |
| | `get_library_component` | Retrieves detailed metadata and pinouts for an acquired library part |
| **KiCad I/O** | `read_kicad_file` | Parses and inspects AST of `.kicad_pcb`, `.kicad_sch`, `.kicad_sym`, `.kicad_mod` |
| | `design_info` | Retrieves design statistics, layer counts, bounding box, and KiCad version |
| **Verification**| `run_drc` | Runs headless PCB Design Rule Check via `kicad-cli` |
| | `run_erc` | Runs headless Schematic Electrical Rules Check via `kicad-cli` |
| | `validate_outline` | Validates that the `Edge.Cuts` board outline is a closed continuous polygon |
| | `reconcile_circuit` | Reconciles schematic instances and connectivity against PCB layout |
| | `export_netlist` | Exports IPC-D-356 or Spice netlist |
| **Routing** | `analyze_net_lengths` | Computes physical track lengths and via counts per net |
| | `analyze_differential_pairs` | Verifies length matching and gap spacing for differential pairs |
| | `run_freerouting` | Executes Freerouting router through Specctra DSN export and SES import |

---

## Running the Server

```bash
# Direct stdio launch (for IDE integration or AI assistants)
python -m src.mcp_server
```
