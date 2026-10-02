"""Logic2Board Knowledge Base Subsystem.

Provides textbook ingestion, intelligent boundary-aware chunking,
embedding generation with nomic-ai/nomic-embed-text-v1.5,
sqlite-vec vector storage, and semantic citation search.
"""

from src.knowledge.extractors import extract_pages, extract_metadata, SUPPORTED_EXTENSIONS
from src.knowledge.ingest import (
    BookIngestionResult,
    IngestionReport,
    UpdateReport,
    TextChunk,
    chunk_book_pages,
    update_knowledge_base,
    ingest_books,
    ingest_single_book,
    init_db,
)
from src.knowledge.search import (
    BookInfo,
    ChunkDetail,
    EmbeddingModelMismatchError,
    SearchHit,
    get_chunk,
    list_books,
    search,
)

__all__ = [
    # Ingestion
    "ingest_books",
    "ingest_single_book",
    "init_db",
    "chunk_book_pages",
    "extract_pages",
    "IngestionReport",
    "BookIngestionResult",
    "TextChunk",
    # Search
    "search",
    "get_chunk",
    "list_books",
    "SearchHit",
    "ChunkDetail",
    "BookInfo",
    "EmbeddingModelMismatchError",
]
