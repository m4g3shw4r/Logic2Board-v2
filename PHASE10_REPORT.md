# Phase 10: Knowledge Base Drop-In Ingestion & Conflict Detection

## Overview
Phase 10 implemented a multi-format, incremental drop-in ingestion system for the `l2b` knowledge base, transforming it into a self-managing repository of engineering rules. Users can now simply drop text files, PDFs, or EPUBs into `books/` and run `l2b update-kb`.

## Features

1. **Multi-Format Extraction (`src/knowledge/extractors.py`)**:
   - Expanded support beyond PDF and EPUB to include `.md`, `.txt`, `.rst`, `.org`, and `.html`.
   - Used standard libraries (`html.parser`, regex) to cleanly extract text pages without introducing new dependencies.

2. **Incremental Ingestion (`update_knowledge_base`)**:
   - Uses `books/_manifest.json` as the source of truth to track files by size, mtime, and SHA-256.
   - Idempotent and non-destructive. Added/modified files are detected and embedded. Removed files are seamlessly pruned from the DB.

3. **Schema Upgrades**:
   - Upgraded `books` table to a more general `sources` table.
   - Automatically migrates existing vector data without dropping the database.
   - Introduced a `conflicts` table to store similarity matrices.

4. **Conflict & Similarity Detection (`src/knowledge/conflicts.py`)**:
   - Leverages `sqlite-vec` KNN functionality to evaluate chunk similarity immediately upon insertion.
   - Groups chunks automatically into `duplicate` (exact), `near_duplicate` (>= 95% similarity), or `related` (85-95%).

5. **Search Deduplication & Ranking Bonus (`src/knowledge/search.py`)**:
   - Reads `books/_sources.yaml` to assign ranking authority to sources (from 1 to 10, default 5).
   - High authority sources (e.g., Bogatin's Signal Integrity) get a relevance boost.
   - Deduplication algorithm skips yielding exact verbatim duplicate texts.
   - Search hits are enriched with near-duplicate and related contextual references.

6. **First-Class CLI Commands**:
   - `l2b update-kb`: Syncs the DB with the directory contents.
   - `l2b kb-list`: Lists all registered sources.
   - `l2b kb-remove`: Purges a source and its vectors.
   - `l2b kb-conflicts`: Displays identified duplicates and near-duplicates.
   - `l2b kb-info`: Provides high-level DB stats and size.

## Testing & Validation
All extraction, ingestion, idempotency, schema migration, conflict detection, and search ranking algorithms were successfully covered with unit tests.
