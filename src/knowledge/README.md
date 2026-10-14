# `src/knowledge` — Engineering Knowledge Base & Typed Fact Derivation Engine

The `src/knowledge` module contains Logic2Board's two-tiered knowledge architecture:
1. **Semantic Text Retrieval (RAG)**: Ingestion and vector search (`data/knowledge.db`) across 11+ engineering textbooks.
2. **Typed Fact Store & Derivation Engine**: A formal, rule-based reasoning engine over hand-curated engineering facts (`books/_facts_seed.yaml`), formulas, and physical constraints.

---

## Architecture & Subsystems

### 1. Typed Fact Store & Derivation Engine (Phase 12.3 / 16)

Instead of relying on fuzzy LLM summaries, the fact engine evaluates physical formulas and constraints deterministically:

- **Fact Schema (`facts.py`)**: Defines `Fact`, `Citation`, `Basis` (`SPEC`, `EMPIRICAL`, `DERIVED`, `HEURISTIC`, `MANUFACTURER`), and `Domain` (`PI`, `SI`, `EMC`, `GND`, `THM`, `DFM`). Supported fact kinds:
  - `FORMULA`: Quantitative equations solved for dependent variables.
  - `CONSTRAINT`: Physical limits (e.g., maximum trace current, minimum decoupling capacitance, maximum loop inductance).
  - `FAILURE_MODE`: Problem conditions and engineering mitigations.
  - `PROCEDURE`, `REFERENCE_ROW`, `PRIOR_DESIGN`.
- **Derivation Engine (`derive.py`)**: Given a `DesignContext`, evaluates applicability predicates, substitutes known values, evaluates expressions, and derives verdicts (`Verdict`) with 3-valued logic (`Tri.TRUE`, `Tri.FALSE`, `Tri.UNKNOWN`).
- **Expression Engine (`expr.py`)**: Safe AST parser and mathematical evaluator for engineering formulas and inequality constraints.
- **Unit System (`units.py`)**: Automatic conversion across SI electrical and geometric units (e.g., `pF`, `uH`, `mil`, `mm`, `A`, `V`).
- **Context Modeling (`context.py`, `predicate.py`)**: Models circuit environment (topology, layer stackup, component types, operating frequencies).

### 2. Textbook Ingestion & Vector Search

- **Multi-Format Extraction (`extractors.py`)**: Ingests textbooks in PDF, EPUB, Markdown, HTML, Org, and RST formats while preserving page boundaries.
- **Intelligent Chunking (`ingest.py`)**: Splits content along semantic boundaries (headers, paragraph breaks) and computes 768-dimensional normalized embeddings via `nomic-ai/nomic-embed-text-v1.5`.
- **Vector Storage (`sqlite-vec`)**: Stores embeddings in a virtual table (`chunks_vec`) in `data/knowledge.db`.
- **Semantic Search (`search.py`)**: Hybrid search applying source authority weighting from `books/_sources.yaml` and surfacing cross-source citations.
- **Conflict & Duplicate Detection (`conflicts.py`)**: Flags contradictory claims or near-duplicate textbook sections using vector cosine similarity.

---

## Key Interfaces

- [`src.knowledge.derive.Deriver`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/knowledge/derive.py): Evaluates fact constraints against a circuit or board context.
- [`src.knowledge.loader.load_facts`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/knowledge/loader.py): Loads and validates facts from YAML files.
- [`src.knowledge.search.search`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/knowledge/search.py): Semantic search querying `data/knowledge.db` with citations and authority ranking.
