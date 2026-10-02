from unittest.mock import patch
from pathlib import Path
from src.propose.models import DesignProposal
from src.propose.rules import extract_and_check_rules
from src.knowledge.search import SearchHit


def test_rule_extraction_known_sentence(tmp_path):
    db_file = tmp_path / "knowledge.db"
    db_file.touch()

    proposal = DesignProposal(
        topology="buck",
        primary_ic_mpn="C1",
        primary_ic_package="SOT",
        primary_ic_stock=100,
        primary_ic_price=1.0,
        primary_ic_is_basic=True,
    )

    hit = SearchHit(
        chunk_id=1,
        book_title="The Art of Electronics",
        page_number=372,
        text="The input capacitor must be placed as close as possible to the IC pin, typically within 5mm.",
        score=0.9,
    )

    with patch("src.propose.rules.search", return_value=[hit]):
        extract_and_check_rules(proposal, kb_db_path=str(db_file))
        assert len(proposal.rule_checks) == 1
        rc = proposal.rule_checks[0]
        assert rc.status == "WARN"
        assert "The input capacitor must be placed as close as possible to the IC pin, typically within 5mm." in rc.description
        assert rc.citation == "The Art of Electronics p.372"


def test_vague_hits_do_not_produce_rules(tmp_path):
    db_file = tmp_path / "knowledge.db"
    db_file.touch()

    proposal = DesignProposal(
        topology="buck",
        primary_ic_mpn="C1",
        primary_ic_package="SOT",
        primary_ic_stock=100,
        primary_ic_price=1.0,
        primary_ic_is_basic=True,
    )

    hit = SearchHit(
        chunk_id=2,
        book_title="General Engineering",
        page_number=10,
        text="Engineers should always think carefully about overall project schedule and cost.",
        score=0.8,
    )

    with patch("src.propose.rules.search", return_value=[hit]):
        extract_and_check_rules(proposal, kb_db_path=str(db_file))
        assert len(proposal.rule_checks) == 1
        rc = proposal.rule_checks[0]
        assert rc.status in ["DEFERRED", "N/A"]
        assert "No extractable design rules found in KB" in rc.description
        assert rc.citation is None


def test_rule_deduplication(tmp_path):
    db_file = tmp_path / "knowledge.db"
    db_file.touch()

    proposal = DesignProposal(
        topology="buck",
        primary_ic_mpn="C1",
        primary_ic_package="SOT",
        primary_ic_stock=100,
        primary_ic_price=1.0,
        primary_ic_is_basic=True,
    )

    hit1 = SearchHit(
        chunk_id=3,
        book_title="Book A",
        page_number=10,
        text="The bypass capacitor must connect directly to ground plane.",
        score=0.9,
    )
    hit2 = SearchHit(
        chunk_id=4,
        book_title="Book B",
        page_number=20,
        text="The bypass capacitor must connect directly to ground plane.",
        score=0.85,
    )

    with patch("src.propose.rules.search", return_value=[hit1, hit2]):
        extract_and_check_rules(proposal, kb_db_path=str(db_file))
        assert len(proposal.rule_checks) == 1
        assert "bypass capacitor must connect directly to ground plane" in proposal.rule_checks[0].description
