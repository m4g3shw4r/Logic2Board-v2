# Knowledge Base Ingestion & Search Subsystem

The Logic2Board Knowledge Base ingests technical engineering textbooks, applies boundary-aware intelligent chunking, computes dense 768-dimensional vector embeddings, and provides semantic citation search powered by `sqlite-vec`. This subsystem serves as the technical ground truth for the Phase 8 Model Context Protocol (MCP) server.

---

## Architecture Overview

```
books/ (PDF / EPUB)
      │
      ▼
extract_pages()       ── Page number preservation & text extraction
      │
      ▼
chunk_book_pages()    ── Paragraph & sentence boundary splitting
                      ── Header detection (Chapter, Section, ALL-CAPS)
                      ── Short paragraph merging (< 100 tokens)
                      ── Token counting via nomic-embed-text-v1.5 tokenizer
      │
      ▼
Embedding Generator   ── nomic-ai/nomic-embed-text-v1.5 (768-dim, normalized)
                      ── Prefix: "search_document: " for ingestion
                      ── Prefix: "search_query: " for querying
      │
      ▼
SQLite + sqlite-vec   ── WAL journal mode, vec0 virtual table
                      ── Tables: meta, books, chunks, chunks_vec
```

---

## Database Schema

All data is stored in a single SQLite database file:

```sql
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE books (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    title TEXT,
    author TEXT,
    total_pages INTEGER,
    ingested_at TEXT NOT NULL,
    file_hash TEXT NOT NULL
);

CREATE TABLE chunks (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES books(id),
    page_number INTEGER,
    chapter TEXT,
    section TEXT,
    text TEXT NOT NULL,
    token_count INTEGER NOT NULL
);

CREATE VIRTUAL TABLE chunks_vec USING vec0(
    chunk_id INTEGER PRIMARY KEY,
    embedding FLOAT[768]
);

CREATE INDEX chunks_book_idx ON chunks(book_id);
```

- **Meta table**: Records `embedding_model` (default: `nomic-ai/nomic-embed-text-v1.5`). Upon searching, this is verified to guarantee mathematical compatibility.
- **WAL mode**: `PRAGMA journal_mode=WAL;` is activated for concurrent reads and writes.
- **sqlite-vec extension**: Loaded via `conn.enable_load_extension(True)` followed by `sqlite_vec.load(conn)`.

---

## Intelligent Chunking Strategy

Standard fixed-size chunking damages semantic coherence in technical literature. The Logic2Board chunker implements the following rules:

1. **Page Preservation**: Every extracted chunk retains its source `page_number` to enable accurate citations (e.g., *"Bogatin, Signal Integrity, p. 142"*).
2. **Paragraph Boundaries**: Text is initially split by blank lines (`\n\s*\n`).
3. **Sentence Boundary Splitting**: If a paragraph exceeds `max_chunk_tokens` (default 512), it is split along sentence terminators (`.`, `!`, `?`).
4. **Short Paragraph Merging**: Consecutive paragraphs smaller than 100 tokens belonging to the same section are concatenated up to `max_chunk_tokens`.
5. **Header Detection**: Lines matching chapter patterns (`^Chapter \d+`), section numbers (`^\d+\.\d+`), or short uppercase headings are recognized as contextual metadata and attached to subsequent chunks.
6. **Token Accuracy**: Token counts are computed using `AutoTokenizer` from `nomic-ai/nomic-embed-text-v1.5`, avoiding naive word-count approximations.

---

## Embedding Model

- **Model**: `nomic-ai/nomic-embed-text-v1.5`
- **Dimensions**: 768 float values
- **Context Length**: 8,192 tokens (comfortably handles 512-token chunks without truncation)
- **Required Prefixes**:
  - Documents: `search_document: <chunk_text>`
  - Queries: `search_query: <query_text>`
- **Normalization**: Vectors are $L_2$-normalized, mapping cosine similarity to Euclidean distance ($d^2 = 2 - 2\cos(\theta)$), yielding score:
  $$\text{score} = 1.0 - \frac{d^2}{2.0}$$

---

## How to Add Books

1. Place your textbook PDF or EPUB files into the `books/` directory (or any custom folder):
   ```bash
   cp "My Engineering Book.pdf" books/
   ```
2. Run ingestion via Python:
   ```python
   from pathlib import Path
   from src.knowledge.ingest import ingest_books, ingest_single_book

   # Ingest entire directory
   report = ingest_books(Path("books"), Path("data/knowledge.db"))
   print(f"Ingested {report.books_processed} books, {report.chunks_created} chunks in {report.duration_seconds}s")

   # Or ingest a single textbook
   result = ingest_single_book(Path("books/My Book.pdf"), Path("data/knowledge.db"))
   print(f"Status: {result.status}, Chunks: {result.chunks_count}")
   ```

### Deduplication & Re-ingestion
- **Idempotent by default**: Book files are hashed with SHA-256. If a file's hash already exists in `books`, it is automatically skipped (`status='skipped'`).
- **Forced Re-ingestion**: Setting `force=True` removes all existing chunks and vector entries for that book and re-computes them.

---

## Search Usage

### Python API

```python
from pathlib import Path
from src.knowledge.search import search, get_chunk, list_books

db_path = Path("data/knowledge.db")

# 1. Semantic search with page citations
hits = search(
    query="decoupling capacitor placement rules",
    db_path=db_path,
    limit=5,
    min_score=0.6,
)

for hit in hits:
    print(f"[{hit.book_title}, p. {hit.page_number}] (Score: {hit.score:.3f})")
    print(f"  {hit.text[:200]}...\n")

# 2. Retrieve chunk details
chunk = get_chunk(chunk_id=1, db_path=db_path)
print(chunk.chapter, chunk.section, chunk.token_count)

# 3. List ingested books
books = list_books(db_path=db_path)
for b in books:
    print(f"{b.title}: {b.chunks_count} chunks, {b.total_pages} pages")
```

---

## Benchmarks & Expected Performance

- **Memory / Download**: Model weights (~550 MB) are automatically cached in `~/.cache/huggingface/`.
- **Text Extraction**: ~0.05s per page with `pypdf`.
- **CPU Embedding Throughput**: ~15–20 chunks/second on modern multi-core x86-64 CPUs.
- **Expected Times**:
  - 100-page book: ~100–150 chunks, ~15–25 seconds.
  - Full 11-book library (~4,000 pages): ~5,000 chunks, ~10–18 minutes on CPU.
  - Search latency: < 15 ms per query with `sqlite-vec`.
