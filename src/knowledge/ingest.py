"""Knowledge base textbook ingestion pipeline.

Reads engineering textbooks (PDF and EPUB), applies boundary-aware intelligent
chunking, generates embeddings with nomic-embed-text-v1.5, and stores vectors
in SQLite using sqlite-vec.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import struct
import sys
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import pypdf
import sqlite_vec
import torch
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer
from transformers import AutoTokenizer
from transformers.modeling_utils import ModuleUtilsMixin

# Compatibility patch for transformers v5 with nomic-ai/nomic-embed-text-v1.5
if not hasattr(ModuleUtilsMixin, "get_extended_attention_mask"):

    def _get_extended_attention_mask(self: Any, attention_mask: torch.Tensor, input_shape: Any = None, dtype: Any = None) -> torch.Tensor:
        if dtype is None:
            dtype = self.dtype
        if attention_mask.dim() == 3:
            extended_attention_mask = attention_mask[:, None, :, :]
        elif attention_mask.dim() == 2:
            extended_attention_mask = attention_mask[:, None, None, :]
        else:
            raise ValueError(f"Wrong shape for attention_mask (shape {attention_mask.shape})")
        extended_attention_mask = extended_attention_mask.to(dtype=dtype)
        extended_attention_mask = (1.0 - extended_attention_mask) * torch.finfo(dtype).min
        return extended_attention_mask

    ModuleUtilsMixin.get_extended_attention_mask = _get_extended_attention_mask


DEFAULT_MODEL_NAME = "nomic-ai/nomic-embed-text-v1.5"
DEFAULT_MAX_CHUNK_TOKENS = 512
DEFAULT_SHORT_PARAGRAPH_TOKENS = 100
DOCUMENT_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "

# Header regexes
CHAPTER_RE = re.compile(r"^Chapter\s+(\d+|[IVXLCDM]+)[\s:.\-]*(.*)$", re.IGNORECASE)
SECTION_RE = re.compile(r"^(\d+\.\d+(?:\.\d+)?)\s+(.+)$")
ALL_CAPS_RE = re.compile(r"^[A-Z0-9\s,\-:]{3,50}$")

# Global cached model and tokenizer
_cached_model: SentenceTransformer | None = None
_cached_tokenizer: Any | None = None


def get_model(model_name: str = DEFAULT_MODEL_NAME) -> SentenceTransformer:
    """Load and cache SentenceTransformer embedding model."""
    global _cached_model
    if _cached_model is None:
        _cached_model = SentenceTransformer(model_name, trust_remote_code=True)
    return _cached_model


def get_tokenizer(model_name: str = DEFAULT_MODEL_NAME) -> Any:
    """Load and cache HuggingFace tokenizer."""
    global _cached_tokenizer
    if _cached_tokenizer is None:
        _cached_tokenizer = AutoTokenizer.from_pretrained(model_name)
    return _cached_tokenizer


class IngestionReport(BaseModel):
    """Overall report for a batch of textbooks ingested."""
    books_processed: int = 0
    chunks_created: int = 0
    duration_seconds: float = 0.0
    errors: list[str] = Field(default_factory=list)


class BookIngestionResult(BaseModel):
    """Result of ingesting a single textbook."""
    book_id: int
    title: str
    chunks_count: int
    status: str  # 'ingested', 'skipped', 'error'
    error: str | None = None


@dataclass
class TextChunk:
    """Intermediate representation of a textbook chunk before embedding."""
    page_number: int | None
    chapter: str | None
    section: str | None
    text: str
    token_count: int


def file_sha256(path: Path) -> str:
    """Compute hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def init_db(conn: sqlite3.Connection, model_name: str = DEFAULT_MODEL_NAME) -> None:
    """Initialize database tables and sqlite-vec virtual table."""
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.execute("PRAGMA journal_mode=WAL;")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS books (
            id INTEGER PRIMARY KEY,
            path TEXT NOT NULL UNIQUE,
            title TEXT,
            author TEXT,
            total_pages INTEGER,
            ingested_at TEXT NOT NULL,
            file_hash TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chunks (
            id INTEGER PRIMARY KEY,
            book_id INTEGER NOT NULL REFERENCES books(id),
            page_number INTEGER,
            chapter TEXT,
            section TEXT,
            text TEXT NOT NULL,
            token_count INTEGER NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(
            chunk_id INTEGER PRIMARY KEY,
            embedding FLOAT[768]
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS chunks_book_idx ON chunks(book_id);")

    # Store or verify embedding model name in meta
    cur = conn.execute("SELECT value FROM meta WHERE key = 'embedding_model'")
    row = cur.fetchone()
    if row is None:
        conn.execute("INSERT INTO meta(key, value) VALUES ('embedding_model', ?)", (model_name,))
    conn.commit()


def extract_pages(file_path: Path) -> list[tuple[int, str]]:
    """Extract (page_number, text) tuples from PDF or EPUB file."""
    pages: list[tuple[int, str]] = []
    suffix = file_path.suffix.lower()

    if suffix == ".pdf":
        reader = pypdf.PdfReader(str(file_path))
        for page_idx, page in enumerate(reader.pages, start=1):
            try:
                txt = page.extract_text() or ""
                pages.append((page_idx, txt))
            except Exception:
                pages.append((page_idx, ""))
    elif suffix == ".epub":
        with zipfile.ZipFile(str(file_path)) as z:
            html_names = sorted(
                n for n in z.namelist() if n.lower().endswith((".html", ".xhtml", ".htm"))
            )
            for page_idx, name in enumerate(html_names, start=1):
                try:
                    raw_bytes = z.read(name)
                    decoded = raw_bytes.decode("utf-8", errors="replace")
                    # Clean html tags
                    clean_txt = re.sub(r"<[^>]+>", " ", decoded)
                    clean_txt = re.sub(r"&[a-z]+;", " ", clean_txt)
                    pages.append((page_idx, clean_txt))
                except Exception:
                    pages.append((page_idx, ""))
    else:
        # Fallback to plain text
        txt = file_path.read_text(encoding="utf-8", errors="replace")
        pages.append((1, txt))

    return pages


def _detect_header(line: str) -> tuple[str | None, str | None]:
    """Detect chapter or section headers in a line.

    Returns:
        (chapter_title, section_title)
    """
    s = line.strip()
    if not s:
        return None, None

    ch_m = CHAPTER_RE.match(s)
    if ch_m:
        return s, None

    sec_m = SECTION_RE.match(s)
    if sec_m:
        return None, s

    # Short uppercase line heuristic
    if ALL_CAPS_RE.match(s) and any(c.isalpha() for c in s) and len(s) >= 4 and len(s) <= 45:
        return s, None

    return None, None


def chunk_book_pages(
    pages: list[tuple[int, str]],
    tokenizer: Any,
    max_chunk_tokens: int = DEFAULT_MAX_CHUNK_TOKENS,
    short_para_threshold: int = DEFAULT_SHORT_PARAGRAPH_TOKENS,
) -> list[TextChunk]:
    """Intelligently chunk extracted book pages preserving headers and page numbers.

    Rules:
    - Split by paragraph boundaries (blank lines)
    - If paragraph > max_chunk_tokens, split at sentence boundaries
    - Merge consecutive short paragraphs (< 100 tokens) up to max_chunk_tokens
    - Detect chapter/section headers
    """
    chunks: list[TextChunk] = []
    current_chapter: str | None = None
    current_section: str | None = None

    def count_tokens(text: str) -> int:
        return len(tokenizer.encode(text, add_special_tokens=False))

    # Buffer for merging consecutive short paragraphs
    accumulated_text: list[str] = []
    accumulated_tokens = 0
    accumulated_page: int | None = None
    accumulated_chapter: str | None = None
    accumulated_section: str | None = None

    def flush_accumulated() -> None:
        nonlocal accumulated_text, accumulated_tokens, accumulated_page
        nonlocal accumulated_chapter, accumulated_section
        if accumulated_text:
            combined = "\n\n".join(accumulated_text).strip()
            if combined:
                chunks.append(
                    TextChunk(
                        page_number=accumulated_page,
                        chapter=accumulated_chapter,
                        section=accumulated_section,
                        text=combined,
                        token_count=accumulated_tokens,
                    )
                )
        accumulated_text = []
        accumulated_tokens = 0
        accumulated_page = None
        accumulated_chapter = None
        accumulated_section = None

    for page_num, page_text in pages:
        if not page_text.strip():
            continue

        raw_paragraphs = re.split(r"\n\s*\n", page_text)

        for raw_para in raw_paragraphs:
            para = raw_para.strip()
            if not para:
                continue

            # Header detection
            lines = para.splitlines()
            if lines:
                new_ch, new_sec = _detect_header(lines[0])
                if new_ch:
                    flush_accumulated()
                    current_chapter = new_ch
                    if len(lines) == 1:
                        continue  # Header alone, next text will inherit
                if new_sec:
                    flush_accumulated()
                    current_section = new_sec
                    if len(lines) == 1:
                        continue

            para_tokens = count_tokens(para)

            # Case 1: Paragraph exceeds max_chunk_tokens -> split at sentence boundaries
            if para_tokens > max_chunk_tokens:
                flush_accumulated()
                # Split at sentence boundaries
                sentences = re.split(r"(?<=[.!?])\s+", para)
                sub_accum: list[str] = []
                sub_tokens = 0

                for s in sentences:
                    s_clean = s.strip()
                    if not s_clean:
                        continue
                    s_tokens = count_tokens(s_clean)

                    # Single ultra-long sentence fallback
                    if s_tokens > max_chunk_tokens:
                        if sub_accum:
                            chunks.append(
                                TextChunk(
                                    page_number=page_num,
                                    chapter=current_chapter,
                                    section=current_section,
                                    text=" ".join(sub_accum),
                                    token_count=sub_tokens,
                                )
                            )
                            sub_accum = []
                            sub_tokens = 0
                        # Chunk the long sentence by words
                        words = s_clean.split()
                        w_accum: list[str] = []
                        w_tokens = 0
                        for w in words:
                            wt = count_tokens(w)
                            if w_tokens + wt > max_chunk_tokens and w_accum:
                                chunks.append(
                                    TextChunk(
                                        page_number=page_num,
                                        chapter=current_chapter,
                                        section=current_section,
                                        text=" ".join(w_accum),
                                        token_count=w_tokens,
                                    )
                                )
                                w_accum = []
                                w_tokens = 0
                            w_accum.append(w)
                            w_tokens += wt
                        if w_accum:
                            chunks.append(
                                TextChunk(
                                    page_number=page_num,
                                    chapter=current_chapter,
                                    section=current_section,
                                    text=" ".join(w_accum),
                                    token_count=w_tokens,
                                )
                            )
                        continue

                    if sub_tokens + s_tokens > max_chunk_tokens and sub_accum:
                        chunks.append(
                            TextChunk(
                                page_number=page_num,
                                chapter=current_chapter,
                                section=current_section,
                                text=" ".join(sub_accum),
                                token_count=sub_tokens,
                            )
                        )
                        sub_accum = []
                        sub_tokens = 0

                    sub_accum.append(s_clean)
                    sub_tokens += s_tokens

                if sub_accum:
                    chunks.append(
                        TextChunk(
                            page_number=page_num,
                            chapter=current_chapter,
                            section=current_section,
                            text=" ".join(sub_accum),
                            token_count=sub_tokens,
                        )
                    )

            # Case 2: Short paragraph (< short_para_threshold) -> candidate for merging
            elif para_tokens < short_para_threshold:
                if accumulated_tokens + para_tokens <= max_chunk_tokens:
                    if not accumulated_text:
                        accumulated_page = page_num
                        accumulated_chapter = current_chapter
                        accumulated_section = current_section
                    accumulated_text.append(para)
                    accumulated_tokens += para_tokens
                else:
                    flush_accumulated()
                    accumulated_page = page_num
                    accumulated_chapter = current_chapter
                    accumulated_section = current_section
                    accumulated_text.append(para)
                    accumulated_tokens = para_tokens

            # Case 3: Regular paragraph within range [100, 512]
            else:
                flush_accumulated()
                chunks.append(
                    TextChunk(
                        page_number=page_num,
                        chapter=current_chapter,
                        section=current_section,
                        text=para,
                        token_count=para_tokens,
                    )
                )

    flush_accumulated()
    return chunks


def extract_metadata(file_path: Path) -> tuple[str, str | None]:
    """Derive book title and author from filename or PDF metadata."""
    title = file_path.stem
    author = None

    # Check filename pattern "Title (Author)"
    m = re.match(r"^(.*?)\s*\((.*?)\)$", title)
    if m:
        title = m.group(1).strip()
        author = m.group(2).strip()

    if file_path.suffix.lower() == ".pdf":
        try:
            reader = pypdf.PdfReader(str(file_path))
            meta = reader.metadata
            if meta:
                if meta.title and len(meta.title.strip()) > 3:
                    title = meta.title.strip()
                if meta.author and len(meta.author.strip()) > 2 and not author:
                    author = meta.author.strip()
        except Exception:
            pass

    return title, author


def ingest_single_book(
    pdf_path: Path,
    db_path: Path,
    force: bool = False,
    model_name: str = DEFAULT_MODEL_NAME,
    batch_size: int = 32,
) -> BookIngestionResult:
    """Ingest a single textbook file into the knowledge base database."""
    if not pdf_path.exists():
        return BookIngestionResult(
            book_id=-1,
            title=pdf_path.name,
            chunks_count=0,
            status="error",
            error=f"File not found: {pdf_path}",
        )

    file_hash = file_sha256(pdf_path)
    title, author = extract_metadata(pdf_path)

    conn = sqlite3.connect(str(db_path))
    init_db(conn, model_name=model_name)

    # Check existing book record
    cur = conn.execute("SELECT id, file_hash, title FROM books WHERE path = ?", (str(pdf_path.resolve()),))
    existing = cur.fetchone()

    if existing is not None:
        book_id, existing_hash, existing_title = existing
        if existing_hash == file_hash and not force:
            count = conn.execute("SELECT COUNT(*) FROM chunks WHERE book_id = ?", (book_id,)).fetchone()[0]
            conn.close()
            return BookIngestionResult(
                book_id=book_id,
                title=existing_title or title,
                chunks_count=count,
                status="skipped",
            )
        else:
            # Delete old chunks
            old_chunk_ids = [
                row[0] for row in conn.execute("SELECT id FROM chunks WHERE book_id = ?", (book_id,)).fetchall()
            ]
            for cid in old_chunk_ids:
                conn.execute("DELETE FROM chunks_vec WHERE chunk_id = ?", (cid,))
            conn.execute("DELETE FROM chunks WHERE book_id = ?", (book_id,))
            conn.commit()
    else:
        book_id = None

    # Extract pages and chunk
    pages = extract_pages(pdf_path)
    total_pages = len(pages)

    tokenizer = get_tokenizer(model_name)
    chunks = chunk_book_pages(pages, tokenizer)

    if not chunks:
        conn.close()
        return BookIngestionResult(
            book_id=book_id or -1,
            title=title,
            chunks_count=0,
            status="error",
            error="No extractable text chunks found in document",
        )

    now_iso = datetime.now(timezone.utc).isoformat()

    if book_id is None:
        cur = conn.execute(
            """
            INSERT INTO books(path, title, author, total_pages, ingested_at, file_hash)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (str(pdf_path.resolve()), title, author, total_pages, now_iso, file_hash),
        )
        book_id = cur.lastrowid
    else:
        conn.execute(
            """
            UPDATE books
            SET title = ?, author = ?, total_pages = ?, ingested_at = ?, file_hash = ?
            WHERE id = ?
            """,
            (title, author, total_pages, now_iso, file_hash, book_id),
        )
    conn.commit()

    # Generate embeddings and insert chunks
    model = get_model(model_name)

    chunk_rows: list[tuple[int, int | None, str | None, str | None, str, int]] = []
    chunk_texts_to_embed: list[str] = []

    for chunk in chunks:
        cur = conn.execute(
            """
            INSERT INTO chunks(book_id, page_number, chapter, section, text, token_count)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (book_id, chunk.page_number, chunk.chapter, chunk.section, chunk.text, chunk.token_count),
        )
        cid = cur.lastrowid
        chunk_texts_to_embed.append(f"{DOCUMENT_PREFIX}{chunk.text}")
        chunk_rows.append((cid, chunk.page_number, chunk.chapter, chunk.section, chunk.text, chunk.token_count))

    # Batch embedding generation
    total_chunks = len(chunk_texts_to_embed)
    for i in range(0, total_chunks, batch_size):
        batch_texts = chunk_texts_to_embed[i : i + batch_size]
        batch_ids = [chunk_rows[j][0] for j in range(i, min(i + batch_size, total_chunks))]

        embeddings = model.encode(batch_texts, normalize_embeddings=True, show_progress_bar=False)

        for cid, emb in zip(batch_ids, embeddings):
            emb_bytes = struct.pack(f"{len(emb)}f", *emb)
            conn.execute(
                "INSERT INTO chunks_vec(chunk_id, embedding) VALUES (?, ?)",
                (cid, emb_bytes),
            )

        if (i + batch_size) % 100 < batch_size or (i + batch_size) >= total_chunks:
            sys.stderr.write(f"[{pdf_path.name[:30]}] Processed {min(i + batch_size, total_chunks)}/{total_chunks} chunks...\n")
            sys.stderr.flush()

    conn.commit()
    conn.close()

    return BookIngestionResult(
        book_id=book_id,
        title=title,
        chunks_count=total_chunks,
        status="ingested",
    )


def ingest_books(
    books_dir: Path,
    db_path: Path,
    force: bool = False,
    model_name: str = DEFAULT_MODEL_NAME,
) -> IngestionReport:
    """Ingest all textbooks found in books_dir into database at db_path."""
    start_time = time.time()
    report = IngestionReport()

    if not books_dir.exists() or not books_dir.is_dir():
        report.errors.append(f"Books directory not found: {books_dir}")
        return report

    book_files = sorted(
        [p for p in books_dir.iterdir() if p.is_file() and p.suffix.lower() in (".pdf", ".epub", ".txt")]
    )

    for book_file in book_files:
        try:
            res = ingest_single_book(book_file, db_path, force=force, model_name=model_name)
            if res.status == "ingested":
                report.books_processed += 1
                report.chunks_created += res.chunks_count
            elif res.status == "skipped":
                report.books_processed += 1
            elif res.status == "error":
                report.errors.append(f"{book_file.name}: {res.error}")
        except Exception as exc:
            report.errors.append(f"{book_file.name}: {exc}")

    report.duration_seconds = round(time.time() - start_time, 2)
    return report
