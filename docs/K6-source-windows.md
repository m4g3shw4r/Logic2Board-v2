# K6 bounded PDF source windows

`Navigation.source_window(document_id, *, extraction_id, page_start, page_end,
context_before=1, context_after=1, max_chars=65536)` returns a replayable derived
view of an existing successful PDF extraction. It never registers, extracts,
creates candidates, or feeds a window into the K4 producer. Text/Markdown line
navigation and `source_units` remain compatible. PDF windows are physical pages,
not supported text-line navigation.

```
l2b kb docs window DOCUMENT_ID --extraction-id EXTRACTION_ID --page-start 89 --page-end 89 --context-before 1 --context-after 1 --library-dir LIBRARY --json
```

The public `python -m src.cli kb docs window ...` route is equivalent. The adapter
prints all fields as JSON (indented without `--json`); invalid requests and missing
or corrupt originals return exit 2. An explicitly incomplete resource-limited view
returns exit 0: inspect completion fields. The CLI requires both target endpoints
and the extraction ID. API-only `max_chars` may lower the positive default budget.
No implicit active extraction, registration, or extraction occurs.

## Policy version 1

Service version `pdf-source-window-v1`: targets contain at most 16 consecutive
pages, context defaults to one page per side and accepts 0..2, and the combined
selection contains at most 20 units. Maximum fetched text is 65,536 Unicode code
points. Physical page coordinates may reach any page in the selected extraction;
the unit ceiling limits selection size, not coordinate magnitude. K2 document,
extraction, worker and input limits are unchanged. These are policy choices, not
performance measurements.

Allocation is deterministic: ascending target pages first, then neighboring pages
by distance from the target range, preceding pages winning equal-distance ties.
Returned units are sorted in physical order with explicit target/context roles
and context sides. Targets can consume all text budget. Each selected existing
page still has an entry, even if it receives zero characters. An empty stored page
has complete access and its original no-text status; zero returned text from a
nonempty page is incomplete. Selected-range metadata uses an indexed SQLite
composite-key range query; text uses bounded `substr` point queries in a read
transaction. No document prefix or all-unit text is loaded. Metadata operations
`length`/NUL detection inspect selected stored text in SQLite, without transferring
it to Python. Managed-original hashing still reads the original PDF before/after
response construction under unchanged K2 limits. No CPU/RAM/latency claim is made.

## Reading the response

- `selection`: requested target pages and requested context coordinates (including
  out-of-document neighbors); `policy` gives effective context/budget/allocation.
- `target_access` and `context_access`: actual returned, complete and incomplete
  pages. Context `complete` concerns existing requested neighbors;
  `all_requested_neighbors_available` separately includes real boundaries.
- `unavailable_context`: missing neighbors due only to document-start/document-end.
  Such boundaries and a source longer than the window are never truncation.
- `resources`: actual selected unit entries and returned Unicode characters;
  `truncated` is true only when selected stored text did not fit the text budget.
- Every unit carries exact text, physical page, extraction/document locator,
  page status, text availability, total/returned lengths, role, text digest,
  completion, structure flags and continuation. Offsets are zero-based half-open
  code points within the stored physical page, never rewritten/normalized text.

A truncated unit represents exactly its returned `[0,end)` span and marks its
role incomplete. Its continuation gives the exact remaining page locator and
public `read` operation (maximum 16,000 characters per response). Repeat bounded
reads if necessary; a continuation is a source location, not a parser resume token.
An empty `[0,0)` span is represented honestly. `resolve_exact` intentionally keeps
K3's nonblank quote/8,000-character limit; replay nonblank slices within that bound
through that public validator. Empty or larger representations can be checked
using exact bounded `read` slices. Exact evidence establishes traceability only.

`window_id` is SHA-256 of canonical JSON containing service version, explicit
extraction ID, selection, effective policy and ordered locators/roles/page statuses,
total lengths and exact UTF-8 text digests. There are no timestamps or metadata or
active-pointer values in this identity. No persistent window cache is created.
Ownership and successful extraction status are checked; managed-original integrity
is checked before reading and after constructing a successful response. Checks are
point-in-time checks, not filesystem locks against future mutation.

## Context and structure

Neighboring pages are visible evidence, not verified parser state. Conditions may
originate outside the window. Cross-page paragraphs may continue. Figures, tables
and reading order may be absent or damaged. Context completeness and engineering
applicability remain unknown even when target/context text access is complete.

Physical page boundaries and stored LF line boundaries are retained. A budget cut
within a line is explicitly partial; page-edge paragraph continuity remains
unknown. No inferred chapters, semantic paragraphs, table cells, equation or
diagram reconstruction are produced. Never reset fences/context and feed this
view into producer version 1 as an independent document. K4 retains its grammar,
source prefix behavior and page 1..32 proposal interface. K6 does not establish
that K4 can interpret or propose from page 89 or real engineering prose.

## Verification and local replay

`tests/test_source_windows.py` uses generated temporary PDFs with controlled
stored extraction text, plus synthetic text and the existing focused matrix.
It checks later coordinates, boundaries/empty pages, ceilings, deterministic
allocation, Unicode continuation, explicit IDs, integrity checks, indexed bounded
queries and public CLI with heavyweight imports and networking actively blocked.

`docs/K6-replay.py --manifest local/k5/annotations.frozen.json --library
local/k5/library --baseline local/k5/results.json` reuses the retained extraction
IDs and frozen manifest hash. Missing prerequisites or changed labels stop replay;
no labels/books are fetched or recreated. It verifies all 24 exact annotation
locators and their presence in ten K6 target windows, including physical 38,39,89.
It adds first/last-page probes and reports units, characters, empty pages and real
boundaries. Output is capped at 128 KiB and retains no source text. Store output
separately from the frozen baseline; actual results/commands are in K6-HANDOFF.md
and the local `local/k6/comparison.json` artifact. K4 recognition is unchanged;
its synthetic evaluation remains a compatibility check, not a real-book score.
