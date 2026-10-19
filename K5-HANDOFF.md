# K5 handoff - 19 October 2026

Pilot completed; stop after this diagnostic. See K5-REAL-DOCUMENT-REPORT.md for
selection, denominators, exact ranges, commands, limitations and decision gate.
No commits, pushes, Git repair, subagents, installation, source PDF edits, K4 tuning,
limit increases, candidate storage, approval, promotion or legacy fact changes.

## Changed / created

- docs/K5-pilot.py: small public-API replay adapter; validates frozen manifest hash,
  source hashes/sizes, extractor version and extraction identity, budget preflight,
  page access classification, exact evidence and bounded output. Reuses existing
  K4 comparator; explicitly rejects positive labels requiring PDF semantic adjudication.
- tests/test_k5_pilot.py: seven synthetic guard/accounting tests, no book excerpts.
- .gitignore: local/k5/ isolation entry only.
- K5-REAL-DOCUMENT-REPORT.md and this handoff.
- local/k5/: disposable local pilot library, provenance, frozen annotation manifest,
  preview results, ten rendered selected pages, README. Not portable test fixtures.
- .l2b/: automatic repository transaction plans/backups for the above artifacts;
  contains local evidence payloads and should not be published as reusable fixtures.

All authored file mutations used src.core.transactions with precondition hashes
for modifications. The existing catalog/navigation services own managed originals
and SQLite writes; Poppler produced derived page PNGs. No extraction engine added.

## Retained artifacts and results

24 provisional annotations, 10 pages, two PDFs totaling 2,246,215 copied bytes.
Frozen annotation SHA-256:
eb70fbe48cec326a084f2d9b6cbe6a9e9af8e6258937171f74bb130ae927bd7f

local/k5/annotations.frozen.json is authoritative; sources.json is the earlier
acquisition snapshot, before final page selection. results.json contains bounded
raw K4 previews plus corrected accounting and exact actual inspected ranges.
Do not edit labels to accommodate producer results. Replays preserve explicit
extraction IDs; unavailable versions stop rather than changing label identities.

Observed: selected text available 10/10 pages, 24 exact locators; 16 prose-preserved,
5 structure-limited, 3 damaged-notation passages. All ten page images inspected.
K4: two completed zero-proposal scans, five partial zero-proposal scans, three
inaccessible pages (seven annotations), zero producer operational failures.
Zero supported annotated opportunities and zero proposals: precision and grammar
recall both undefined (0/0). These are not overall textbook recall results.
No candidate tables exist in the pilot DB. Producer/version/context rules unchanged.

Actual focused Windows check: 189 passed in 54.96s (182 existing + 7 adapter tests).
No full suite or Linux execution. No dependency installed; existing pytest reused
from TEMP/l2b-k1-test-deps, pypdf 6.10.0 from bundled Python 3.12.14. The runtime path
and replay/test commands are in the report. Git status was unavailable because this
checkout was not recognized as a Git repository; no repair was attempted.

## Retention, budget and cleanup

100 MiB total pilot budget. Initially reserved 90 MiB with 10 MiB headroom after
verifying 2.25 MB source bytes. local/k5 was 4,969,405 bytes after final results;
conservatively charging all existing .l2b data put retention below 10 MiB before
report transactions. Final measurement after report creation: local/k5 = 4,969,405 bytes;
local/k5 plus the entire preexisting .l2b tree = 10,253,796 bytes
(9.78 MiB), before this small handoff measurement update. Both are below 100 MiB. Intermediate PDF
worker data was temporary; no duplicated full-page text files were retained.
Memory peaks were not measured. Source PDFs remain only in books plus managed
original copies in this disposable library.

To clean up later, first resolve local/k5 to an absolute path and verify it is
inside this checkout, then remove that exact directory using native PowerShell
Remove-Item -LiteralPath with -Recurse. This removes the disposable library,
excerpts, results and rendered PNGs; it must never target books/. Keep the report,
runner/tests and frozen manifest if reproducibility is still needed. Deleting the
manifest destroys local annotation replay capability; archive privately if desired.

Transaction trail may retain excerpts after local/k5 deletion. Review .l2b/plans and
.l2b/transactions for K5 paths and remove only their matching plan/transaction and
backup entries through the transaction lifecycle after confirming ownership. Do
not delete the whole .l2b tree: it predates K5 and contains other milestones. No
cleanup was executed. The narrow .gitignore entry prevents accidental local-corpus
tracking if this tree is later restored as a Git checkout; no publication is authorized.

Next recommendation: bounded source structure/page access, then a separately
adjudicated model-assisted preview experiment, then notation fidelity/formalization.
This is a recommendation, not evidence those unimplemented changes work.
