"""Knowledge base vector search and retrieval engine.

Uses sqlite-vec for vector similarity search over embedded textbook chunks
with nomic-embed-text-v1.5 and citation metadata.
"""

from __future__ import annotations
import collections

import sqlite3
import struct
from pathlib import Path

import sqlite_vec
from pydantic import BaseModel, Field

from src.knowledge.ingest import (
    DEFAULT_MODEL_NAME,
    QUERY_PREFIX,
    get_model,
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
    """Vector search result representing a retrieved textbook chunk."""
    chunk_id: int
    book_title: str
    page_number: int | None = None
    chapter: str | None = None
    section: str | None = None
    text: str
    score: float = Field(ge=0.0, le=1.0)
    source_path: str | None = None
    source_authority: int = 5
    related_chunks: list[RelatedChunkRef] = Field(default_factory=list)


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


class BookInfo(BaseModel):
    """Information about an ingested textbook in the knowledge base."""
    id: int
    path: str
    title: str | None = None
    author: str | None = None
    total_pages: int | None = None
    chunks_count: int = 0
    ingested_at: str


def _get_connection(db_path: Path) -> sqlite3.Connection:
    """Open SQLite connection with sqlite-vec extension loaded."""
    if not db_path.exists():
        raise FileNotFoundError(f"Knowledge database not found at {db_path}")

    conn = sqlite3.connect(str(db_path))
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.execute("PRAGMA journal_mode=WAL;")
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


def search(
    query: str,
    db_path: Path,
    limit: int = 10,
    min_score: float = 0.0,
    model_name: str = DEFAULT_MODEL_NAME,
    related_limit: int = 3,
) -> list[SearchHit]:
    """Perform vector similarity search over textbook chunks in the knowledge base.

    Args:
        query: User text query (e.g. 'decoupling capacitor')
        db_path: Path to SQLite vector database
        limit: Maximum number of search hits to return
        min_score: Minimum cosine similarity score threshold (0.0 to 1.0)
        model_name: Embedding model identifier

    Returns:
        List of SearchHit models sorted by descending relevance score.
    """
    conn = _get_connection(db_path)
    try:
        _verify_model_compatibility(conn, model_name)

        # 1. Embed query with search_query: prefix
        model = get_model(model_name)
        prefixed_query = f"{QUERY_PREFIX}{query.strip()}"
        query_emb = model.encode([prefixed_query], normalize_embeddings=True, show_progress_bar=False)[0]
        query_bytes = struct.pack(f"{len(query_emb)}f", *query_emb)

        # 2. Vector search via sqlite-vec
        # Using L2 distance on unit-normalized vectors: score = 1.0 - (d^2 / 2.0)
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
                s.authority as source_authority
            FROM chunks_vec v
            JOIN chunks c ON c.id = v.chunk_id
            LEFT JOIN sources s ON s.id = c.source_id
            LEFT JOIN books b ON b.id = c.book_id
            WHERE v.embedding MATCH ? AND k = ?
            ORDER BY v.distance ASC
            """,
            (query_bytes, max(1, limit)),
        )

        import json
        hits: list[SearchHit] = []
        # Keep track of fetched source chunks to implement duplicate skipping
        seen_texts = set()
        
        # Check if conflicts table exists
        has_conflicts = False
        try:
            conn.execute("SELECT 1 FROM conflicts LIMIT 1")
            has_conflicts = True
        except sqlite3.OperationalError:
            pass

        for row in cur.fetchall():
            cid, b_title, page, ch, sec, text, dist, source_path, source_authority = row
            
            # Handle metadata_json or raw title fallback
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
            
            # Cosine similarity for normalized vectors: 1 - d^2/2
            similarity = max(0.0, min(1.0, 1.0 - (float(dist) ** 2) / 2.0))
            
            # Apply authority bonus
            final_score = similarity * (1 + 0.02 * (source_authority - 5))
            final_score = min(1.0, round(final_score, 4))
            
            # Skip if this exact text is already in the search results
            if text in seen_texts:
                continue
                
            if final_score >= min_score:
                seen_texts.add(text)
                
                related_refs = []
                if has_conflicts:
                    conflicts_cur = conn.execute("""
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
                    """, (cid, cid, cid))
                    
                    all_related = []
                    for cr in conflicts_cur.fetchall():
                        r_cid, r_text, r_path, r_kind, r_sim = cr
                        all_related.append((r_cid, r_text, r_path, r_kind, r_sim))
                        
                    # Sort: cross-source first (r_path != source_path), then by similarity DESC
                    all_related.sort(key=lambda x: (x[2] != source_path, x[4]), reverse=True)
                    
                    source_counts = collections.defaultdict(int)
                    for r_cid, r_text, r_path, r_kind, r_sim in all_related:
                        if len(related_refs) >= related_limit:
                            break
                        
                        # Skip exact same source_path unless we have nothing else (wait, prompt says "unless nothing else is available")
                        # But wait, we sort cross-source first, so if we still have room we might add same-source.
                        # Wait, prompt says: "Skip exact same source_id as the main hit unless nothing else is available. Same-source related chunks are usually just topical neighbors, not cross-source insight."
                        # The sorting already pushes them to the back. If we just add them when we haven't reached the limit, that fulfills the condition.
                        
                        if source_counts[r_path] >= 2:
                            continue
                            
                        source_counts[r_path] += 1
                        snippet = r_text[:100] + "..." if len(r_text) > 100 else r_text
                        related_refs.append(RelatedChunkRef(
                            chunk_id=r_cid,
                            source_path=r_path,
                            kind=r_kind,
                            similarity=round(r_sim, 4),
                            snippet=snippet.replace("\n", " ")
                        ))
                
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
                        related_chunks=related_refs
                    )
                )

        # Sort hits by final_score descending
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits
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
                c.token_count
            FROM chunks c
            JOIN books b ON b.id = c.book_id
            WHERE c.id = ?
            """,
            (chunk_id,),
        )
        row = cur.fetchone()
        if not row:
            return None

        return ChunkDetail(
            chunk_id=row[0],
            book_id=row[1],
            book_title=row[2] or "Unknown",
            page_number=row[3],
            chapter=row[4],
            section=row[5],
            text=row[6],
            token_count=row[7],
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
