# Freerouting Windows timeout cleanup baseline repair

20 October 2026. The bounded lifecycle repair is implemented and stopped for review.
Focused checks pass, including production cleanup of disposable Windows children
and descendants. Native Linux execution and real Java/Freerouting execution remain
UNDETERMINED.

**The raw full-suite comparison is FAIL.** I narrowed the outer launcher's PATH
too far and omitted the existing Node executable. The single full run therefore
contains one environment-induced failure in an otherwise previously passing test.
That exact node passes when the established C:-only PATH is retained. The original
full output and comparison have not been replaced or relabeled. No second full
suite was run, preserving the user's one-full-run limit. A complete full-suite
confirmation under the corrected environment remains UNDETERMINED.

## Repository, scope, and preservation

- Repository: `C:/Users/mm2ma/Projects/L2B/Logic2Board-v2`.
- Branch: `codex/windows-k6-reproducible`.
- HEAD: `a67b009549420e9c41e7f737a8f76ac760551f2e`.
- Staged diff remains empty. Index entries remain identical to the initial snapshot.
- New evidence: `local/dev-verify/freerouting-timeout-20261020/`.
- Fresh TEMP/TMP: `C:/Users/mm2ma/Projects/L2B/l2b-k6-temp/freerouting-timeout-20261020`.
- Windows host: version tuple `10.0.26300`; existing Python 3.12.14, 64-bit AMD64.
- No staging, commits, branch changes, delegation, installs, publication, hardware
  access, global configuration changes, or persistent services occurred.
- All filesystem work used explicit C: paths. Neither forbidden dual-boot volume
  was accessed. The explicit Windows PowerShell launcher used login disabled.

Before editing or running tests, the phase retained the complete working-tree
binary diff, status, branch, HEAD, staged diff, and index entries. It inventoried
26,289 existing files and backed up all 81 existing `.rpt` copies as complete bytes.
These include root reports and report copies inside earlier verification evidence.
Existing source, configuration, documentation, fixtures, and other non-local inputs
also have retained pre-phase copies. Ancestors of the repository, evidence, and
scratch paths were checked for symlinks/reparse points before creating fresh paths.

The pre-full, post-full, and final preservation audits compare current bytes and
hashes against that snapshot. Current report bytes, frozen sources/references,
annotations, fixtures, accepted policy/isolation work, and all earlier evidence
remain unchanged. No automatic restoration was performed. Runtime/dependency caches
are excluded from the protected inventory, as in the prior phase.

**Historical preservation remains FAIL.** The original bytes of `board-drc.rpt`,
`demo_01-drc.rpt`, `rel-drc.rpt`, and `release_test-drc.rpt` were lost in PILOT1.
This phase preserves their current replacement bytes and retained historical
evidence. It neither recovers those originals nor makes a recovery claim.

## Exact changed files

| File | Change |
| --- | --- |
| `src/routing/freerouting.py` | Add a Freerouting-specific Windows Job Object owner and bounded platform-specific termination. Start Windows children suspended, assign the job, resume the owned root, stop the tree on timeout, reap the root, drain/close pipes, remove partial staging, and retain the original timeout cause. Preserve POSIX session/group ownership and force remaining group members after graceful termination. Use monotonic duration accounting. |
| `tests/test_freerouting.py` | Repair the original timeout test without fake Windows POSIX functions or real signals to synthetic PIDs. Isolate the existing success mock's new OS boundary. Add 21 regression cases covering both platform branches, cleanup errors, publication preservation, caller behavior, and three real disposable Windows trees. |
| `FREEROUTING-TIMEOUT-HANDOFF.md` | This review handoff. |

`phase-only.diff` records the two implementation/test changes against the retained
pre-phase bytes. `implementation-hashes.json` pins the source and tests used by the
final focused checks and the full run. Those bytes were unchanged afterward.
`baseline-hashes.json` pins the corrective handoff, XML, comparison, and deselections.

No parser, sourcing, routing-algorithm, release-policy, gate, fixture, or dependency
change was made. No general subprocess framework was introduced.

## Lifecycle behavior and limits

Windows uses `CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP`. A fresh, noninheritable
Job Object enables kill-on-close and leaves breakaway disabled. The suspended root
joins the job before execution resumes, preventing children from spawning before
ownership is established. Only the owned root's thread is opened/resumed. Job
accounting tracks descendants even after the root exits. A console break requests
graceful exit where a console supports it; otherwise cleanup forces the owned job.
Termination is checked through the job's active-process count. Assignment failure
kills and reaps the still-suspended root rather than leaving it behind.

POSIX retains `start_new_session=True`. The new session leader's PID is already its
process-group ID, so no `getpgid` lookup is needed. Cleanup sends SIGTERM to that
owned group, allows a bounded drain, then sends SIGKILL to any remaining group
members even when the root has already exited. The contract covers descendants
that retain the inherited group; deliberately detached descendants are outside it.
Native POSIX execution was not available in this Windows session. Unit regressions
exercise actual POSIX cleanup control flow while replacing the signal boundary.

Each graceful, forced-exit, root-wait, pipe-drain, or closing wait is bounded by the
named two-second cleanup interval. The host tests also enforce a 15-second elapsed
bound. Timeout cleanup removes only the unique staged SES. A pre-existing target
SES remains byte-identical. `TimeoutError` retains the original `TimeoutExpired`
as its cause. Cleanup failures appear in the timeout message or, for job-close
failure during an existing exception, an exception note. A job-close failure after
ordinary execution raises `FreeroutingExecutionError` and prevents publication.
Success and nonzero exit still return the established result model and use the
same atomic promotion rule. Invalid text output still returns an execution failure
while forcing cleanup and removing partial output.

Relevant implementation locations are `freerouting.py:154` for Windows ownership,
`:298` for tree cleanup, and `:349` for orchestration. Relevant test locations are
`test_freerouting.py:130` for the original timeout node, `:343` for disposable trees,
`:525` for caller preservation, and `:555` for output-decoding failure cleanup.

The Windows API contracts follow Microsoft's [Job Objects documentation](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects),
[extended limit structure](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_extended_limit_information),
[thread snapshot structure](https://learn.microsoft.com/en-us/windows/win32/api/tlhelp32/ns-tlhelp32-threadentry32),
and [ResumeThread contract](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-resumethread).
The implementation uses only the standard library and existing dependencies.

## Reproduction and focused verification

Every command executed through `run_check.py` has an exact argument array, C:
working directory, process-local setup, input hashes, timeout, UTC timestamps,
elapsed time, raw log, and child exit code in its `*.command.json`/`*.log` pair.
Pytest XML is retained separately. The wrapper's exit is distinct from the recorded
child exit code. Expected reproductions and full-suite failures are not passes.

The environment uses the existing venv, offline flags, refusal proxies, fresh
TEMP/TMP and cache paths, explicit KiCad/Java paths, and process-local Git config
suppression. No network opt-in was enabled. Later records also retain the exact
C:-only PATH. `verification-commands.json` indexes the command records; later audit
records remain beside it.

| Check | Evidence / principal command | Result |
| --- | --- | --- |
| Original Windows failure | `reproduce-original`: `python -m pytest tests/test_freerouting.py::test_run_freerouting_mocked_timeout -q` | Expected FAIL: one failure, `os.getpgid` missing during mock construction. |
| Production pre-fix behavior | `reproduce-host`: `python -m pytest tests/test_freerouting.py::test_timeout_disposable_child_and_descendant -q` | Expected FAIL: all three real-tree cases hit missing `os.getpgid` in production cleanup. Independent harness cleanup reaped the children. |
| First repaired scope | `targeted-first` | FAIL: 20 passed, one skip, one success-mock failure. The mock had not isolated Windows job assignment, which failed opening its synthetic PID with WinError 87. No real termination signal was sent to that synthetic PID. The mock boundary was corrected. |
| Refined Freerouting scope | `targeted-refined` | PASS: 25 passed, one inherited real-JAR skip. |
| Final focused scope | `focused-final` | PASS: 81 passed, one inherited real-JAR skip; 13.02 seconds in pytest. Includes all 21 new cases, 32 PILOT1 isolation cases, 16 R1 refusal cases, and four existing safe Specctra checks. |
| Scoped Ruff | `ruff-reviewed`: `ruff check src/routing/freerouting.py tests/test_freerouting.py` | PASS. |
| Tracked whitespace | `diff-reviewed`: `git diff --check` | PASS. |
| Pre-full byte/state audit | `prefull-final-audit` | PASS. Only the two intended existing files differed. |

The exact final focused selection was:

```text
python -m pytest tests/test_freerouting.py tests/test_pilot_isolation.py tests/test_release_refusal.py tests/test_specctra.py::test_export_dsn_missing_source_raises tests/test_specctra.py::test_import_ses_missing_inputs_raise tests/test_specctra.py::test_refill_zones_preserves_board_validity tests/test_specctra.py::test_fixture_hashes_remain_unchanged -q --basetemp=local/dev-verify/freerouting-timeout-20261020/focused-final-run/tmp --junitxml=local/dev-verify/freerouting-timeout-20261020/focused-final.xml
```

The 21 additions cover graceful/forced cleanup on both branches; termination,
accounting, pipe-drain, and close failures; an already-exited POSIX group; Windows
assignment failure; successful/nonzero publication; caller preservation on both
branches; invalid output decoding on both branches; and three host process trees.
They do not change the process-wide operating-system identity or install fake
`os.getpgid`/`os.killpg` attributes on Windows. Signal/job boundaries are replaced
before synthetic-PID tests execute production orchestration.

The host cases use Python children and descendants, not Java or Freerouting. Each
case checks root exit, closed pipes, removed partial output, preserved destination,
and termination of independently held Windows process handles. Its separate
cleanup path uses those handles rather than production job helpers. Disposable
processes also have a finite lifetime. Full-run case durations were:

| Case | Result | Seconds |
| --- | --- | ---: |
| Graceful tree | PASS | 2.228 |
| Tree resisting graceful termination | PASS | 4.218 |
| Parent exits while resistant descendant retains pipes | PASS | 4.199 |

## Single full offline suite and exact comparison

Only one full suite ran. Its exact command record is `full.command.json`:

```text
C:\Users\mm2ma\Projects\L2B\Logic2Board-v2\.venv\Scripts\python.exe -m pytest -p local.dev-verify.freerouting-timeout-20261020.collection_observer --basetemp=local/dev-verify/freerouting-timeout-20261020/full-run/tmp --junitxml=local/dev-verify/freerouting-timeout-20261020/full.xml
```

Normal pytest configuration and conftest remained active. The observer records
executed phases and default deselections without changing selection or outcomes.
Raw results are in `full.log`, `full.xml`, `full-executed-phases.json`, and
`full-deselected-executed.json`.

```text
= 10 failed, 994 passed, 5 skipped, 52 deselected, 3 errors in 190.18s (0:03:10) =
```

The bounded command took 191.25 seconds and exited 1. The corrective baseline was
973 passed, 10 failed, three errors, five skipped, and 52 deselected.
`full-comparison.json` retains every added node, both changed nodes, all current
nonpasses with verbatim diagnostics, all skip reasons, and both exact deselection
inventories. Its honest raw verdict is **FAIL**:

- The intended original timeout node changed from failure to pass.
- All 21 added regression cases passed, including all three real Windows trees.
- 989 prior selected nodes retained their exact outcomes.
- No prior selected node was removed. All 52 deselected nodes and effective
  markers match exactly. All five skip reasons remain identical.
- One skip's diagnostic source-line location moved because the test file changed;
  its raw before/after diagnostics are retained separately from the unchanged reason.
- One previously passing node changed to failure:
  `tests/test_evidence.py::test_cross_check_manifest_id_matches_legacy_nodejs`.
  Its subprocess could not locate `node` because the outer phase launch command
  replaced PATH with four C: entries. The established runner already filters
  inherited PATH to C:, so that narrowing was unnecessary.

`environment-diagnostic.json` retains the actual full-run PATH, the restored C:
entries, and the existing Node location `C:/msys64/ucrt64/bin/node.EXE`.
`node-environment-recheck.command.json` runs only that affected node with the
established C:-only environment: **PASS, one passed**, 0.41 seconds in pytest.
No source, test, dependency, or global setting changed for the recheck.

`outcome-reconciliation.json` is **PASS for explaining every delta**, not a new
full-suite verdict. It links the raw environment failure to its isolated passing
recheck. The raw full counts and comparison remain unchanged. A full run under
the complete established environment was not executed, so that confirmation is
UNDETERMINED. No synthetic replacement XML or adjusted full-run pass count exists.

The nine inherited failures remain in simulator/bring-up/SPICE assertions (three),
native routing boundaries (three), the historical Linux evidence-oracle path
(one), historical documentation metrics (one), and the clean-demo ERC gate (one).
The three inherited setup errors remain:

- `tests/test_phase27j_s5_mutation.py::test_mutation_suite_control_and_attribution`
- `tests/test_phases_22_to_25_ground_truth.py::test_d1_kicad_cli_pcb_drc_demo_specs`
- `tests/test_phases_22_to_25_ground_truth.py::test_d2_mutation_testing_harness`

The five inherited skips remain the real Freerouting-JAR test, real routing round
trip, simulator perturbation test, symlink-permission test, and ordinary PowerShell
activation-policy test. Unavailable integrations and deselected tests are not passes.
No unrelated repair was attempted.

## Final review state and remaining gaps

`postfull-preservation.json` and `final-preservation.json` record protected bytes,
complete report-byte comparisons, branch, HEAD, and index-entry preservation.
`final-processes.json` records **PASS**, with no remaining phase process. Its
read-only process query excludes only the auditor/query process and the auditor's
documented ancestor chain. It sends no signals. No phase-owned process survives.

R1 fabrication release refusal remains unconditional; all 16 refusal cases pass.
The retained real datasheet pilot remains **FAIL, 0/6 correct terminal mappings**.
That pilot was not rerun or improved in this phase. Its frozen data and prior
evidence remain byte-identical. No fabrication, real-routing, or physical-validation
qualification follows from this repair.

Review verdicts:

- Windows timeout cleanup and its targeted regressions: **PASS**.
- Current protected bytes, report contents, branch/HEAD/index, and process cleanup:
  **PASS**.
- Raw full-suite exact baseline comparison: **FAIL**, with the Node PATH delta
  isolated and explained by a passing targeted recheck.
- Full suite under the complete established environment: **UNDETERMINED**.
- Native Linux execution and real Java/Freerouting routing: **UNDETERMINED**.
- Historical four-report preservation: **FAIL**, unchanged and unresolved.

Stop for review. No next repair, parser phase, commit, or publication has started.
