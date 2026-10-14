# `books` — Engineering Textbook Corpus & Curated Fact Store

The `books/` directory houses the reference engineering textbooks, incremental ingestion manifests, source authority mappings, and hand-curated typed engineering facts for Logic2Board.

---

## Directory Contents

- **Textbooks**: Authoritative reference books covering Signal Integrity, Power Integrity, Grounding, EMC compliance, and RF PCB design (Eric Bogatin, Howard Johnson, Ralph Morrison, Tim Williams, Mark Montrose, Dragan Maksimovic).
- `_facts_seed.yaml`: 100 hand-curated typed engineering facts (`FactKind.FORMULA`, `FactKind.CONSTRAINT`, `FactKind.FAILURE_MODE`). Each fact includes:
  - Unique identifier (e.g., `pdn-target-impedance`, `xtalk-3w-rule`, `thermal-via-density`).
  - Mathematical expression or limit inequality.
  - Applicability conditions (`DesignContext`).
  - Strict `(book, page)` citation and authority score (1–10).
- `_manifest.json`: SHA-256 tracking file for incremental ingestion via `l2b update-kb`.
- `_sources.yaml`: Weighting configuration that boosts high-authority textbooks during semantic vector searches.
- `_facts_todo.md`: Curated queue for future domain fact extraction.
