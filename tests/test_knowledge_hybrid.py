"""Tests for Phase 12.4: Structure-Aware Book Ingestion, Hybrid FTS5+Vec Retrieval & Executable Rule Binding."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.knowledge.facts import FactKind
from src.knowledge.loader import load_facts
from src.knowledge.query import FactStore
from src.knowledge.search import hybrid_search, search
from src.knowledge.sieve import (
    BlockType,
    classify_block,
    is_noise_chunk,
)
from src.propose.models import DesignProposal, DesignSpec
from src.propose.rules import extract_rules_for_proposal


def test_is_noise_chunk_preface_and_toc():
    assert is_noise_chunk("This is the preface of the book explaining why it was written.", section_title="Preface") is True
    assert is_noise_chunk("Table of Contents\nChapter 1: Transmission Lines\nChapter 2: Decoupling") is True
    assert is_noise_chunk("About the Author: Eric Bogatin received his BS from MIT...", section_title="About the Author") is True
    assert is_noise_chunk("Index\nCapacitors, 12-15\nInductance, 45-50", section_title="Index") is True
    assert is_noise_chunk("Bibliography and Collected References for Chapter 4", section_title="References") is True


def test_is_noise_chunk_homework_and_answers():
    assert is_noise_chunk("10.29 This is a design problem. Calculate the required capacitance for a 5V rail.") is True
    assert is_noise_chunk("Practice Questions\n1. Explain the difference between characteristic impedance and input impedance.") is True
    assert is_noise_chunk("Answers to Selected Problems:\n1.1 50 ohms\n1.2 10 pF") is True


def test_is_noise_chunk_hdl_and_matlab():
    vhdl_code = "library IEEE;\nuse IEEE.STD_LOGIC_1164.ALL;\nentity Counter is\nport (clk : in std_logic);\nend Counter;"
    assert is_noise_chunk(vhdl_code) is True
    verilog_code = "module dff(q, d, clk);\ninput d, clk;\noutput reg q;\nalways @(posedge clk) q <= d;\nendmodule"
    assert is_noise_chunk(verilog_code) is True
    matlab_code = ">> whos\n>> syms x y\n>> clc\ny = x^2;"
    assert is_noise_chunk(matlab_code) is True


def test_is_noise_chunk_valid_engineering_prose():
    valid = "To minimize loop inductance, the decoupling capacitor must be placed as close as possible to the IC power and ground pins."
    assert is_noise_chunk(valid, section_title="Decoupling Strategies") is False


def test_classify_block_callout_rule():
    t1 = "POINTS TO REMEMBER\n1. Always route high-speed traces over an unbroken reference plane."
    assert classify_block(t1) == BlockType.CALLOUT_RULE

    t2 = "SUMMARY OF KEY POINTS: Keep current loops small to minimize radiated emissions."
    assert classify_block(t2) == BlockType.CALLOUT_RULE

    t3 = "Summary of the Best Design Practices for Power Distribution Networks"
    assert classify_block(t3) == BlockType.CALLOUT_RULE

    t4 = "Rule of thumb: The return current flows in the path of least impedance."
    assert classify_block(t4) == BlockType.CALLOUT_RULE

    t5 = "Rule 4: Never route sensitive analog signals near noisy switching nodes."
    assert classify_block(t5) == BlockType.CALLOUT_RULE


def test_classify_block_equation_block():
    eq1 = "The characteristic impedance is given by (Eq. 3.16):\nZ0 = sqrt(L / C)\nwhere L is inductance and C is capacitance."
    assert classify_block(eq1) == BlockType.EQUATION_BLOCK

    eq2 = "Z_target = delta_V / delta_I  [3.1] where delta_V is voltage ripple."
    assert classify_block(eq2) == BlockType.EQUATION_BLOCK


def test_classify_block_parameter_table():
    table = (
        "| Layer | Thickness | Width | Spacing |\n"
        "|-------|-----------|-------|---------|\n"
        "| Top   | 1.4 mil   | 6 mil | 6 mil   |\n"
        "| In1   | 0.7 mil   | 5 mil | 5 mil   |\n"
    )
    assert classify_block(table) == BlockType.PARAMETER_TABLE


def test_classify_block_heuristic_prose():
    prose = "The engineer must minimize the loop inductance between the power plane and decoupling capacitor to avoid ringing."
    assert classify_block(prose) == BlockType.HEURISTIC_PROSE


def test_classify_block_general_prose():
    prose = "Printed circuit boards have been manufactured using glass-reinforced epoxy substrates for several decades."
    assert classify_block(prose) == BlockType.GENERAL_PROSE


def test_fact_store_lru_caching(tmp_path: Path):
    facts_file = tmp_path / "test_facts.yaml"
    facts_file.write_text(
        "- id: test.dfm.width\n"
        "  kind: constraint\n"
        "  basis: heuristic\n"
        "  domain: [dfm]\n"
        "  payload: {quantity: trace_width_mil, op: '>=', limit: 6.0}\n"
        "  citation: {book: 'Bogatin', page: 113, authority: 10}\n"
    )

    FactStore.clear_all_caches()
    store1 = FactStore.from_yaml(facts_file)
    store2 = FactStore.from_yaml(facts_file)
    assert len(store1) == 1
    assert len(store2) == 1
    # Both loaded from the same cached tuple
    assert store1._facts[0] is store2._facts[0]


def test_seed_facts_count_and_new_facts():
    seed_path = Path("books/_facts_seed.yaml")
    assert seed_path.exists()
    facts = load_facts(seed_path)
    assert len(facts) >= 115

    fact_ids = {f.id for f in facts}
    expected_new_ids = [
        "bogatin.dfm.trace_width.no_cost_adder",
        "bogatin.dfm.trace_space.no_cost_adder",
        "bogatin.dfm.via_drill.no_cost_adder",
        "bogatin.dfm.via_pad.no_cost_adder",
        "bogatin.dfm.silkscreen_stroke.legibility",
        "bogatin.dfm.silkscreen_height.legibility",
        "bogatin.dfm.test_point_pitch.accessibility",
        "bogatin.dfm.test_point_edge_distance",
        "bogatin.dfm.manual_assembly_pitch",
        "johnson.signal_integrity.via_plane_transition_return",
        "johnson.signal_integrity.timing_margin",
        "montrose.emc.pdn_target_impedance",
        "montrose.dfm.unconnected_via_stubs",
        "buck.inductor.ripple_current_ratio_max",
        "buck.inductor.ripple_current_ratio_min",
        "buck.vrm.loop_inductance_decoupling_proximity",
        "ldo.thermal.power_dissipation_limit",
    ]
    for fid in expected_new_ids:
        assert fid in fact_ids, f"Expected seed fact {fid} missing from books/_facts_seed.yaml"


@pytest.mark.retrieval
def test_hybrid_search_rrf_scoring():
    db_path = Path("data/knowledge.db")
    if not db_path.exists():
        pytest.skip("No knowledge.db")

    hits = hybrid_search("decoupling capacitor loop inductance", db_path, limit=5)
    assert len(hits) > 0
    top = hits[0]
    assert top.score > 0.0
    assert top.block_type is not None
    assert top.book_title
    assert top.page_number is not None


@pytest.mark.retrieval
def test_hybrid_search_block_type_filter():
    db_path = Path("data/knowledge.db")
    if not db_path.exists():
        pytest.skip("No knowledge.db")

    hits = hybrid_search(
        "decoupling capacitor",
        db_path,
        limit=5,
        allowed_block_types={BlockType.CALLOUT_RULE, BlockType.EQUATION_BLOCK},
    )
    for h in hits:
        assert h.block_type in {"CALLOUT_RULE", "EQUATION_BLOCK"}


def test_extract_rules_for_proposal_populated():
    proposal = DesignProposal(
        topology="buck",
        primary_ic_mpn="TPS54302",
        primary_ic_package="SOT-23-6",
        primary_ic_stock=1000,
        primary_ic_price=0.30,
        primary_ic_is_basic=True,
    )
    spec = DesignSpec(vin_min=4.5, vin_max=5.5, vout=3.3, iout=0.5, topology="buck")

    extract_rules_for_proposal(proposal, spec=spec)
    assert len(proposal.rule_checks) > 0

    # Ensure it is not deferred
    statuses = [rc.status for rc in proposal.rule_checks]
    assert "DEFERRED" not in statuses

    # Check for presence of citations
    citations = [rc.citation for rc in proposal.rule_checks if rc.citation]
    assert len(citations) > 0
    assert any("p." in c for c in citations)


def test_extract_rules_for_proposal_ldo():
    proposal = DesignProposal(
        topology="ldo",
        primary_ic_mpn="LM1117",
        primary_ic_package="SOT-223",
        primary_ic_stock=500,
        primary_ic_price=0.15,
        primary_ic_is_basic=True,
    )
    spec = DesignSpec(vin_min=4.5, vin_max=5.5, vout=3.3, iout=0.5, topology="ldo")

    extract_rules_for_proposal(proposal, spec=spec)
    assert len(proposal.rule_checks) > 0

    descriptions = " ".join(rc.description for rc in proposal.rule_checks)
    assert "power_dissipation_w" in descriptions or "thermal" in descriptions.lower() or "ldo" in descriptions.lower()


@pytest.mark.retrieval
def test_cli_lookup_shows_block_type():
    db_path = Path("data/knowledge.db")
    if not db_path.exists():
        pytest.skip("No knowledge.db")

    res = subprocess.run(
        [sys.executable, "-m", "src.cli", "lookup", "decoupling capacitor loop inductance", "--limit", "2"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0
    assert "score=" in res.stdout
    # Verify block type is printed in output e.g. [CALLOUT_RULE] or [EQUATION_BLOCK] or [HEURISTIC_PROSE]
    assert any(tag in res.stdout for tag in ["[CALLOUT_RULE]", "[EQUATION_BLOCK]", "[HEURISTIC_PROSE]", "[PARAMETER_TABLE]", "[GENERAL_PROSE]"])
