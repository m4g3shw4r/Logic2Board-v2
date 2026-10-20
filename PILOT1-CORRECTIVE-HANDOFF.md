# PILOT1 corrective phase: native staging and corpus path confinement

20 October 2026. The two authorized isolation corrections are ready for review.
Isolation checks pass. The full offline suite remains red with the exact inherited
PILOT1 failures, setup errors, skips, and deselections. No datasheet extraction
improvement was made. Stop here for review.

R1 fabrication release refusal remains unconditional. The qualification target
remains “software-qualified hardware design flow, without physical validation.”
This phase establishes neither fabrication qualification nor physical validation.

## Scope and preserved baseline

- Repository: `C:/Users/mm2ma/Projects/L2B/Logic2Board-v2`.
- Branch: `codex/windows-k6-reproducible`.
- HEAD: `a67b009549420e9c41e7f737a8f76ac760551f2e`.
- The index was empty and remains unchanged. No staging, commits, branch changes,
  publishing, chat creation, delegation, installs, hardware access, global
  configuration changes, or persistent services occurred.
- Existing user changes, accepted R1/R2a/PILOT1 work, fixtures, annotations, frozen
  sources/references, and earlier evidence were retained. No earlier handoff or
  verification result was rewritten.

All new verification material is in
[`local/dev-verify/pilot1-isolation-20261020/`](local/dev-verify/pilot1-isolation-20261020/).
The initial branch, HEAD, complete working-tree status/binary diff, index diff and
index entries, intended scope, and SHA-256 inventory of 23,195 existing files are
retained there. Disposable TEMP/TMP data is in the new sibling directory
`C:/Users/mm2ma/Projects/L2B/l2b-k6-temp/pilot1-isolation-20261020`.
All existing ancestors of these fresh directories were checked for links and
Windows reparse points before creation. No old scratch directory was reused.

Before executing tests, all 20 existing `.rpt` files were backed up byte-for-byte:
ten root reports and their ten existing `local/dev-verify/generated-reports/`
copies. [`report-backups.json`](local/dev-verify/pilot1-isolation-20261020/report-backups.json)
records their paths, sizes, and hashes; copies are under the new `before/` tree.
Accepted source/configuration/document files also have retained pre-phase copies.
Final report comparisons use complete bytes against these backups, in addition
to the hash inventory. No automatic restoration was performed.

**Historical preservation remains FAIL.** PILOT1 lost the original bytes of
`board-drc.rpt`, `demo_01-drc.rpt`, `rel-drc.rpt`, and `release_test-drc.rpt`.
Their original hashes and retained replacement evidence remain unchanged in
`local/dev-verify/pilot1-bench/`. This phase preserves the current replacement
bytes; its new backups and preventive fix do not recover those originals.
No speculative recovery search was performed.

## Exact changed files and rationale

| File | Corrective change |
| --- | --- |
| `src/emit/release.py` | Resolve the owned native staging directory to an absolute path; supply DRC with an explicit staged report path; set `cwd` to staging for DRC and all three native export subprocesses. |
| `src/library/pilot_evaluation.py` | Reject unsupported relative-name syntax before filesystem calls, then reuse the existing transaction path policy for ancestor-first `lstat` checks and confinement. Apply the boundary to fixed manifest/task/database/render inputs and corpus size-accounting paths as well. Preserve the existing traversal error's “escapes” wording. |
| `tests/test_pilot_isolation.py` | Add 32 behavioral regressions for renderer spill, pre-access syntax rejection, symlink/reparse ancestors, valid nested/missing paths, public replay refusal, and fixed input links. |
| `PILOT1-CORRECTIVE-HANDOFF.md` | This new corrective handoff. |

[`corrective-only.diff`](local/dev-verify/pilot1-isolation-20261020/corrective-only.diff)
compares against the accepted working tree at phase start, rather than conflating
earlier uncommitted changes with this correction.
[`implementation-hashes.json`](local/dev-verify/pilot1-isolation-20261020/implementation-hashes.json)
pins the implementation and regression bytes used for verification.

The renderer retains its 60-second subprocess timeouts, `check` settings, capture
behavior, cross-checks, and fallback behavior. Native commands receive absolute
staged input/output paths and use staging as their working directory. Relative
native sidecars therefore stay there too. The existing renderer may subsequently
copy staged files into its explicitly requested inspection output directory;
that intentional archival behavior is unchanged. The public release API remains
closed, and the private renderer remains unqualified.

`_inside` rejects empty/non-string names, absolute/rooted names, drive-qualified
and drive-relative names, UNC/device forms, parent traversal using either slash,
NUL, and alternate-stream forms before accessing the filesystem. The existing
`validate_path_syntax` and `path_policy` helpers then inspect ancestors from the
filesystem root using `lstat`, reject symlinks and Windows reparse points, and
resolve only after those checks. No shared transaction implementation changed.
Ordinary nested paths, spaces, Unicode names, and missing leaves remain valid.

These are validation/use checks for a cooperative filesystem, not a handle-based
sandbox. They do not protect against hostile concurrent directory replacement.
They also do not establish arbitrary native-program or operating-system isolation.
The corpus root is an explicitly provisioned caller input, not a hard-coded drive
allowlist. Foreign-drive regression inputs were strings in memory behind spies;
neither forbidden volume was accessed.

## Before and after evidence

The controlled CLI substitute models KiCad's default DRC report in the caller's
working directory when no report output is supplied. It also writes relative
Gerber/drill/position sidecars. The test calls the renderer, places binary sentinel
files in a separate disposable caller directory, and checks their complete bytes,
the unchanged source PCB, all four native calls, every modeled write's staging
containment, and temporary-directory cleanup. It does not merely check for a flag.

- Initial inherited implementation: **22 failed, 10 passed**, exit 1, retained in
  `reproduce.log/xml`. Both renderer cases overwrite disposable caller sentinels.
- First repaired attempt: **30 passed, 2 failed**, exit 1, `repaired.log/xml`.
  The two leaf-link metadata models needed an existing intermediate directory;
  otherwise the policy correctly stopped at that missing parent. Test setup was
  corrected by creating it.
- Corrected tests against the retained pre-fix implementations loaded in memory:
  **22 failed, 10 passed**, exit 1, `reproduce-corrected.log/xml`. `pre_fix.py`
  loads the original backed-up source bytes without reverting checkout files.
- The same corrected tests against the repair: **32 passed**, exit 0,
  `repaired-corrected.log/xml`.

Path spies fail if unsafe syntax reaches `resolve`, `lstat`, `stat`, `exists`,
`open`, or link queries. Ancestor models fail if validation resolves through a
modeled link or inspects descendants before rejecting it. Both symlink metadata
and Windows reparse-point metadata cover the corpus root's parent, the root,
a nested directory, and the leaf. No new skip or exclusion was added.

## Commands and results

Every recorded check has an exact argument array, C: working directory,
process-local environment, timeout, timestamps, input hashes, child exit code,
and raw log in its `*.command.json`/`*.log` pair. Test XML is separate.
[`verification-commands.json`](local/dev-verify/pilot1-isolation-20261020/verification-commands.json)
collects the test/check/replay command records through the comparison step.
Later audit records remain beside it. The wrapper's own completion is distinct
from the recorded child exit code; expected reproduction/product failures were
not converted into test passes.

| Check | Command record and principal arguments | Result |
| --- | --- | --- |
| Corrected pre-fix reproduction | `reproduce-corrected.command.json`: `-m pytest -p local.dev-verify.pilot1-isolation-20261020.pre_fix tests/test_pilot_isolation.py -q` | Expected FAIL: 22 failed, 10 passed. |
| Repaired isolation | `repaired-corrected.command.json`: `-m pytest tests/test_pilot_isolation.py -q` | PASS: 32 passed. |
| Initial focused check | `focused.command.json`: isolation, evaluator, renderer, refusal, and transaction files | FAIL: 208 passed, one existing skip, one error-message compatibility failure. The diagnostic wording was corrected without changing the existing test. |
| Final focused check | `focused-final.command.json`: `-m pytest tests/test_pilot_isolation.py tests/test_datasheet_pilot.py tests/test_release.py tests/test_release_refusal.py tests/test_transactions.py -q` | PASS: 209 passed, one inherited symlink-permission skip. Includes all 72 existing evaluator cases, 16 R1 refusal cases, and 87 transaction passes. |
| Installed native confirmation | `native-confirmation.command.json`: existing core Python runs `native_confirmation.py` | PASS for output confinement; four real native commands completed. The synthetic board's DRC itself has two findings and is FAIL as a design check. |
| Frozen real pilot | `pilot-replay.command.json`: unchanged `docs/PILOT1-replay.py`, original corpus, `freeze.v2.json`, reference SHA `f2b8ebbc921031d7cadaff91f331d22780ad60e6ce4b46a20edf1ca03771f6d4`, fresh `real-pilot/` output | Product FAIL, exit 1. Zero operational replay errors; 0/6 correct terminal mappings, no valid asset. |
| Scoped Ruff | `ruff-final.command.json`: `ruff check src/emit/release.py src/library/pilot_evaluation.py tests/test_pilot_isolation.py` | PASS, exit 0. |
| Tracked whitespace | `diff-check.command.json`: `git diff --check` | PASS, exit 0. |
| One standard full offline suite | `full.command.json`: `-m pytest -p local.dev-verify.pilot1-isolation-20261020.collection_observer --basetemp=local/dev-verify/pilot1-isolation-20261020/full-run/tmp --junitxml=local/dev-verify/pilot1-isolation-20261020/full.xml` | FAIL overall: 973 passed, 10 failed, three setup errors, five skipped, 52 deselected. Pytest 215.32 seconds; bounded command 217.375 seconds; exit 1. |
| Exact baseline comparison | `compare.command.json`: `compare_outcomes.py` | PASS: all 959 prior selected outcomes unchanged, no removed node, exactly 32 added passing isolation nodes, identical skip reasons and 52 exact deselections. |
| Replay comparison | `review-artifacts.command.json`: `review_artifacts.py` | PASS: combined evaluation equals the retained PILOT1 combined result. This equality preserves a product failure. |

Only one full-suite run occurred, after isolation passed and report byte backups
and the pre-full preservation audit existed. Normal pytest configuration and
conftest remained active. The passive observer records outcomes and deselections;
it changes no selection, marker, assertion, or gate. No network opt-in was used.

Raw full summary:

```text
= 10 failed, 973 passed, 5 skipped, 52 deselected, 3 errors in 215.32s (0:03:35) =
```

## Exact full-suite accounting

[`full-comparison.json`](local/dev-verify/pilot1-isolation-20261020/full-comparison.json)
contains every added node, all current nonpassing nodes and verbatim diagnostics,
their original inventory entries, all 52 exact deselected nodes and effective
markers, and both selected-outcome counts. `full.xml`, `full.log`, and
`full-executed-phases.json` retain raw failures and setup/teardown phases.
No inherited failure is counted as a pass. No prior node was removed or changed.

The ten unchanged failures remain in simulator loading/bring-up/SPICE assertions
(three), native `pcbnew` routing boundaries (three), the Windows `getpgid` mock
(one), the historical Linux evidence-oracle path (one), historical documentation
metrics (one), and the clean-demo real ERC gate (one). The three unchanged setup
errors share the already-failing populated routed-baseline ERC/DRC fixture:

- `tests/test_phase27j_s5_mutation.py::test_mutation_suite_control_and_attribution`
- `tests/test_phases_22_to_25_ground_truth.py::test_d1_kicad_cli_pcb_drc_demo_specs`
- `tests/test_phases_22_to_25_ground_truth.py::test_d2_mutation_testing_harness`

The five unchanged skips are the existing Freerouting-JAR test, full routing
round trip, simulator perturbation test, symlink-permission test, and ordinary
PowerShell activation-policy test. Their exact nodes and unchanged reasons are
retained in the comparison. Deselected network/retrieval integrations remain
unexecuted and are not passes. Unrelated baseline repairs were not attempted.

## Native confirmation and preservation

The installed executable is
`C:/Users/mm2ma/AppData/Local/Programs/KiCad/10.0/bin/kicad-cli.exe`, version
**10.0.5**. [`native-confirmation.json`](local/dev-verify/pilot1-isolation-20261020/native-confirmation.json)
records the exact four native command arrays, working directories, timeout/check
settings, return codes, stdout/stderr, and staged-file hashes. The disposable
source was a copy of the existing synthetic `pair.kicad_pcb` fixture. The actual
repaired renderer ran, with observation wrappers delegating to the installed CLI.

DRC wrote `pair-drc.rpt` to staging; Gerbers, drill, position output and the native
`pair.kicad_prl` sidecar also stayed there. A retained copy of the stage is in
`native/retained-stage/`. The actual temporary stage was removed. The caller's
binary report sentinel and disposable input copy remained byte-identical.
DRC reported a dangling via and missing `Generic` footprint library, zero
unconnected pads. Those findings remain visible; native command completion and
cross-check selection do not qualify this synthetic board or a TPS54302 asset.

`prefull-preservation.json` and `postfull-preservation.json` record PASS for
protected-byte comparison, report contents/inventory, branch, HEAD, and index.
The final audit is retained as `final-preservation.json` with the completed
handoff present. Only the two intended source files differ from existing inputs;
the regression file and this handoff are the intentional new review files.
All existing reports, frozen corpus files, references, scoring data, accepted
sources outside the surgical corrections, and earlier evidence remain unchanged.
Excluded runtime/dependency caches (`.git`, venvs, `node_modules`, Python/pytest/
Ruff caches) are not presented as protected corpus/source evidence.

Writes and verification used the established explicit C: Windows PowerShell
launcher with login disabled and the existing venv, process-local C:-only PATH,
offline flags, and fresh TEMP/TMP. An initial read-only Git probe encountered an
inherited global-config permission error; process-local `GIT_CONFIG_GLOBAL=NUL`
and `GIT_CONFIG_NOSYSTEM=1` resolved it without modifying configuration files.
No launcher that enumerates forbidden volumes was used. Final matching-process
evidence is retained separately; no phase-owned process survives.

## Remaining limits and next bounded recommendation

The real combined replay result is unchanged: **FAIL, 0/6 correct terminal
mappings**, no valid real-part candidate, and **UNDETERMINED native candidate
asset validation**. Dimensions, exact applicability, source-backed electrical
functions, graph answers, and engineering qualification remain unresolved.
The installed native probe validates containment on a synthetic board only.
Linux execution remains UNDETERMINED; confirming it requires running these
unchanged regressions in the existing Linux environment. No new dependency,
parser tuning, reference-answer adjustment, or qualification bypass was added.

For a separate parser phase, limit work to deterministic pin-table boundary and
row extraction with exact page/span citations. Distinguish table rows from
section headings, preserve literal pin identifiers/names, and abstain on ambiguous
diagram/package applicability. Keep the frozen reference out of producer inputs.
Acceptance should require the unchanged pilot's six mappings with valid source
bindings plus negative controls for headings, missing rows, duplicate identifiers,
and ambiguous applicability. Leave dimensions, graphs, asset generation, and
release authority outside that next phase.

The historical four-report preservation failure remains disclosed and unresolved.
No recovery claim follows from this phase. Stop for review; no next parser work
has started.
