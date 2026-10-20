# K2 handoff â€” 19 October 2026

Work was confined to C:\Users\mm2ma\Projects\L2B\Logic2Board-v2.
No other supplied copies, private books, immutable fixtures, legacy records,
originals, facts, manifests, or Git metadata were edited. No subagents,
installations, model downloads, commits, pushes, or Git repair were performed.
Repository file edits used src.core.transactions with precondition hashes.

## Implemented changes

- src/knowledge/navigation.py: reusable standard-library Navigation service;
  extraction identity/provenance, integrity checks, bounded text input, page/line
  locators, Markdown outline, bounded read and literal search, atomic SQLite
  publication, and retained immutable prior extractions.
- src/knowledge/navigation_worker.py: absolute-path Python worker entry point;
  lazy PDF dependency, parent timeout/kill/reap, bounded intermediate output and
  error details, temporary-directory cleanup.
- src/knowledge/formats.py: separate navigation allowlist. K1 registration
  extensions are unchanged.
- src/knowledge/extractors.py: moved existing pypdf imports into PDF operations;
  legacy format extraction behavior otherwise retained.
- src/knowledge/__init__.py: lazy Navigation export and dependency-free shared
  SUPPORTED_EXTENSIONS export.
- src/cli/catalog.py: extract/outline/read/search added to the lightweight
  dispatcher. src/cli/main.py was inspected and required no change.
  K1 add/list/show/edit remain compatible.
- tests/test_document_navigation.py: 20 tests using generated temporary inputs.
- docs/K2-document-navigation.md: exact flags, examples, offset/line/page/search
  semantics, storage, limits, limitations, and dependency behavior.

K1-HANDOFF.md, docs/K1-document-catalog.md, applicable repository instructions,
the relevant implementation and both requested existing test files were read.
No full audit was repeated.

## Storage and compatibility

The same explicit library directory owns knowledge.db. Additive schema version
navigation-v1 introduces:

1. navigation_v1_extractions: immutable extraction ID primary key, document ID,
   source SHA-256, context JSON, UTC creation timestamp, success status, coverage
   JSON, and outline JSON.
2. navigation_v1_units: extraction ID/unit composite primary key, one text copy
   per physical PDF page or complete text document, unit extraction status, and
   optional printed label.
3. navigation_v1_active: document ID primary key and successful extraction ID.

No legacy initializer, embeddings, sqlite-vec, sources/chunks/books mutation,
automatic legacy association, or semantic retrieval is involved. Catalog
metadata remains separate; metadata edits do not change extraction identity.
Catalog status continues describing registration, not navigation state.

Identity is SHA-256 of document ID plus canonical sorted extractor context JSON:
format, extractor name/version, schema/normalization, parse options and policy
limits. Text extractor version is 1; PDF version comes from installed pypdf
distribution metadata. Normalization is utf8-sig-strict-lf-v1 for text and
pypdf-text-unmodified-v1 for PDF. Future parsing changes must bump the applicable
extractor/normalization version. Explicit older extraction IDs never redirect.

Managed input is stream-hashed before extraction/reuse. Parser input is bounded
to input_bytes + 1 and hash-verified before parsing; PDF reads this buffer via
BytesIO. Original bytes are stream-hashed again before publication. Both size
and digest must match the K1 record. Format uses immutable original_filename,
including for extensionless managed objects.

Parsing holds no database write lock. Complete metadata, units and active
pointer publish in a short SQLite transaction. Failures roll back all newly
derived rows and preserve prior active data. Concurrent publication never mixes
units into an existing immutable result. Reuse does not append text; reusing an
older existing context leaves the newer active pointer alone. Failed attempts
are returned as errors and are not retained as extraction-history rows.

## Navigation semantics

Locators identify document, extraction, physical PDF page or inclusive one-based
text line range, and zero-based half-open Unicode code-point offsets within the
stored unit. Text offsets refer to the whole normalized document; PDF offsets
refer to the selected physical page. Printed labels remain null rather than
being inferred. Every physical page is retained, including empty pages.

Text is strict UTF-8 with optional leading BOM removal, CRLF/CR normalized to LF,
no replacement or Unicode normalization. NUL is rejected. A final LF does not
create a phantom line. A BOM-only document has zero lines. Markdown recognizes
ATX headings outside basic backtick/tilde fences, with hierarchical parent
indexes. PDF chapters and plain-text outlines are not inferred. PDF bookmarks,
Setext headings and full CommonMark interpretation are not implemented.

Read accepts --page OR --line-start/--line-end, optional --start/--end offsets,
--max-chars, and --extraction-id. It reports exact returned range, total extent,
defaulted_to_active and explicit truncation. Outline and search accept explicit
extraction IDs and bounded --limit/--offset. Search requires --query, is literal
case-sensitive Unicode matching, finds non-overlapping occurrences, and returns
exact match/snippet locators in deterministic page/offset order. SQL/wildcard
syntax remains literal; SQL values are parameterized.

## Policy defaults and dependency behavior

- Input: 32 MiB; PDF physical pages: 2000.
- Total extracted text: 4,000,000 Unicode code points.
- Text lines: 100,000; Markdown entries: 10,000.
- PDF intermediate output: 32 MiB; extraction duration: 30 seconds.
- Read: 8000 default / 16000 maximum characters.
- Search: 20 default / 100 maximum results; offset 0..10000;
  query 1..1000 code points; snippets query length + up to 160.
- Outline: CLI default 20, service default 50 / maximum 200 entries;
  offset 0..100000; labels capped at 200 with explicit label truncation.
- PDF error detail: 1000 characters; worker stdout/stderr discarded.

The reusable service permits only lower positive policy limits; integer
resources require integers. Limits are part of extraction context. These are
policy limits, not performance measurements.

No dependencies were installed. PDF integration used already installed pypdf
6.10.0, imported only inside requested PDF processing (or an explicit legacy PDF
operation). Missing package metadata produces a clear optional-dependency error.
K1 and Markdown/plain-text operations were tested with pypdf and ML/vector
imports actively forbidden, and socket creation/connections blocked.

Malformed and encrypted PDFs fail explicitly. K2 has no password interface.
Image-only/no-text PDFs retain page navigation with unavailable-text/OCR-needed
coverage; mixed PDFs enumerate no-text pages. EPUB/HTML/RST/Org stay registered
but all navigation operations report unsupported-for-navigation.

## Actual verification â€” Windows only

Bundled Python:
C:\Users\mm2ma\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe
(Python 3.12.14). Existing pytest 8.4.2 and dependencies were reused from
$env:TEMP\l2b-k1-test-deps. No dependency installation occurred in K2.

Normal focused collection:

```text
python -m pytest tests/test_document_catalog.py tests/test_document_navigation.py tests/test_knowledge_extractors.py -q
ImportError while loading conftest '...\tests\conftest.py'.
tests\conftest.py:5: in <module>
    import fcntl
E   ModuleNotFoundError: No module named 'fcntl'
```

A normal full-suite attempt, python -m pytest -q, stopped on the same conftest
error. Neither normal run reached test execution; no checks were weakened.

Final isolated command, using the existing pytest target in PYTHONPATH:

```text
python -m pytest --noconftest tests/test_document_catalog.py tests/test_document_navigation.py tests/test_knowledge_extractors.py -q
collected 37 items
tests\test_document_catalog.py .............. [37%]
tests\test_document_navigation.py .................... [91%]
tests\test_knowledge_extractors.py ... [100%]
============================= 37 passed in 10.62s =============================
```

This bypasses conftest and is **not a passing normal/full suite** or evidence
that the historical 549-test baseline passes on Windows.

Independent final K2 run:

```text
python -m unittest discover -s tests -p test_document_navigation.py -q
----------------------------------------------------------------------
Ran 20 tests in 6.345s

OK
```

Seven changed Python files were AST-parsed; subsequent final pytest/unittest
runs imported the final changed implementation successfully. Ruff was not
available and was not installed.

The first isolated run had 41 passing and two failing duration assertions
(before removal of inherited duplicate tests). Windows monotonic clock
resolution was 15.625 ms; elapsed extraction checks were corrected to use
perf_counter. Subsequent runs passed. Final review added bounded/hash-verified
parser input and BOM-only regression checks before the final passing results.

Coverage includes hash-only PDF paths; physical pages 1/empty 2/3; real
image-XObject-only, malformed and encrypted PDFs; exact Unicode match/read/
snippet locators; newline/BOM policy; fenced-code exclusion; outline hierarchy/
pagination; literal quote/SQL/wildcard-like queries; metadata identity; dedup;
distinct extractor versions with changed text and replay of old locators;
missing/tampered/changed/growing originals; page/text/input/line/outline/output
limits; partial worker output failure; parser failure injection; real spawned
worker timeout with confirmed termination and temporary-directory cleanup;
transaction rollback after unit-insert failure; parsing without a write lock;
unchanged legacy tables and managed originals; and public CLI dispatch from an
unrelated working directory with network/ML/vector/PDF imports blocked for text.
A python -m src.cli read subprocess also ran from an unrelated working directory.
K1's unchanged 14 tests include its public module entry-point checks.

## Remaining limitations / deferred work

Linux was not executed. Worker code uses portable subprocess kill/wait and
TemporaryDirectory APIs; this is not a claim of Linux validation.

The PDF worker is not a complete security sandbox and has no OS-enforced memory
ceiling: pypdf can allocate/decompress before text/output caps can be checked.
Parent-enforced PDF timeout, bounded input/output and cleanup do not promise
protection against every hostile parser input. Text parsing checks elapsed time
before publication; it is not preempted in its own process.

Diagram, formula, table layout and reading order fidelity are not promised.
No-text pages may be blank or require OCR; no understanding/full-coverage
claim is made. No OCR, PDF bookmarks, extra format navigation, semantic
integration, fact extraction, approval, rule promotion, failed-attempt history,
or extraction garbage collection was added. Old successful contexts are
retained and therefore deliberate repeated context changes can grow the library.
Normal-suite Windows conftest portability remains unresolved.
