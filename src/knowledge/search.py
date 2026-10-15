"""Knowledge base vector search, FTS5 full-text, and hybrid RRF retrieval engine.

Combines sqlite-vec semantic search with SQLite FTS5 lexical ranking via
Reciprocal Rank Fusion (RRF), block-type multipliers, and structural sieve filtering.
"""

from __future__ import annotations

import collections
import json
import re
import sqlite3
import struct
from pathlib import Path
from typing import Any

import sqlite_vec
from pydantic import BaseModel, Field

from src.knowledge.ingest import (
    DEFAULT_MODEL_NAME,
    QUERY_PREFIX,
    get_model,
)
from src.knowledge.sieve import (
    BLOCK_TYPE_WEIGHTS,
    BlockType,
    classify_block,
    is_noise_chunk,
)


class EmbeddingModelMismatchError(Exception):
    """Raised when the database embedding model differs from the current model."""


class RelatedChunkRef(BaseModel):
    chunk_id: int
    source_path: str
    kind: str
    similarity: float
    snippet: str


class SearchHit(BaseModel):
    """Search result representing a retrieved textbook chunk."""
    chunk_id: int
    book_title: str
    page_number: int | None = None
    chapter: str | None = None
    section: str | None = None
    text: str
    score: float = Field(ge=0.0)
    source_path: str | None = None
    source_authority: int = 5
    related_chunks: list[RelatedChunkRef] = Field(default_factory=list)
    block_type: str | None = None


class ChunkDetail(BaseModel):
    """Detailed view of a textbook chunk with full metadata."""
    chunk_id: int
    book_id: int
    book_title: str
    page_number: int | None = None
    chapter: str | None = None
    section: str | None = None
    text: str
    token_count: int
    block_type: str | None = None


class BookInfo(BaseModel):
    """Information about an ingested textbook in the knowledge base."""
    id: int
    path: str
    title: str | None = None
    author: str | None = None
    total_pages: int | None = None
    chunks_count: int = 0
    ingested_at: str


def ensure_schema_and_fts(conn: sqlite3.Connection) -> None:
    """Ensure block_type column, chunks_fts virtual table, and sync triggers exist."""
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(chunks)").fetchall()]
        if not cols:
            return

        if "block_type" not in cols:
            conn.execute("ALTER TABLE chunks ADD COLUMN block_type TEXT;")
            rows = conn.execute("SELECT id, text FROM chunks WHERE block_type IS NULL").fetchall()
            if rows:
                conn.executemany(
                    "UPDATE chunks SET block_type = ? WHERE id = ?",
                    [(classify_block(txt).value, cid) for cid, txt in rows],
                )
                conn.commit()

        fts_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunks_fts'"
        ).fetchone()
        if not fts_exists:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    text,
                    book,
                    section,
                    tokenize='unicode61'
                );
                """
            )
            cnt = conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
            if cnt == 0:
                conn.execute(
                    """
                    INSERT INTO chunks_fts(rowid, text, book, section)
                    SELECT c.id, c.text, COALESCE(b.title, s.metadata_json, ''), COALESCE(c.section, '')
                    FROM chunks c
                    LEFT JOIN books b ON b.id = c.book_id
                    LEFT JOIN sources s ON s.id = c.source_id;
                    """
                )
                conn.commit()

        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
                INSERT INTO chunks_fts(rowid, text, book, section)
                VALUES (
                    new.id,
                    new.text,
                    COALESCE(
                        (SELECT title FROM books WHERE id = new.book_id),
                        (SELECT path FROM sources WHERE id = new.source_id),
                        ''
                    ),
                    COALESCE(new.section, '')
                );
            END;
            """
        )
        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
                DELETE FROM chunks_fts WHERE rowid = old.id;
            END;
            """
        )
        conn.commit()
    except sqlite3.OperationalError:
        pass


def _get_connection(db_path: Path) -> sqlite3.Connection:
    """Open SQLite connection with sqlite-vec extension loaded."""
    if not db_path.exists():
        raise FileNotFoundError(f"Knowledge database not found at {db_path}")

    conn = sqlite3.connect(str(db_path))
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.execute("PRAGMA journal_mode=WAL;")
    ensure_schema_and_fts(conn)
    return conn


def _verify_model_compatibility(conn: sqlite3.Connection, expected_model: str) -> None:
    """Verify that database was created with the expected embedding model."""
    cur = conn.execute("SELECT value FROM meta WHERE key = 'embedding_model'")
    row = cur.fetchone()
    if row is None:
        raise EmbeddingModelMismatchError("Database missing 'embedding_model' metadata")
    db_model = row[0]
    if db_model != expected_model:
        raise EmbeddingModelMismatchError(
            f"Embedding model mismatch: database was built with '{db_model}', but '{expected_model}' was requested"
        )


_FTS5_RESERVED_PUNCT = re.compile(r'[\"\'\(\)\:\*\^\-\+\/\\\[\]\{\}\<\>\=\~\!\?\,\;]')
_FTS5_RESERVED_KEYWORDS = {"AND", "OR", "NOT", "NEAR"}


def sanitize_fts5_query(query: str) -> str:
    """Sanitize query string into safe and effective FTS5 expression.

    Safely strips/escapes FTS5 reserved operators and punctuation
    (\", ', (, ), :, *, ^, -, +, /, \\, [, ], NEAR, AND, OR, NOT)
    so arbitrary natural-language or formula strings never raise sqlite3.OperationalError.
    """
    if not query or not query.strip():
        return ""
    cleaned = _FTS5_RESERVED_PUNCT.sub(" ", query)
    tokens: list[str] = []
    for tok in cleaned.split():
        tok_clean = tok.strip()
        if not tok_clean:
            continue
        if tok_clean.upper() in _FTS5_RESERVED_KEYWORDS:
            continue
        safe = tok_clean.replace('"', '""')
        tokens.append(f'"{safe}"')
    return " OR ".join(tokens)


_clean_fts5_query = sanitize_fts5_query


def hybrid_search(
    query: str,
    db_path: Path,
    limit: int = 10,
    min_score: float = 0.0,
    model_name: str = DEFAULT_MODEL_NAME,
    related_limit: int = 3,
    allowed_block_types: set[str | BlockType] | None = None,
) -> list[SearchHit]:
    """Perform Hybrid RRF Search combining FTS5 BM25 and sqlite-vec semantic ranking.

    RRF formula: score = weight_block_type * (1 / (60 + rank_fts) + 1 / (60 + rank_vec))
    Filters noise chunks (prefaces, indices, questions, HDL listings).
    """
    conn = _get_connection(db_path)
    try:
        _verify_model_compatibility(conn, model_name)

        # 1. Vector Search (top 50)
        vec_ranks: dict[int, int] = {}
        try:
            model = get_model(model_name)
            prefixed_query = f"{QUERY_PREFIX}{query.strip()}"
            query_emb = model.encode([prefixed_query], normalize_embeddings=True, show_progress_bar=False)[0]
            query_bytes = struct.pack(f"{len(query_emb)}f", *query_emb)

            v_cur = conn.execute(
                """
                SELECT chunk_id, distance
                FROM chunks_vec
                WHERE embedding MATCH ? AND k = 50
                ORDER BY distance ASC
                """,
                (query_bytes,),
            )
            for r_idx, (cid, _) in enumerate(v_cur.fetchall(), 1):
                vec_ranks[cid] = r_idx
        except Exception:
            vec_ranks = {}

        # 2. FTS5 Lexical Search (top 50)
        fts_ranks: dict[int, int] = {}
        fts_expr = _clean_fts5_query(query)
        if fts_expr:
            try:
                f_cur = conn.execute(
                    """
                    SELECT rowid, rank
                    FROM chunks_fts
                    WHERE chunks_fts MATCH ?
                    ORDER BY rank ASC
                    LIMIT 50
                    """,
                    (fts_expr,),
                )
                for r_idx, (cid, _) in enumerate(f_cur.fetchall(), 1):
                    fts_ranks[cid] = r_idx
            except sqlite3.OperationalError:
                fts_ranks = {}

        candidate_ids = set(vec_ranks.keys()) | set(fts_ranks.keys())
        if not candidate_ids:
            return []

        # 3. Retrieve chunk records
        placeholders = ",".join("?" for _ in candidate_ids)
        c_cur = conn.execute(
            f"""
            SELECT
                c.id,
                COALESCE(s.metadata_json, b.title) as b_title,
                c.page_number,
                c.chapter,
                c.section,
                c.text,
                s.path as source_path,
                s.authority as source_authority,
                c.block_type
            FROM chunks c
            LEFT JOIN sources s ON s.id = c.source_id
            LEFT JOIN books b ON b.id = c.book_id
            WHERE c.id IN ({placeholders})
            """,
            list(candidate_ids),
        )

        has_conflicts = False
        try:
            conn.execute("SELECT 1 FROM conflicts LIMIT 1")
            has_conflicts = True
        except sqlite3.OperationalError:
            pass

        hits: list[SearchHit] = []
        seen_texts = set()

        for row in c_cur.fetchall():
            cid, b_title, page, ch, sec, text, source_path, source_authority, btype_raw = row

            # Reject noise chunks
            if is_noise_chunk(text, sec or ""):
                continue

            # Skip duplicate content
            if text in seen_texts:
                continue

            # Determine block type
            if btype_raw:
                try:
                    btype = BlockType(btype_raw)
                except ValueError:
                    btype = classify_block(text)
            else:
                btype = classify_block(text)

            # Filter by allowed block types if specified
            if allowed_block_types:
                allowed_vals = {
                    t.value if isinstance(t, BlockType) else str(t) for t in allowed_block_types
                }
                if btype.value not in allowed_vals:
                    continue

            # Compute RRF score
            rank_fts = fts_ranks.get(cid)
            rank_vec = vec_ranks.get(cid)

            term_fts = (1.0 / (60.0 + rank_fts)) if rank_fts is not None else 0.0
            term_vec = (1.0 / (60.0 + rank_vec)) if rank_vec is not None else 0.0

            multiplier = BLOCK_TYPE_WEIGHTS.get(btype, 1.0)
            score = multiplier * (term_fts + term_vec)
            score = round(score, 4)

            if score < min_score:
                continue

            seen_texts.add(text)

            # Resolve book title
            title_str = "Unknown"
            if b_title:
                if b_title.startswith("{"):
                    try:
                        title_str = json.loads(b_title).get("title", "Unknown")
                    except Exception:
                        title_str = b_title
                else:
                    title_str = b_title

            source_authority = source_authority if source_authority is not None else 5

            # Related chunks lookup if conflicts table exists
            related_refs: list[RelatedChunkRef] = []
            if has_conflicts:
                conflicts_cur = conn.execute(
                    """
                    SELECT 
                        c2.id,
                        c2.text,
                        s2.path,
                        cf.kind,
                        cf.similarity
                    FROM conflicts cf
                    JOIN chunks c2 ON (cf.chunk_a_id = c2.id OR cf.chunk_b_id = c2.id)
                    JOIN sources s2 ON s2.id = c2.source_id
                    WHERE (cf.chunk_a_id = ? OR cf.chunk_b_id = ?) 
                      AND c2.id != ?
                    """,
                    (cid, cid, cid),
                )
                all_related = conflicts_cur.fetchall()
                all_related.sort(key=lambda x: (x[2] != source_path, x[4]), reverse=True)
                source_counts: dict[str, int] = collections.defaultdict(int)
                for r_cid, r_text, r_path, r_kind, r_sim in all_related:
                    if len(related_refs) >= related_limit:
                        break
                    if source_counts[r_path] >= 2:
                        continue
                    source_counts[r_path] += 1
                    snippet = r_text[:100] + "..." if len(r_text) > 100 else r_text
                    related_refs.append(
                        RelatedChunkRef(
                            chunk_id=r_cid,
                            source_path=r_path,
                            kind=r_kind,
                            similarity=round(r_sim, 4),
                            snippet=snippet.replace("\n", " "),
                        )
                    )

            hits.append(
                SearchHit(
                    chunk_id=cid,
                    book_title=title_str,
                    page_number=page,
                    chapter=ch,
                    section=sec,
                    text=text,
                    score=score,
                    source_path=source_path,
                    source_authority=source_authority,
                    related_chunks=related_refs,
                    block_type=btype.value,
                )
            )

        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]
    finally:
        conn.close()


def search(
    query: str,
    db_path: Path,
    limit: int = 10,
    min_score: float = 0.0,
    model_name: str = DEFAULT_MODEL_NAME,
    related_limit: int = 3,
    hybrid: bool = False,
    allowed_block_types: set[str | BlockType] | None = None,
) -> list[SearchHit]:
    """Perform vector similarity or hybrid search over textbook chunks in the knowledge base."""
    if hybrid:
        return hybrid_search(
            query=query,
            db_path=db_path,
            limit=limit,
            min_score=min_score,
            model_name=model_name,
            related_limit=related_limit,
            allowed_block_types=allowed_block_types,
        )

    conn = _get_connection(db_path)
    try:
        _verify_model_compatibility(conn, model_name)

        model = get_model(model_name)
        prefixed_query = f"{QUERY_PREFIX}{query.strip()}"
        query_emb = model.encode([prefixed_query], normalize_embeddings=True, show_progress_bar=False)[0]
        query_bytes = struct.pack(f"{len(query_emb)}f", *query_emb)

        cur = conn.execute(
            """
            SELECT
                c.id,
                COALESCE(s.metadata_json, b.title) as b_title,
                c.page_number,
                c.chapter,
                c.section,
                c.text,
                v.distance,
                s.path as source_path,
                s.authority as source_authority,
                c.block_type
            FROM chunks_vec v
            JOIN chunks c ON c.id = v.chunk_id
            LEFT JOIN sources s ON s.id = c.source_id
            LEFT JOIN books b ON b.id = c.book_id
            WHERE v.embedding MATCH ? AND k = ?
            ORDER BY v.distance ASC
            """,
            (query_bytes, max(1, limit * 2)),
        )

        hits: list[SearchHit] = []
        seen_texts = set()

        has_conflicts = False
        try:
            conn.execute("SELECT 1 FROM conflicts LIMIT 1")
            has_conflicts = True
        except sqlite3.OperationalError:
            pass

        for row in cur.fetchall():
            cid, b_title, page, ch, sec, text, dist, source_path, source_authority, btype_raw = row

            title_str = "Unknown"
            if b_title:
                if b_title.startswith("{"):
                    try:
                        title_str = json.loads(b_title).get("title", "Unknown")
                    except Exception:
                        title_str = b_title
                else:
                    title_str = b_title

            source_authority = source_authority if source_authority is not None else 5
            similarity = max(0.0, min(1.0, 1.0 - (float(dist) ** 2) / 2.0))
            final_score = similarity * (1 + 0.02 * (source_authority - 5))
            final_score = min(1.0, round(final_score, 4))

            if text in seen_texts:
                continue

            if btype_raw:
                try:
                    btype = BlockType(btype_raw)
                except ValueError:
                    btype = classify_block(text)
            else:
                btype = classify_block(text)

            if allowed_block_types:
                allowed_vals = {
                    t.value if isinstance(t, BlockType) else str(t) for t in allowed_block_types
                }
                if btype.value not in allowed_vals:
                    continue

            if final_score >= min_score:
                seen_texts.add(text)

                related_refs: list[RelatedChunkRef] = []
                if has_conflicts:
                    conflicts_cur = conn.execute(
                        """
                        SELECT 
                            c2.id,
                            c2.text,
                            s2.path,
                            cf.kind,
                            cf.similarity
                        FROM conflicts cf
                        JOIN chunks c2 ON (cf.chunk_a_id = c2.id OR cf.chunk_b_id = c2.id)
                        JOIN sources s2 ON s2.id = c2.source_id
                        WHERE (cf.chunk_a_id = ? OR cf.chunk_b_id = ?) 
                          AND c2.id != ?
                        """,
                        (cid, cid, cid),
                    )
                    all_related = conflicts_cur.fetchall()
                    all_related.sort(key=lambda x: (x[2] != source_path, x[4]), reverse=True)
                    source_counts = collections.defaultdict(int)
                    for r_cid, r_text, r_path, r_kind, r_sim in all_related:
                        if len(related_refs) >= related_limit:
                            break
                        if source_counts[r_path] >= 2:
                            continue
                        source_counts[r_path] += 1
                        snippet = r_text[:100] + "..." if len(r_text) > 100 else r_text
                        related_refs.append(
                            RelatedChunkRef(
                                chunk_id=r_cid,
                                source_path=r_path,
                                kind=r_kind,
                                similarity=round(r_sim, 4),
                                snippet=snippet.replace("\n", " "),
                            )
                        )

                hits.append(
                    SearchHit(
                        chunk_id=cid,
                        book_title=title_str,
                        page_number=page,
                        chapter=ch,
                        section=sec,
                        text=text,
                        score=final_score,
                        source_path=source_path,
                        source_authority=source_authority,
                        related_chunks=related_refs,
                        block_type=btype.value,
                    )
                )

        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]
    finally:
        conn.close()


def get_chunk(chunk_id: int, db_path: Path) -> ChunkDetail | None:
    """Retrieve full details of a specific chunk by its primary key ID."""
    conn = _get_connection(db_path)
    try:
        cur = conn.execute(
            """
            SELECT
                c.id,
                c.book_id,
                b.title,
                c.page_number,
                c.chapter,
                c.section,
                c.text,
                c.token_count,
                c.block_type
            FROM chunks c
            JOIN books b ON b.id = c.book_id
            WHERE c.id = ?
            """,
            (chunk_id,),
        )
        row = cur.fetchone()
        if not row:
            return None

        btype = row[8] or classify_block(row[6]).value

        return ChunkDetail(
            chunk_id=row[0],
            book_id=row[1],
            book_title=row[2] or "Unknown",
            page_number=row[3],
            chapter=row[4],
            section=row[5],
            text=row[6],
            token_count=row[7],
            block_type=btype,
        )
    finally:
        conn.close()


def list_books(db_path: Path) -> list[BookInfo]:
    """List all ingested textbooks and their chunk counts."""
    conn = _get_connection(db_path)
    try:
        cur = conn.execute(
            """
            SELECT
                b.id,
                b.path,
                b.title,
                b.author,
                b.total_pages,
                COUNT(c.id) as chunks_count,
                b.ingested_at
            FROM books b
            LEFT JOIN chunks c ON c.book_id = b.id
            GROUP BY b.id
            ORDER BY b.id ASC
            """
        )
        books: list[BookInfo] = []
        for row in cur.fetchall():
            books.append(
                BookInfo(
                    id=row[0],
                    path=row[1],
                    title=row[2],
                    author=row[3],
                    total_pages=row[4],
                    chunks_count=row[5],
                    ingested_at=row[6],
                )
            )
        return books
    finally:
        conn.close()
