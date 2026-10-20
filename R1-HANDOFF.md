# R1: fabrication release refusal

20 October 2026. This change is ready for review of the refusal boundary. The full
offline suite remains red. R1 does not establish fabrication qualification.

## Behavior

- `package_fab_release` keeps its name and argument signature, but always raises
  `FabricationReleaseUnavailable` before input inspection, provenance checks,
  output changes, native discovery, subprocesses, or rendering.
- `l2b build` and `l2b release` keep their parser entries and arguments. Their
  handlers immediately call the shared refusal. They report the same actionable
  reason on stderr and exit 2, including with `--json`, without success output.
- Converter `fab_package`, including its public re-export, returns
  `ok=False`, one shared error, and no steps. It does not resolve paths, inspect
  input, create directories, run exports, or write a conversion report.
- `l2b-convert fab` reports that failed result on stderr and exits 1, including
  with `-q/--quiet`.
- There is no approval input, release profile, environment/configuration switch,
  force option, or successful public release path.
- Separate draft design, raw conversion, import, mechanical conversion, and
  document knowledge commands remain outside this refusal. Raw conversion success
  means only that the operation completed. It does not qualify the design or
  manufacturing output, and no raw command grants release approval.

The shared reason is:

> Fabrication release is unavailable: qualification of the final design and manufacturing artifacts has not been established. Use draft design or raw conversion commands for inspection; their outputs are not fabrication-qualified.

This is an application release-authority boundary. Manual external tools and
private Python calls are outside that boundary.

## Exact changed files

| File | Purpose |
| --- | --- |
| `src/core/release_policy.py` | New lightweight, deterministic refusal exception, reason, and function. It imports only typing and performs no I/O. |
| `src/emit/release.py` | Guard the public API and retain its legacy implementation as private `_render_unqualified_fab_bundle`. Clarify that the checklist is structural, not approval. |
| `src/cli/_legacy_main.py` | Replace build/release handlers with refusal and update their help. Remove unreachable release-success workflows. |
| `src/tools/format_convert/pipeline.py` | Return the refused result and retain private `_render_unqualified_fab_package` for existing native-renderer coverage. |
| `src/tools/format_convert/cli.py` | Report fab refusal on stderr even when quiet; clarify help and raw-conversion limits. |
| `tests/test_release_refusal.py` | New public refusal, preservation, boundary-spy, re-export, raw-conversion, and draft-plan regressions. |
| `tests/test_release.py` | Exercise private rendering while retaining LCSC matching and strict rejection checks. |
| `tests/test_cli_revamp_and_pipeline.py` | Preserve renderer assertions, replace obsolete public release success expectations, and bound its subprocess helper. |
| `tests/test_phase27j_s2_lcsc.py` | Preserve LCSC/BOM/re-import assertions against private rendering. |
| `tests/test_phase27j_s6_oracles.py` | Preserve gate and measured-export assertions; clarify renderer-only coverage. |
| `tests/test_phase27j_s7_s8_physical.py` | Preserve re-import, mirror-mutant rejection, and separate simulation coverage. |
| `tests/test_phases_22_to_25_ground_truth.py` | Preserve export measurement and subsequent SPICE assertions under a renderer-specific name. |
| `tests/test_format_convert.py` | Retain the existing network-marked native renderer test, with all assertions and its marker unchanged. |
| `tests/test_phase_26_bringup.py` | Replace obsolete build-as-setup with its existing draft fixture; retain both bring-up CLI modes and their assertions; bound subprocesses. |
| `README.md` | Remove manufacturing-ready/package availability claims and state qualification limits. |
| `docs/CLI.md` | Document refusal statuses and the distinction between raw completion and release approval. |
| `src/tools/format_convert/README.md` | Document converter refusal and unqualified raw conversion. |
| `R1-HANDOFF.md` | This review handoff. |

Changed Python files also contain mechanical Ruff fixes for inherited findings:
import ordering, unused imports, an unnecessary f-string, three expanded one-line
conditionals, and two descriptive loop-variable names. No engineering logic or
threshold was changed. `src/tools/format_convert/__init__.py` is unchanged; its
existing public re-export reaches the guarded API.

## Evidence and commands

All new evidence is separate under
[`local/dev-verify/r1-release-refusal/`](local/dev-verify/r1-release-refusal/).
[verification-commands.txt](local/dev-verify/r1-release-refusal/verification-commands.txt)
contains actual test/check command bodies, output redirection, exit recording, and
the directly entered process-local setup. Raw logs, exit files, and JUnit XML are
retained for every test attempt.

All shell calls used explicit C: PowerShell, `login=False`, and
`sandbox_permissions="require_escalated"`. No activation scripts, dependency sync,
installations, policy changes, network opt-in, hardware, or persistent services
were used. Core tests used the existing Python 3.12.14 venv, separately from native
KiCad Python. The approved launcher reported `RemoteSigned`; the ordinary-shell
activation test retained its policy-related skip. No execution policy was changed.

TEMP/TMP used the new authorized outside-checkout scratch:
`C:/Users/mm2ma/Projects/L2B/l2b-k6-temp/r1-e91dbd634d2242598af2ca62111ecada`.
Containment and every existing ancestor were checked for reparse points before
creation. No older scratch root was reused or removed.

The commands below ran through that recorded setup using `$py` and `$venv`:

| Check | Actual test/check arguments | Result |
| --- | --- | --- |
| Required environment check first | `& $py -m pytest tests/test_source_windows.py::test_public_cli_and_service_offline_outside_checkout -q --basetemp=local/dev-verify/r1-release-refusal/environment-tmp --junitxml=local/dev-verify/r1-release-refusal/environment.xml` | PASS, exit 0: 1 passed. |
| Reproduce before repair | `& $py -m pytest tests/test_release_refusal.py -q --basetemp=local/dev-verify/r1-release-refusal/reproduce-tmp --junitxml=local/dev-verify/r1-release-refusal/reproduce.xml` | FAIL as expected, exit 1: 14 failed, 2 controls passed. |
| Initial repaired refusal check | `& $py -m pytest tests/test_release_refusal.py -q --basetemp=local/dev-verify/r1-release-refusal/refusal-tmp --junitxml=local/dev-verify/r1-release-refusal/refusal.xml` | PASS, exit 0: 16 passed. |
| Affected refusal, renderer, CLI, and engineering checks | Full eight-file invocation in `verification-commands.txt`; `focused-tmp` and `focused.xml` | FAIL, exit 1: 53 passed, 3 inherited failures, 2 inherited setup errors, 1 skipped, 2 deselected. |
| Accepted transaction preservation | `& $py -m pytest tests/test_transactions.py -q --basetemp=local/dev-verify/r1-release-refusal/transactions-tmp --junitxml=local/dev-verify/r1-release-refusal/transactions.xml` | PASS, exit 0: 87 passed, 1 symlink-permission skip. |
| Refusal plus adapted bring-up setup | `& $py -m pytest tests/test_release_refusal.py tests/test_phase_26_bringup.py::test_cli_bringup_protocol_and_correlation_from_draft -q --basetemp=local/dev-verify/r1-release-refusal/bringup-focused-tmp --junitxml=local/dev-verify/r1-release-refusal/bringup-focused.xml` | PASS, exit 0: 17 passed. |
| Changed-file Ruff | `& "$venv/Scripts/ruff.exe" check` followed by all 14 changed Python paths in the command record | PASS, exit 0: all checks passed; `ruff-reviewed.log`. |
| Whitespace | `git diff --check` | PASS, exit 0; only LF/CRLF conversion warnings; `diff-check-reviewed.log`. |
| Final full default offline suite | `& $py -m pytest --basetemp=local/dev-verify/r1-release-refusal/full-reviewed-run/full-tmp --junitxml=local/dev-verify/r1-release-refusal/full-reviewed.xml` | FAIL, exit 1: 876 collected, 824 selected; 806 passed, 10 failed, 3 setup errors, 5 skipped, 52 deselected; 195.57 seconds. |

The pre-repair calls wrote ZIP/BOM/PnP files, overwrote plausible sentinel artifacts,
and printed a passing release checklist or successful JSON. Converter fab executed
four mocked successful export steps and returned success. Build reached intent/POR
parsing rather than a policy refusal. The original regression source, before-edit
source copies, raw reproduction log/XML, artifact hashes, and reproduction files
remain in `reproduce-test.py`, `before/`, `reproduce.log`, `reproduce.xml`,
`reproduction-artifacts.json`, and `reproduce-tmp/`.

There were two earlier full attempts, both retained and disclosed:

1. `full.log/xml`: my nested basetemp parent was missing. No test body ran;
   822 setup errors, 2 skips, and 52 deselections resulted. The correction created
   a fresh owned parent; no code or assertions changed.
2. `full-final.log/xml`: 805 passed, 11 failed, 3 setup errors, 5 skipped,
   52 deselected. This exposed the overlooked bring-up test's obsolete
   `l2b build` setup. Its existing draft fixture replaced that setup, while all
   seven remaining assertion conditions were preserved. The final full run above
   verifies that specific test-only adaptation. Product code did not change.

A command used to save evidence initially exceeded Windows' command-line limit
before process creation. Smaller writes succeeded. Nothing was installed or
reconfigured to work around these issues.

## Full-suite comparison

[full-reviewed-comparison.json](local/dev-verify/r1-release-refusal/full-reviewed-comparison.json)
compares parsed JUnit outcomes with historical
[full.xml](local/dev-verify/state-lock-recovery/full.xml), using explicit node
mappings. Historical results and
[full-comparison.json](local/dev-verify/state-lock-recovery/full-comparison.json)
are unchanged.

- Baseline: 789 passed, 11 failed, 3 setup errors, 5 skipped, 52 deselected.
- Final: 806 passed, 10 failed, 3 setup errors, 5 skipped, 52 deselected.
- All 16 added cases pass. No pre-existing selected case was removed after mapping.
- No new failure or setup-error node remains. The 10 inherited failures and all
  three inherited setup errors remain.
- The outside-checkout CLI/service check now passes, both individually and in the
  final full run. Its assertion and implementation were not changed.
- All 87 transaction cases pass in the full run; its separate symlink case skips.
- Skip nodes and reasons match. Deselection counts remain 52 with unchanged marker
  definitions. JUnit does not list deselected nodes, so their counts come from logs.
  Deselections and unavailable integrations are not passes.

The remaining failures are not all dependency problems:

| Test node | Retained failure |
| --- | --- |
| `tests/test_architectural_unification.py::test_simulate_produces_distinct_ic_results` | ngspice library loading fails. |
| `tests/test_evidence.py::test_cross_check_legacy_create_evidence_manifest_matches_nodejs` | Legacy Node comparison command uses the historical Linux module path. |
| `tests/test_freerouting.py::test_run_freerouting_mocked_timeout` | Windows has no `os.getpgid` used by the test. |
| `tests/test_mcp_server.py::test_run_freerouting_execution` | Core interpreter has no usable `pcbnew.LoadBoard`. |
| `tests/test_phase27j_s6_oracles.py::test_gate5_clean_demos_and_bad_fixture_fails` | Native ERC returns FAIL, including footprint-library warnings. |
| `tests/test_phase_26_bringup.py::test_extract_bench_targets_buck_3v3` | Simulation is DEFERRED because ngspice cannot load. |
| `tests/test_phases_22_to_25_ground_truth.py::test_d1_unqualified_renderer_cross_check_and_spice` | Renderer/export measurements execute; subsequent SPICE status assertion fails. |
| `tests/test_phases_22_to_25_ground_truth.py::test_d8_d9_doc_sync_and_import_contracts` | Historical documentation metrics drift. |
| `tests/test_specctra.py::test_export_dsn_creates_valid_specctra` | Core interpreter has no usable `pcbnew.LoadBoard`. |
| `tests/test_specctra.py::test_import_ses_creates_routed_board` | Same native binding boundary. |

The three setup-error nodes are
`tests/test_phase27j_s5_mutation.py::test_mutation_suite_control_and_attribution`,
`tests/test_phases_22_to_25_ground_truth.py::test_d1_kicad_cli_pcb_drc_demo_specs`,
and `tests/test_phases_22_to_25_ground_truth.py::test_d2_mutation_testing_harness`.
Their routed baseline still fails real gates, including ERC library warnings,
crossing/shorting tracks, solder-mask bridges, and 12 unconnected items. No gate,
threshold, warning disposition, or fixture was loosened.

## Coverage and node mappings

Both private renderer implementation ASTs match their pre-edit bodies after
removing function names and docstrings:
[renderer-implementation-preservation.json](local/dev-verify/r1-release-refusal/renderer-implementation-preservation.json).
All 56 assertion bodies across the 11 tests directly exercising those renderers
are unchanged:
[renderer-assertion-preservation.json](local/dev-verify/r1-release-refusal/renderer-assertion-preservation.json).
These are unqualified rendering checks, not manufacturing approval.

ZIP/layer structure, BOM/PnP fields, LCSC checks, measured exports, re-import, mirror
rejection, and combined export/SPICE assertions remain enabled. ERC/DRC, outline,
reconciliation, ratings, provenance, and marker meanings remain intact. The mixed
export/SPICE test reaches its inherited simulation failure rather than stopping at
an expected public refusal.

| File | Previous node | Current node |
| --- | --- | --- |
| `test_cli_revamp_and_pipeline.py` | `test_package_fab_release_filenames_and_structure` | `test_unqualified_renderer_filenames_and_structure` |
| Same | `test_package_fab_release_gerber_and_drill_layers` | `test_unqualified_renderer_gerber_and_drill_layers` |
| Same | `test_package_fab_release_bom_and_pnp_csv_columns` | `test_unqualified_renderer_bom_and_pnp_csv_columns` |
| Same | `test_cli_release_command` | `test_cli_release_command_refuses` |
| Same | `test_cli_build_text_to_gerber_end_to_end` | `test_cli_build_refuses_release[text]` |
| Same | `test_cli_build_with_flags_only` | `test_cli_build_refuses_release[flags]` |
| Same | `test_cli_build_json_output` | `test_cli_build_refuses_release[json]` |
| `test_phase27j_s6_oracles.py` | `test_release_measured_tolerances_only` | `test_unqualified_renderer_measured_tolerances_only` |
| `test_phases_22_to_25_ground_truth.py` | `test_d1_kicad_export_cross_check_and_spice` | `test_d1_unqualified_renderer_cross_check_and_spice` |
| `test_format_convert.py` | `test_fab_package_produces_gerbers` | `test_unqualified_converter_renderer_produces_gerbers` |
| `test_phase_26_bringup.py` | `test_cli_bringup_protocol_and_correlation_end_to_end` | `test_cli_bringup_protocol_and_correlation_from_draft` |

The four former public build/release success cases now check refusal. The bring-up
test removes only its obsolete build-success assertion and preserves the seven
remaining conditions, recorded in
[bringup-assertion-preservation.json](local/dev-verify/r1-release-refusal/bringup-assertion-preservation.json).
The converter renderer's existing network marker remains deselected by default;
its native integration is not reported as verified.

## Preservation and review state

Repository: `C:/Users/mm2ma/Projects/L2B/Logic2Board-v2`.
Branch remains `codex/windows-k6-reproducible`.
HEAD remains `a67b009549420e9c41e7f737a8f76ac760551f2e`.

The initial status and complete inherited diff are saved in `initial-status.txt`
and `initial.diff`. The initially empty index is recorded in
`initial-index.diff`. All four accepted uncommitted files remain byte-identical:

- `src/core/transactions.py`
- `tests/test_transactions.py`
- `docs/windows-development.md`
- `ENVIRONMENT-K6-VERIFICATION.md`

The user-modified `.agents/agents.md`, tracked missing U+E606 zero-byte path, and
unrelated encoded untracked path retain their original state. All 3,187 preserved
file hashes match, covering accepted work, immutable fixtures, data, the unrelated
untracked file, and earlier transaction/recovery evidence. No files were added to
those preserved trees. Final verification input hashes also match.

All bounded test commands exited. The final process query found zero surviving
processes referencing the R1 evidence or scratch roots. No persistent service was
started. The fresh R1 evidence directory and outside-checkout scratch root are
intentional retained resources; reproduction files and every test attempt remain
available. No older evidence, upload, archive, fixture, or user change was cleaned.

The final Git index is empty. Nothing was staged, committed, pushed, published,
merged, or delegated. The working tree contains the intended R1 edits and the
pre-existing changes listed above, ready for review.

Suggested instruction update: create each nested pytest basetemp parent before
launch, and search CLI subcommand invocations across all tests before adapting
public command contracts.

## Qualification limits and next review

R1 establishes refusal behavior only. It does not establish correct electronics,
verified sourcing, complete provenance, qualified exports, or physical validation.
A legacy checklist passing is not manufacturing qualification.

A future positive release authority requires separate implementation and review
of complete, trustworthy checks against immutable final design and manufacturing
artifacts, sourced identities and ratings, provenance, export conventions, and
applicable simulation evidence. The agreed qualification target remains
‘software-qualified hardware design flow, without physical validation.’
Physical validation is outside that claim. Existing engineering failures remain
blockers to their respective claims. Linux execution and unavailable
native/retrieval/network integrations remain UNDETERMINED here. No qualification
work was started.
