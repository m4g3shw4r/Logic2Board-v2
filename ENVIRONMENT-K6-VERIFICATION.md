# Windows environment verification — 19 October 2026

## Current refresh and publication scope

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
