# R2a: exact MPN lookup and direct-caller protection

20 October 2026. The bounded R2a implementation is ready for review. Its focused
checks pass. The full default offline suite remains red with the same inherited
failures and setup errors as R1. No live sourcing or hardware validation occurred.

## Baseline and review state

- Repository: `C:/Users/mm2ma/Projects/L2B/Logic2Board-v2`.
- Branch: `codex/windows-k6-reproducible`.
- HEAD: `a67b009549420e9c41e7f737a8f76ac760551f2e`.
- The initial and post-full indexes are empty. No staging, commits, pushes,
  publication, merges, chat creation, or delegation occurred.
- Accepted Windows transaction/recovery and R1 refusal changes remain present.
  R1 release is still unconditionally closed.
- The corrected `R1-HANDOFF.md` retains SHA-256
  `4e92af713176d8090f29e02de25ee8042071a8bfbeefcb90dad8d180c6a287de`.
  Its qualification-scope supplement and all earlier verification snapshots are
  unchanged. No historical handoff was edited.

## Behavior

Exact lookup validates a nonblank string before provider search. The module-level
wrapper validates before default-provider setup. Invalid input raises a clear
`ValueError`. Comparison trims only surrounding whitespace and ignores ASCII
letter case. Internal whitespace, punctuation, hyphens, slashes, suffixes, digits,
and non-ASCII characters remain distinct. There is no fuzzy fallback or Unicode
case/compatibility folding. A request for `LM358` cannot return `NE555`, `LM358A`,
`LM-358`, or `LM 358`. No exact result returns an empty list.

Every exact candidate row is retained, including literal duplicates. Provider
MPNs, manufacturer, package and reported pin count, provider and part ID, stock,
minimum order quantity, every price break, datasheet URL, lifecycle, parameters,
and extra metadata are unchanged. Stock is never merged between offers. Results
sort by descending stock, with ties retaining the provider/result input order.
The existing provider-error diagnostics remain available.

BOM lines with explicit MPNs no longer fall back to value/package substitutions.
An unresolved line retains its requested MPN, has no selected supplier, price, or
datasheet, appears in `missing`, and explains the problem in notes. Conflicting
exact identities also remain unresolved. Compatible exact offers retain the
existing commercial ranking. Value/package search for lines without an MPN and
explicitly labeled out-of-stock alternatives remain available as suggestions.
`generate_bom(strict=True)` still returns ordinary unresolved lines in its report;
the CLI still refuses missing lines in strict mode. Existing strict distributor
failure handling remains unchanged.

Fresh single-identity selection requires explicit, nonblank manufacturer and
package strings that agree literally across exact offers. Reported pin counts
must also agree, including unknown versus known. If all reported counts are
unknown, they remain unknown; no pinout is inferred. No manufacturer aliases,
package equivalences, or metadata filling are introduced. This conservative rule
can refuse catalog rows that need additional evidence to reconcile.

Fresh MPN acquisition raises the existing `SourcingError` for incomplete or
conflicting identity metadata before downloads, asset generation, or entry
persistence for a chosen identity. Compatible offers retain the existing LCSC
preference. Secondary supplier-code resolution must agree with the requested MPN
and selected identity. A failed secondary provider lookup logs its existing
operation context and returns no code instead of silently swallowing the error.

Fresh datasheet lookup rejects mismatched MPN rows from both exact lookup and a
supplied LCSC code. It refuses conflicting identities before HTTP. Standalone
ambiguity returns `None` with a diagnostic. The additive keyword-only
`expected_candidate` argument constrains an acquisition requery; conflicting
fresh results raise `SourcingError`, so acquisition cannot continue generating
assets. Existing local documents are returned unchanged and are not relabeled as
verified. The downloader's HTTP, redirect, PDF detection, and retry behavior was
not rebuilt.

CLI and MCP exact routes expose separate exact offers. CLI exact text now includes
manufacturer, provider ID, package, and reported pin count; JSON/MCP retain complete
fields. Invalid CLI input uses existing stderr/exit-2 handling; MCP uses its
existing error dictionary convention. CLI query classification and general keyword
and provider-specific search remain unchanged. Public lookup names and the
`list[PartCandidate]` shape remain unchanged.

## Exact R2a files

| File | Reason |
| --- | --- |
| `src/sourcing/identity.py` | Add small shared conservative MPN filtering and reported-identity checks. |
| `src/sourcing/aggregator.py` | Validate, filter exactly, preserve all offers, and retain stable stock ordering. |
| `src/bom/generator.py` | Remove explicit-MPN substitution; report unresolved identities and rank only compatible exact offers. |
| `src/library/acquire.py` | Check identity before supplier preference, code resolution, downloads, and asset generation. |
| `src/library/datasheet.py` | Reject wrong-MPN URLs, check identity agreement, and constrain acquisition requeries. |
| `src/cli/_legacy_main.py` | Validate input and expose identity fields in exact text output. |
| `src/mcp_server/server.py` | Correct the exact-lookup contract documentation. |
| `tests/test_exact_mpn.py` | Add mocked lookup, offer preservation, Unicode, wrapper, CLI/MCP, BOM, acquisition, and datasheet regressions. |
| `tests/test_sourcing_aggregator.py` | Replace the obsolete NE555/deduplication expectation with two exact LM358 supplier offers. |
| `tests/test_library_acquire.py` | Supply explicit synthetic identity metadata and mock provider boundaries for existing acquisition behaviors. |
| `tests/test_library_datasheet.py` | Supply explicit synthetic identity metadata and isolate existing HTTP tests from provider lookup. |
| `docs/exact-mpn-lookup.md` | Document comparison, offers, caller selection, invalid/empty outcomes, and qualification limits. |
| `docs/CLI.md` | Link source-command behavior to the exact lookup contract. |
| `docs/MCP_SERVER.md` | Replace the MPN-only deduplication promise with separate offers. |
| `R2a-HANDOFF.md` | Record this review handoff and verification evidence. |

Changed Python files also contain mechanical Ruff corrections: import ordering,
unused imports in affected implementation files, and expansion of one inherited
one-line conditional. No engineering thresholds or renderer behavior changed.
`src/sourcing/__init__.py` is unchanged; regression tests exercise its existing
public re-export. All existing CLI function ASTs except `cmd_source` match the
initial working tree, including R1 build/release refusal handlers.

## Test-first reproduction

Product code remained inherited until the final reproduction completed:

1. `reproduce.log/xml` stopped at collection because the new parameter used
   pytest's reserved name `request`: one collection error, exit 2.
2. Renaming it also accidentally renamed an HTTP response fixture keyword.
   `reproduce-corrected.log/xml` retained 42 failures, 5 passes, and 6 fixture setup
   errors, exit 1. These fixture errors were corrected before implementation.
3. `reproduce-final.log/xml` ran all initial cases: **46 failed, 7 passed**, exit 1,
   in 2.66 seconds. This is the valid before-repair result.

The failures demonstrated wrong-MPN results, discarded supplier offers, invalid
requests reaching the wrong code paths, BOM substitution, arbitrary acquisition
selection reaching forbidden boundaries, secondary-code identity conflicts, and
wrong/conflicting datasheet URL downloads. Passing controls included permitted
case/outer whitespace, ordinary keyword suggestions, compatible supplier preference,
and preservation of an existing local document.

`reproduction-tests.py`, `before/`, and the recorded regression transaction plans
retain the reproduction source and inherited implementation. Additional focused
checks cover requery conflicts, incomplete single-offer identity, compatible BOM
ranking, CLI text fields, and separate provider keyword search. The parameter-name
mistake suggests one local test-writing rule: avoid pytest's reserved `request`
name in parametrization and keep HTTP `request=` keywords unchanged during renames.

## Commands and results

Evidence is retained under
[`local/dev-verify/r2a-exact-lookup/`](local/dev-verify/r2a-exact-lookup/).
[`verification-commands.txt`](local/dev-verify/r2a-exact-lookup/verification-commands.txt)
contains exact executed commands. Each `*.command.json` records absolute arguments,
working directory, process-local setup, timeout, timestamps, and child exit code.
Raw logs and JUnit XML remain separate for every attempt. Commands used the normal
`pyproject.toml` configuration and conftest, without network opt-in, custom markers,
or deselection overrides.

| Check | Exact command source and principal arguments | Outcome |
| --- | --- | --- |
| Valid pre-repair reproduction | `reproduce-final.command.json`: `-m pytest tests/test_exact_mpn.py tests/test_sourcing_aggregator.py::test_find_part_by_mpn_preserves_exact_offers -q` | FAIL as expected: 46 failed, 7 passed; exit 1. |
| Initial repaired lookup/caller regressions | `repaired.command.json`: `-m pytest tests/test_exact_mpn.py tests/test_sourcing_aggregator.py -q` | PASS: 58 passed; exit 0. |
| Broad affected callers | `callers.command.json`: exact tests, sourcing aggregator, library acquisition/datasheet, BOM, CLI, and MCP files | FAIL overall: 119 passed, 1 inherited MCP Freerouting failure, 14 deselected; exit 1. |
| Final focused behaviors | `focused-final.command.json`: exact tests, sourcing aggregator, acquisition/datasheet, BOM, and existing MCP lookup node | PASS: 86 passed, 2 deselected; exit 0. The two inherited network-marked cases remain normally deselected. New mocked MCP coverage passes. |
| R1 and transaction preservation | `preservation.command.json`: `-m pytest tests/test_release_refusal.py tests/test_transactions.py -q` | PASS: 103 passed, 1 existing symlink-permission skip; exit 0. |
| Initial changed-file Ruff | `ruff-initial.command.json` | FAIL: 15 findings, including inherited import/unused-import/one-line-conditional findings; exit 1. |
| Final changed-file Ruff | `ruff-final.command.json`: all 11 changed Python files | PASS: all checks passed; exit 0. |
| Tracked whitespace | `diff-check.command.json`: `git diff --check` | PASS: exit 0; existing LF/CRLF conversion warnings only. |
| One phase-end full default offline suite | `full.command.json`: `-m pytest --basetemp=C:/Users/mm2ma/Projects/L2B/Logic2Board-v2/local/dev-verify/r2a-exact-lookup/full-run/tmp --junitxml=C:/Users/mm2ma/Projects/L2B/Logic2Board-v2/local/dev-verify/r2a-exact-lookup/full.xml` | FAIL overall: 869 passed, 10 failed, 3 setup errors, 5 skipped, 52 deselected; exit 1; 179.01 seconds. |
| Parsed R1 comparison | `.venv/Scripts/python.exe local/dev-verify/r2a-exact-lookup/compare_results.py` | PASS: no changed existing outcomes or skip reasons; exit 0. |
| SHA-256 preservation | `post-full-preservation.json` | PASS: no unexpected changed/missing initial entry, no added file in older evidence, and no source/test change during the full run. |

No full suite rerun was used to obtain a different result. Product code and tests
were frozen before this run. Raw final summary:

```text
= 10 failed, 869 passed, 5 skipped, 52 deselected, 3 errors in 179.01s (0:02:59) =
```

## Full-suite comparison with R1

[`full-comparison.json`](local/dev-verify/r2a-exact-lookup/full-comparison.json)
compares the final XML with
`local/dev-verify/r1-release-refusal/full-reviewed.xml` and uses the saved logs for
deselection counts. The only mapped rename is
`tests.test_sourcing_aggregator::test_find_part_by_mpn_deduplication` to
`tests.test_sourcing_aggregator::test_find_part_by_mpn_preserves_exact_offers`.
Its old wrong-MPN/deduplication assertions intentionally change.

| Outcome | R1 | R2a |
| --- | ---: | ---: |
| Passed | 806 | 869 |
| Failed | 10 | 10 |
| Setup errors | 3 | 3 |
| Skipped | 5 | 5 |
| Deselected | 52 | 52 |
| Selected | 824 | 887 |

All 63 added selected cases pass. No existing selected node was removed after
mapping. Every existing selected node has the same outcome. Skip nodes and full
skip reasons match. JUnit does not enumerate deselected nodes; their unchanged
count comes from logs, with unchanged marker definitions/configuration. Deselected
integrations are not claimed as passes.

All 87 transaction cases pass, with its separate symlink case skipped. All 16 R1
refusal cases pass. The outside-checkout CLI/service test passes. The retained
failures are:

| Test | Retained cause |
| --- | --- |
| `test_architectural_unification.py::test_simulate_produces_distinct_ic_results` | ngspice cannot load. |
| `test_evidence.py::test_cross_check_legacy_create_evidence_manifest_matches_nodejs` | The legacy comparison references a historical Linux module path. |
| `test_freerouting.py::test_run_freerouting_mocked_timeout` | The Windows `os` module has no `getpgid`. |
| `test_mcp_server.py::test_run_freerouting_execution` | The core interpreter has no usable `pcbnew.LoadBoard`. |
| `test_phase27j_s6_oracles.py::test_gate5_clean_demos_and_bad_fixture_fails` | Real native ERC returns FAIL, including footprint-library warnings. |
| `test_phase_26_bringup.py::test_extract_bench_targets_buck_3v3` | ngspice failure leaves simulation deferred. |
| `test_phases_22_to_25_ground_truth.py::test_d1_unqualified_renderer_cross_check_and_spice` | Subsequent SPICE assertions fail after renderer/export checks. |
| `test_phases_22_to_25_ground_truth.py::test_d8_d9_doc_sync_and_import_contracts` | Historical documentation metrics drift. |
| `test_specctra.py::test_export_dsn_creates_valid_specctra` | No usable `pcbnew.LoadBoard` in the core interpreter. |
| `test_specctra.py::test_import_ses_creates_routed_board` | The same native binding boundary remains. |

The three unchanged setup errors are
`test_phase27j_s5_mutation.py::test_mutation_suite_control_and_attribution`,
`test_phases_22_to_25_ground_truth.py::test_d1_kicad_cli_pcb_drc_demo_specs`, and
`test_phases_22_to_25_ground_truth.py::test_d2_mutation_testing_harness`. Their
routed baseline still fails real ERC/DRC gates, including shorts, crossings,
solder-mask bridges, and unconnected items. No gate or fixture was weakened.

## Preservation, resources, and execution limits

The initial status, complete binary diff, empty index diff, accepted-file copies,
and 18,510-entry SHA-256 inventory are retained. After the full run, 18,499 initial
entries are unchanged and exactly 11 intended pre-existing files differ. The three
new implementation/test/contract files and this handoff are intentional additions.
The inventory includes 1,371 earlier database artifacts and 15 immutable fixture
files; their hashes remain unchanged. The user's `.agents/agents.md`, tracked
missing U+E606 zero-byte filename, and unrelated encoded untracked filename remain
in their original states. All older verification evidence, retained knowledge
artifacts represented by the inventory, and R1 code are preserved. Shared accepted
CLI/document changes receive only the documented R2a additions.

Source/document edits used the existing atomic transaction engine with expected
hashes. Text previews, plans, and apply results are retained in this evidence
folder. The existing `preview_mutation` API previews PCB moves, so Python/document
edits use recorded textual previews rather than invoking an unrelated design move.
No design artifact or transaction implementation was edited.

All shell work used `exec_command`, explicit permitted C: working directories, and
`sandbox_permissions="require_escalated"`. The first three read-only inspections
left shell/login at tool defaults. Every write and verification call explicitly
selected Windows PowerShell and `login=False`. No forbidden-volume access or
rejected approval was observed. The existing `.venv` was reused. Test setup used the guide's
process-local offline flags and existing native-tool paths; no activation script,
execution-policy change, dependency/tool/model installation, or native integration
setup occurred. New sourcing and HTTP tests use mocked boundaries. No credentials
were inspected by the agent, and no live-provider result is claimed.

TEMP/TMP used this fresh, containment-checked outside-checkout scratch:
`C:/Users/mm2ma/Projects/L2B/l2b-k6-temp/r2a-cb629a3d296e484082eccbe41e924ccc`.
Every existing ancestor was checked for reparse points before creation. No old
scratch root was reused or deleted. New evidence and owned test/transaction
artifacts remain intentionally under `local/dev-verify/r2a-exact-lookup/`.
Bounded pytest subprocesses finished; no test server or persistent service was
started. Pytest commands had a 900-second timeout and checks a 60-second timeout.
No cleanup removed uploads, archives, datasheets, or previous evidence.

Lookup retains O(n) candidate storage and uses O(n log n) stock sorting for the
returned provider rows, as before. It now retains all exact offers rather than
only one per MPN. Existing per-provider query limits remain. No new dependency,
cache, database schema, package-size target, or performance claim is introduced.

## Remaining qualification and review boundary

Exact text matching and reported-identity agreement do not establish correct
manufacturer/package equivalence, pinouts, ratings, package geometry, dimensions,
datasheet revision/applicability, safe generic component profiles, live-provider
accuracy, or fabrication qualification. Unknown values remain unknown. Provider
search limits mean an empty lookup does not prove a part unavailable everywhere.

The library index remains MPN-keyed and case-insensitive. Existing entries can be
returned before fresh sourcing, and datasheet/extraction paths remain MPN-based.
Existing documents are reused without verification. Sourcing cache schemas are
unchanged. No-candidate acquisition can still follow its existing unqualified
skeleton path. These cache/library/profile limitations require separate work.
Downloader redirect policy, parser isolation, file-size limits, document revision,
and applicability verification also remain separate work.

Linux behavior, live-provider accuracy, and physical validation remain
UNDETERMINED. Closing those gaps requires separately authorized validation, not a
change to R2a's matching rule. The agreed future target remains
“software-qualified hardware design flow, without physical validation.” Physical
validation is outside that claim. R1 remains unconditionally closed.

Stop here for review of the uncommitted R2a working tree. No next milestone has
been started.
