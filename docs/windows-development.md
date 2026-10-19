# Windows core development through K6

This route was exercised from ordinary Windows PowerShell on 19 October 2026.
It reuses this checkout's isolated CPython 3.12.14 `.venv`, with uv 0.13.1.
It does not require the Codex application to run or a Codex-specific path in the
commands. The existing venv still depends on its existing base interpreter files;
creating a new environment from an independently installed CPython 3.12 remains
unverified. Do not substitute KiCad's Python 3.11 interpreter.

## 1. Configure the current session

Run these commands directly at the PowerShell prompt. They do not execute `.ps1`
files or change execution policy. Paths and environment changes are process-local.
Only C: is used; optional native provisioning and global changes are outside scope.

```powershell
$root = 'C:\Users\mm2ma\Projects\L2B\Logic2Board-v2'
Set-Location -LiteralPath $root
$venv = Join-Path $root '.venv'
$py = Join-Path $venv 'Scripts\python.exe'
$uv = Join-Path $venv 'Scripts\uv.exe'
$env:PATH = (($env:PATH -split ';' | Where-Object { $_ -match '^C:\\' }) -join ';')
$env:VIRTUAL_ENV = $venv
$env:PATH = "$venv\Scripts;$env:PATH"
$env:PYTHONPATH = $null
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONUTF8 = '1'
$env:UV_PYTHON_DOWNLOADS = 'never'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:UV_CACHE_DIR = "$root\local\dev-verify\uv-cache"
$env:PIP_CACHE_DIR = "$root\local\dev-verify\pip-cache"
$env:TEMP = 'C:\Users\mm2ma\Projects\L2B\l2b-k6-temp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:UV_CACHE_DIR,$env:PIP_CACHE_DIR,$env:TEMP | Out-Null
```

The temporary directory is outside the checkout but inside the authorized C:
workspace, because some tests assert working-directory independence. Do not reuse
test `--basetemp` directories for personal data; pytest owns and recreates them.

## 2. Synchronize pinned dependencies

Synchronization is separate from session activation. Repeat it when dependency
metadata changes; activation alone needs no package installation.

```powershell
& $py --version
& $uv --version
& $uv sync --locked --extra dev --inexact --python $py
if ($LASTEXITCODE) { throw 'Dependency synchronization failed.' }
& $uv lock --check --offline --python $py
if ($LASTEXITCODE) { throw 'Lock consistency check failed.' }
& $py -m pip check
if ($LASTEXITCODE) { throw 'Installed dependencies are inconsistent.' }
& "$venv\Scripts\l2b.exe" kb docs --help
```

`uv.lock` pins the dependency graph, including optional features. `--inexact`
retains bootstrap pip/uv and any extra installed packages; it does not remove
unexpected packages. The checked environment contains no Torch, transformers,
sentence-transformers, or model weights. Do not request `--all-extras` or the
`retrieval` extra for core development. NumPy and jsonschema are declared directly
because the code/tests already import them; their existing locked versions remain
unchanged. The existing CPU-only torch index is retained for optional provisioning.

Where local-script policy permits execution, `scripts/setup-windows.ps1` performs
synchronization, bootstrapping pinned uv only if it is missing or has the wrong
version. A missing venv requires an explicit `-Python` C: CPython 3.12 x64 path.
`scripts/activate-windows.ps1` configures the session without installing packages.
Both share C: containment/reparse checks in `scripts/windows-paths.ps1`.
Windows PowerShell 5.1 currently has effective `Restricted` policy. The user chose
to retain it, so the wrappers remain blocked there. Do not change policy or invoke
an execution-policy bypass. Use the directly entered session commands above.

## 3. Configure existing native tools

```powershell
$kicad = 'C:\Users\mm2ma\AppData\Local\Programs\KiCad\10.0'
$env:L2B_KICAD_CLI = "$kicad\bin\kicad-cli.exe"
$env:L2B_KICAD_PYTHON = "$kicad\bin\python.exe"
$env:KICAD10_SYMBOL_DIR = "$kicad\share\kicad\symbols"
$env:KICAD10_FOOTPRINT_DIR = "$kicad\share\kicad\footprints"
$env:L2B_KICAD_LOG_FILE = "$root\local\dev-verify\kicad-cli.log"
$env:L2B_JAVA = 'C:\Program Files\Java\jdk-21\bin\java.exe'
$env:FREEROUTING_JAR = $null
$env:PATH = "$venv\Scripts;$kicad\bin;C:\Program Files\Java\jdk-21\bin;$env:PATH"
& $env:L2B_KICAD_CLI --version
& $env:L2B_KICAD_PYTHON -c 'import sys,pcbnew; print(sys.version); print(pcbnew.GetBuildVersion())'
& $env:L2B_JAVA -version
```

Verified: KiCad CLI 10.0.5; native Python 3.11.5 AMD64; pcbnew 10.0.5-rc1;
Java 21.0.8. The CPython 3.11 native extension is incompatible with core Python
3.12. Never install PyPI pcbnew or inject KiCad site-packages into the core venv.
The native interpreter is an explicit separate execution route, not an in-process
routing adapter. No Freerouting JAR was found in the inspected C: locations.
KiCad ships a private ngspice DLL; no compatible PySpice integration is established.
Do not repurpose it or claim simulation/autorouting passes. Additional native
provisioning requires a reviewed component/version/source/license/size/check plan
and approval before download or installation.

## 4. Verify supported capabilities

```powershell
& $py -m pytest tests/test_kicad_configuration.py tests/test_kicad_cli.py -q --basetemp=local/dev-verify/manual-native
& $env:L2B_KICAD_PYTHON scripts/native-kicad-smoke.py --source "$root/tests/fixtures/kicad/synthetic/pair.kicad_pcb" --work-dir "$root/local/dev-verify/manual-native-bindings"
& $py -m pytest tests/test_source_windows.py tests/test_k5_pilot.py tests/test_candidate_proposals.py tests/test_knowledge_candidates.py tests/test_document_catalog.py tests/test_document_navigation.py tests/test_knowledge_extractors.py tests/test_knowledge_expr.py -q --basetemp=local/dev-verify/manual-core
& $py -m pytest tests/test_pytest_infrastructure.py tests/test_windows_environment.py -q --basetemp=local/dev-verify/manual-infrastructure
```

User-run application checks: 209 passed; native CLI/config: 6 passed; native
load/export/fill/save/reload passed with the source hash unchanged. After fixing the
child proxy port, agent-run infrastructure plus the isolated simulation-failure
unit test: 20 passed, 1 skipped. The skipped ordinary-shell activation test reports
the retained `Restricted` policy explicitly. Duplicate image-handler warnings from
KiCad did not prevent the native probe from passing.

## Selection, offline boundaries, and remaining defects

Default pytest excludes `network` and `retrieval`. These are capability selections,
not a claim that those integrations pass. Selecting live tests also requires
`--allow-network`; no live tests were authorized or run in this refresh. Retrieval
requires the optional extra plus separately provisioned model weights/data. Native
KiCad and simulation markers identify integrations; they are not blanket-skipped
by the default selection. Missing prerequisites or genuine native gate failures
remain visible. Preserve assertions and immutable fixtures.

For default tests, conftest blocks external socket/DNS access in the pytest process
and directs child HTTP clients to an explicit loopback proxy. The guard test
intercepts the socket boundary before any connection. Port 9 is explicit; port 0
must not be used because HTTPX normalizes it to default HTTP port 80. Arbitrary
non-HTTP child networking is not an OS sandbox, and proxy settings are not proof
that every possible external program is confined. Repository live HTTP paths are
marked for explicit selection. Do not add unmarked external-service calls.

A later broad check is `& $py -m pytest --basetemp=local/dev-verify/full-tmp` with
normal conftest/configuration. It was not rerun for this narrow publication fix.
The last full baseline was 706 passed, 57 failed, 6 setup errors, 8 skipped,
5 deselected, before the current selection changes. It is historical evidence,
not the current full-suite verdict. See ENVIRONMENT-K6-VERIFICATION.md for categories.

Windows transaction path policy, synthesis/routing/release behavior, electrical
checks, and export defects were not repaired. K4 producer version 1 and frozen
K5/K6 evidence remain unchanged. No retained-library replay, source registration,
extraction, model loading, candidate writes, or knowledge promotion occurred in
this refresh. Linux and clean wheel installation remain UNDETERMINED.
