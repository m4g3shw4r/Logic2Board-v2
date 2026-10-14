# `tests` — Logic2Board Verification Suite

The `tests/` directory contains comprehensive unit, integration, and end-to-end regression tests verifying all Logic2Board subsystems.

---

## Test Organization

| Test Module | Coverage Area |
|---|---|
| `test_bom.py` | BOM generation, costing, package normalization |
| `test_cli.py` | Subprocess execution of all 29 `l2b` CLI commands |
| `test_doc_to_md.py` | Document text extraction and vision figure tagging |
| `test_easyeda_converter.py` | Conversion of EasyEDA JSON into native KiCad symbols/footprints |
| `test_end_to_end.py` | End-to-end design generation and verification |
| `test_evidence.py` | Cryptographic evidence manifests and hash freshness |
| `test_format_convert.py` | EDA import, fabrication packages, and 3D mechanical exports |
| `test_freerouting.py` | Specctra DSN export, Freerouting router execution, SES import |
| `test_geometry.py` | `Edge.Cuts` closed outline verification and polygon geometry |
| `test_kicad_cli.py` | Headless DRC, ERC, and netlist generation |
| `test_knowledge_*.py` | Ingestion, vector search, fact schemas, expression evaluator, deriver |
| `test_library_*.py` | Autonomous acquisition, datasheets, IPC-7351 footprints, library index |
| `test_mcp_server.py` | FastMCP server registration (18 tools), schema validation, stdio JSON-RPC |
| `test_models.py` | Board Intermediate Representation (IR), evidence, and maturity gates |
| `test_propose_*.py` | Proposer engine, Pareto optimization, adversarial checks, PySpice sim |
| `test_reader.py`, `test_sexpr.py` | S-expression parser, tokenizer, AST node tree |
| `test_reconcile.py` | Schematic vs. PCB netlist and component reconciliation |
| `test_reviewer.py`, `test_reviewer_adapter.py` | Fact-driven deterministic board reviewer and KiCad IR adapter |
| `test_sourcing_*.py` | PartAggregator, TTL cache, distributor clients (LCSC, Digi-Key, Mouser, etc.) |
| `test_specctra.py` | Specctra DSN syntax and session roundtripping |
| `test_trace_geometry.py` | Trace length calculation, stub detection, differential pair skew |
| `test_transactions.py` | Two-phase atomic mutations, file locks, path confinement, and rollbacks |

---

## Fixture Invariant

Files in `tests/fixtures/` are **immutable** golden references. Their SHA-256 hashes are asserted during test runs (e.g., `test_fixture_integrity_preserved`). Never edit existing fixtures in place; create new fixture files for new test cases.

---

## Running Tests

```bash
# Run complete test suite (skipping live external network calls by default)
.venv/bin/pytest

# Run a specific module
.venv/bin/pytest tests/test_reviewer.py

# Run including live network tests (requires network connectivity and API keys)
.venv/bin/pytest -m network
```
