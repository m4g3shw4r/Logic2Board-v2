"""Knowledge subsystem with lazy public exports; catalog needs only the standard library."""
from importlib import import_module

_EXPORTS = {'DESIGN_CONTEXT_FIELDS': ('src.knowledge.context', 'DESIGN_CONTEXT_FIELDS'), 'UnknownFieldError': ('src.knowledge.context', 'UnknownFieldError'), 'validate_field': ('src.knowledge.context', 'validate_field'), 'ExprError': ('src.knowledge.expr', 'ExprError'), 'ParsedExpr': ('src.knowledge.expr', 'ParsedExpr'), 'Value': ('src.knowledge.expr', 'Value'), 'check_dimensions': ('src.knowledge.expr', 'check_dimensions'), 'parse': ('src.knowledge.expr', 'parse'), 'evaluate_expr': ('src.knowledge.expr', 'evaluate'), 'SUPPORTED_EXTENSIONS': ('src.knowledge.formats', 'SUPPORTED_EXTENSIONS'), 'extract_metadata': ('src.knowledge.extractors', 'extract_metadata'), 'extract_pages': ('src.knowledge.extractors', 'extract_pages'), 'BookIngestionResult': ('src.knowledge.ingest', 'BookIngestionResult'), 'IngestionReport': ('src.knowledge.ingest', 'IngestionReport'), 'TextChunk': ('src.knowledge.ingest', 'TextChunk'), 'UpdateReport': ('src.knowledge.ingest', 'UpdateReport'), 'chunk_book_pages': ('src.knowledge.ingest', 'chunk_book_pages'), 'ingest_books': ('src.knowledge.ingest', 'ingest_books'), 'ingest_single_book': ('src.knowledge.ingest', 'ingest_single_book'), 'init_db': ('src.knowledge.ingest', 'init_db'), 'update_knowledge_base': ('src.knowledge.ingest', 'update_knowledge_base'), 'Applicability': ('src.knowledge.predicate', 'Applicability'), 'Condition': ('src.knowledge.predicate', 'Condition'), 'Tri': ('src.knowledge.predicate', 'Tri'), 'evaluate_predicate': ('src.knowledge.predicate', 'evaluate'), 'BookInfo': ('src.knowledge.search', 'BookInfo'), 'ChunkDetail': ('src.knowledge.search', 'ChunkDetail'), 'EmbeddingModelMismatchError': ('src.knowledge.search', 'EmbeddingModelMismatchError'), 'SearchHit': ('src.knowledge.search', 'SearchHit'), 'get_chunk': ('src.knowledge.search', 'get_chunk'), 'list_books': ('src.knowledge.search', 'list_books'), 'search': ('src.knowledge.search', 'search'), 'DIMENSIONLESS': ('src.knowledge.units', 'DIMENSIONLESS'), 'Dim': ('src.knowledge.units', 'Dim')}
_EXPORTS['Navigation'] = ('src.knowledge.navigation', 'Navigation')
__all__ = list(_EXPORTS)

def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(name)
    module, attribute = _EXPORTS[name]
    value = getattr(import_module(module), attribute)
    globals()[name] = value
    return value
