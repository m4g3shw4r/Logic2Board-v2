# Knowledge Base Ingestion & Search Subsystem

The Logic2Board Knowledge Base incrementally ingests technical engineering textbooks and documentation in multiple formats (PDF, EPUB, MD, TXT, RST, ORG, HTML). It applies boundary-aware intelligent chunking, computes dense 768-dimensional vector embeddings, and provides semantic citation search powered by `sqlite-vec`. 

---

## Architecture Overview

```
books/ (PDF / EPUB / MD / TXT / ...) + _manifest.json + _sources.yaml
      │
      ▼
extract_pages()       ── Page number preservation & text extraction
      │
      ▼
chunk_book_pages()    ── Paragraph & sentence boundary splitting
                      ── Header detection (Chapter, Section, ALL-CAPS)
                      ── Short paragraph merging (< 100 tokens)
      │
      ▼
update_knowledge_base() ── Incremental tracking via _manifest.json
                        ── Authority ranking from _sources.yaml
                        ── Automatic duplicate & conflict detection
      │
      ▼
Embedding Generator   ── nomic-ai/nomic-embed-text-v1.5 (768-dim, normalized)
      │
      ▼
SQLite + sqlite-vec   ── WAL journal mode, vec0 virtual table
                      ── Tables: sources, chunks, chunks_vec, conflicts
```

---

## Database Schema

All data is stored in a single SQLite database file (`data/knowledge.db`):

```sql
CREATE TABLE sources (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL,
    kind TEXT,
    authority INTEGER DEFAULT 5,
    metadata_json TEXT,
    ingested_at TEXT NOT NULL
);

CREATE TABLE chunks (
    id INTEGER PRIMARY KEY,
    source_id INTEGER REFERENCES sources(id),
    page_number INTEGER,
    chapter TEXT,
    section TEXT,
    text TEXT NOT NULL,
    token_count INTEGER NOT NULL
);

CREATE TABLE conflicts (
    id INTEGER PRIMARY KEY,
    chunk_a_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    chunk_b_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    similarity REAL NOT NULL,
    kind TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    UNIQUE(chunk_a_id, chunk_b_id)
);

CREATE VIRTUAL TABLE chunks_vec USING vec0(
    chunk_id INTEGER PRIMARY KEY,
    embedding FLOAT[768]
);
```

---

## Incremental Ingestion & Duplicate Detection

The ingestion engine ensures idempotency using a fast manifest (`books/_manifest.json`). When running `l2b update-kb`, the CLI will incrementally ingest new or updated documents and automatically prune deleted ones.

Deduplication works by running a Vector K-Nearest Neighbors (KNN) check immediately after a source is ingested:
- `duplicate` (exact text match): Handled in search to skip duplicate text from showing up multiple times.
- `near_duplicate` (similarity ≥ 0.95): Kept in search results, but ranked by authority.
- `related` (0.85 ≤ similarity < 0.95): Surfaced alongside related chunks.

---

## Source Authority

You can specify the authority of specific documents or folders using `books/_sources.yaml`. The search ranking applies a bonus up to +10% for high-authority sources, boosting them over notes or drafts.

```yaml
authority:
  "Signal Integrity": 10
  "drafts": 1
default: 5
```

---

## CLI Usage

```bash
# Update the knowledge base (incremental, drop-in ingestion)
l2b update-kb

# Force re-ingestion of everything
l2b update-kb --force

# List all ingested sources and their chunk counts
l2b kb-list

# Show semantic duplicates and conflicts
l2b kb-conflicts

# Show DB size and overall stats
l2b kb-info
```
