# K5 real-document diagnostic pilot - 19 October 2026

This pilot found useful engineering content but no K4 proposals. It does not
establish real-book understanding, engineering qualification, hardware correctness,
production eligibility or expert review. Labels are provisional agent judgments,
not independent expert ground truth. K4 producer l2b-bounded version 1, grammar,
context policy and K2 limits were unchanged. All operations were local and preview-only.

## Selection and provenance

| Document | Actual original bytes | Physical selected pages | Identity / revision |
|---|---:|---|---|
| David L. Jones, PCB Design Tutorial | 394,147 | 6,7,8,9,11 | Revision A, June 29 2004, title page |
| Ralph Morrison, Noise and Other Interfering Signals | 1,852,068 | 17,23,38,39,89 | Copyright 1992 verso; metadata says December 1991; edition unknown |

These are a tutorial and a book, rather than two full-length textbooks. They cover
manufacturing/layout versus noise/power/analog topics, contain text, mathematical
material, conditional advice, procedures and figures/tables, and fit K2's 32 MiB
limit. Actual file SHA-256 values matched the old manifest; byte verification was
performed before copying. Full hashes, relative source paths, immutable extraction
IDs and contexts are in local/k5/annotations.frozen.json, not reusable fixtures.
Jones document SHA begins aedfdcb1; Morrison d2d19836. The explicit extraction IDs are:

- Jones: 5265fa79fc48ba683a7da7e40dd13f46c373ff9cd44154c5a252d084ece71669
- Morrison: 4649d0bee7a5f16bb614df1590f82c37813215c253d7f91a38774f0f26f22fb2

Sampling preceded producer execution. Bounded inspection covered Jones front/content
pages 1..9 and 11, Morrison 1..12,15,17,21,23,38,39,89. The contents guided selection;
15 and 21 were exploratory and not retained in the final ten-page sample. No search
for successful recognizer matches occurred. A printed/physical page mapping was
corrected before labels were frozen: Morrison physical 38 is printed 24, physical
89 printed 73. No source pages were repackaged or renumbered. The acquisition
snapshot sources.json predates the final selection; the frozen annotation manifest
is authoritative. Initial plans mentioned regulator stability, but the final sample
covers rectifier failure mechanisms and analog noise, not regulator stability.

## Extraction and visual fidelity

Public Catalog.add -> Navigation.extract -> Navigation.outline/read ->
Proposals.propose(store=False) -> proposal_evaluation.compare were used. K2 extracts
entire selected documents, not just sampled pages: 25 + 160 = 185 physical pages,
176 text-bearing and 9 no-text. These are extraction availability counts, not 185
reviewed pages. Extraction took 0.66 s and 3.45 s respectively. All 10 selected
pages had text; all 24 annotation locators resolved against explicit extraction IDs.
The two PDF outline calls returned no-outline-available; contents were read directly.

All ten selected pages were rendered with existing Poppler pdftoppm at 1100-pixel
long edge and visually compared with K2 text. Jones rendering emitted missing
Symbol/ArialUnicode display-font warnings. Visual checking is provisional and at
screen resolution; it is not comprehensive glyph verification. No OCR ran. Morrison
contains an existing OCR/ClearScan text layer; parsing that layer is not correcting it.

Of 24 annotations, 16 retained the needed prose information, 5 were structure-limited
and 3 had damaged notation. These categories are disjoint. There were no wholly
text-unavailable annotations, but text availability did not preserve all information.
The manifest stores bounded excerpts, Unicode half-open offsets, physical pages,
expected meanings/conditions, candidate kinds, unsupported-grammar reasons,
uncertainties and visual verification status. Unknown adjoining context stays unknown.

## A. Pipeline availability

| Measure | Observed count |
|---|---:|
| Selected pages / passages | 10 / 24 |
| Selected pages successfully extracted / navigated | 10 / 10 |
| Fidelity-limited passages (structure or damaged notation) | 8 / 24 |
| Proposal-eligible selected pages / passages | 7 / 17 |
| Pages / passages blocked by physical-page boundary | 3 / 7 |
| Completed proposal scans with zero proposals | 2 |
| Partial proposal scans with zero observed proposals | 5 |
| Producer operational failures | 0 |

Morrison 38,39,89 exceed K4's requested physical-page interval 1..32. No producer
call was made for them; these are inaccessible ranges, not abstentions. K2 navigation
succeeded there. The 7 blocked annotations remain in the broader-gap denominator.

All five Jones requests returned partial, limit_reason=source_chars_or_units,
stopping_position unit 18 offset 2808, continuation null. Each fetched a 65,536-character
prefix spanning 18 units, although the actual parser inspection ended at its requested
page. Preserve this conservative producer status even though the requested page was
within the inspected text; do not describe those five as completed negative scans.

| Request | Actual inspected prefix | Lines inspected | Characters inspected |
|---|---|---:|---:|
| Jones 6 | physical 1..6 | 268 | 25,463 |
| Jones 7 | physical 1..7 | 317 | 28,792 |
| Jones 8 | physical 1..8 | 359 | 32,108 |
| Jones 9 | physical 1..9 | 404 | 34,655 |
| Jones 11 | physical 1..11 | 512 | 44,356 |
| Morrison 17 | physical 1..17 including empty 1,2,12,14 | 359 | 16,629 |
| Morrison 23 | physical 1..23 including those empty pages | 512 | 25,039 |

Morrison calls each accessed 32 units / 42,776 characters before scanning the smaller
prefix. Full per-unit character/line ranges are retained in results.json. Repeated
prefix/context access is not independent evidence or additional sampled coverage.

## B. Existing grammar performance

Frozen labels contained **0 supported annotated opportunities**, across both the
17 eligible and 7 inaccessible passages. Real prose, lists, inline equations,
unsupported notation and multi-line paragraphs do not satisfy the full published
K4 contract. A visually simple C=Q/V equation in an example is not an isolated,
unqualified K4 opportunity. Do not extract it from its paragraph to improve scores.

- Correct proposals: 0; missed supported opportunities: 0 of 0.
- Actual proposals: 0 across 7 attempted ranges; spurious proposals: 0 observed.
- Field/evidence/qualification mismatches: 0 observed because no proposals exist.
- Precision: 0/0 = undefined; supported-grammar recall: 0/0 = undefined.
- Completed zero-result scans: 2; incomplete zero-result scans: 5, separately.

There is no positive real-document grammar-performance estimate here, and no
semantic-correctness demonstration. The adapter reuses the K4 comparator for empty
expected lists, then separates partial scans from operational errors/abstentions.
It deliberately rejects positive labels pending a PDF-aware semantic comparison.
Any future unexpected output requires adjudication, including unannotated statements;
schema validity/exact quoting alone would not establish correctness.

## C. Broader application gap and representative failures

All **24/24 relevant annotated passages** fall outside K4's full grammar; this
includes 11 constraint interpretations, 5 formulas/relationships, 3 procedures,
and 5 failure modes. Procedure/failure_mode are K3 kinds unsupported by K4. Zero
useful proposals were observed for the 17 eligible annotations (13 on partial-scan
pages, 4 on completed-scan pages); the other 7 were inaccessible. This is lost
sampled useful coverage, not overall textbook recall or proof every annotation
would be a valid production rule.

Representative local annotation IDs avoid reproducing long excerpts:

- K5-05 / Jones 7: current-width table numbers survive, but explicit cell/column
  relationships and the 10 C rise qualification are not structured evidence.
- K5-11 / Jones 9: clearance table depends on internal/external layers and altitude;
  coating context starts on page 8. A single flattened row would lose qualifications.
- K5-12 / Jones 9: ten-step layout guide is explicitly variable, not a complete
  mandatory checklist. Bullet glyphs became accented characters in extraction.
- K5-15 / Morrison 17: visual V-squared/R became V2/R with a corrupted equation
  number. A text-only formula parser cannot safely assume that 2 is a superscript.
- K5-16 / Morrison 23: Figure 1.6 curves and axis relationships are absent from text.
- K5-17 / Morrison 23: same-frequency/same-phase sum versus differing-frequency
  heating equivalence is prose with an adjoining-page continuation. It must not
  become unconditional arithmetic addition; scope needs expert adjudication.
- K5-18 / Morrison 38: equality and micro-units are corrupted in the extracted
  capacitor example. It is also inaccessible to K4; these are separate failure layers.
- K5-21 / Morrison 38: core saturation/overheating discussion includes small-power
  and severe-case qualifications. A universal failure rule would overstate it.
- K5-22 / Morrison 39: rectifier parasitic coupling is diagram/topology-dependent;
  captions do not encode the circuit connections.
- K5-23 / Morrison 89: 1/f notation became 1ff; physical 89 is inaccessible to K4.

Unknowns include current applicability of the old tutorial's recommendations,
completeness of cross-page conditions, OCR fidelity outside selected pages and
expert agreement with candidate kinds/interpretations. No missing facts were filled
from external sources, and no legal/safety recommendations are adopted from the book.

## Reproduction, resource use and checks

Existing bundled Python 3.12.14 and pypdf 6.10.0 were used, without installation.
Run from this checkout in PowerShell (source and library paths are configurable):

```powershell
$py = 'C:/Users/mm2ma/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
$env:PYTHONPATH = "$pwd;$env:TEMP/l2b-k1-test-deps"
& $py docs/K5-pilot.py --manifest local/k5/annotations.frozen.json --annotation-sha256 eb70fbe48cec326a084f2d9b6cbe6a9e9af8e6258937171f74bb130ae927bd7f --source-root . --library local/k5/library
```

The manifest was frozen before the first preview and never amended afterward.
The runner re-registers/verifies and reuses/extracts under the frozen context,
verifies exact annotations, previews eligible single-page ranges and evaluates.
Missing/mismatched source bytes, unavailable/mismatched pypdf, changed manifest
hash or extraction identity stop clearly. No replacements or new label identities
are generated. Retain the manifest/hash together. This is a local replay, not a
portable copyrighted corpus. stdout is bounded at 2 MiB, manifest at 256 KiB;
retained result is 81,387 bytes. The public producer retains its own 128 KiB bound.
Results were retained through the repository transaction engine, not shell redirection.
The final replay took under one second after extraction reuse; elapsed time is in JSON.

Rendering command pattern actually executed (ten individual pages):
`pdftoppm -f N -l N -scale-to 1100 -singlefile -png SOURCE local/k5/render/KEY-N`.
Initial registration/extraction/navigation were direct public API calls with the
same document identities and selected source paths as replay.

Initial copy estimate was 2,246,215 bytes and a 90 MiB reservation under the 100 MiB
total ceiling. Final replay estimates 20 MiB including derived artifacts from the
measured small sources and checks remaining capacity before copying. No source PDF
was changed. Retained local/k5 footprint before reports was 4,969,405 bytes. Even
charging the entire preexisting .l2b transaction directory (5,195,727 bytes at that
check) kept the conservative total below 10 MiB before report metadata. No RAM/CPU
peak instrumentation was performed. K2 worker intermediate output is transient;
actual small-document outputs plus retained data stayed well below the reservation.
The budget is specific to these two fixed hashed documents, not a larger-library claim.

Focused Windows verification, once after adapter implementation:

```text
python -m pytest tests/test_k5_pilot.py tests/test_candidate_proposals.py tests/test_knowledge_candidates.py tests/test_document_catalog.py tests/test_document_navigation.py tests/test_knowledge_extractors.py tests/test_pytest_infrastructure.py tests/test_knowledge_expr.py -q
collected 189 items
============================ 189 passed in 54.96s =============================
```

Seven synthetic adapter tests cover accounting, missing files, hash mismatch,
extractor availability/version, page-32/33 classification and bounded output. No
copyrighted fixture was added. SQLite inspection found no candidate tables in the
pilot library. No Linux/full-suite verification, installations or model execution
are claimed. Initial sandbox launches failed on unrelated unreadable E: volume;
approved outside-sandbox execution worked. One artifact create failed because its
parent directory was absent; creating that directory resolved it before extraction.

## Decision gate: recommended next three improvements

1. **Bounded source structure and page access.** First support selected later pages
   with explicit, replayable context or persisted parser state; separately distinguish
   requested-range completion from prefetched-source truncation. Preserve honest
   unknown-context reporting. Measured motivation: 3/10 pages inaccessible and 5/7
   attempted ranges partial. Add structural blocks, table cells and page-image links
   so uncertainty is inspectable. Do not simply raise ceilings or reset context.
2. **Model-assisted interpretation in a separately evaluated preview experiment.**
   The largest language gap is qualified multi-line prose, procedures and failures:
   24/24 annotations are outside the baseline. Compare against independently reviewed
   frozen labels; retain conditions and abstention, with no automatic promotion.
   This pilot did not run or validate a model; improved access alone will not solve
   the observed grammar gap.
3. **Mathematical/notation fidelity before unit formalization.** Preserve superscript,
   equality and micro-symbol evidence and flag OCR uncertainty before parsing units
   or equations. The 3 damaged-notation annotations demonstrate this prerequisite;
   tables/diagram relationships need separate structured handling.

Recommendation is inferred from this small sample, not a measured comparison of
alternative implementations. Larger-book support was not exercised: both selected
sources fit existing limits, so this pilot gives no evidence to rank that first.
Stop here; no production knowledge, legacy facts or source documents were changed.
