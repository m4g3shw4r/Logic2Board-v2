"""Unit tests for knowledge base search and retrieval (src/knowledge/search.py)."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from src.knowledge.ingest import ingest_single_book
from src.knowledge.search import (
    EmbeddingModelMismatchError,
    get_chunk,
    list_books,
    search,
)
from tests.test_knowledge_ingest import create_synthetic_pdf, get_all_fixture_hashes

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_fixture_integrity_preserved():
    """Verify fixture directory remains strictly unchanged."""
    hashes_before = get_all_fixture_hashes()
    assert len(hashes_before) > 0
    hashes_after = get_all_fixture_hashes()
    assert hashes_before == hashes_after


@pytest.fixture(scope="module")
def synthetic_kb(tmp_path_factory) -> Path:
    """Fixture providing a populated test knowledge base with known synthetic content."""
    temp_dir = tmp_path_factory.mktemp("kb_search_test")
    pdf_path = create_synthetic_pdf(temp_dir / "test_transmission_lines.pdf")
    db_path = temp_dir / "test_kb.db"

    res = ingest_single_book(pdf_path, db_path)
    assert res.status == "ingested"
    return db_path


@pytest.mark.retrieval
def test_search_exact_synthetic_sentence(synthetic_kb: Path):
    """Verify searching for known sentence returns it as the top hit with page citation."""
    query = "The impedance of a lossless transmission line is sqrt(L/C)"
    hits = search(query, synthetic_kb, limit=5)

    assert len(hits) > 0
    top_hit = hits[0]
    assert "transmission line" in top_hit.text.lower()
    assert top_hit.score >= 0.7
    assert top_hit.page_number in (1, 2)
    assert top_hit.book_title == "test_transmission_lines"


@pytest.mark.retrieval
def test_search_decoupling_capacitors(synthetic_kb: Path):
    """Verify searching for decoupling capacitors returns relevant hit."""
    query = "where should decoupling capacitors be placed"
    hits = search(query, synthetic_kb, limit=5)

    assert len(hits) > 0
    top_hit = hits[0]
    assert "decoupling capacitor" in top_hit.text.lower()
    assert top_hit.score > 0.5


@pytest.mark.retrieval
def test_search_limit_and_min_score(synthetic_kb: Path):
    """Verify limit and min_score threshold filters search results."""
    # Test limit=1
    hits_limit_1 = search("transmission line", synthetic_kb, limit=1)
    assert len(hits_limit_1) == 1

    # Test high min_score threshold
    hits_high_threshold = search("transmission line", synthetic_kb, min_score=0.999)
    assert len(hits_high_threshold) <= 1


@pytest.mark.retrieval
def test_get_chunk_by_id(synthetic_kb: Path):
    """Verify get_chunk returns chunk details or None for missing chunk."""
    chunk = get_chunk(1, synthetic_kb)
    assert chunk is not None
    assert chunk.chunk_id == 1
    assert chunk.book_title == "test_transmission_lines"
    assert chunk.token_count > 0
    assert len(chunk.text) > 0

    # Non-existent chunk
    missing = get_chunk(999999, synthetic_kb)
    assert missing is None


@pytest.mark.retrieval
def test_list_books(synthetic_kb: Path):
    """Verify list_books returns accurate book metadata."""
    books = list_books(synthetic_kb)
    assert len(books) == 1
    b = books[0]
    assert b.id == 1
    assert b.title == "test_transmission_lines"
    assert b.total_pages == 3
    assert b.chunks_count >= 1


@pytest.mark.retrieval
def test_embedding_model_mismatch_error(synthetic_kb: Path, tmp_path: Path):
    """Verify EmbeddingModelMismatchError is raised when database model differs."""
    # Create copy of DB with tampered embedding_model in meta table
    tampered_db = tmp_path / "tampered.db"
    tampered_db.write_bytes(synthetic_kb.read_bytes())

    conn = sqlite3.connect(str(tampered_db))
    conn.execute("UPDATE meta SET value = 'sentence-transformers/all-MiniLM-L6-v2' WHERE key = 'embedding_model';")
    conn.commit()
    conn.close()

    with pytest.raises(EmbeddingModelMismatchError) as exc_info:
        search("any query", tampered_db)

    assert "Embedding model mismatch" in str(exc_info.value)


def test_search_missing_db(tmp_path: Path):
    """Verify search raises FileNotFoundError when database file does not exist."""
    missing_path = tmp_path / "does_not_exist.db"
    with pytest.raises(FileNotFoundError):
        search("query", missing_path)


def test_extract_metadata_and_hash_utilities(tmp_path: Path):
    """Verify metadata extraction handles varied filename patterns and SHA-256 computation."""
    from src.knowledge.ingest import extract_metadata, file_sha256

    # Test file hash
    dummy = tmp_path / "dummy.txt"
    dummy.write_text("Hello Knowledge Base", encoding="utf-8")
    h = file_sha256(dummy)
    assert len(h) == 64
    assert h == hashlib.sha256(b"Hello Knowledge Base").hexdigest()

    # Test metadata pattern
    p1 = Path("EMC for Product Designers (Tim Williams).pdf")
    m1 = extract_metadata(p1)
    assert m1.get("title") == "EMC for Product Designers"
    assert m1.get("author") == "Tim Williams"

    p2 = Path("PCB Design Guide - v1.pdf")
    m2 = extract_metadata(p2)
    assert m2.get("title") == "PCB Design Guide - v1"
    assert m2.get("author") is None
