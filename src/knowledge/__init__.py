"""Logic2Board Knowledge Base Subsystem.

Provides:
- Textbook ingestion and vector search (Phases 7-10).
- Typed-fact primitives (Phase 12.3+): SI dimensions, restricted
  expressions, three-valued predicates, frozen DesignContext fields.
"""
from src.knowledge.context import (
    DESIGN_CONTEXT_FIELDS,
    UnknownFieldError,
    validate_field,
)
from src.knowledge.expr import (
    ExprError,
    ParsedExpr,
    Value,
    check_dimensions,
    parse,
)
from src.knowledge.expr import evaluate as evaluate_expr
from src.knowledge.extractors import (
    SUPPORTED_EXTENSIONS,
    extract_metadata,
    extract_pages,
)
from src.knowledge.ingest import (
    BookIngestionResult,
    IngestionReport,
    TextChunk,
    UpdateReport,
    chunk_book_pages,
    ingest_books,
    ingest_single_book,
    init_db,
    update_knowledge_base,
)
from src.knowledge.predicate import (
    Applicability,
    Condition,
    Tri,
)
from src.knowledge.predicate import evaluate as evaluate_predicate
from src.knowledge.search import (
    BookInfo,
    ChunkDetail,
    EmbeddingModelMismatchError,
    SearchHit,
    get_chunk,
    list_books,
    search,
)
from src.knowledge.units import (
    DIMENSIONLESS,
    Dim,
)
__all__ = [
    # Ingestion
    "ingest_books",
    "ingest_single_book",
    "init_db",
    "chunk_book_pages",
    "update_knowledge_base",
    "extract_pages",
    "extract_metadata",
    "SUPPORTED_EXTENSIONS",
    "IngestionReport",
    "BookIngestionResult",
    "UpdateReport",
    "TextChunk",
    # Search
    "search",
    "get_chunk",
    "list_books",
    "SearchHit",
    "ChunkDetail",
    "BookInfo",
    "EmbeddingModelMismatchError",
    # Typed-fact primitives
    "Dim",
    "DIMENSIONLESS",
    "DESIGN_CONTEXT_FIELDS",
    "validate_field",
    "UnknownFieldError",
    "parse",
    "evaluate_expr",
    "evaluate_predicate",
    "check_dimensions",
    "ParsedExpr",
    "Value",
    "ExprError",
    "Tri",
    "Condition",
    "Applicability",
]
