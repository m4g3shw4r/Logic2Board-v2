# K6 handoff - 19 October 2026

Implemented bounded PDF source windows and stopped after K6. All repository work
used C:/Users/mm2ma/Projects/L2B/Logic2Board-v2 through the approved escalated C:
command route. No sandbox/Node launcher retry, E:/F: inspection, WSL, drive/runtime
repair, subagents, Git operations, commits, pushes, installations, networking,
models, OCR, GPU work or extraction-limit increases occurred in this resumed run.
The earlier blocked turn's launcher failure remains accurately described in chat.
No full audit, full-suite collection or Linux execution is claimed.

Read .agents/agents.md and applicable development/transaction rules, K5 real report,
K4/K5 handoffs, K2/K3/K4 contracts, Navigation source_units/read/resolve_exact/
verify_original, CLI and focused tests. User scope overrides repository's default
full-suite/commit protocol. No hardware design was changed. Authored changes used
src.core.transactions plans and hash preconditions for modifications. Its
preview_mutation API is specific to PCB footprint moves; source edits used inspected
contents plus transaction preconditions, not that unrelated PCB operation.

## Delivered files

- src/knowledge/source_windows.py: bounded indexed retrieval and response contract.
- src/knowledge/navigation.py: public source_window delegator; PDF read selects
  only the requested physical page, making exact replay independent of all-unit
  loading. Text/Markdown read and old source_units semantics remain compatible.
- src/cli/catalog.py: thin docs window subcommand with required extraction ID and
  target endpoints, default context one per side, optional 0..2 per side, JSON.
- tests/test_source_windows.py: 34 generated-PDF/synthetic regressions.
- docs/K6-source-windows.md: public API/CLI, policy, identity, context and evidence.
- docs/K6-replay.py: bounded retained-library comparison; validates frozen labels,
  never adds/registers/extracts, retains only metadata/locators/digests.
- .gitignore: local/k6 isolation; existing K5 entry preserved.
- local/k6/comparison.json (92,240 bytes) and COMPARISON.md: separate local results.
- K6-HANDOFF.md: this handoff.

K1/K2/K3 identities, extraction data, legacy tables/seed facts, K4 grammar/producer
version 1 and synthetic labels, K5 annotations/replay/results/reports preserved.
The K5 database byte hash before/after replay is identical; candidate tables remain
absent. Replay hashes four protected baseline artifacts and verifies unchanged
content. No candidates were stored, approved, promoted or sent through the producer.

## Version/policy and resource semantics

Service pdf-source-window-v1; source-window identity is SHA-256 of canonical JSON
of explicit extraction ID, requested selection, effective policy, service version,
ordered exact spans/roles/statuses/lengths and UTF-8 text digests. No timestamps,
metadata or active pointer. Stable across title edits/active extraction changes.
No window cache or new extraction record exists.

Targets: 1..16 consecutive physical pages at any valid coordinate in extraction.
Context: default one before/after, 0..2 allowed. Combined units <=20; returned text
<=65,536 Unicode code points (API can lower positive max_chars). Targets allocate
ascending first, then nearest context with before-side distance ties first. Results
sort physically. Empty pages retain status and [0,0) location; selected nonempty
pages receiving no budget are incomplete. Truncated pages return exact represented
ranges with remaining-page continuation via public read (<=16,000 chars per call).
K3 resolve_exact retains its nonblank <=8,000 quote policy. No normalized text is
relocated using original offsets.

Target/context access and actual/complete/incomplete page lists are separate from
text/structure availability, budget truncation and document-boundary neighbors.
Context access.complete concerns existing requested neighbors; all requested
neighbor availability is a separate field. A longer source is not truncation.
Conditions outside windows, continuing paragraphs, absent/damaged figures/tables/
reading order, unknown context completeness and applicability are explicit.
No parser state is inferred or reset; windows never feed old producers.

Indexed composite-key range query fetches selected metadata only, then bounded
substr point queries fetch text. No prefix, whole-document text transfer or PDF
parser is used. A read transaction keeps selected metadata/slices consistent.
Selected-page SQL length/NUL operations may inspect stored text internally;
resource counts report returned slice characters and selected entries, not CPU or
I/O instrumentation. Original integrity hashing still reads bounded managed PDF
bytes before/after successful window construction. Point-in-time hashing does not
lock originals against future mutation. K2 size/worker/page limits unchanged.

## Actual focused Windows verification

Python 3.12.14 from existing bundled runtime; reused pytest 8.4.2 through existing
TEMP/l2b-k1-test-deps. pypdf available; no dependency installed. All commands use
this C: checkout as working directory. Setup per command:

```powershell
$py = 'C:/Users/mm2ma/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
$env:PYTHONPATH = 'C:/Users/mm2ma/Projects/L2B/Logic2Board-v2;' + $env:TEMP + '/l2b-k1-test-deps'
& $py -m pytest tests/test_source_windows.py tests/test_k5_pilot.py tests/test_candidate_proposals.py tests/test_knowledge_candidates.py tests/test_document_catalog.py tests/test_document_navigation.py tests/test_knowledge_extractors.py tests/test_pytest_infrastructure.py tests/test_knowledge_expr.py -q --basetemp=local/k6/matrix-tmp
```

Final matrix once after final implementation/test edits, normal pyproject/conftest:

```text
collected 223 items
34 K6 + 7 K5 + 60 K4 + 39 K3 + 14 catalog + 20 navigation
+ 3 extractors + 14 infrastructure + 32 expressions
============================ 223 passed in 42.55s =============================
```

Earlier new-test run initially had 31 setup errors because pytest's requested
basetemp parent local/k6 did not exist. Created that exact project-local parent;
new tests then passed 31/31 in 7.64s. Three replay prerequisite guards were added
before the final 223-test matrix. No product gate/test assertion was weakened.

Coverage includes single/multiple pages >32; first/last boundaries; empty target/
context; invalid coordinates/types/budgets/ownership/failed extraction; ceilings
independent of page magnitude; target-vs-context exhaustion; exact Unicode ranges
and continuation through resolve_exact/read; deterministic identity despite title/
active changes; originals missing/tampered both before and during window service;
missing/NUL units; bounded SQL trace plus EXPLAIN QUERY PLAN and _units blocked;
legacy source_units/K4 behavior; CLI from an unrelated C: temporary working folder.
Stored-PDF window CLI blocks PDF/ML/vector/engineering imports, sockets, connections
and DNS, and patches registration/extraction to fail if invoked. A public
python -m src.cli invocation is also exercised. Synthetic PDFs/extractions only;
no real-book fixture added. Existing focus matrix covers actual PDF extraction.

Compatibility command executed successfully:

```powershell
& $py -m src.knowledge.proposal_evaluation --corpus tests/k4_evaluation.json
```

36 cases: correct 12, expected/actual 12, abstentions 24, misses/spurious/field-
evidence mismatches/operational failures all zero; precision 12/12 and recall
12/12. This is unchanged synthetic grammar behavior, not real-book accuracy.

## Real-document comparison and retention

Retained manifest/library were available. Invoked docs/K6-replay.py run() through
Python, transactionally wrote separate bounded local/k6/comparison.json, then
verified the standalone CLI with the same explicit arguments and PYTHONPATH:

```powershell
& $py docs/K6-replay.py --manifest local/k5/annotations.frozen.json --library local/k5/library --baseline local/k5/results.json
```

CLI exit 0; stdout 91,801 ASCII bytes. A first standalone CLI invocation without
the documented PYTHONPATH failed to import src; setting the existing per-command
project path resolved it. No runtime configuration was changed persistently.
Frozen SHA-256 eb70fbe48cec326a084f2d9b6cbe6a9e9af8e6258937171f74bb130ae927bd7f.

10/10 targets and existing contexts complete, all 24 exact annotation locators
match and occur within returned targets. Ten windows return 30 units / 76,924 code
points in aggregate (repeated neighboring pages counted); no truncated window.
Annotation replay quotes total 8,065 additional returned code points. First/last
probes for both documents separately demonstrate real boundaries; Morrison first
and second pages remain present/no-text. Full per-window counts/digests/locators
and boundary probes are in comparison.json; no book text is duplicated there.
K6 newly exposes physical 38,39,89. K4's frozen five partial-prefix results and
three inaccessible proposal ranges are unchanged, as is its inability to interpret
these real-prose annotations. No claim K4 processes page 89 is made.

Measured before final comparison Markdown/handoff transactions:
local/k5 4,969,405 bytes (unchanged); local/k6 14,343,387 bytes, comprising comparison
JSON 92,240 plus disposable matrix-tmp 9,609,017 and test-tmp 4,642,130 bytes.
Entire .l2b tree 6,142,115 bytes (conservative total includes old milestones).
Their combined snapshot was 25,454,907 bytes, under K5's 100 MiB retention ceiling.
Final tiny Markdown/transaction additions are additional, not included in that
snapshot. No books were duplicated; temporary trees contain generated sources.
New implementation file sizes: source_windows.py 7,997; test_source_windows.py
13,971; K6-source-windows.md 6,998; K6-replay.py 5,911 bytes. Modified navigation.py
25,286 and catalog.py 5,373 bytes are full sizes, not incremental growth. Transaction
plans/backups retain authored metadata; no new persistent window cache exists.
No cleanup of K5 or transaction history was performed.

Remaining limitations: PDF text fidelity/reading order, OCR, semantic paragraphs,
tables/diagrams/equations, distant conditions, parser-state resume, engineering
recognition/applicability and larger-book provisioning remain separate work.
Resource bounds are policy, not measured performance guarantees. Stop after K6.
