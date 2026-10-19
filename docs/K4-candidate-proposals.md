# K4 bounded synthetic-grammar candidate proposals

Grammar specified before implementation (producer l2b-bounded, version 1).
This is a deterministic baseline, not general textbook understanding.

A formula is one standalone paragraph line: a Unicode letter-led symbol (letters,
digits, underscore, at most 32 characters), one ASCII equality, and a sequence of
at most 32 symbol/decimal atoms separated by + - * / and balanced parentheses
(depth at most 4). Unary minus is permitted. No calls, powers, implicit products,
LaTeX, inequalities, chained equalities or units in expressions. Expression text
is preserved exactly; output symbol is recorded with unknown meaning and units.

A constraint is one standalone paragraph line with a letter-led quantity (at
most 64 characters, letters/digits/spaces/underscore), exactly `must not exceed`
or `shall be at least` (case insensitive), a signed decimal, optional single
letter-led unit token (letters plus slash), and optional terminal period.
Only horizontal whitespace varies. Quantity, operator phrase, numeric limit and
unit token retain source spelling. These are inert strings, not checked units. Known qualifier/optional/negative
words in either the quantity or captured unit token cause abstention.

Each matched line must have blank neighbors (or source boundaries). Multi-line
paragraphs abstain. Fenced backtick/tilde blocks, indented text, quotations,
Markdown lists, tables, examples, optional/negative/hypothetical/conditional
language, absolute maxima, typical values and cross-references are unsupported.
A nonmatching nonblank paragraph puts following text into unresolved context;
ATX headings exactly `Formulas` or `Constraints` are neutral but never erase
an earlier qualification. Other headings also suppress subsequent matches. This deliberately rejects many
valid passages. PDF page boundaries reset paragraph adjacency but never clear
unresolved context or fences. No proposal establishes complete context.

Basis and applicability stay unknown. Every candidate is automated, retains
interpretation limitations, and has production_eligibility false in its report
and K3 validation. No execution, approval, promotion or Fact mapping occurs.


## Commands and public API

```text
l2b kb candidates propose DOCUMENT_ID --extraction-id EXTRACTION_ID --library-dir LIBRARY [--page-start N --page-end N] [--line-start N --line-end N] [--store] [--json]
python -m src.knowledge.proposal_evaluation --corpus tests/k4_evaluation.json
python -m src.knowledge.proposal_evaluation --corpus tests/k4_evaluation.json --split held-out
python docs/K4-example.py
```

Use `python -m src.cli kb candidates ...` if the console script is unavailable.
Both range endpoints are required. Pages select PDF physical pages; lines select
normalized text lines. They cannot be mixed. Explicit extraction IDs are mandatory
and never follow the active pointer. No registration or extraction is implicit.

`Proposals(library_dir).propose(document_id, extraction_id=..., store=False,
page_start=None, page_end=None, line_start=None, line_end=None, limits=None)`
returns ordinary dictionaries. API limits may only lower defaults; output budget
must remain at least 32768 bytes. `Navigation.source_units(document_id,
extraction_id, max_units=32, max_chars=65536)` provides a reusable bounded stored
prefix with physical empty units, original text, total length, status, and explicit
truncation. It checks extraction ownership; callers use `verify_original` for
managed-byte integrity. NUL-containing source fails rather than silently accepting
SQLite text truncation. Producers never query Navigation tables directly.

Preview creates no candidate rows or candidate tables. Navigation/catalog schema
initialization may run. Each candidate passes `validate_schema` and the same
`Navigation.resolve_exact` path K3 uses; integrity is checked before processing,
before storage, and before successful return. Candidate content has no run IDs,
timestamps, statistics or supersedes field. K3 supplies deterministic identities.

`--store` checks the complete bounded proposal batch before any insertion, then
calls `Candidates.add` for each item. Reports distinguish newly created/reused
identities. This is not a batch transaction. A failed later insertion returns
`operational_failure`, acknowledged `stored` IDs and counts, plus the error.
`unconfirmed_storage` identifies an attempted content identity whose acknowledgement
failed: it may already have committed, and can be inspected or validated. Counts
only describe acknowledged results. No manual candidate is overwritten.

CLI returns exit 2 on operational failure, with the full proposal report on stdout
(including partial persistence). Argument/setup errors follow existing stderr
conventions. Completed and explicit partial scans return exit 0; inspect `status`.
A partial batch can be explicitly stored; it never represents a completed request.

## Bounds and coverage semantics

| Resource | Default / maximum |
|---|---|
| Requested physical PDF coordinates | 1..32, paired endpoints |
| Requested normalized text line coordinates | 1..2048, paired endpoints |
| Stored prefix accessed | 32 units, 65536 Unicode code points |
| Scanned prefix | 2048 lines, within accessed character budget |
| Input/pattern/evidence line | 512 code points, including terminal LF |
| Expression atoms / parentheses | 32 / depth 4 |
| Candidates per report | 16 |
| Observation details | 32; further observations counted as omitted |
| Context lookahead | next 4 source lines within the same unit |
| Evidence quote/context | complete original line, at most 512 code points |
| Processing | 10 seconds, checked cooperatively at bounded operation boundaries |
| Serialized report | 131072 ASCII JSON bytes, including readable indentation |

This is a cooperative elapsed-time budget, not an OS preemptive deadline. Original
hashes remain bounded by K2's 32 MiB limit. Slow operations can finish before the
next checkpoint; expiry is an operational failure with `limit_stopped=true` and
`limit_reason=seconds`, never a completed scan. There is no network/model/parser
work in the producer. It consumes already stored text only.

Unrecognized following nonblank prose within the four-line lookahead causes
abstention, so a supported line is not detached from a nearby qualification.
Blank paragraphs, page boundaries and neutral headings do not establish complete
context. A previous unsupported nonblank line suppresses following proposals;
fences and unresolved context carry across physical PDF pages. No proposal claims
that context outside these bounds is understood. Neighbor text is used only to
abstain; it is never concatenated into evidence. Broader context is not silently
truncated or labeled complete. Matching is restricted to isolated paragraph lines.

Offsets are zero-based half-open Unicode code points in the stored whole text
or physical PDF page. Evidence includes the full original line including its LF
and trailing whitespace. Payload captures exclude delimiter/trailing horizontal
whitespace; internal spelling and whitespace remain inert. `matched_span` reports
the precise recognized text separately from the complete evidence line.

`requested` records selection; `inspected` records actual contiguous prefix ranges
per unit. Prefix work before a selected range is necessary for fences/context and
is included in `lines_inspected`, `characters_inspected` and `units_inspected`.
`empty_units_inspected` retains empty PDF page identities. `source_units_accessed`
and `source_characters_accessed` separately report bounded text fetched, which
can exceed the requested scan. `proposed`, `created`, and `reused` are counts, not
knowledge coverage. Unsupported/ambiguous observations include bounded positions
and reasons, total count and omitted-detail count. Absence of a match never proves
absence of relevant engineering knowledge.

`completed` means the requested scan completed, including valid zero-proposal
results. `partial` means a configured source/line/proposal/output limit stopped it;
`stopping_position` records the boundary. Only proposal/output limits provide a
replayable `continuation`: select its line (text) or page (PDF), reprocess the
prefix, and rely on deterministic reuse for overlapping proposals. Source/line
ceilings have no safe arbitrary-offset continuation in version 1: fence/context
state must be replayed, so the report leaves continuation null. Increasing a
lowered API budget up to policy defaults can help; policy ceilings require a
future version. No extra matches are silently dropped. Operational failures
have a separate status and explicit error; interrupted processes fail nonzero.

## Independent synthetic evaluation

`tests/k4_evaluation.json` contains 36 manually labeled synthetic cases: 16 tuning
and 20 identifiable held-out regression cases. Expected kind, full payload,
original evidence quote, offsets, line, and matched text are specified as data,
independently of the recognizer. Abstention labels include reasons. The evaluator
does not generate or rewrite expected answers. Labels were not changed after runs.

The command reports correct proposals, missed supported labels, spurious proposals,
field/evidence mismatches, abstentions and operational/incomplete scans. Precision
is exact correct / all actual proposals; recall is exact correct / all labeled
supported proposals. A mismatch counts as both spurious and missed. Zero
denominators return null. Unexpected proposals are false positives even when
candidate JSON and exact evidence are valid. A negative-control test verifies this.
Exit 1 means missed/spurious proposals or a noncompleted scan; exit 0 means none.

Actual Windows results: all 36 cases completed, 12/12 correct, 24 abstentions,
zero missed/spurious/mismatched proposals. Precision 12/12 and recall 12/12.
Tuning: 6/6 correct, 10 abstentions. Held-out: 6/6 correct, 14 abstentions.
These are synthetic grammar results, not validation of arbitrary textbooks.

## Executable lifecycle

`python docs/K4-example.py` creates a temporary synthetic text document explicitly
for demonstration, calls the public CLI to register/extract/preview/store/reuse/
validate, verifies preview wrote zero candidates, and cleans up. Its two statements
are synthetic examples, not authoritative engineering guidance.

Actual example: document `3e05593027296f6e386e59a5d715687a527b2330bb0449e567a8d73d8e63a1f1`,
extraction `9508482438b5ca8aea111daa0cad155533d0f4a06538b8d06369a172b550159e`.
Two preview proposals; two created; repeat reused both. Formula evidence is
`V = I * R\n`, normalized line 3, offsets [12,22). Both K3 validations resolved
exactly; production eligibility remained false.

K2's 32 MiB original-document limit is unchanged. Larger-book provisioning and
extraction remain outstanding. Procedures, failure modes, arbitrary prose,
figures, tables, scanned material, richer mathematical notation, unit normalization,
semantic validity, model-assisted comparison on real books, engineering review,
approval, promotion and production Fact mapping remain outside K4.
