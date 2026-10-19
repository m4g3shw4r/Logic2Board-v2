# K1 handoff — 19 October 2026

Selected source tree: `C:\Users\mm2ma\Projects\L2B\Logic2Board-v2`.
The other supplied checkout and `audit-build` were not edited. No commit or push.
Git status fails because this supplied tree has incomplete Git metadata; it was
not repaired. The existing audit was read, not repeated.

## Change

- `src/knowledge/catalog.py`: reusable SQLite catalog service, bounded hashing,
  immutable content identity, staged publication, metadata editing, pagination,
  literal Unicode case-insensitive search, explicit managed storage paths.
- `src/knowledge/formats.py`, `src/knowledge/extractors.py`: shared existing
  supported-extension definition, with extractor behavior otherwise unchanged.
- `src/knowledge/__init__.py`: lazy public exports so catalog imports do not
  initialize retrieval dependencies; existing public export names retained.
- `src/cli/main.py`: small public dispatcher routes `kb docs` before heavy imports.
  Existing CLI implementation moved to `src/cli/_legacy_main.py`, with only a
  docs help/handler registration added. Other command implementations are retained.
- `src/cli/catalog.py`: argument validation, service calls and JSON formatting.
- `tests/test_document_catalog.py`: temporary synthetic-document tests, including
  public CLI operation with networking and ML/retrieval imports actively blocked.
- `docs/K1-document-catalog.md`: commands, metadata semantics and storage limits.

## Verification actually run (Windows only)

System Python: `C:\msys64\ucrt64\bin\python.exe` (3.14).
Bundled development Python: Codex runtime `dependencies\python\python.exe` (3.12.14).
Neither initially had pytest. Only pytest 8.4.2 and its small dependencies were
installed into `$env:TEMP\l2b-k1-test-deps`; no runtime project/ML/model install.

From the selected tree:

```powershell
python -m unittest discover -s tests -p test_document_catalog.py -v
# 14 tests passed on Python 3.14.

$env:PYTHONPATH = "$env:TEMP\l2b-k1-test-deps"
# With the bundled Python executable:
python -m pytest tests/test_document_catalog.py tests/test_knowledge_extractors.py tests/test_knowledge_ingest.py tests/test_knowledge_search.py
# Blocked loading tests/conftest.py: No module named 'fcntl'.

python -m pytest --noconftest tests/test_document_catalog.py tests/test_knowledge_extractors.py -q
# 17 passed: 14 new catalog tests plus 3 existing extractor tests, Python 3.12.

python -m pytest --noconftest tests/test_knowledge_ingest.py tests/test_knowledge_search.py -q
# 2 collection errors: No module named 'yaml'. No model initialization performed.
```

The isolated run explicitly bypasses conftest and is not a passing normal/full
suite or baseline. `conftest.py` was not changed. Linux was not tested.
Final reruns again passed all 17 isolated pytest tests and all 14 stdlib tests.
The lifecycle test also executes both `python -m src.cli` and
`python -m src.cli.main` from an unrelated working directory. All eight changed
Python files parsed successfully. A focused AST comparison against the supplied
reference copy confirmed the relocated legacy CLI is identical after excluding
the four added docs-registration statements.
The initial K1 run exposed SQLite connection lifetime and lazy dispatch errors;
both were fixed before the passing runs.

Covered: add/list/show/edit through the public entry function from an unrelated
working directory; dedup without recopy/metadata overwrite; changed bytes and
same-title isolation; identity/byte preservation on edit; hostile and Unicode
titles; literal Unicode search and pagination; missing/empty/unsupported/directory
inputs; copy/publication/insert/commit failure cleanup; source mutation during copy;
concurrent duplicates; orphan preservation; unchanged legacy books/sources/chunks.
CLI test subprocesses reject torch, transformers, sentence_transformers,
sqlite_vec, pypdf, pydantic and httpx imports and block socket creation/connections.
Only small synthetic documents were registered; no private books or immutable
fixtures were ingested or edited.

## Schema and compatibility

`<explicit-library-dir>/knowledge.db` receives only `catalog_documents`.
Immutable columns: full SHA-256 ID/hash, positive byte size, unique relative
path, original filename, UTC registration time, local-upload origin and original
absolute local path. Editable descriptive metadata and optional declared source
URL live in metadata JSON. Unique ID/hash/path constraints and immediate write
transactions serialize duplicates. Stored originals use hash-only internal paths.

This extends the same SQLite knowledge store without invoking its sqlite-vec
initializer. Existing sources/chunks/books and path-based manifest remain intact.
No legacy source is assumed to match a catalog document, and no citations or
embeddings are rewritten. See the usage document for recovery and filesystem
requirements. Registration is neither format readability validation nor approval.

## Remaining limits and next milestone

Hard-link publication requires a suitable local filesystem. A crash can leave
staging files or complete orphan objects; these are not silently overwritten and
there is no automatic recovery command. Power-loss durability across filesystem
and SQLite is not guaranteed. External modification of managed originals is not
automatically detected/repaired. Existing non-catalog command dependencies,
Windows conftest portability, and distribution packaging remain outside K1.

Next: source locators and document structure navigation on these stable identities,
including explicit evidence-backed links to legacy sources where hashes match,
before model-assisted knowledge extraction.
