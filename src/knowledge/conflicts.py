import sqlite3
from typing import NamedTuple
from pathlib import Path
from datetime import datetime, UTC

class RelatedPair(NamedTuple):
    chunk_a_id: int
    chunk_b_id: int
    similarity: float
    kind: str
    source_a_path: str
    source_b_path: str


def detect_related_chunks(db_path: Path, source_id: int, similarity_threshold: float = 0.85) -> list[RelatedPair]:
    """Detect duplicate, near-duplicate, and related chunks for a given source."""
    conn = sqlite3.connect(str(db_path))
    conn.enable_load_extension(True)
    import sqlite_vec
    sqlite_vec.load(conn)
    conn.row_factory = sqlite3.Row
    
    # Ensure conflicts table exists (normally created by ingest schema update, but double check)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS conflicts (
            id INTEGER PRIMARY KEY,
            chunk_a_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
            chunk_b_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
            similarity REAL NOT NULL,
            kind TEXT NOT NULL,
            detected_at TEXT NOT NULL,
            UNIQUE(chunk_a_id, chunk_b_id)
        )
    """)
    conn.commit()
    
    # Get all chunks for this source
    chunks_cur = conn.execute(
        "SELECT id, text FROM chunks WHERE source_id = ?",
        (source_id,)
    )
    new_chunks = chunks_cur.fetchall()
    
    related_pairs = []
    now_iso = datetime.now(UTC).isoformat()
    
    # For O(n) sqlite-vec KNN, doing it loop-wise is acceptable per the instructions.
    for row in new_chunks:
        chunk_a_id = row["id"]
        chunk_a_text = row["text"]
        
        # Get embedding for this chunk
        emb_row = conn.execute("SELECT embedding FROM chunks_vec WHERE chunk_id = ?", (chunk_a_id,)).fetchone()
        if not emb_row:
            continue
        emb_bytes = emb_row["embedding"]
        
        # Query top 11 similar chunks (including self)
        cur = conn.execute(
            """
            SELECT
                c.id as b_id,
                c.text as b_text,
                s.path as b_path,
                v.distance
            FROM chunks_vec v
            JOIN chunks c ON c.id = v.chunk_id
            JOIN sources s ON s.id = c.source_id
            WHERE v.embedding MATCH ? AND k = 11
            ORDER BY v.distance ASC
            """,
            (emb_bytes,)
        )
        
        for match_row in cur.fetchall():
            chunk_b_id = match_row["b_id"]
            if chunk_b_id == chunk_a_id:
                continue
                
            dist = float(match_row["distance"])
            similarity = max(0.0, min(1.0, 1.0 - (dist ** 2) / 2.0))
            
            if similarity >= similarity_threshold:
                chunk_b_text = match_row["b_text"]
                source_b_path = match_row["b_path"]
                
                if chunk_a_text == chunk_b_text:
                    kind = "duplicate"
                elif similarity >= 0.95:
                    kind = "near_duplicate"
                else:
                    kind = "related"
                    
                # To avoid symmetric duplicates, always store smaller ID as chunk_a_id
                c1, c2 = min(chunk_a_id, chunk_b_id), max(chunk_a_id, chunk_b_id)
                
                # Check if it exists
                existing = conn.execute(
                    "SELECT 1 FROM conflicts WHERE chunk_a_id = ? AND chunk_b_id = ?",
                    (c1, c2)
                ).fetchone()
                
                if not existing:
                    conn.execute(
                        """
                        INSERT INTO conflicts (chunk_a_id, chunk_b_id, similarity, kind, detected_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (c1, c2, similarity, kind, now_iso)
                    )
                    
                    # We need the source_a path for the return type. 
                    a_path = conn.execute("SELECT path FROM sources WHERE id = ?", (source_id,)).fetchone()["path"]
                    
                    related_pairs.append(RelatedPair(
                        chunk_a_id=c1,
                        chunk_b_id=c2,
                        similarity=similarity,
                        kind=kind,
                        source_a_path=a_path if chunk_a_id == c1 else source_b_path,
                        source_b_path=source_b_path if chunk_a_id == c1 else a_path
                    ))
    
    conn.commit()
    conn.close()
    return related_pairs
