"""Model Context Protocol (MCP) Server for Logic2Board-v2.

Exposes hardware design, component sourcing, KiCad automation,
verification, trace geometry, and knowledge base search as MCP tools.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP

    class MCPServer(FastMCP):
        def __init__(self, name: str = None, version: str = None, description: str = None, **kwargs):
            super().__init__(name=name or "mcp", instructions=description, **kwargs)
            self.version = version
            self.description = description

        async def list_tools(self):
            tools = await super().list_tools()
            for t in tools:
                if not hasattr(t, "input_schema") and hasattr(t, "inputSchema"):
                    object.__setattr__(t, "input_schema", t.inputSchema)
            return tools

from src.core.transactions import path_policy
from src.kicad.cli import export_schematic_netlist, run_pcb_drc, run_schematic_erc
from src.kicad.reader import read_file
from src.knowledge.search import list_books as _list_books_engine
from src.knowledge.search import search
from src.routing.freerouting import FreeroutingOptions, discover_freerouting_jar
from src.routing.specctra import roundtrip_routing
from src.routing.trace_geometry import (
    analyze_differential_pairs as analyze_diff_pairs_engine,
)
from src.routing.trace_geometry import (
    analyze_net_lengths as analyze_net_lengths_engine,
)
from src.sourcing.aggregator import PartAggregator
from src.sourcing.aggregator import fetch_and_convert_part as fetch_convert_engine
from src.sourcing.types import PartSearchQuery
from src.verification.geometry import validate_outline as validate_outline_engine
from src.verification.reconcile import reconcile as reconcile_engine

# Stdio protocol strictness: Log only to stderr
logger = logging.getLogger("logic2board.mcp")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def _make_json_serializable(obj: Any) -> Any:
    """Recursively convert Pydantic models, dataclasses, Paths, and dicts/lists to JSON-safe primitives."""
    if obj is None or isinstance(obj, (int, float, str, bool)):
        return obj
    if isinstance(obj, Path):
        return str(obj)
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {k: _make_json_serializable(v) for k, v in dataclasses.asdict(obj).items()}
    if isinstance(obj, dict):
        return {str(k): _make_json_serializable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_make_json_serializable(item) for item in obj]
    return str(obj)


server = MCPServer(
    name="logic2board-mcp",
    version="0.1.0",
    description="Logic2Board hardware design, sourcing, and verification MCP server",
)


# ==============================================================================
# Knowledge & Guidance Tools
# ==============================================================================


@server.tool()
async def search_knowledge_base(
    query: str,
    limit: int = 5,
    min_score: float = 0.4,
) -> list[dict]:
    """Search engineering textbooks and reference guides in the knowledge base.

    Args:
        query: Technical search query string (e.g. 'decoupling capacitor placement').
        limit: Maximum number of search hits to return (default: 5).
        min_score: Minimum cosine similarity score threshold 0.0-1.0 (default: 0.4).

    Returns:
        List of matching textbook chunks with book titles, page numbers, chapters, sections, and text excerpts.
    """
    def _search() -> list[dict]:
        db_path = Path("data/knowledge.db")
        if not db_path.exists():
            return []
        hits = search(query=query, db_path=db_path, limit=limit, min_score=min_score)
        return [_make_json_serializable(h) for h in hits]

    try:
        return await asyncio.to_thread(_search)
    except Exception as exc:
        logger.error("search_knowledge_base error: %s", exc)
        return [{"error": str(exc)}]


@server.tool()
async def list_books() -> list[dict]:
    """List all ingested textbooks and reference documents in the knowledge base.

    Returns:
        List of book records with ID, title, author, total pages, chunk counts, and ingestion dates.
    """
    def _list() -> list[dict]:
        db_path = Path("data/knowledge.db")
        if not db_path.exists():
            return []
        books = _list_books_engine(db_path=db_path)
        return [_make_json_serializable(b) for b in books]

    try:
        return await asyncio.to_thread(_list)
    except Exception as exc:
        logger.error("list_books error: %s", exc)
        return [{"error": str(exc)}]


# ==============================================================================
# Component Sourcing Tools
# ==============================================================================


@server.tool()
async def search_components(
    keywords: str,
    max_results: int = 10,
    min_stock: int = 0,
) -> dict:
    """Search for electronic components across all configured distributors.

    Args:
        keywords: Part search keywords, MPN, or component description.
        max_results: Maximum results per distributor provider (default: 10).
        min_stock: Minimum inventory count required (default: 0).

    Returns:
        Dictionary mapping provider names to search results, plus any captured errors.
    """
    def _run() -> dict:
        aggregator = PartAggregator()
        query = PartSearchQuery(
            keywords=keywords,
            max_results=max_results,
            min_stock=min_stock,
        )
        results = aggregator.search_all(query)
        output: dict[str, Any] = {
            name: _make_json_serializable(r) for name, r in results.items()
        }
        output["errors"] = results.errors
        return output

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("search_components error: %s", exc)
        return {"error": str(exc)}


@server.tool()
async def find_part_by_mpn(mpn: str) -> list[dict]:
    """Find exact MPN offers across distributors, preserving separate rows and sorting by stock.

    Args:
        mpn: Manufacturer Part Number to locate.

    Returns:
        List of unchanged exact offers sorted by descending stock, with stable ties.
        Only outer whitespace and ASCII letter case are ignored; no match returns [].
        Invalid input uses the existing error result. Matches are not qualified parts.
    """
    def _run() -> list[dict]:
        aggregator = PartAggregator()
        candidates = aggregator.find_part_by_mpn(mpn)
        return [_make_json_serializable(c) for c in candidates]

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("find_part_by_mpn error: %s", exc)
        return [{"error": str(exc)}]


@server.tool()
async def fetch_and_convert_part(lcsc_code: str, output_dir: str) -> dict:
    """Fetch an EasyEDA component by LCSC code and convert it to native KiCad symbol and footprint.

    Args:
        lcsc_code: LCSC part number (e.g. 'C25804').
        output_dir: Destination directory for converted .kicad_sym and .kicad_mod files.

    Returns:
        Conversion result dictionary with symbol_path, footprint_path, warnings, and errors.
    """
    def _run() -> dict:
        target_dir = path_policy(output_dir, must_exist=False)
        converted = fetch_convert_engine(lcsc_code=lcsc_code, output_dir=target_dir)
        return _make_json_serializable(converted)

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("fetch_and_convert_part error: %s", exc)
        return {"error": str(exc)}


# ==============================================================================
# KiCad File Operations
# ==============================================================================


@server.tool()
async def read_kicad_file(path: str) -> dict:
    """Read and parse a native KiCad schematic, PCB layout, or netlist file into IR representation.

    Args:
        path: Path to .kicad_pcb, .kicad_sch, or .net file.

    Returns:
        Parsed IR representation containing circuit, schematic, or board entities.
    """
    def _run() -> dict:
        target_path = path_policy(path, must_exist=True)
        ir_obj = read_file(target_path)
        return _make_json_serializable(ir_obj)

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("read_kicad_file error: %s", exc)
        return {"error": str(exc)}


@server.tool()
async def run_drc(pcb_path: str) -> dict:
    """Run native KiCad Design Rules Check (DRC) on a PCB layout in isolated staging.

    Args:
        pcb_path: Path to .kicad_pcb file to verify.

    Returns:
        DRC report dictionary with outcome ('pass' or 'violations_found'), violation counts, and violation details.
    """
    def _run() -> dict:
        target_path = path_policy(pcb_path, must_exist=True)
        drc_result = run_pcb_drc(target_path)
        return _make_json_serializable(drc_result)

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("run_drc error: %s", exc)
        return {"error": str(exc)}


@server.tool()
async def run_erc(schematic_path: str) -> dict:
    """Run native KiCad Electrical Rules Check (ERC) on a schematic file in isolated staging.

    Args:
        schematic_path: Path to .kicad_sch file to verify.

    Returns:
        ERC report dictionary with outcome ('pass' or 'violations_found'), violation counts, and sheets breakdown.
    """
    def _run() -> dict:
        target_path = path_policy(schematic_path, must_exist=True)
        erc_result = run_schematic_erc(target_path)
        return _make_json_serializable(erc_result)

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("run_erc error: %s", exc)
        return {"error": str(exc)}


@server.tool()
async def export_netlist(schematic_path: str) -> str:
    """Export a native KiCad S-expression netlist (.net) from a schematic file.

    Args:
        schematic_path: Path to input .kicad_sch file.

    Returns:
        Full text of the exported S-expression netlist.
    """
    def _run() -> str:
        target_path = path_policy(schematic_path, must_exist=True)
        return export_schematic_netlist(target_path)

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("export_netlist error: %s", exc)
        return f"Error: {exc}"


# ==============================================================================
# Verification Tools
# ==============================================================================


@server.tool()
async def reconcile_circuit(circuit_path: str) -> dict:
    """Verify consistency between schematic and physical PCB layout domains.

    Checks component references, footprint library IDs, pin-to-pad mappings,
    values, and net parity.

    Args:
        circuit_path: Path to circuit file (.kicad_pcb or .kicad_sch).

    Returns:
        Reconciliation verdict ('pass', 'fail', or 'warn'), maturity state, and discrepancies list.
    """
    def _run() -> dict:
        target_path = path_policy(circuit_path, must_exist=True)
        circuit = read_file(target_path)
        reconcile_res = reconcile_engine(circuit)
        return _make_json_serializable(reconcile_res)

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("reconcile_circuit error: %s", exc)
        return {"error": str(exc)}


@server.tool()
async def validate_outline(pcb_path: str) -> dict:
    """Perform closed-loop topological validation on PCB edge cutouts (Edge.Cuts layer).

    Validates that board boundary forms closed, non-branching contours without gaps or self-intersections.

    Args:
        pcb_path: Path to .kicad_pcb file.

    Returns:
        Outline validation report with status ('closed', 'open', 'branched', 'self_intersecting') and validity verdict.
    """
    def _run() -> dict:
        target_path = path_policy(pcb_path, must_exist=True)
        circuit = read_file(target_path)
        outline_res = validate_outline_engine(circuit)
        return _make_json_serializable(outline_res)

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("validate_outline error: %s", exc)
        return {"error": str(exc)}


# ==============================================================================
# Trace Analysis Tools
# ==============================================================================


@server.tool()
async def analyze_net_lengths(pcb_path: str) -> dict:
    """Analyze routed copper trace lengths, segment counts, via counts, and layer utilization.

    Args:
        pcb_path: Path to .kicad_pcb file.

    Returns:
        Per-net routing metrics, total board trace length, and layer length breakdown.
    """
    def _run() -> dict:
        target_path = path_policy(pcb_path, must_exist=True)
        report = analyze_net_lengths_engine(target_path)
        return _make_json_serializable(report)

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("analyze_net_lengths error: %s", exc)
        return {"error": str(exc)}


@server.tool()
async def analyze_differential_pairs(
    pcb_path: str,
    pairs: list[list[str]],
    tolerance_mm: float = 0.1,
) -> list[dict]:
    """Analyze length matching and skew between differential pair nets.

    Args:
        pcb_path: Path to .kicad_pcb file.
        pairs: List of [positive_net, negative_net] pairs to evaluate.
        tolerance_mm: Maximum allowable length skew in millimeters (default: 0.1mm).

    Returns:
        List of differential pair reports with skew millimeters, skew percentage, and match status.
    """
    def _run() -> list[dict]:
        target_path = path_policy(pcb_path, must_exist=True)
        tuple_pairs = [(p[0], p[1]) for p in pairs]
        reports = analyze_diff_pairs_engine(target_path, tuple_pairs, tolerance_mm=tolerance_mm)
        return [_make_json_serializable(r) for r in reports]

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("analyze_differential_pairs error: %s", exc)
        return [{"error": str(exc)}]


# ==============================================================================
# Autorouting Tools
# ==============================================================================


@server.tool()
async def run_freerouting(
    pcb_path: str,
    output_path: str,
    passes: int = 10,
    timeout_seconds: int = 120,
) -> dict:
    """Run Freerouting autorouter on a PCB layout through complete Specctra roundtrip pipeline.

    Exports Specctra DSN, runs Freerouting optimizer, imports SES session, refills zones, and checks DRC.

    Args:
        pcb_path: Source unrouted .kicad_pcb file.
        output_path: Destination path for routed output .kicad_pcb.
        passes: Maximum autorouting passes (default: 10).
        timeout_seconds: Subprocess timeout in seconds (default: 120).

    Returns:
        Routing outcome report with success flag, routed track count, duration, and DRC results.
    """
    def _run() -> dict:
        src_path = path_policy(pcb_path, must_exist=True)
        dst_path = path_policy(output_path, must_exist=False)
        outcome = roundtrip_routing(
            pcb_path=src_path,
            output_path=dst_path,
            options=FreeroutingOptions(passes=passes, timeout_seconds=timeout_seconds),
        )
        return _make_json_serializable(outcome)

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("run_freerouting error: %s", exc)
        return {"error": str(exc)}


# ==============================================================================
# Design Info Tool
# ==============================================================================


@server.tool()
async def design_info() -> dict:
    """Get system capabilities, tool versions, Freerouting availability, and knowledge base statistics.

    Returns:
        Dictionary containing server version, KiCad version, Freerouting status, configured providers, and knowledge base stats.
    """
    def _run() -> dict:
        # KiCad version
        kicad_ver = "unknown"
        cli_bin = shutil.which("kicad-cli") or "/usr/bin/kicad-cli"
        if Path(cli_bin).exists():
            try:
                proc = subprocess.run([cli_bin, "--version"], capture_output=True, text=True, check=False)
                kicad_ver = proc.stdout.strip()
            except Exception:
                pass

        # Freerouting
        fr_available = False
        fr_path: str | None = None
        try:
            jar = discover_freerouting_jar()
            fr_available = True
            fr_path = str(jar)
        except Exception:
            pass

        # Sourcing providers
        try:
            aggregator = PartAggregator()
            configured_providers = list(aggregator.get_configured_providers().keys())
        except Exception:
            configured_providers = []

        # Knowledge base
        kb_stats: dict[str, Any] = {"books_count": 0, "chunks_count": 0, "database_path": "data/knowledge.db"}
        db_path = Path("data/knowledge.db")
        if db_path.exists():
            try:
                conn = sqlite3.connect(str(db_path))
                b_count = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
                c_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
                conn.close()
                kb_stats["books_count"] = b_count
                kb_stats["chunks_count"] = c_count
            except Exception:
                pass

        return {
            "server_version": "0.1.0",
            "kicad_version": kicad_ver,
            "freerouting_available": fr_available,
            "freerouting_path": fr_path,
            "configured_providers": configured_providers,
            "knowledge_base": kb_stats,
        }

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        logger.error("design_info error: %s", exc)
        return {"error": str(exc)}

@server.tool("acquire_component")
async def mcp_acquire_component(mpn_or_lcsc: str) -> dict[str, Any]:
    """Acquire a component and generate symbol, footprint, and datasheet."""
    def _run():
        from pathlib import Path

        from src.library.acquire import acquire_component
        entry = acquire_component(mpn_or_lcsc, Path("library"))
        return entry.model_dump()
    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        return {"error": str(exc)}

@server.tool("list_library_components")
async def mcp_list_library_components() -> list[dict[str, Any]]:
    """List all components in the library."""
    def _run():
        from pathlib import Path

        from src.library.manager import LibraryIndex
        idx = LibraryIndex(Path("library/index.db"))
        return [e.model_dump() for e in idx.list_all()]
    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        return [{"error": str(exc)}]

@server.tool("get_library_component")
async def mcp_get_library_component(mpn: str) -> dict[str, Any]:
    """Get details of a specific component from the library."""
    def _run():
        from pathlib import Path

        from src.library.manager import LibraryIndex
        idx = LibraryIndex(Path("library/index.db"))
        entry = idx.get(mpn)
        return entry.model_dump() if entry else {"error": "Not found"}
    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        return {"error": str(exc)}


def create_server() -> MCPServer:
    """Factory creating configured MCPServer instance."""
    return server


async def main() -> None:
    """Entry point running MCP server over stdio transport."""
    app = create_server()
    await app.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())
