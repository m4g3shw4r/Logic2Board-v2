# Windows environment verification — 19 October 2026

## Previous environment publication snapshot (a67b009)

Environment-only work on `codex/windows-k6-reproducible`, following published commit
`bc508b20773cba868ed7def89455cb840b980887`. No K7, feature implementation, hardware,
KiCad installation, models, global configuration, forbidden-volume access, history
rewrite, or merge. The user's `.agents/agents.md` changes and filename discrepancy
are preserved outside the intended commit.

The canonical ordinary PowerShell route is in [docs/windows-development.md](docs/windows-development.md).
The user ran its manual session variables and native executables successfully,
without changing script-execution policy. Synchronization and activation are now
separate: setup bootstraps uv only when necessary; activation never installs it.
A fresh independently provisioned Python/wheel environment was not established.
The current venv still depends on its existing Codex-distributed base files,
although the Codex application need not run and commands use repo-local paths.

## Capability verdicts and evidence

| Capability | Verdict | Actual evidence |
| --- | --- | --- |
| Existing isolated core venv | PASS | CPython 3.12.14 x64; system-site-packages false |
| Ordinary PowerShell manual route | PASS | User transcript: sync, lock, package health, CLI help and application/native checks |
| Locked sync consistency | PASS | `uv lock --check --offline --python .venv/Scripts/python.exe`, exit 0 |
| No-op repeat synchronization | PASS | `uv sync --check --locked --extra dev --inexact --offline --python .venv/Scripts/python.exe`, exit 0; would make no changes |
| Package health | PASS | `.venv/Scripts/python.exe -m pip check`, exit 0; no broken requirements |
| K1-K6 application compatibility | PASS | User command from guide: 209 passed in 30.32s |
| Native CLI/configuration | PASS | User command from guide: 6 passed in 2.77s |
| KiCad Python operations | PASS | Load/export/fill/save/reload; source SHA-256 unchanged |
| Proxy fix and infrastructure | PASS | 19 infrastructure tests passed; explicit nonzero proxy port matches socket-boundary assertion |
| Simulation failure unit isolation | PASS | Mocked native availability lets its intended mocked failure execute; assertions unchanged |
| Scripted fresh-shell activation | UNDETERMINED | One explicit skip for effective Restricted policy; user declined policy override |
| Relevant lint | FAIL, inherited diagnostic | Only E712 on unchanged `test_cli_propose_constrain` assertion remains; all new-code diagnostics resolved |
| Current full suite | UNDETERMINED | No full rerun for this narrow fix, as agreed |
| Optional retrieval/models | UNDETERMINED | Not installed or loaded; explicitly excluded by default |
| Full autorouting and native SPICE | UNDETERMINED | Freerouting JAR absent; supported ngspice integration unavailable |
| Independent clean-wheel install / Linux | UNDETERMINED | Neither was validated |

Agent's final targeted command (normal pytest/config/conftest):

```powershell
. .\scripts\activate-windows.ps1 -KiCadRoot 'C:\Users\mm2ma\AppData\Local\Programs\KiCad\10.0' -Java 'C:\Program Files\Java\jdk-21\bin\java.exe'
.\.venv\Scripts\python.exe -m pytest tests/test_pytest_infrastructure.py tests/test_windows_environment.py tests/test_propose_simulate.py::test_diverging_simulation_sets_unverified -q --basetemp=local/dev-verify/environment-refresh/publish-check-tmp --junitxml=local/dev-verify/environment-refresh/publish-check.xml
```

Exit 0: **20 passed, 1 skipped in 16.98s**. This ran through the already approved C:
execution route, whose shell policy permits local scripts. It does not prove that
Windows PowerShell 5.1 can execute wrappers under its retained Restricted policy.
The activation check confines the child PowerShell module path to its own built-in
C: modules, avoiding incompatible inherited PowerShell 7 modules. No policy is set.

The failed child-proxy test was caused by HTTPX normalizing configured port 0 to 80.
Configuration and both assertions now use explicit port 9. Its socket call is mocked
at the external boundary; no actual connection is needed. No assertion was weakened.
The existing convergence-failure unit test now mocks the unrelated native availability
check so it reaches its intended failure branch without a real ngspice DLL.

## Dependencies, tooling and measured footprint

- Core Python 3.12.14; pip 25.0.1; uv 0.13.1; pytest 9.1.1; Ruff 0.17.1.
- Native CLI 10.0.5 at `C:/Users/mm2ma/AppData/Local/Programs/KiCad/10.0/bin/kicad-cli.exe`.
- Native Python 3.11.5 AMD64 at that installation's `bin/python.exe`; pcbnew 10.0.5-rc1.
- Java 21.0.8 at `C:/Program Files/Java/jdk-21/bin/java.exe`.
- The CPython 3.11 pcbnew extension is not injected into the CPython 3.12 core.
- NumPy 2.5.4 and jsonschema 4.26.0 now have direct declarations reflecting existing imports.
  No package name/version in the lock changed; the lock update changes project dependency metadata.
- Torch/transformers/sentence-transformers and model weights remain absent. CPU-only torch
  index retained for optional work; no GPU/OCR/vision service provisioned.
- Editor/type-checker targets align with Python 3.12. Existing diagnostic suppressions
  were not expanded. VS Code uses the repo-local venv rather than an absolute Linux path.
- Logical file bytes measured on C:, excluding reparse points: `.venv` 399,365,766 bytes
  (380.86 MiB), uv cache 361,706,584 bytes (344.95 MiB), pip cache 0 bytes. Allocated
  disk blocks and RAM were not measured. No destructive cleanup was performed.

## Honest selection and remaining work

Default pytest now excludes genuinely live-network and optional retrieval/data tests.
Network selection additionally requires `--allow-network`. Native and simulation
markers are additive labels; their substantive assertions and gates remain intact.
All existing test assertions were compared by function against HEAD and preserved.
Tests using retained knowledge data are explicitly optional; no retained DB was opened
or replayed during this refresh. Frozen annotations/results and K4 producer/corpus
fingerprints remain unchanged. The test network guard blocks external sockets/DNS
in pytest and confines child HTTP clients through proxy settings; it is not an OS
sandbox for arbitrary non-HTTP children.

The last broad Windows result is historical: **706 passed, 57 failed, 6 setup errors,
8 skipped, 5 deselected** (332.89s), before the new labels. Do not treat deselected
integrations as passing or subtract them to invent current full-suite counts.
Remaining baseline failures have these causes and concrete next actions:

| Category | Evidence / affected behavior | Next action |
| --- | --- | --- |
| Environment prerequisites | Default PySpice DLL lookup unavailable; no Freerouting JAR; Java was installed but previously not on test PATH | Use explicit Java path; obtain separate approval before supported native provisioning, with version/source/license/size/check plan |
| Platform implementation defects | Windows absolute paths rejected by transactions and conversion APIs; Specctra core proxy has no compatible pcbnew | Separate Windows path-confinement implementation milestone, preserving escape rejection and atomicity; design a supported native subprocess adapter separately |
| Test isolation/platform assumptions | Linux-only `os.getpgid` mocks/dead-PID assumptions, legacy Node path, doc metrics tied to historical reports; remaining E712 lint warning | Repair tests at external boundaries or provide explicit oracle prerequisites; preserve substantive assertions and frozen historical reports |
| Engineering/native verification | ERC/DRC baseline failures, unrouted connections/library-table findings, mutation baselines, release/review/export failures | Reproduce on disposable generated designs and repair the responsible implementation in separately authorized work; never loosen gates |
| Optional unprovisioned features | Transformer/model ingestion/search and retained-data integration | Explicit retrieval selection only after separate CPU dependencies/model/data provisioning; no fake embeddings or baseline edits |

The smallest next implementation milestone is Windows transaction-path handling:
support valid contained native Windows paths while preserving traversal, symlink,
concurrent mutation, stale-hash and rollback protections. It is not K7 and was not
implemented here. Current full-suite status still needs one deliberate future run.

## Git review and local evidence

All changes are environment scripts/configuration, accurate test selection/isolation,
and these existing docs. No production algorithm, transaction policy, synthesis,
routing, release policy, electrical gate or export behavior is modified.
The user's `.agents/agents.md` edit and the pre-existing zero-byte filename encoding
discrepancy are excluded. Local evidence, caches, environment, books, databases,
managed originals and recovery/transaction payloads remain uncommitted.

Logs and JUnit XML: `local/dev-verify/environment-refresh/publish-check.log/xml`;
earlier failed attempts are retained separately. The ordinary-shell evidence is the
user's transcript in this chat. Complete final publication SHA/PR/status is appended
to the existing ignored `local/dev-verify/PUBLICATION-HANDOFF.md` after publication.
PR #1 remains a draft; no merge or history rewrite is authorized.


## Bounded Windows transaction compatibility milestone

This uncommitted milestone follows `a67b009549420e9c41e7f737a8f76ac760551f2e`
on `codex/windows-k6-reproducible`. It changes only the transaction engine,
transaction regressions, the Windows guide and this handoff. No commit, push,
publication, PR merge or K7 work is authorized in this milestone. PR #1 remains
unmerged. Existing user instruction edits and the filename discrepancy remain.

### Contract and implementation

Accepted forms were defined before editing: contained drive-absolute Windows paths
with either separator; native POSIX absolute paths on POSIX; relative paths based
on the first allowed root; spaces and Unicode. UNC/device namespaces, ambiguous
drive/root-relative inputs, traversal, NUL, sibling-prefix escapes, outside roots,
Windows alternate streams, reserved device names and trailing-dot/space aliases
are rejected. Windows syntax is checked lexically on every host; foreign native
syntax is not passed to filesystem resolution.

`path_policy` now provides the shared boundary for planning, canonical sources,
application, transaction storage and recovery paths. It checks lexical containment
before inspecting the target and walks ancestors with `lstat` before resolution,
rejecting symlinks and Windows reparse points. Application revalidates targets
after hooks and before replacement. Rollback checks its stored source and backup
paths; a plan token is searched as an identifier rather than used as an oversized
Windows filename. Serialized schemas remain `l2b.mutation-plan.v1` and
`l2b.transaction.v1`; content encoding and producer behavior are unchanged.

The direct validation callers were `path_policy`, `canonical_source` and
`plan_transaction`, with public exports from `src.core`. CLI `_legacy_main.py` and
MCP `server.py` consume `path_policy` for conversion, reads, engineering tools and
outputs. `core/evidence.py` consumes transaction storage; preview/read adapters
consume canonical source validation. These consumers receive the shared fix;
there are no per-caller bypasses or changes to engineering/export behavior.

Enabling these paths exposed a Windows lock-liveness hazard: the POSIX
`os.kill(pid, 0)` probe interrupted the test shell at active-lock contention.
Windows now uses read-only `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` and
`GetExitCodeProcess`, closes the handle, and conservatively retains locks on access
denial. POSIX probing is unchanged. The dead-PID test uses the portable liveness
interface rather than assuming a POSIX exception from a Windows signal call.
Active-lock contention and stale-lock eviction both execute and pass.

Expected hashes, native-validator rejection, same-filesystem atomic replacement,
staging failure preservation, rollback divergence/hash checks and existing overwrite
behavior remain intact. The protocol is cooperative locking with repeated path
checks, not a race-proof handle-based filesystem sandbox. No dependency, venv,
policy, global/native configuration, model or retained library was changed.

### Actual bounded verification

Approved C-only PowerShell route, normal pytest configuration/conftest, existing
CPython 3.12.14 environment; pytest 9.1.1 and Ruff 0.17.1. Native paths remain the
explicit KiCad 10.0 installation and Java 21 locations documented above. No native
tool or model was installed. Tests use disposable C: paths; foreign-drive rejection
uses `Z:` with the target filesystem boundary mocked. E: and F: are never tested.

Commands use the session setup in `docs/windows-development.md` and these arguments:

| Check | Exact pytest arguments / command | Result |
| --- | --- | --- |
| Before fix | `tests/test_transactions.py -q --basetemp=local/dev-verify/windows-transactions/before-tmp --junitxml=local/dev-verify/windows-transactions/before.xml` | Exit 1; 16 selected, 4 passed, 11 failed, 1 skipped; no deselections/setup errors |
| Final focused | `tests/test_transactions.py -q --basetemp=local/dev-verify/windows-transactions/final-focused-tmp --junitxml=local/dev-verify/windows-transactions/final-focused.xml` | Exit 0; 49 selected, 48 passed, 1 skipped; no deselections/failures/setup errors; 4.63s |
| Affected callers (before last three extra link regressions) | `tests/test_transactions.py tests/test_evidence.py tests/test_easyeda_converter.py tests/test_mcp_server.py tests/test_cli.py -q --basetemp=local/dev-verify/windows-transactions/callers-tmp --junitxml=local/dev-verify/windows-transactions/callers.xml` | Exit 1; 117 collected, 100 selected, 97 passed, 2 failed, 1 skipped, 17 deselected; no setup errors; 49.53s |
| Changed Python lint | `.venv/Scripts/ruff.exe check src/core/transactions.py tests/test_transactions.py` | Exit 0; all checks passed |

Every pytest invocation is `.venv/Scripts/python.exe -m pytest` with the arguments
shown. All 11 original failing transaction nodes now pass. New regressions cover
serialized apply/rollback using relative/native/forward-slash names, spaces and
Unicode, stale preconditions, lexical escapes before storage creation, foreign-drive
rejection without probing, junction targets/roots/storage, post-plan and post-hook
link replacement, recovery-path confinement, and CLI/MCP conversion with only the
supplier boundary mocked. Ordinary Windows symlink creation lacks permission and
is explicitly skipped; real Windows junction regressions execute successfully.

The first baseline invocation had 16 setup errors because the new basetemp parent
did not exist. That harness mistake was corrected before reproduction; the rerun
above reproduced the actual defect. A subsequent run was interrupted by the active
PID probe and has no valid summary. Both attempts remain in ignored local evidence;
neither is counted as a passing or completed verification run.

The caller failures are the unavailable Linux legacy Node oracle and the missing
core-Python pcbnew/Freerouting adapter. They do not justify changing assertions,
installing models/native tools or substituting a CPython 3.11 extension into 3.12.
The single phase-end full-suite result is recorded below.

### Preservation and review

All nine saved metadata fingerprints remain unchanged, including the user's
`.agents/agents.md`, K4 producer/corpus, frozen K5 annotations/results, K5/K6
handoffs and retained K6 comparison. Frozen annotation SHA-256 remains
`eb70fbe48cec326a084f2d9b6cbe6a9e9af8e6258937171f74bb130ae927bd7f`.
Tracked fixture diffs are empty. No retained source registration, extraction,
replay, candidate write or promotion occurred. Ignored evidence is under
`local/dev-verify/windows-transactions/`; source-edit transaction records remain
under ignored `.l2b/`. Linux execution and native/model integrations beyond the
existing supported bounded checks remain UNDETERMINED.


### Single final full-suite result

```powershell
. .\scripts\activate-windows.ps1 -KiCadRoot 'C:\Users\mm2ma\AppData\Local\Programs\KiCad\10.0' -Java 'C:\Program Files\Java\jdk-21\bin\java.exe'
.\.venv\Scripts\python.exe -m pytest --basetemp=local/dev-verify/windows-transactions/full-tmp --junitxml=local/dev-verify/windows-transactions/full.xml
```

The activation command ran only in the already approved shell; ordinary Windows
PowerShell continues to use the manual session commands in the guide without a
policy change. Output was retained in `local/dev-verify/windows-transactions/full.log`.
Exit **1**, **248.74s**: **821 collected, 769 selected, 751 passed, 10 failed,
5 skipped, 52 deselected, 3 setup errors, 0 collection errors**. No full rerun
was performed. All 48 transaction regressions pass in this full run as well.
The 52 deselections use the existing network/retrieval defaults. The prior historical
706/57/6 result used different selection and cannot be subtracted to attribute
full-suite improvement solely to this patch.

Every remaining failed/setup-error node is accounted for here:

| Cause | Failed/setup-error nodes | Concrete next action |
| --- | --- | --- |
| Unavailable supported ngspice integration, 3 failures | `test_architectural_unification::test_simulate_produces_distinct_ic_results`; `test_phase_26_bringup::test_extract_bench_targets_buck_3v3`; `test_phases_22_to_25_ground_truth::test_d1_kicad_export_cross_check_and_spice` | Define and separately approve a compatible native simulator prerequisite, or separately repair unit-test boundary isolation where intended. Do not use KiCad's private DLL or claim simulated results. |
| Core/native platform boundary, 3 failures | `test_mcp_server::test_run_freerouting_execution`; `test_specctra::test_export_dsn_creates_valid_specctra`; `test_specctra::test_import_ses_creates_routed_board` | Separately implement/verify a supported native-interpreter adapter. CPython 3.11 pcbnew cannot load into 3.12; full routing also requires an approved Freerouting JAR. |
| Linux legacy oracle prerequisite, 1 failure | `test_evidence::test_cross_check_legacy_create_evidence_manifest_matches_nodejs` | Provide an explicit supported oracle/source location in separate compatibility work; preserve the manifest assertion. The hard-coded `/home/m4/...` module is unavailable. |
| Platform-specific mock assumption, 1 failure | `test_freerouting::test_run_freerouting_mocked_timeout` | Separately model Windows process cancellation at its external boundary; `os.getpgid` does not exist on Windows. |
| Native engineering finding, 1 failure | `test_phase27j_s6_oracles::test_gate5_clean_demos_and_bad_fixture_fails` | Diagnose the 12 reported ERC errors on disposable demo copies; retain the clean-demo and bad-fixture assertions. |
| Routed engineering baseline, 3 setup errors | `test_phase27j_s5_mutation::test_mutation_suite_control_and_attribution`; `test_phases_22_to_25_ground_truth::test_d1_kicad_cli_pcb_drc_demo_specs`; `test_phases_22_to_25_ground_truth::test_d2_mutation_testing_harness` | Inspect failed gates on generated baseline copies, including 12 missing connections and missing footprint-library configuration. Establish an explicit valid baseline before dependent mutation/oracle verification. Do not label all findings as missing dependencies. |
| Historical documentation metric assumption, 1 failure | `test_phases_22_to_25_ground_truth::test_d8_d9_doc_sync_and_import_contracts` | Review current metrics versus frozen historical reports in separate work; do not rewrite evidence to force synchronization. |

The five skips are separate from failures: one real Freerouting JAR check, one
round-trip routing JAR check, one ngspice physical perturbation check, one Windows
symlink permission check, and the ordinary-PowerShell activation check under the
retained Restricted policy. Real junction tests ran. Optional ML/retrieval/model
integrations were deselected/unprovisioned; none is verified by this result.
Linux was not executed. Existing native CLI/configuration checks pass in the full
run; native SPICE and routing are not declared ready.

### Final review handoff

- PASS: native Windows contained plan/apply/serialized reload/rollback, relative
  resolution, Unicode/spaces, stale preconditions, existing lock semantics via a
  safe Windows PID query, and tested escape/reparse rejection.
- PASS: relevant synthetic offline conversion/CLI and transaction/evidence workflows;
  changed-file Ruff and `git diff --check`; immutable tracked fixture diff is empty.
- FAIL: full-suite result above, with each remaining node assigned a cause/action.
- UNDETERMINED: Linux execution, permission-dependent symlink creation, optional
  model integrations, full native routing/simulation and fresh scripted activation.

Exactly four intended files are modified: `src/core/transactions.py`,
`tests/test_transactions.py`, `docs/windows-development.md`, and this handoff.
Nothing is staged or committed. HEAD remains `a67b009` on
`codex/windows-k6-reproducible`; PR #1 remains unmerged. The user's modified
`.agents/agents.md`, tracked missing U+E606 zero-byte filename and unrelated
untracked encoded filename remain unchanged. Local logs and transaction recovery
payloads are ignored. No persistent process was intentionally started; bounded
pytest/native subprocesses completed under their existing harness lifecycles.

Next is review of this diff. A separate small follow-up can reproduce the generated
routed baseline's library-table and missing-connection findings, without modifying
engineering gates or immutable fixtures. No follow-up implementation began here.

## Partial-application recovery repair - 19 October 2026

This follow-up repairs the inherited apply failure path in the existing uncommitted
Windows compatibility tree. The previous milestone above remains historical evidence.
No routed-baseline, simulator, export, hardware or other follow-up repair was made.

### Defect, scope and behavior

`apply_transaction` previously enabled recovery only after every replacement and
deletion completed. A later filesystem error could leave earlier replacements in
place. Its recovery loop also omitted newly created files and restored untouched
backups without checking for later external edits.

Apply now journals successful target mutations immediately after `os.replace` or
`Path.unlink` returns. The journal stores the target and actual applied-stage hash,
or absence for a completed deletion. Failure recovery walks that journal in reverse,
restores exact original bytes, and removes files created by this apply. Existing
create-over-existing behavior restores its original bytes. Untouched targets do not
receive restoration attempts. Empty originals remain distinct from absent files.

Recovery validates target and restoration-stage confinement, compares the current
target with the state written by this apply, and verifies the restored state. It
rechecks the target after preparing restoration bytes. Diverged targets are preserved.
Recovery continues with other completed mutations after a restoration fails. Locks
remain held during recovery and are released by the existing `finally` block.

Complete recovery reports `rolled_back` / `rollbackPerformed=true`. No completed
mutation, or incomplete recovery, reports `failed` / `rollbackPerformed=false`.
`appliedCount` remains zero on these results; the original error is retained, and
recovery errors are appended explicitly. Additive `details.recovery` fields report
completed count, recovered paths, path/reason failures, backup/stage locations and
the attempted transaction-record path. Locations can be consumed by successful
replacement/cleanup. A failed restoration retains available backups and unused or
failed restore stages. A failed record write can leave partial JSON, retained as
failure evidence and explicitly identified, not a successful apply result.

The native Windows confinement fix, PID liveness query, lock acquisition/release,
expected hashes, plan tokens, v1 schemas, successful results and standalone rollback
contracts are preserved. The journal adds one staged-file hash read per replacement
and O(number of completed mutations) in-memory entries. It is not a durable journal.

### Actual verification

All runs used the approved escalated C:-only PowerShell route and documented manual
process-local environment setup, with existing CPython 3.12.14, pytest 9.1.1 and Ruff
0.17.1. Normal `pyproject.toml` and conftest selection remained active. No installation,
policy bypass, global change, network opt-in or optional model loading occurred.

Each pytest command below is `.venv/Scripts/python.exe -m pytest` followed by the
exact arguments shown. Logs and XML are intentionally retained under ignored
`local/dev-verify/partial-recovery/`.

| Check | Exact arguments or command | Result |
| --- | --- | --- |
| Reproduce on inherited engine | `tests/test_transactions.py -q -k test_apply_recovers_completed_mutations --basetemp=local/dev-verify/partial-recovery/reproduce-tmp --junitxml=local/dev-verify/partial-recovery/reproduce.xml` | FAIL, exit 1: 6 failed, 49 deselected, 1.09s. Failures show changed bytes or newly created files remaining. |
| First focused repair check | `tests/test_transactions.py -q --basetemp=local/dev-verify/partial-recovery/focused-tmp --junitxml=local/dev-verify/partial-recovery/focused.xml` | PASS, exit 0: 61 passed, 1 skipped, 4.51s. |
| Final focused regressions | `tests/test_transactions.py -q --basetemp=local/dev-verify/partial-recovery/final-focused-tmp --junitxml=local/dev-verify/partial-recovery/final-focused.xml` | PASS, exit 0: 64 passed, 1 skipped, 4.92s. |
| Changed-file lint | `.venv/Scripts/ruff.exe check src/core/transactions.py tests/test_transactions.py` | PASS, exit 0, all checks passed. |
| Single phase-end full offline suite | `--basetemp=local/dev-verify/partial-recovery/full-tmp --junitxml=local/dev-verify/partial-recovery/full.xml` | FAIL, exit 1: 837 collected, 785 selected; 767 passed, 10 failed, 5 skipped, 52 deselected, 3 setup errors; 264.05s. No collection errors. |
| Whitespace and index inspection | `git diff --check`; `git diff --cached --name-only` | PASS: no whitespace errors; index remains empty. |

The 16 added transaction cases exercise the public plan/apply API on disposable C:
files. Filesystem-boundary injection covers the required cases:

| Failure boundary | Verified final state and result |
| --- | --- |
| Two modifications, second replacement fails | Both originals remain byte-identical; only the first mutation is recovered. |
| Creation then modification, later replacement fails | Created file is absent; the failed modification retains original bytes. |
| Modification then deletion, deletion fails | Modified file is restored; failed deletion retains exact original bytes. |
| Record write fails after creation, modification and deletion | All original existence/bytes are restored in reverse filesystem order; the created file is removed; partial record bytes remain identified as failure evidence. |

Every required case asserts `rolled_back`, true recovery reporting, zero final
applied count, no successful transaction ID, the original error, actual reverse
recovery order, exact final bytes/existence, untouched sentinel bytes, and released
locks. Further cases cover create-only record failure, create-over-existing, an
empty original, actual corrupted stage bytes, failure before any mutation, external
edits to created/modified/recreated-deleted targets, and external edits to an
uncompleted target. A failed restoration of the second completed modification
reports `failed`, retains its original backup and restore bytes plus unused stage
bytes, still restores the first modification, and releases all locks. Real Windows
junction substitutions of the target parent and restoration-stage directory are
rejected without writing outside the project. The ordinary symlink case still
skips for Windows permissions.

### Full-suite failures and remaining limits

Parsed JUnit failure/error node sets match the prior Windows compatibility full run
exactly. All 64 transaction tests pass in this full run; the existing symlink case
skips. The earlier per-node cause/action table still applies to all 10 failures and
3 setup errors: three unavailable ngspice integration failures, three core/native
pcbnew boundary failures, the unavailable Linux legacy Node oracle, the Windows
`os.getpgid` mock assumption, the clean-demo ERC finding, historical documentation
metric drift, and three generated routed-baseline setup failures. This run's routed
baseline reports 12 ERC findings, 34 DRC findings and 12 unconnected items. Engineering
gates and immutable fixtures were not changed to hide these results.

The five skips remain the two real Freerouting/JAR checks, one ngspice physical
perturbation check, the symlink permission check and ordinary PowerShell activation
under retained Restricted policy. Network/retrieval selection accounts for all 52
deselections. Those integrations are not reported as passing. Linux execution,
power-loss/crash behavior and hostile filesystem races remain UNDETERMINED; this
change promises ordinary in-process recovery only. Repeated path/hash checks and
cooperative locks cannot exclude another process changing a path between calls.

Before/after read-only SHA-256 inventories match for all 168 protected files
(63,206,499 bytes), including 153 existing database/sidecar entries under the explicit
data/library/books/local K5/K6 roots and 15 fixture files. No retained catalog,
knowledge database or fixture content changed. Inventory evidence is in
`protected-before.json` and `protected-after.json` under the local evidence folder.

### Review handoff

Only the same four intended uncommitted files receive this repair:
`src/core/transactions.py`, `tests/test_transactions.py`,
`docs/windows-development.md`, and this handoff. Incremental engine/test/guide sizes
are 40,325 to 43,076 bytes, 26,445 to 40,433 bytes, and 11,501 to 13,496 bytes,
respectively. Copies and the pre-repair diff are retained in the ignored evidence
folder for comparison with the existing Windows changes.

The user's `.agents/agents.md` is byte-identical to its pre-repair copy. Git status
retains the same unrelated missing U+E606 filename and untracked encoded filename.
Nothing was staged, committed, pushed, published or merged. No E:/F: access, retained
database write, dependency installation or hardware access was performed. The
bounded pytest process has exited; no persistent process was started.

Stop for review. Unrelated full-suite failures remain visible and require separate
authorized work; no follow-up implementation is included here.

## Apply-state and lock-acquisition recovery repair - 20 October 2026

This follow-up repairs two ordinary failure gaps in the same uncommitted Windows
and partial-recovery work. All preceding evidence remains historical and unchanged.
The intended changes remain limited to `src/core/transactions.py`,
`tests/test_transactions.py`, `docs/windows-development.md`, and this handoff.

### Shared-code behavior

Apply now captures the original existence and SHA-256 hash of every target while
holding the cooperative locks, before staging hooks or native validation can alter
another target. `None` represents absence; an existing empty original has its own
SHA-256 hash and backup. All `before_replace` hooks run, including those for absent
create targets, before a complete target-state verification pass. Apply repeats
the state/confinement check immediately before each replacement or deletion.

When a check refuses a mutation, the target retains external bytes or absence.
Only successful `os.replace`/`unlink` calls enter the existing mutation journal.
The existing reverse recovery, applied-state divergence checks, retained failure
evidence and result semantics remain intact. Create-over-existing still succeeds
when its captured state matches, including an empty original.

Lock acquisition now runs inside the shared recovery `try`/`finally`. An ordinary
filesystem error acquiring a later lock returns `failed`, zero applied/completed
mutations, no transaction ID, `rollbackPerformed=false`, and the original error text.
The `finally` block releases every earlier acquired lock.

The state map uses O(number of targets) entries. Existing originals receive one
additional full hash read immediately before their mutation compared with the
inherited path; absent targets receive existence checks at both verification passes.
No durable journal, dependency, schema or external caller change is introduced.

### Regression evidence

Tests were added before the engine repair. The inherited engine produced 20 failures
and one passing control among the first 21 new cases. The failures reproduce lost
external bytes, recreated removed originals, missed later-target drift, and an
escaping second-lock `PermissionError`. Two further positive cases retain matching
create-over-existing behavior. All 23 new cases use public `plan_transaction` and
`apply_transaction` calls with disposable, owned C: paths.

| Regression | Assertions |
| --- | --- |
| Initially absent first or later target appears during the first staging hook, with empty or nonempty bytes | External bytes survive, other target remains absent, no completed mutation, failed result, released locks. |
| Existing create/modify/delete target disappears in `before_replace`, with empty or nonempty original | External absence survives, no completed mutation, failed result, released locks. |
| Second staging or pre-replacement hook edits/removes the first target | External state and untouched second original survive, no completed mutation, failed result, released locks. |
| First replacement completes, then changes/removes a later create/modify/delete target | First original is recovered, external later state survives, only the first path is recovered, rolled-back result, released locks. |
| Matching create-over-existing, with empty or nonempty original | Apply succeeds, replacement bytes and exact original backup match, released locks. |
| Second lock's `os.open` raises `PermissionError` after first lock exists, with reversed plan order | Deterministic acquisition order, exact original error text, both originals unchanged, failed result, no completed mutation, released locks. |

Every refused/recovered case asserts zero `appliedCount`, no successful transaction
ID, recovery count/path/failure fields, and the appropriate rollback flag. Existing
reverse-recovery, divergence and retained-evidence regressions remain enabled.

### Verification route and evidence

All verification uses the established approved escalated C:-only PowerShell launcher,
its process-local C:-filtered PATH/module path, and the existing CPython 3.12.14 venv.
Normal `pyproject.toml` selection and conftest remain active. No dependency sync,
download, provisioning, policy bypass, network opt-in or optional model loading is
performed. This task confines TEMP/TMP and all new evidence to the checkout under
`local/dev-verify/state-lock-recovery/` to honor its work-only-here restriction.

Exact command bodies, including session setup and output redirection, are retained
in `verification-commands.txt` in that separate ignored directory. Before-edit copies,
the inherited diff/status, reproduction/focused/full logs and XML remain separate
from `local/dev-verify/partial-recovery/` and earlier evidence. The first sandbox Git
inspection failed reading the redirected global config; the approved escalated route
then succeeded. No Git configuration was changed.

| Check | Exact arguments or command | Result |
| --- | --- | --- |
| Reproduce before engine repair | `.venv/Scripts/python.exe -m pytest tests/test_transactions.py -q -k test_apply_state_ --basetemp=local/dev-verify/state-lock-recovery/reproduce-tmp --junitxml=local/dev-verify/state-lock-recovery/reproduce.xml` | FAIL, exit 1: 20 failed, 1 passed, 65 deselected; 2.94s. |
| Focused transaction suite after repair | `.venv/Scripts/python.exe -m pytest tests/test_transactions.py -q --basetemp=local/dev-verify/state-lock-recovery/focused-tmp --junitxml=local/dev-verify/state-lock-recovery/focused.xml` | PASS, exit 0: 87 passed, 1 skipped; 9.26s. |
| Changed-file Ruff | `.venv/Scripts/ruff.exe check src/core/transactions.py tests/test_transactions.py` | PASS, exit 0: all checks passed. |
| Pre-suite whitespace | `git diff --check` | PASS, exit 0; only existing LF/CRLF conversion warnings. |
| Single phase-end full offline suite | `.venv/Scripts/python.exe -m pytest --basetemp=local/dev-verify/state-lock-recovery/full-tmp --junitxml=local/dev-verify/state-lock-recovery/full.xml` | FAIL, exit 1: 860 collected, 808 selected; 789 passed, 11 failed, 5 skipped, 52 deselected, 3 setup errors; 251.41s. No collection errors. |

### Full-suite comparison and remaining qualification

`full-comparison.json` records the parsed failure and error node sets against
`local/dev-verify/partial-recovery/full.xml`. All 10 prior failure nodes remain;
none was removed. All three setup-error nodes match exactly. The comparison check
returns exit 1 because this run adds one failure:

`tests/test_source_windows.py::test_public_cli_and_service_offline_outside_checkout`

The added failure is a verification-environment limitation, not a transaction
failure. `tests/test_source_windows.py:239` requires its `TemporaryDirectory` working
directory to be outside the checkout. This task placed TEMP/TMP inside the checkout
to honor its work-only-here restriction, so that assertion fails before the child
CLI/service check runs. The earlier approved guide uses the sibling
`C:/Users/mm2ma/Projects/L2B/l2b-k6-temp` location. No outside-checkout directory was
created or used in this phase. Closing this gap requires authorization for that
disposable outside-checkout C: location and a targeted rerun. The assertion and
environment tests remain unchanged; no second full-suite run was made.

All 87 transaction cases pass in the full run; its one symlink-permission case skips.
The same five skip nodes remain. Network/retrieval defaults account for all 52
deselections. The inherited simulator/native/oracle/platform/engineering/document
failures and routed-baseline setup errors remain visible as recorded above. A green
full offline suite is not claimed.

Qualification remains cooperative, ordinary in-process recovery only. Crash/power-loss
atomicity, filesystem-race protection between checks and mutations, Linux execution,
and the outside-checkout CLI/service check in this environment remain UNDETERMINED.
No K7, unrelated repair, weakened check, frozen-evidence edit, download, provisioning,
hardware access, global change, external publication or persistent process is included.

### Preservation and review handoff

Before/after SHA-256 inventories match for all 194 listed files: the 168 protected
files from the prior recovery inventory, the user's `.agents/agents.md`, and 25
top-level files of earlier transaction/recovery evidence. The 168 protected files
also match that prior inventory exactly. `protected-before.json`,
`protected-after.json`, and `preservation.log` retain the comparison. Both documents
retain their complete pre-edit byte prefixes. Engine/test/guide sizes change from
43,076 to 43,097 bytes, 40,433 to 49,238 bytes, and 13,496 to 15,330 bytes respectively.
These are file sizes, not timing or memory benchmarks.

The reproduction's leaked lock remains only as intentional disposable failure
evidence under its owned test directory. Successful focused/full tests assert lock
release. New logs, XML, copies, diffs and command records stay under the separate
ignored evidence directory; prior evidence is unchanged. Post-suite command bodies
are retained separately in `post-suite-commands.txt` there.
Final whitespace, index/status comparison and incremental-diff results are retained
in `final-checks.log`; final size/prefix checks are in `final-incremental-sizes.json`.

Stop for review. No commit, push, publication, merge, chat creation or delegation is
performed. The new full-suite environment failure and inherited failures remain
explicitly unresolved.
