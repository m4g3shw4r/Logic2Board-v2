# Pilot 1: task-aware TPS54302DDCR datasheet evaluation bench

20 October 2026. Bench artifacts are delivered for review. The real product pilot
fails. Preservation is incomplete: the required full suite regenerated six ignored
root DRC reports. Two were restored byte-for-byte against their initial SHA-256
values; four could not be recovered. Accepted source work and every earlier
verification/corpus directory remain unchanged. Do not accept this handoff as a
clean preservation pass.

R1 remains unconditionally closed. R2a remains awaiting planner acceptance. This
milestone grants no fabrication qualification, physical validation, independent
engineering approval, or universal document/graph understanding claim.

## Scope and delivered code

- `src/library/pilot_evaluation.py` provides answer-blind existing-API production,
  bounded offline replay, exact citation checks, separate task-relative metrics,
  graph numerical checks, and semantic candidate-asset evaluation support.
- `tests/test_datasheet_pilot.py` contains 72 passing synthetic evaluator cases,
  including wrong pin identifiers/mappings, mirrored geometry, scale/units,
  missing terminals, stale bindings, wrong graph curves/units/log scales,
  extrapolation, precision, Unicode offsets, abstention and input boundaries.
- `docs/PILOT1-replay.py` replays both existing routes separately: knowledge
  navigation/K4 proposals and the existing library regex component parser.
- `.gitignore` excludes `local/pilot1*/`, including any unique sibling corpus.
  No manufacturer PDF or annotations were added to tracked fixtures.

No K1-K6 contract, frozen K5 evidence, extraction implementation, generator,
qualification gate, marker, pytest configuration or conftest was changed.
Source/document changes used the existing atomic transaction engine with recorded
text previews, expected hashes, plans and apply results in the new evidence folder.

## Pinned source and provisional reference

Private corpus: [`local/pilot1/`](local/pilot1/).
Evidence: [`local/dev-verify/pilot1-bench/`](local/dev-verify/pilot1-bench/).

The requested and final acquisition URL was
`https://www.ti.com/lit/ds/symlink/tps54302.pdf`. There were no redirects or retries.
The single retrieval completed at `2026-10-20T02:47:21.117965+00:00`.
The retained original is 2,316,621 bytes, 32 physical pages, SLVSDG6C,
May 2016, revised March 2026. The appended packaging, materials and drawing dates
are recorded separately. Physical page 25 explicitly lists TPS54302DDCR with
six-pin DDC applicability; pages 3 and 29 identify the pin drawing and DDC0006A
mechanical drawing. No package equivalence was inferred from the part name.

Original SHA-256:
`1632b388d1ba3a46c8e8f090ddfec2114c0f538cfb8364ddcda583fee3fdbdc5`.

The one complete original is retained at
`local/pilot1/library/documents/16/1632b388d1ba3a46c8e8f090ddfec2114c0f538cfb8364ddcda583fee3fdbdc5`.
No identical original existed in the initial hash inventory. The catalog was
explicitly provisioned with this single managed original instead of retaining a
second registration copy. Existing K2 extraction produced all 32 text pages.
The extraction identifier and canonical full-extraction text hash are pinned in
[`source-manifest.json`](local/pilot1/source-manifest.json).

Acquisition used httpx 0.28.1 with verified TLS, no environment proxy inheritance,
HTTPS TI-origin/path validation before each redirect, explicit 10-second connect,
15-second read, 45-second total and four-redirect ceilings, and the existing
32 MiB original ceiling. The parent command had a 90-second timeout.
The acquisition script and command/log are retained separately; replay never
imports or invokes the acquisition script.

The reference is **Agent-prepared, visually checked, provisional reference.
Independent engineering review pending.** It is not independent expert ground
truth. Nine selected complete pages were rendered and visually inspected: physical
3, 14, 18, 19, 25, 27, 29, 30 and 31. The reference records physical page numbers
separately from manually observed printed labels. Renderer-reported PDF labels
were empty; they do not replace the observed printed labels.

The reference records exact Unicode code-point, zero-based half-open text spans,
text/document/extraction hashes, figure/table identifiers and bounding boxes.
Boxes use unrotated PDF points, top-left origin, x right, y down, 72 points/inch.
Every required fact has source-region links. The six terminals, literal source
types, BOOT/EN/FB/GND instructions, body/lead ranges, land dimensions, viewpoints,
numbering, mask/stencil notes and unresolved interpretations remain distinct.

[`reference.v1.json`](local/pilot1/reference.v1.json) was frozen before production.
A pre-producer visual QA correction expanded the C6/C8 region and separated DDC
applicability from the DDC0006A drawing identifier. Version 1 was preserved.
Final [`reference.v2.json`](local/pilot1/reference.v2.json), with 13 tasks,
38 facts and 22 source regions, was frozen before any producer run.
Its SHA-256 is:
`f2b8ebbc921031d7cadaff91f331d22780ad60e6ce4b46a20edf1ca03771f6d4`.
Both freeze records and all image hashes still match. No labels were adjusted to
accommodate output.

## Task and scoring contract

[`tasks.public.json`](local/pilot1/tasks.public.json) supplies user-style questions
and literal search phrases, without reference answers. This evaluates guided
literal search and source windows, not autonomous natural-language task routing.
The producer subprocess reads source/public-task inputs only. Evaluators read
answer annotations after the producer exits. The direct regex-parser worker gets
only the pinned original path. Reference JSON is never a runtime answer lookup.

The 13 tasks cover symbol evidence; component versus land/tape dimensions;
efficiency access, curve comparison, approximate value and logarithmic midpoint;
missing curve conditions; unsupported extrapolation and precision; shipping data;
absent information; unsupported package; and conflicting C6 prose/C8 table labels.
Relevance belongs to each task. Shipping material remains available for shipping
questions. Complete documents are retained, and necessary conditions, warnings,
footnotes and interpretation notes are preserved in reference context.

Numerical graph labels identify the red VIN=12 V, VOUT=5 V curve first. The
horizontal axis is logarithmic in amperes; efficiency is linear in percent.
The frozen visual intervals are 94-97% at 1 A and 86-90% at the geometric midpoint
between 1 mA and 10 mA. The reference freezes the axis transform, point regions,
resolution/line-width rationale, x tolerances and zero-decimal reporting limit.
These are coarse plot readings, not a manufactured numerical data table or
minimum-efficiency guarantee. The physical-page-14 application disclaimer is
required context. A caption/region access pass cannot pass interpretation.

Exact structured facts, source binding, conditions, graph interpretation, numeric
accuracy, citation validity, abstention and retrieval have separate denominators.
Missing outputs remain in totals. Empty literal search is not proof of absence,
and an unsupported answerer is not credited with a correct abstention.

Candidate-asset controls use explicitly synthetic semantic records in a documented
top-view coordinate system. They check all required terminal mappings, source
hash/reference binding, source types, special-pad policy, numbering geometry,
pad size, millimeters and a 0.005 mm serialization tolerance. This tolerance is
pilot policy, not a fabrication tolerance. Record hashes test reproducible binding,
not independent engineering correctness. One positive control and eight negative
controls using the six-terminal reference are retained in
[`asset-evaluator-controls.json`](local/dev-verify/pilot1-bench/asset-evaluator-controls.json).
A semantic-record pass does not establish that a KiCad file loads. No real-part
candidate passed the document prerequisites, so generation and native KiCad 10
asset loading remain UNDETERMINED. Generic profiles, IPC lookup tables, CAD assets
and skeletons did not fill failed extraction fields.

## Real-document baseline

Authoritative combined result:
[`real-pilot-reviewed/combined-evaluation.json`](local/dev-verify/pilot1-bench/real-pilot-reviewed/combined-evaluation.json).
Raw outputs and independent detailed knowledge evaluation remain beside it.
Earlier attempts are retained, not overwritten.

| Capability | Result |
| --- | --- |
| Guided evidence retrieval | 22/23 required regions accessed; footprint view lacked its pin-drawing cross-reference. Eleven task retrieval passes, one failure, one undetermined absence task. |
| Exact returned-text citations | 21/21 valid access locators. This does not establish correct engineering answers. |
| K4 task facts and source-backed fields | 0/42; all four answerable graph-interpretation cases fail. K4 emitted zero proposals. |
| Required interpreted conditions | 0/17. Condition text availability is separate from interpreting and preserving it in an answer. |
| Numerical graph answers | 0/2. Both cases remain in totals. |
| Required abstention/clarification | 0/6. The adapter has no task answerer and does not receive credit merely for producing nothing. |
| Existing library regex parser | 0/6 correct terminal mappings; reported pin count 23 instead of 6; no package dimensions. |
| Exact DDCR/DDC applicability from regex output | UNDETERMINED. Reported `SOT-23` does not bind the exact package/drawing. |
| Real asset generation/native validation | UNDETERMINED; zero valid real-part candidates, no generator/native file-load attempt. |
| Operational replay errors | Zero. Product capability failures are reported through exit 1. |

The direct parser actually returned names `Features`, `Applications`,
`Description`, `CIN` and `VIN` under identifiers `1`, `2`, `3`, `6` and `D100`.
The untouched JSON is retained. Its name-based electrical-type inference and
package-name-derived count are unverified output, not accepted facts.

Per-task returned and other-context character counts are reported explicitly.
For example, symbol retrieval returns 2,674 characters outside its labeled
relevant spans, and several graph tasks include the nearby line-regulation
figure. No single aggregate score hides a bad pin or dimension.

## Offline replay and limits

Use the existing venv and directly entered process-local setup in
[`docs/windows-development.md`](docs/windows-development.md), from this repository.
Do not install/synchronize dependencies or change shell policy. One command, with
an automatically fresh output path, replays both explicitly provisioned routes:

```powershell
& 'C:\Users\mm2ma\Projects\L2B\Logic2Board-v2\.venv\Scripts\python.exe' 'C:\Users\mm2ma\Projects\L2B\Logic2Board-v2\docs\PILOT1-replay.py' --corpus 'C:\Users\mm2ma\Projects\L2B\Logic2Board-v2\local\pilot1' --freeze freeze.v2.json --reference-sha f2b8ebbc921031d7cadaff91f331d22780ad60e6ce4b46a20edf1ca03771f6d4 --output ('C:\Users\mm2ma\Projects\L2B\Logic2Board-v2\local\dev-verify\pilot1-bench\replay-' + [guid]::NewGuid().ToString('N'))
```

Exit 1 is the recorded unsuccessful product baseline, not a failed evaluator.
Exit 2 identifies invalid/missing/corrupt inputs, operational errors or an existing
output directory. Replay validates original/extraction/task/reference bindings,
never registers or extracts a replacement, and never fetches sources.
Socket connection and DNS calls are blocked in both producer routes. Default
pytest retains its existing offline guard and child proxy policy.

Pilot policy limits: 24 tasks, four literal queries/task, two hits/query, six
selected units/task, 16,000 source-window characters/task, 8,000/unit, 160/query,
60-second knowledge producer, 30-second component worker, 2 MiB input JSON,
16 MiB output JSON and 32 MiB retained corpus derivatives. K2 retains its
32 MiB input/output, 4,000,000-character and 30-second worker ceilings. Bounds are
policy, not proven machine performance guarantees. Query snippets and K4's
repeated original-source scans are measured separately from returned windows.

Rendering policy limited each page to 3,300,000 pixels, all selected renders to
24,000,000 pixels, and RGB samples to 9,900,000 bytes/pixmap. Rendering had a
30-second worker check and 45-second parent timeout. Actual renders total
17,517,396 pixels and 1,439,892 PNG bytes; the largest RGB sample allocation is
6,016,932 bytes. These raster bounds do not bound complete process RSS; peak RSS
remains UNDETERMINED. No OCR/model stack was installed or integrated.

Measured corpus storage is 3,973,572 bytes, including the original. Verification
storage was 35,177,707 bytes before final handoff/recovery evidence; final totals
are recorded in the final preservation/resource evidence. The reviewed replay
returned 27,049 source-window characters and 4,079 search-snippet characters.
K4 accessed 1,117,920 characters across repeated bounded scans. Replay rendered
zero pixels. The reviewed two-route command took 4.657 seconds; its component
worker took 2.515 seconds. These measurements do not imply other documents fit.

Versions: Windows core CPython 3.12.14, pypdf 6.20.1, PyMuPDF 1.28.2,
httpx 0.28.1, pytest 9.1.1 and Ruff 0.17.1. Existing KiCad/native integration
findings in the full suite are unrelated to qualifying a TPS54302 asset.
Linux execution and native loading of a real-part candidate remain UNDETERMINED.

## Verification and inherited failures

Every bounded check's exact argument array, process-local setup, timeout,
start/end UTC timestamps, exit code, input hashes and raw log are recorded as
`*.command.json`/`*.log` under the new evidence directory. Test XML is separate.
No network opt-in, marker override, conftest replacement or gate relaxation ran.
The full suite used an observation-only `pytest_deselected` plugin to retain exact
node IDs and effective markers. It does not modify selection or outcomes.

| Check | Result and evidence |
| --- | --- |
| Initial focused evaluator | PASS: 60 passed; `evaluator-initial.log/xml`, exit 0. |
| Final focused evaluator/navigation/K4/K5/R1/transactions | PASS: 310 passed, one existing symlink-permission skip; `focused-final.log/xml`, exit 0. Includes all 72 final evaluator cases, 16 R1 cases and 87 transaction passes. |
| Final changed-file Ruff | PASS: `ruff-reviewed.log`, exit 0, all three new Python files. The earlier helper import-order finding was fixed. |
| Real two-route replay | Completed with product FAIL, exit 1; `pilot-combined-reviewed.command.json` and `real-pilot-reviewed/`. |
| Replay helper controls/comparison | PASS: correct/changed/duplicate mappings, count, actual spurious D100 and output preservation; `replay-helper-checks.json` and `comparison-and-controls.log`, exit 0. Existing-output CLI probe refused with expected exit 2. |
| Single full default offline suite | FAIL overall: 941 passed, ten failures, three setup errors, five skips and 52 deselections, 219.37 seconds; `full.log/xml`, exit 1. |
| Full-suite comparison | PASS: all prior selected outcomes and skip reasons match R2a, no node removed, all 72 added nodes pass; `full-comparison.json`. |
| Whitespace/final preservation | Exact final command results and the preservation failure are in the final audit evidence. Four ignored root reports remain changed; this is not a preservation pass. |

Raw full summary:

```text
= 10 failed, 941 passed, 5 skipped, 52 deselected, 3 errors in 219.37s (0:03:39) =
```

The focused test file exercises the evaluator. The standalone two-route helper is
also checked through its actual offline command and explicit control assertions;
default pytest does not itself execute that script. No second full-suite run was
used to change the result.

[`baseline-failure-inventory.json`](local/dev-verify/pilot1-bench/baseline-failure-inventory.json)
contains all 70 exact failure/error/skip/deselection nodes, observed cause,
evidence paths, remaining hypothesis, confirmation check and bounded repair.
Ten failures comprise three simulator failures, three native pcbnew boundary
failures, one Windows process mock, one historical Linux oracle path, one
historical-metric contract and one clean-demo ERC failure. Three setup errors
share the populated routed-baseline fixture. The five skips are two routing,
one simulator, one symlink-permission and one ordinary-shell-policy case.

Static AST analysis finds 30 network-only nodes, 21 retrieval-only and one marked
both. This is distinguished from executed R2a aggregate evidence. The new passive
observer independently records the same exact 52 default-deselected nodes and
those group counts. Deselections and unavailable capabilities are not passes.

The real retained gate report is preserved as
[`r2a-routed-gate-report.json`](local/dev-verify/pilot1-bench/r2a-routed-gate-report.json):
12 ERC library-link findings; 35 DRC findings consisting of two track crossings,
six shorts, ten mask bridges, three dangling tracks, two dangling vias and
12 library-footprint issues; plus 12 unconnected items. The full report and old
populated board remain intact. These are not all missing-tool problems.

The proposed repair order is: platform process-control boundary; explicit legacy
oracle location; isolated native pcbnew boundary; reviewed simulator integration;
ERC library-link correctness; populated routing/emitter correctness; current
versus historical metric contract; separately authorized optional integrations.
The JSON specifies acceptance for each phase. No such repair was performed here.

## Preservation exception and review boundary

Repository branch remains `codex/windows-k6-reproducible`, HEAD
`a67b009549420e9c41e7f737a8f76ac760551f2e`. Index is empty. No staging, commit,
push, merge, publication, chat creation or delegation occurred.

The initial status, complete binary diff, empty index and 21,134-file hash snapshot
are retained. All accepted transaction/recovery, R1 and R2a files, user-modified
`.agents/agents.md`, immutable fixtures, retained sources and older evidence
directories match their initial bytes. The tracked missing U+E606 path and unrelated
encoded untracked path remain in their original states. `.gitignore` is the only
intentional modification to a pre-existing file.

The full suite's native tools also regenerated six ignored root `*-drc.rpt`
outputs. I had hashed these files but failed to back up their bytes. This was a
preservation mistake. Current generated bytes were retained before any recovery.
`bad_board-drc.rpt` and `sonde-xilinx-drc.rpt` were recovered only after complete-file
SHA-256 equality with the initial snapshot proved exact prior bytes, then restored
through expected-hash transactions. The bounded recovery search and all candidates
are disclosed; none is presented as newly acquired manufacturer evidence.

Four ignored root reports remain changed:

- `board-drc.rpt`
- `demo_01-drc.rpt`
- `rel-drc.rpt`
- `release_test-drc.rpt`

Their original hashes, changed hashes/lengths and current copies are retained in
`root-report-differences.json`, `root-report-recovery-search*.json` and
`root-report-recovery-candidates/`. No exact original copy was found. Their old
content cannot be claimed preserved or reconstructed. No report was emptied,
warning suppressed, gate changed or unrelated implementation repaired.

Intentional retained paths are `local/pilot1/`,
`local/dev-verify/pilot1-bench/`, and authorized outside-checkout scratch
`C:/Users/mm2ma/Projects/L2B/l2b-k6-temp/pilot1-a1e4e8269050448ab8668e8dd009f290`.
All existing ancestors were checked for reparse points before scratch creation.
Every shell launch used explicit C: PowerShell, login disabled and
`sandbox_permissions="require_escalated"`. No forbidden-volume access or approval
rejection occurred. No installation, policy/global-config change, hardware,
production access or persistent server was used. Bounded processes exited; final
matching-process and resource evidence records the last check. No cleanup removed
older uploads, archives, datasheets or evidence.

Suggested workflow update: before a required full suite, back up ignored root
native reports as well as hashing them; inspect both the knowledge producer and
`src/library/extract.py` before declaring a component-understanding baseline.

Stop for review. Bench behavior and an unsuccessful pilot are documented, but the
four-report preservation exception remains unresolved. Independent engineering
review, actual source-backed asset generation, native candidate validation and
all manufacturing/physical qualification remain outside the achieved result.
