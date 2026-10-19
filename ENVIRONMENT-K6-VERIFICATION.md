# Windows environment and K1-K6 verification — 19 October 2026

K1-K6 focused behavior is verified. The full Windows suite is **not green**.
No K7 work, model/OCR downloads, KiCad replacement, global Python/PATH/Git changes,
PR merge, force push, or remote history rewrite is part of this work.

## Environment and reproducible setup

Workspace: `C:/Users/mm2ma/Projects/L2B/Logic2Board-v2`.

| Component | Actual version / executable |
| --- | --- |
| Core Python | CPython 3.12.14, AMD64, `.venv/Scripts/python.exe` |
| Existing base Python | `C:/Users/mm2ma/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe` |
| pip | 25.0.1, `.venv/Scripts/python.exe -m pip` |
| uv | 0.13.1, `.venv/Scripts/uv.exe` |
| pytest | 9.1.1 |
| Git | 2.55.0.windows.3, `C:/Program Files/Git/cmd/git.exe` |
| KiCad CLI | 10.0.5, `C:/Users/mm2ma/AppData/Local/Programs/KiCad/10.0/bin/kicad-cli.exe` |
| Native KiCad Python | CPython 3.11.5, AMD64, `C:/Users/mm2ma/AppData/Local/Programs/KiCad/10.0/bin/python.exe` |
| pcbnew | 10.0.5-rc1, KiCad `bin/Lib/site-packages/pcbnew.py` and its installed native extension |

The core venv has `include-system-site-packages = false`. It uses no former temporary
pytest dependency directory. Core Python cannot import pcbnew; KiCad Python imports
it successfully. The CPython 3.11 extension is not ABI compatible with CPython 3.12.
No substitute PyPI pcbnew was installed. Native load/export/fill/save/reload runs in
KiCad's own interpreter without installing the >=3.12 project there. Native CLI
integration runs from the core venv with an explicit executable, library directories
and project-local log setting. The installed symbol and footprint directories exist;
older gate failures still include library-table/footprint lookup and electrical or
unrouted violations. No gate was suppressed or native library/config installation changed.

See [the PowerShell guide](docs/windows-development.md) and
[scripts/setup-windows.ps1](scripts/setup-windows.ps1). The tested setup command is:

```powershell
. .\scripts\setup-windows.ps1 -Python 'C:\Users\mm2ma\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' -KiCadRoot 'C:\Users\mm2ma\AppData\Local\Programs\KiCad\10.0'
. .\.venv\Scripts\Activate.ps1
python -m pip check
```

`uv.lock` was regenerated with uv 0.13.1 and verified by `uv sync --locked --extra dev
--inexact --python .venv/Scripts/python.exe` (exit 0). PyYAML is declared directly;
a pip-compatible dev extra supplements the existing dev group. The stale lock now
contains pytest-xdist. Torch, sentence-transformers and einops are an explicit
`retrieval` extra. The lock preserves the existing CPU torch index and contains no
NVIDIA/CUDA packages. Core K1-K6 development installs no ML stack or model weights.
The lock contains optional feature resolutions, but resolving them does not install
them. `--inexact` retains bootstrap pip/uv; project dependencies still use the lock.

Key installed packages: pydantic 2.14.1, PyYAML 6.0.3, httpx 0.28.1, mcp 2.3.0,
pypdf 6.20.1, PyMuPDF 1.28.2, sqlite-vec 0.1.9, PySpice 1.5.
Final `pip check`: exit 0, `No broken requirements found.`

Process PATH was filtered to C: for discovery/execution. The setup enables UTF-8,
clears PYTHONPATH, disables model downloads, and puts caches/logs under ignored
`local/dev-verify`. A sibling C: directory, `C:/Users/mm2ma/Projects/L2B/l2b-k6-temp`,
is used for disposable tests that must run outside the checkout. Its temporary
children are removed by their native TemporaryDirectory lifecycle. E:/F: were not
inspected or touched. No sandbox/Node tool launcher or disk troubleshooting was used.

## Git recovery and preservation

Connected GitHub plugin verified private repository `m4g3shw4r/Logic2Board-v2`, push
permission, default `main`, and base `26da294fdc7440a6632b6ad6f93255db93e28711`.
The exported `.git` retained HEAD, index, refs and reflogs but lacked objects.
Before source changes, 343 intended/source/protected files were SHA-256 inventoried
and the original Git metadata was copied to ignored
`local/dev-verify/git-metadata-before` with symlinks preserved rather than followed.

`git init` completed the existing metadata and `git fetch origin` restored remote
objects without checking files over the working tree, resetting or cleaning it.
The pre-existing HEAD/index matched GitHub main. `git fsck --full --no-reflogs`
exits 0. Full fsck additionally identifies historical reflog object
`e1717e89ac70033d9c10105a87ea27e31b8846b7`, already absent from the export; an exact
SHA fetch was rejected by GitHub as `not our ref`. Its reflog metadata remains
preserved and backed up; no recoverable local history was deleted. This is a
reachable-history recovery, not a claim that the missing historical object exists.

The dedicated branch is `codex/windows-k6-reproducible`, based on verified main.
It was established through Git branch/ref operations without a working-tree checkout.
Existing usable Git author identity matched the remote history; no identity was
invented and global Git configuration was unchanged.

The pre-existing export has one unrelated zero-byte filename encoding discrepancy:
tracked U+E606 appears deleted and an unrelated encoded filename appears untracked.
Both were excluded from staging; the remote tracked entry remains in the commit.
All intended paths are staged explicitly. No bulk deletions, local/k5, local/k6,
local/dev-verify, books, managed originals, extraction DBs, transaction payloads,
recovery backups, .venv, caches or raw logs are included. Existing tracked baseline
metadata is preserved. Legacy CLI code is retained in `_legacy_main.py`; comparison
against main found only the six-line catalog hook besides the dispatcher split.

## Actual verification

All pytest runs retained normal pyproject configuration and conftest. No assertions,
markers or gates were weakened. Existing `not network` default exclusion is intact.
The full runs set HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE, unset distributor credentials
and opt-in flags, and set HTTP/HTTPS/ALL proxies to closed local port 127.0.0.1:9.
Existing unmarked live tests fail against that closed proxy rather than call live
services. No books, distributor results or model weights were fetched during tests.

| Check | Exit | Actual result |
| --- | --- | --- |
| Initial focused matrix | 1 | 222 passed, 1 failed in 56.85s; TEMP was incorrectly inside checkout |
| Initial full default suite | 1 | 689 passed, 68 failed, 10 skipped, 5 deselected, 9 setup errors; 291.64s |
| Final focused matrix | 0 | **223 passed**, 0 failed/skipped/deselected/errors; 60.82s |
| Final full default suite | 1 | **706 passed, 57 failed, 8 skipped, 5 deselected, 6 setup errors**; 332.89s |
| Native CLI + config | 0 | **6 passed**; 8.99s, real native DRC/netlist + fixture integrity |
| KiCad-native Python probe | 0 | Real load, DSN export, zone fill, save, reload; source hash unchanged |
| Installed l2b lifecycle | 0 | 21 console commands from unrelated C: cwd, PYTHONPATH removed |
| K4 synthetic evaluation | 0 | 36 cases; 12 correct/12 expected/12 actual; 24 abstentions; all error counts zero |
| K6 retained-source replay | 0 | 10/10 target + context access complete; 24/24 exact locators |
| Dependency check | 0 | No broken requirements found |
| Git reachable object check | 0 | `git fsck --full --no-reflogs` |

The focused matrix command is exactly:

```powershell
python -m pytest tests/test_source_windows.py tests/test_k5_pilot.py tests/test_candidate_proposals.py tests/test_knowledge_candidates.py tests/test_document_catalog.py tests/test_document_navigation.py tests/test_knowledge_extractors.py tests/test_pytest_infrastructure.py tests/test_knowledge_expr.py -q --basetemp=local/dev-verify/focused-final-tmp --junitxml=local/dev-verify/focused-final.xml
```

Final default command:

```powershell
python -m pytest --basetemp=local/dev-verify/full-final-tmp --junitxml=local/dev-verify/full-final.xml
```

Native and public integration commands:

```powershell
python -m pytest tests/test_kicad_configuration.py tests/test_kicad_cli.py -q --basetemp=local/dev-verify/native-cli-tmp --junitxml=local/dev-verify/native-cli.xml
& 'C:/Users/mm2ma/AppData/Local/Programs/KiCad/10.0/bin/python.exe' scripts/native-kicad-smoke.py --source "$PWD/tests/fixtures/kicad/synthetic/pair.kicad_pcb" --work-dir "$PWD/local/dev-verify/native"
python scripts/verify-installed-cli.py --temp-root 'C:/Users/mm2ma/Projects/L2B/l2b-k6-temp'
python -m src.knowledge.proposal_evaluation --corpus tests/k4_evaluation.json
python docs/K6-replay.py --manifest "$PWD/local/k5/annotations.frozen.json" --library "$PWD/local/k5/library" --baseline "$PWD/local/k5/results.json"
```

The installed probe covers add/deduplicate/list/show/edit, extraction/outline/search/
read, proposal preview/store/reuse, candidate show/validate, and generated PDF page
89 windows. Only its disposable library receives two synthetic candidates; neither
is production eligible. Existing K6 subprocess tests actively block PDF/ML/vector/
engineering imports, sockets, connections and DNS during stored navigation, and
forbid registration/extraction. They pass in the final focused and default runs.

## K4 and retained K5 -> K6 evidence

K4 producer version 1, its grammar, 1..32 page interface and synthetic corpus are
byte-identical to the pre-work inventory. Synthetic precision and recall are both
12/12. This does not establish real-prose recognition or engineering understanding.

K6 reused `local/k5/annotations.frozen.json`, `local/k5/library`, and
`local/k5/results.json` with explicit paths and existing extraction IDs. It did not
register, extract, regenerate labels, invoke the producer, write candidates or
promote knowledge. New report: ignored `local/dev-verify/k6-replay.json`.

Frozen annotation SHA-256:
`eb70fbe48cec326a084f2d9b6cbe6a9e9af8e6258937171f74bb130ae927bd7f`.

Selected pages: 6, 7, 8, 9, 11, 17, 23, **38, 39, 89**. All ten targets and existing
requested contexts complete, all 24 exact annotation locators represented and
matched. Returned windows total 30 units / 76,924 Unicode code points, including
repeated neighbors; exact annotation reads return another 8,065 code points.
No resource-truncated window. First/last probes for both documents identify real
start/end boundaries; Morrison pages 1 and 2 remain explicit no-text entries.
All original integrity checks pass. Retained-library database hash before/after:
`a61997f23b3f676903219fe0581b2cf62ca09df3b6e99d0f041af6d268650f88`.
Candidate tables remain absent. All 70 protected fingerprints still match, including
retained K5 sources/reports/library, fixture files, seed/legacy data, K4 source/corpus.
Historical K1-K6 handoffs and frozen reports were not silently rewritten.

## Remaining limitations and coverage categories

The final full suite collected 782 items, selected 777, and had zero collection
errors. Its six errors are runtime setup errors in legacy embedding/search fixtures
because the optional transformers/model subsystem is intentionally not provisioned.
Missing model weights were not downloaded or replaced with fake embeddings.

The 57 failures are not all missing dependencies. They include Windows absolute-path
rejection in older transaction/conversion APIs, Linux-only process/mock assumptions,
legacy Node oracle paths referring to an unavailable Linux checkout, proposal/
simulation expectations without a compatible configured ngspice runtime, real
unrouted/electrical/native library-table gate failures, documentation metric drift,
and unmarked live-network tests blocked as required. The installed KiCad has its
private `bin/ngspice.dll`; PySpice 1.5 fails its default DLL lookup and no supported
resource/library adapter was asserted for that private DLL. Java/Freerouting were
not found by existing test discovery. The Linux-oriented Specctra proxy does not
supply pcbnew to the >=3.12 Windows venv, so full project autorouting remains
unsupported even though the separate native interpreter probe passes.
These older subsystems were not redesigned and their failures were not hidden.
No clean hardware/ERC/DRC, full-suite success, model accuracy, or K7 result is claimed.

Final full-suite failure/setup-error counts by file:

| Test module | Failures + setup errors |
| --- | --- |
| tests.test_architectural_unification | 1 |
| tests.test_cli | 4 |
| tests.test_easyeda_converter | 4 |
| tests.test_emit | 3 |
| tests.test_end_to_end | 4 |
| tests.test_evidence | 4 |
| tests.test_fabs | 2 |
| tests.test_freerouting | 1 |
| tests.test_knowledge_conflicts | 2 |
| tests.test_knowledge_ingest | 3 |
| tests.test_knowledge_search | 6 |
| tests.test_knowledge_update | 2 |
| tests.test_mcp_server | 2 |
| tests.test_phase27j_s5_mutation | 1 |
| tests.test_phase27j_s6_oracles | 1 |
| tests.test_phase_26_bringup | 1 |
| tests.test_phases_22_to_25_ground_truth | 4 |
| tests.test_propose_simulate | 1 |
| tests.test_sourcing_easyeda | 2 |
| tests.test_sourcing_lcsc | 2 |
| tests.test_specctra | 2 |
| tests.test_transactions | 11 |

Skipped (8, separate from failures/errors):

- `tests.test_cli::test_cli_source_json`: No API keys
- `tests.test_cli::test_cli_convert`: Network tests disabled
- `tests.test_freerouting::test_real_freerouting_execution_with_jar`: Real Freerouting JAR or Java not found
- `tests.test_phase27j_s7_s8_physical::test_spice_physical_perturbations`: ngspice not available
- `tests.test_sourcing_digikey::test_digikey_search_live`: DIGIKEY_CLIENT_ID not configured
- `tests.test_sourcing_mouser::test_mouser_search_live`: MOUSER_API_KEY is not configured or unapproved
- `tests.test_specctra::test_roundtrip_routing_full_cycle`: Freerouting JAR or Java unavailable
- `tests.test_transactions::test_path_confinement_rejects_symlinks`: Symlink creation not permitted in this environment

Deselected by the unchanged network marker (5): vision-model health, Eagle import,
fab package, live acquisition routing through EasyEDA, and Octopart live search.
No Linux execution, GPU/model/OCR processing, K7, live distributor/model access,
production candidate storage or knowledge promotion was executed.

## Evidence and publication receipt

Raw output and JUnit files are retained locally under ignored `local/dev-verify`:
`setup-final.log`, `focused.log`, `focused-final.log/xml`, `full.log/xml`,
`full-final.log/xml`, `full-final-failures.json`, `native-cli.log/xml`,
`native-bindings.log`, `installed-cli.json`, `k4-evaluation.json`, `k6-replay.json`,
`before.json`, `protected-after.json`, and `tracked-diff.patch`.
Only summary evidence and source/configuration are published, never those payloads.

The final commit SHA, PR URL, verified remote/base, and exact final working-tree
status are recorded after publication in ignored
`local/dev-verify/PUBLICATION-HANDOFF.md` and the chat response. That receipt avoids
pretending a committed file can contain its own final commit SHA. Main is not merged.
