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
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import json
import yaml
from src.knowledge.extractors import extract_pages, extract_metadata, SUPPORTED_EXTENSIONS, UnsupportedFormatError
from src.knowledge.conflicts import detect_related_chunks


import pypdf
import sqlite_vec
from pydantic import BaseModel, Field


def _patch_transformers() -> None:
    """Compatibility patch for transformers v5 with nomic-ai/nomic-embed-text-v1.5."""
    import torch
    from transformers.modeling_utils import ModuleUtilsMixin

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
_cached_model: Any | None = None
_cached_tokenizer: Any | None = None


def get_model(model_name: str = DEFAULT_MODEL_NAME) -> Any:
    """Load and cache SentenceTransformer embedding model."""
    global _cached_model
    if _cached_model is None:
        _patch_transformers()
        from sentence_transformers import SentenceTransformer

        _cached_model = SentenceTransformer(model_name, trust_remote_code=True)
    return _cached_model


def get_tokenizer(model_name: str = DEFAULT_MODEL_NAME) -> Any:
    """Load and cache HuggingFace tokenizer."""
    global _cached_tokenizer
    if _cached_tokenizer is None:
        from transformers import AutoTokenizer

        _cached_tokenizer = AutoTokenizer.from_pretrained(model_name)
    return _cached_tokenizer



class UpdateReport(BaseModel):
    files_added: int = 0
    files_updated: int = 0
    files_deleted: int = 0
    files_unchanged: int = 0
    chunks_added: int = 0
    chunks_removed: int = 0
    conflicts_detected: int = 0
    duration_seconds: float = 0.0
    errors: list[str] = Field(default_factory=list)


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
        CREATE TABLE IF NOT EXISTS sources (
            id INTEGER PRIMARY KEY,
            path TEXT NOT NULL UNIQUE,
            sha256 TEXT NOT NULL,
            kind TEXT,
            authority INTEGER DEFAULT 5,
            metadata_json TEXT,
            ingested_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chunks (
            id INTEGER PRIMARY KEY,
            book_id INTEGER REFERENCES books(id),
            source_id INTEGER REFERENCES sources(id),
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
        CREATE TABLE IF NOT EXISTS conflicts (
            id INTEGER PRIMARY KEY,
            chunk_a_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
            chunk_b_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
            similarity REAL NOT NULL,
            kind TEXT NOT NULL,
            detected_at TEXT NOT NULL,
            UNIQUE(chunk_a_id, chunk_b_id)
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
    metadata = extract_metadata(pdf_path)
    title = metadata.get("title")
    author = metadata.get("author")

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

    now_iso = datetime.now(UTC).isoformat()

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

def _get_authority(sources_yaml_path: Path, file_rel_path: str) -> tuple[int, str]:
    if not sources_yaml_path.exists():
        return 5, 'unknown'
    try:
        import yaml
        with open(sources_yaml_path, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f) or {}
    except Exception:
        # Fallback minimal parser
        data = {'authority': {}, 'default': 5}
        try:
            with open(sources_yaml_path, 'r', encoding='utf-8') as f:
                current_section = None
                for line in f:
                    line = line.strip()
                    if line.startswith('#') or not line: continue
                    if line.startswith('authority:'):
                        current_section = 'authority'
                        continue
                    if line.startswith('default:'):
                        data['default'] = int(line.split(':')[1].strip())
                        current_section = None
                        continue
                    if current_section == 'authority' and ':' in line:
                        parts = line.split(':')
                        key = parts[0].strip().strip('"').strip("'")
                        val = int(parts[1].strip())
                        data['authority'][key] = val
        except Exception:
            pass
            
    auth_rules = data.get('authority', {})
    default_auth = data.get('default', 5)
    
    # Matching rule: first substring match
    for k, v in auth_rules.items():
        if k in file_rel_path:
            return v, 'unknown'
    return default_auth, 'unknown'

def update_knowledge_base(books_dir: Path, db_path: Path, force: bool = False, dry_run: bool = False) -> UpdateReport:
    start_time = time.time()
    report = UpdateReport()
    
    if not books_dir.exists() or not books_dir.is_dir():
        report.errors.append(f"Books directory not found: {books_dir}")
        return report
        
    manifest_path = books_dir / "_manifest.json"
    sources_yaml_path = books_dir / "_sources.yaml"
    
    manifest = {"version": 1, "updated_at": "", "files": {}}
    if manifest_path.exists():
        try:
            with open(manifest_path, 'r', encoding='utf-8') as f:
                manifest = json.load(f)
        except Exception as e:
            report.errors.append(f"Failed to load manifest: {e}")
            
    # Connect and init DB (even for dry run, to do migration check)
    conn = sqlite3.connect(str(db_path))
    init_db(conn, model_name=DEFAULT_MODEL_NAME)
    
    # Check if migration needed
    cur = conn.execute("SELECT COUNT(*) FROM sources")
    sources_count = cur.fetchone()[0]
    cur = conn.execute("SELECT COUNT(*) FROM books")
    books_count = cur.fetchone()[0]
    
    # Ensure source_id column exists on chunks (for older DBs)
    chunk_cols = [r[1] for r in conn.execute("PRAGMA table_info(chunks)")]
    if "source_id" not in chunk_cols:
        conn.execute("ALTER TABLE chunks ADD COLUMN source_id INTEGER REFERENCES sources(id)")
        conn.commit()

    if sources_count == 0 and books_count > 0 and not dry_run:
        # Migrate books to sources
        sys.stderr.write("Migrating legacy books table to sources table...\n")
        books_rows = conn.execute("SELECT id, path, title, author, total_pages, ingested_at, file_hash FROM books").fetchall()
        for row in books_rows:
            b_id, b_path, b_title, b_author, b_pages, b_ingested, b_hash = row
            try:
                rel_path = str(Path(b_path).relative_to(books_dir.resolve()))
            except ValueError:
                rel_path = Path(b_path).name
            
            meta = json.dumps({"title": b_title, "author": b_author, "page_count": b_pages})
            auth, kind = _get_authority(sources_yaml_path, rel_path)
            
            cur = conn.execute("""
                INSERT INTO sources (path, sha256, kind, authority, metadata_json, ingested_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (rel_path, b_hash, kind, auth, meta, b_ingested))
            new_source_id = cur.lastrowid
            
            conn.execute("UPDATE chunks SET source_id = ? WHERE book_id = ?", (new_source_id, b_id))
            
            # Add to manifest
            manifest["files"][rel_path] = {
                "sha256": b_hash,
                "size": Path(b_path).stat().st_size if Path(b_path).exists() else 0,
                "mtime": Path(b_path).stat().st_mtime if Path(b_path).exists() else 0,
                "source_id": new_source_id,
                "ingested_at": b_ingested
            }
        conn.commit()
    
    current_files = {}
    for root, dirs, files in os.walk(books_dir):
        for name in files:
            p = Path(root) / name
            if p.name.startswith("_"):
                continue
            if p.suffix.lower() in SUPPORTED_EXTENSIONS:
                try:
                    rel_path = str(p.relative_to(books_dir))
                    current_files[rel_path] = p
                except ValueError:
                    continue
                    
    queued_ingest = []
    queued_delete = []
    
    for rel_path, p in current_files.items():
        try:
            stat = p.stat()
            size = stat.st_size
            if size == 0:
                manifest_entry = manifest["files"].get(rel_path)
                if not manifest_entry:
                    manifest["files"][rel_path] = {"sha256": "", "size": 0, "mtime": stat.st_mtime, "source_id": None, "ingested_at": datetime.now(UTC).isoformat()}
                report.files_unchanged += 1
                continue
                
            mtime = stat.st_mtime
            
            manifest_entry = manifest["files"].get(rel_path)
            
            # Fast path: check mtime and size first, only hash if force or mismatched
            if not force and manifest_entry and manifest_entry.get("size") == size and manifest_entry.get("mtime") == mtime:
                report.files_unchanged += 1
                continue
                
            file_hash = file_sha256(p)
            
            if not manifest_entry:
                queued_ingest.append((rel_path, p, file_hash, size, mtime, "new"))
            else:
                if manifest_entry.get("sha256") == file_hash and not force:
                    # Just update mtime in manifest
                    manifest["files"][rel_path]["mtime"] = mtime
                    report.files_unchanged += 1
                else:
                    queued_ingest.append((rel_path, p, file_hash, size, mtime, "update"))
        except Exception as e:
            report.errors.append(f"{rel_path}: {e}")
            
    # Find deletions
    for rel_path, entry in manifest["files"].items():
        if rel_path not in current_files and entry.get("source_id") is not None:
            queued_delete.append((rel_path, entry["source_id"]))
            
    if dry_run:
        print("Knowledge base update (DRY RUN)")
        print(f"  Books directory: {books_dir}")
        print(f"  Database:        {db_path}")
        print(f"\n  New files:       {len([x for x in queued_ingest if x[5] == 'new'])}")
        print(f"  Updated:         {len([x for x in queued_ingest if x[5] == 'update'])}")
        print(f"  Deleted:         {len(queued_delete)}")
        print(f"  Unchanged:       {report.files_unchanged}")
        conn.close()
        return report
        
    tokenizer = get_tokenizer(DEFAULT_MODEL_NAME)
    model = get_model(DEFAULT_MODEL_NAME)
    
    # Process deletions
    for rel_path, source_id in queued_delete:
        try:
            old_chunk_ids = [row[0] for row in conn.execute("SELECT id FROM chunks WHERE source_id = ?", (source_id,)).fetchall()]
            for cid in old_chunk_ids:
                conn.execute("DELETE FROM chunks_vec WHERE chunk_id = ?", (cid,))
            conn.execute("DELETE FROM chunks WHERE source_id = ?", (source_id,))
            conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
            conn.commit()
            del manifest["files"][rel_path]
            report.files_deleted += 1
            report.chunks_removed += len(old_chunk_ids)
        except Exception as e:
            report.errors.append(f"Failed to delete {rel_path}: {e}")
            
    # Process ingestions
    for rel_path, p, file_hash, size, mtime, action in queued_ingest:
        start_ingest = time.time()
        try:
            pages = extract_pages(p)
            chunks = chunk_book_pages(pages, tokenizer)
            metadata = extract_metadata(p)
            metadata["page_count"] = len(pages)
            meta_json = json.dumps(metadata)
            
            auth, kind = _get_authority(sources_yaml_path, rel_path)
            now_iso = datetime.now(UTC).isoformat()
            
            if action == "update":
                source_id = manifest["files"][rel_path]["source_id"]
                old_chunk_ids = [row[0] for row in conn.execute("SELECT id FROM chunks WHERE source_id = ?", (source_id,)).fetchall()]
                for cid in old_chunk_ids:
                    conn.execute("DELETE FROM chunks_vec WHERE chunk_id = ?", (cid,))
                conn.execute("DELETE FROM chunks WHERE source_id = ?", (source_id,))
                
                conn.execute("""
                    UPDATE sources SET sha256 = ?, kind = ?, authority = ?, metadata_json = ?, ingested_at = ?
                    WHERE id = ?
                """, (file_hash, kind, auth, meta_json, now_iso, source_id))
                
                report.files_updated += 1
                report.chunks_removed += len(old_chunk_ids)
            else:
                cur = conn.execute("""
                    INSERT INTO sources (path, sha256, kind, authority, metadata_json, ingested_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (rel_path, file_hash, kind, auth, meta_json, now_iso))
                source_id = cur.lastrowid
                report.files_added += 1
                
            conn.commit()
            
            # Insert new chunks
            chunk_rows = []
            chunk_texts_to_embed = []
            for chunk in chunks:
                cur = conn.execute("""
                    INSERT INTO chunks(book_id, source_id, page_number, chapter, section, text, token_count)
                    VALUES (NULL, ?, ?, ?, ?, ?, ?)
                """, (source_id, chunk.page_number, chunk.chapter, chunk.section, chunk.text, chunk.token_count))
                cid = cur.lastrowid
                chunk_texts_to_embed.append(f"{DOCUMENT_PREFIX}{chunk.text}")
                chunk_rows.append(cid)
                
            report.chunks_added += len(chunk_rows)
            
            batch_size = 32
            total_chunks = len(chunk_texts_to_embed)
            for i in range(0, total_chunks, batch_size):
                batch_texts = chunk_texts_to_embed[i : i + batch_size]
                batch_ids = chunk_rows[i : i + batch_size]
                embeddings = model.encode(batch_texts, normalize_embeddings=True, show_progress_bar=False)
                for cid, emb in zip(batch_ids, embeddings):
                    emb_bytes = struct.pack(f"{len(emb)}f", *emb)
                    conn.execute("INSERT INTO chunks_vec(chunk_id, embedding) VALUES (?, ?)", (cid, emb_bytes))
                    
            conn.commit()
            
            # Run similarity detection
            related_pairs = detect_related_chunks(db_path, source_id)
            report.conflicts_detected += len(related_pairs)
            
            manifest["files"][rel_path] = {
                "sha256": file_hash,
                "size": size,
                "mtime": mtime,
                "source_id": source_id,
                "ingested_at": now_iso
            }
            
            dur = time.time() - start_ingest
            print(f"  {rel_path} ....................... {len(chunks)} chunks ({dur:.1f}s)")
            
        except Exception as e:
            report.errors.append(f"{rel_path}: {e}")
            
    manifest["updated_at"] = datetime.now(UTC).isoformat()
    try:
        with open(manifest_path, 'w', encoding='utf-8') as f:
            json.dump(manifest, f, indent=2)
    except Exception as e:
        report.errors.append(f"Failed to save manifest: {e}")
        
    conn.close()
    report.duration_seconds = round(time.time() - start_time, 2)
    return report
