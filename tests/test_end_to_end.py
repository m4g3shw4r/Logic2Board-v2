"""End-to-End Integration Tests for Logic2Board-v2.

Simulates the complete hardware engineering workflow through the MCP tool layer:
1. Sourcing: search_components("LM317") -> verify distributor results
2. Conversion: fetch_and_convert_part("C25804") -> verify native KiCad symbol and footprint generation
3. Knowledge: search_knowledge_base("decoupling capacitor placement") -> verify semantic citations
4. Reconciliation: reconcile_circuit("tests/fixtures/kicad/synthetic/pair.kicad_pcb") -> verify findings
5. DRC: run_drc(...) -> verify DRC violation detection
6. Trace Analysis: analyze_net_lengths(...) -> verify net lengths and layer distribution
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.mcp_server.server import (
    analyze_differential_pairs,
    analyze_net_lengths,
    fetch_and_convert_part,
    find_part_by_mpn,
    read_kicad_file,
    reconcile_circuit,
    run_drc,
    run_erc,
    search_components,
    search_knowledge_base,
    validate_outline,
)

SYNTHETIC_PCB = "tests/fixtures/kicad/synthetic/pair.kicad_pcb"
SYNTHETIC_SCH = "tests/fixtures/kicad/synthetic/symbol.kicad_sch"


@pytest.mark.network
@pytest.mark.asyncio
async def test_end_to_end_sourcing_flow() -> None:
    """Step 1: Sourcing - Search components across distributors for LM317."""
    search_res = await search_components("LM317", max_results=5, min_stock=0)
    assert isinstance(search_res, dict)
    assert "error" not in search_res
    assert "errors" in search_res

    # Verify LCSC results if configured
    if "lcsc" in search_res:
        lcsc_data = search_res["lcsc"]
        assert "results" in lcsc_data
        candidates = lcsc_data["results"]
        assert len(candidates) > 0, "Expected at least one LCSC candidate for LM317"
        first = candidates[0]
        assert "mpn" in first
        assert "stock" in first


@pytest.mark.network
@pytest.mark.asyncio
async def test_end_to_end_conversion_flow(tmp_path: Path) -> None:
    """Step 2: Conversion - Fetch component C25804 and convert to KiCad symbol & footprint."""
    output_dir = str(tmp_path / "e2e_components")
    conv_res = await fetch_and_convert_part("C25804", output_dir=output_dir)
    assert isinstance(conv_res, dict)
    assert "error" not in conv_res or conv_res.get("error") is None
    assert conv_res.get("lcsc_code") == "C25804"

    sym_path = conv_res.get("symbol_path")
    fp_path = conv_res.get("footprint_path")
    assert sym_path is not None, "Missing converted symbol path"
    assert fp_path is not None, "Missing converted footprint path"

    sym_file = Path(sym_path)
    fp_file = Path(fp_path)
    assert sym_file.is_file(), f"Symbol file does not exist: {sym_file}"
    assert fp_file.is_file(), f"Footprint file does not exist: {fp_file}"

    # Verify S-expression structure
    sym_text = sym_file.read_text(encoding="utf-8")
    assert "(kicad_symbol_lib" in sym_text
    fp_text = fp_file.read_text(encoding="utf-8")
    assert "(footprint" in fp_text


@pytest.mark.retrieval
@pytest.mark.asyncio
async def test_end_to_end_knowledge_guidance() -> None:
    """Step 3: Knowledge - Query vector knowledge base for engineering guidelines."""
    db_file = Path("data/knowledge.db")
    if not db_file.exists():
        pytest.skip("Knowledge base data/knowledge.db not present")

    hits = await search_knowledge_base("decoupling capacitor placement", limit=3, min_score=0.2)
    assert isinstance(hits, list)
    assert len(hits) > 0, "Expected at least one knowledge hit for decoupling capacitor"
    best_hit = hits[0]
    assert "error" not in best_hit
    assert "book_title" in best_hit
    assert "score" in best_hit
    assert best_hit["score"] > 0.0
    assert "text" in best_hit
    assert len(best_hit["text"]) > 20


@pytest.mark.asyncio
async def test_end_to_end_reconciliation() -> None:
    """Step 4: Reconciliation - Reconcile schematic and PCB domains."""
    rec_res = await reconcile_circuit(SYNTHETIC_PCB)
    assert isinstance(rec_res, dict)
    assert "error" not in rec_res
    assert "status" in rec_res
    assert "findings" in rec_res
    # Synthetic pair fixture has known design-side finding
    findings = rec_res["findings"]
    assert len(findings) > 0


@pytest.mark.asyncio
async def test_end_to_end_drc_verification() -> None:
    """Step 5: DRC - Execute native KiCad DRC and verify violations."""
    drc_res = await run_drc(SYNTHETIC_PCB)
    assert isinstance(drc_res, dict)
    assert "error" not in drc_res
    assert drc_res.get("outcome") in ("pass", "violations_found")
    assert "violations_count" in drc_res
    assert "violations" in drc_res


@pytest.mark.asyncio
async def test_end_to_end_trace_analysis() -> None:
    """Step 6: Trace Analysis - Compute net lengths and differential pair parity."""
    geom_res = await analyze_net_lengths(SYNTHETIC_PCB)
    assert isinstance(geom_res, dict)
    assert "error" not in geom_res
    assert "nets" in geom_res
    assert "SIGNAL" in geom_res["nets"]

    diff_res = await analyze_differential_pairs(SYNTHETIC_PCB, [["DP_P", "DP_N"]])
    assert isinstance(diff_res, list)
    assert len(diff_res) == 1
    assert diff_res[0].get("status") == "matched"


@pytest.mark.retrieval
@pytest.mark.network
@pytest.mark.asyncio
async def test_end_to_end_unified_pipeline(tmp_path: Path) -> None:
    """Sequential unified end-to-end pipeline simulating the complete engineering workflow."""
    # 1. Source part
    candidates = await find_part_by_mpn("LM317")
    assert isinstance(candidates, list)

    # 2. Convert footprint
    conv = await fetch_and_convert_part("C25804", output_dir=str(tmp_path / "pipeline_parts"))
    assert conv.get("lcsc_code") == "C25804"

    # 3. Consult knowledge base
    db_file = Path("data/knowledge.db")
    if db_file.exists():
        hits = await search_knowledge_base("ground plane return path", limit=1, min_score=0.2)
        assert len(hits) >= 1

    # 4. Verify board outline
    outline = await validate_outline(SYNTHETIC_PCB)
    assert outline.get("status") == "closed"
    assert outline.get("valid") is True

    # 5. Reconcile circuit
    rec = await reconcile_circuit(SYNTHETIC_PCB)
    assert rec.get("status") in ("pass", "warn")

    # 6. Run DRC
    drc = await run_drc(SYNTHETIC_PCB)
    assert "violations_count" in drc

    # 7. Analyze trace geometry
    trace = await analyze_net_lengths(SYNTHETIC_PCB)
    assert "nets" in trace
