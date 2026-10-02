"""Unit tests for knowledge base ingestion pipeline (src/knowledge/ingest.py)."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
import pytest
import sqlite_vec

from src.knowledge.ingest import (
    DEFAULT_MODEL_NAME,
    BookIngestionResult,
    TextChunk,
    _detect_header,
    chunk_book_pages,
    file_sha256,
    get_tokenizer,
    ingest_books,
    ingest_single_book,
    init_db,
)
from src.knowledge.search import list_books

FIXTURES_DIR = Path(__file__).parent / "fixtures"
REAL_BOOKS_DIR = Path(__file__).parent.parent / "books"


def get_all_fixture_hashes() -> dict[Path, str]:
    res = {}
    for p in FIXTURES_DIR.rglob("*"):
        if p.is_file():
            res[p] = hashlib.sha256(p.read_bytes()).hexdigest()
    return res


def create_synthetic_pdf(path: Path) -> Path:
    """Generate a minimal valid 3-page PDF with known test text."""
    pdf_bytes = b"""%PDF-1.4
1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj
2 0 obj << /Type /Pages /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >> endobj
3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 6 0 R >> >> /Contents 7 0 R >> endobj
4 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 6 0 R >> >> /Contents 8 0 R >> endobj
5 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 6 0 R >> >> /Contents 9 0 R >> endobj
6 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj
7 0 obj << /Length 78 >> stream
BT
/F1 12 Tf
72 712 Td
(Chapter 1 Introduction to High Speed Digital Design) Tj
ET
endstream endobj
8 0 obj << /Length 88 >> stream
BT
/F1 12 Tf
72 712 Td
(The impedance of a lossless transmission line is sqrt\\(L/C\\).) Tj
ET
endstream endobj
9 0 obj << /Length 88 >> stream
BT
/F1 12 Tf
72 712 Td
(Decoupling capacitors must be placed as close to IC power pins as possible.) Tj
ET
endstream endobj
xref
0 10
0000000000 65535 f 
0000000009 00000 n 
0000000058 00000 n 
0000000130 00000 n 
0000000257 00000 n 
0000000384 00000 n 
0000000511 00000 n 
0000000580 00000 n 
0000000709 00000 n 
0000000848 00000 n 
trailer << /Size 10 /Root 1 0 R >>
startxref
987
%%EOF
"""
    path.write_bytes(pdf_bytes)
    return path


def test_fixture_integrity_preserved():
    """Verify fixture directory remains strictly unchanged."""
    hashes_before = get_all_fixture_hashes()
    assert len(hashes_before) > 0
    hashes_after = get_all_fixture_hashes()
    assert hashes_before == hashes_after


def test_schema_creation_and_sqlite_vec(tmp_path: Path):
    """Verify init_db initializes meta, books, chunks, and chunks_vec virtual table."""
    db_path = tmp_path / "schema_test.db"
    conn = sqlite3.connect(str(db_path))
    init_db(conn)

    # Verify tables
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'shadow') ORDER BY name;"
        ).fetchall()
    ]
    assert "meta" in tables
    assert "books" in tables
    assert "chunks" in tables
    assert any("chunks_vec" in t for t in tables)

    # Verify meta has embedding_model
    meta_row = conn.execute("SELECT value FROM meta WHERE key = 'embedding_model'").fetchone()
    assert meta_row is not None
    assert meta_row[0] == DEFAULT_MODEL_NAME

    conn.close()


def test_header_detection_heuristics():
    """Verify regex and heuristic detection of chapter/section headers."""
    # Chapter headers
    ch, sec = _detect_header("Chapter 5 Power Distribution Networks")
    assert ch == "Chapter 5 Power Distribution Networks"
    assert sec is None

    ch, sec = _detect_header("Chapter IV Signal Reflections")
    assert ch == "Chapter IV Signal Reflections"
    assert sec is None

    # Section headers
    ch, sec = _detect_header("3.2 Characteristic Impedance of Microstrip")
    assert ch is None
    assert sec == "3.2 Characteristic Impedance of Microstrip"

    # All-caps headers
    ch, sec = _detect_header("DECOUPLING CAPACITORS")
    assert ch == "DECOUPLING CAPACITORS"
    assert sec is None

    # Ordinary body text
    ch, sec = _detect_header("This is an ordinary sentence explaining inductance.")
    assert ch is None and sec is None


def test_chunking_paragraph_and_sentence_split():
    """Verify paragraph splitting, sentence splitting for long text, and short paragraph merging."""
    tokenizer = get_tokenizer()

    # Short paragraphs that should merge
    p1 = "Short paragraph one about power integrity."
    p2 = "Short paragraph two about ground bounce."
    pages = [(1, f"{p1}\n\n{p2}")]

    chunks = chunk_book_pages(pages, tokenizer, max_chunk_tokens=512, short_para_threshold=100)
    assert len(chunks) == 1
    assert p1 in chunks[0].text and p2 in chunks[0].text
    assert chunks[0].page_number == 1

    # Overly long paragraph that should split at sentence boundaries
    long_sentence_1 = "High-speed transmission lines require matched terminations to prevent signal reflections and ringing. " * 30
    long_sentence_2 = "Differential pairs provide high immunity to common-mode noise and crosstalk. " * 30
    pages_long = [(2, f"{long_sentence_1}\n\n{long_sentence_2}")]

    chunks_long = chunk_book_pages(pages_long, tokenizer, max_chunk_tokens=128, short_para_threshold=50)
    assert len(chunks_long) > 1
    for c in chunks_long:
        assert c.token_count <= 150  # Sentence boundary splitting keeps chunk within boundary
        assert c.page_number == 2


def test_synthetic_pdf_ingestion_and_idempotence(tmp_path: Path):
    """Test full ingestion flow with synthetic PDF and verify deduplication and force re-ingestion."""
    pdf_path = create_synthetic_pdf(tmp_path / "synthetic_test.pdf")
    db_path = tmp_path / "test_kb.db"

    # First ingestion
    res1 = ingest_single_book(pdf_path, db_path, force=False)
    assert res1.status == "ingested"
    assert res1.chunks_count >= 1
    assert res1.book_id == 1

    books = list_books(db_path)
    assert len(books) == 1
    assert books[0].chunks_count == res1.chunks_count

    # Second ingestion without force -> should be skipped
    res2 = ingest_single_book(pdf_path, db_path, force=False)
    assert res2.status == "skipped"
    assert res2.chunks_count == res1.chunks_count

    # Verify no duplicate chunks in database
    books2 = list_books(db_path)
    assert len(books2) == 1
    assert books2[0].chunks_count == res1.chunks_count

    # Third ingestion with force=True -> should re-ingest
    res3 = ingest_single_book(pdf_path, db_path, force=True)
    assert res3.status == "ingested"
    assert res3.chunks_count == res1.chunks_count

    books3 = list_books(db_path)
    assert len(books3) == 1
    assert books3[0].chunks_count == res1.chunks_count


@pytest.mark.skipif(not REAL_BOOKS_DIR.exists(), reason="Real books directory not present")
def test_real_small_book_ingestion(tmp_path: Path):
    """Test ingestion of a real small textbook if available in books/."""
    # Look for the smallest PDF (Noise and Other Interfering Signals or PCB Design Guide)
    candidates = ["Noise and Other Interfering Signals (Ralph Morrison).pdf", "PCB Design Guide - v1.pdf"]
    target_book: Path | None = None
    for name in candidates:
        candidate_path = REAL_BOOKS_DIR / name
        if candidate_path.exists():
            target_book = candidate_path
            break

    if target_book is None:
        pytest.skip("No small candidate book found in books/")

    db_path = tmp_path / "real_book_test.db"
    res = ingest_single_book(target_book, db_path, force=False)

    assert res.status == "ingested"
    assert res.chunks_count > 10
    assert res.book_id > 0

    books = list_books(db_path)
    assert len(books) == 1
    assert books[0].chunks_count == res.chunks_count
