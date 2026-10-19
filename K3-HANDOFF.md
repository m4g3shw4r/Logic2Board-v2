# K3 handoff - 19 October 2026

Implemented only in C:\Users\mm2ma\Projects\L2B\Logic2Board-v2.
Stopped after K3. No subagents, installations, audit repetition, Git repair,
commits, pushes, private-book processing, immutable-fixture edits or promotion.
Read applicable .agents instructions, K1/K2/K2.1 handoffs, catalog/navigation/CLI,
Fact/Applicability/Expr/Dim interfaces and document/infrastructure test patterns.
Repository source/document edits used src.core.transactions with precondition
hashes for modifications. Tests used temporary synthetic sources and existing
PDF generation helpers. Production originals, facts, manifests and legacy
sources/chunks/books were not changed.

## Changed files

- src/knowledge/candidates.py: reusable dependency-free Candidates service,
  candidate-v1 schema, strict bounded JSON parsing, deterministic content IDs,
  immutable registration, atomic evidence rows, correction references,
  historical show, current validation, literal filters and bounded pagination.
- src/knowledge/navigation.py: public verify_original and resolve_exact APIs.
  Explicit extraction/document ownership, source/catalog identity and managed
  byte integrity checks; exact full quote, canonical structural coordinates,
  half-open Unicode offsets and truncation rejection. Existing read/search/
  outline semantics and K2 budgets remain intact.
- src/cli/candidates.py: add/list/show/validate adapter with established JSON,
  stderr/error and exit-2 conventions; no approval/promote operation.
- src/cli/main.py: one additional lightweight dispatch branch before legacy
  imports. Existing docs route and legacy implementation remain unchanged.
- tests/test_knowledge_candidates.py: 39 new synthetic focused cases.
- docs/K3-knowledge-candidates.md: complete field contract, command/API usage,
  bounds, validation/identity semantics, Fact mapping gaps, executable public-CLI
  worked example and its actual returned K2 coordinates/IDs.
- K3-HANDOFF.md: this report.

## Storage and identity

Additive tables in the explicit library's existing knowledge.db:

- candidates_v1: full SHA-256 primary key, candidate-v1 schema constraint,
  unique canonical content JSON, UTC registration timestamp and nullable
  supersedes foreign key with self-reference constraint.
- candidate_v1_evidence: candidate foreign key, ordinal composite primary key,
  locator JSON and bounded exact quote snapshot.

Candidate/evidence writes use one immediate SQLite transaction with foreign
keys enabled, parameterized values and explicitly closed connections. Invalid
second evidence and injected evidence-insert failures leave no partial rows.
Supersedes must exist; corrections retain prior records. API exposes no edits,
deletes, approval or promotion.

Identity hashes compact sorted-key ASCII JSON (ensure_ascii=True,
allow_nan=False). Text and array order, including steps/evidence, are preserved;
optional omission and explicit null are distinct. Schema version, interpretation,
evidence and producer contribute; registration/check timestamps do not.
Identical submissions recheck evidence, reuse one record and retain original time.

Bounds: raw and canonical JSON each 256 KiB, nesting 12, general arrays/object
fields 64, general text/quote 8000 code points, evidence 16, title/producer 200,
notes/steps/preconditions/variable descriptions or units 2000, tags 32 x 100,
variable symbols 100. List default 50/max 100, offset 0..10000, query <=1000.
At the offset ceiling, offset_limit_reached is explicit and next_offset null.
Reject malformed UTF-8/JSON, duplicate keys, non-finite numbers, floats, wrong
types, unknown fields, excessive resources and unpaired Unicode surrogates.
Numeric expressions/values are inert text. No eval/exec of candidate content.

## Validation and production boundary

Each candidate requires nonempty supporting text with a full exact K2 locator
and explicit extraction ID. Evidence does not follow active extraction changes.
Validation separates schema, exact evidence, managed-original integrity and
outstanding completeness issues. Mathematical/dimensional and semantic/
engineering validation are always not performed. Production eligibility is
always false. Exact matching proves traceability only, not correctness, authority,
completeness, mathematical validity or engineering applicability.

Unknown conditions and assumptions remain text with optional evidence indexes.
Empty conditions never imply universal scope. Global applicability remains an
unverified assertion. Missing optional quantities/units/provenance stay unknown.
Show explicitly labels historical snapshots as not freshly revalidated; validate
rehashes managed originals and checks current evidence. Missing/tampered originals
produce invalid_or_unavailable results while preserving historical candidates.

No candidate path is connected to legacy Fact loading, review, synthesis or
production constraint evaluation. Tests guard engineering imports during CLI
operations and check legacy tables, seed bytes and production integration
boundaries. Actual fact/derive/conflict regression execution is unavailable due
to PyYAML, so this is not a claim of running hardware or production pipelines.

Later explicit reviewed mapping can translate known kinds/bases/domains and
formalized conditions into Fact/Applicability and use existing Expr/Dim parsing.
Unknown scope must not map to legacy empty Applicability (which evaluates true).
Legacy Citation requires book/page and defaults authority; it cannot represent
all K2 line/offset/extraction locators. Extend citations before integration;
never fabricate printed page numbers or authority to satisfy the older schema.

## Actual verification - Windows only

Bundled Python 3.12.14:
C:\Users\mm2ma\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe
Existing pytest 8.4.2 reused via PYTHONPATH=$env:TEMP\l2b-k1-test-deps.
Existing pypdf 6.10.0 exercised real PDF extraction. No new dependencies installed.
All pytest commands used normal conftest and pyproject configuration.

Final command:

```text
python -m pytest tests/test_knowledge_candidates.py tests/test_document_catalog.py tests/test_document_navigation.py tests/test_knowledge_extractors.py tests/test_pytest_infrastructure.py tests/test_knowledge_expr.py -q
collected 122 items
39 candidate + 14 catalog + 20 navigation + 3 extractor + 14 infrastructure + 32 expression tests
============================ 122 passed in 31.91s =============================
```

An earlier complete run also passed 122 tests in 28.46s. Final test refinement
strengthened production import guards and checked retained PDF evidence after
a mocked new extractor publishes different text as active. The final run above
includes these refinements. K3 CLI lifecycle subprocesses run outside the checkout
with sockets/DNS actively rejected and heavy engineering/ML/vector/PDF imports
actively forbidden. Public module entry points also run outside the checkout.
No checks or assertions were bypassed.

The first new combined run reported 84 passed / 2 setup errors: pytest generated
unbounded parameter IDs from large malformed-input byte strings, exceeding
Windows temporary-path limits. Short explicit parameter IDs fixed the tests;
product bounds were not weakened. Final runs include both oversized/deep cases.

Legacy knowledge prerequisites:

```text
python -m pytest tests/test_knowledge_facts.py tests/test_knowledge_expr.py tests/test_knowledge_derive.py tests/test_knowledge_conflicts.py -q
collected 32 items / 3 errors
ERROR tests/test_knowledge_facts.py: No module named 'yaml'
ERROR tests/test_knowledge_derive.py: No module named 'yaml'
ERROR tests/test_knowledge_conflicts.py: No module named 'yaml'
Interrupted: 3 errors during collection
```

Ran the available expression regressions independently: 32 passed in 0.13s;
they also pass in the final matrix. No full-suite collection/run, Linux validation,
model initialization, native engineering tools or networking was performed.

Executed the complete documentation worked example through subprocess public
CLI commands. Actual synthetic source result:

```text
document_id: 30b7ac144e9f995c725027e038de5751412d36e1ec0b1ace913fe492426fae1b
extraction_id: 1581404ccec2dc70d0231bfe652e500fae383145b964fca45279a3d98e34458a
line_start: 2; line_end: 2; start: 29; end: 67
quote: Inspect the connector before assembly.
candidate_id: 508ec0b7d90d96e133d1272e255fc7f5724bffe36160dcda1a1b61568f8c8770
production_eligibility: false
```

The example derives coordinates from K2 search rather than hardcoding them.
The source explicitly identifies itself as synthetic teaching material.

The sandbox execution launcher failed before shell startup due to an unreadable
unrelated E: volume. The alternate Node launcher failed identically. Approved
outside-sandbox PowerShell execution worked; all repository operations still
used only this checkout and temporary synthetic test resources.

## Limitations and next steps

- K2 still caps original documents at 32 MiB. Larger-book processing needs a
  later bounded-budget task; no limit was raised here.
- Current integrity checks are point-in-time observations, not filesystem locks
  against subsequent external mutation. Direct external database modification
  is outside API immutability guarantees, as for K1/K2.
- Evidence snapshot storage is intentionally duplicated in canonical content
  and normalized evidence rows; only bounded selected passages are retained.
- Literal list filtering has bounded responses/offsets, not a full-text index.
- Unknown notation/units, conditions and source authority need explicit review.
  Completeness observations never prove complete assumptions.
- K2 PDF fidelity/OCR/parser limitations persist. No OCR, automatic producer,
  semantic checking, approval, promotion or hardware generation was added.
- Linux and dependency-complete legacy fact/review/synthesis tests remain for a
  prepared environment. No broad installation was attempted.
- A future milestone can build an automated producer against this same API,
  then introduce evidence-aware reviewed Fact mapping with explicit eligibility
  gates. These are next steps, not work started in K3.
