# Reproducible Windows development through K6

Python >=3.12, 64 bit is required for the project. Use an explicit existing C: interpreter.
The verified core environment uses CPython 3.12.14. Run from the checkout in PowerShell:

```powershell
# Substitute your own installed C: Python and KiCad directory when necessary.
. .\scripts\setup-windows.ps1 -Python 'C:\Users\mm2ma\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' -KiCadRoot 'C:\Users\mm2ma\AppData\Local\Programs\KiCad\10.0'
. .\.venv\Scripts\Activate.ps1
python -m pip check
l2b kb docs --help
```

The script filters process PATH to C:, keeps dependency caches and logs in ignored
`local/dev-verify`, clears PYTHONPATH, enables process-local UTF-8 output, and disables model downloads. It makes no global
configuration change. Its temporary directory is a sibling of the checkout inside
the C: L2B workspace, so cwd-independence tests really execute outside the checkout.
Environment variables set by dot-sourcing apply to this shell and its children only.
Do not use a Python installed on another drive for this scoped route.

`uv.lock` is the authoritative resolved dependency graph, including optional features.
Bootstrap uv 0.13.1 and use `uv sync --locked --extra dev --inexact` as above.
`--inexact` retains the pip/uv bootstrap tools; project dependencies remain locked.
The dev extra also supports `python -m pip install -e ".[dev]"`, but that command alone
is not a locked install. PyYAML is now declared directly. Torch, sentence-transformers
and einops are in the explicit `retrieval` extra; CPU torch remains mapped to the
existing CPU index in the lock. They are not installed for K1-K6 source navigation.
No model weights are provisioned. Legacy embedding/search integration tests need
that extra and a separately provisioned compatible local model cache; the core
Windows verification does not claim that subsystem passes.

```powershell
python -m pytest tests/test_source_windows.py tests/test_k5_pilot.py tests/test_candidate_proposals.py tests/test_knowledge_candidates.py tests/test_document_catalog.py tests/test_document_navigation.py tests/test_knowledge_extractors.py tests/test_pytest_infrastructure.py tests/test_knowledge_expr.py -q --basetemp=local/dev-verify/focused-tmp
# Full default suite: retain existing pyproject/conftest, including not-network filter.
# Keep distributor test flags/credentials unset and model downloads disabled.
python -m pytest --basetemp=local/dev-verify/full-tmp
python -m src.knowledge.proposal_evaluation --corpus tests/k4_evaluation.json
python scripts/verify-installed-cli.py --temp-root $env:TEMP
python docs/K6-replay.py --manifest "$PWD/local/k5/annotations.frozen.json" --library "$PWD/local/k5/library" --baseline "$PWD/local/k5/results.json"
```

The installed-CLI probe generates its own text and PDF, stores candidates only in a
disposable library, and removes it afterward. It uses the installed `l2b` executable
with PYTHONPATH removed. The focused K6 tests additionally block PDF/ML/vector/
engineering imports and socket/DNS access during stored-extraction navigation.
Retained K5 replay never registers or extracts. Never replace its frozen labels or
write synthetic candidates into its retained library. K4 producer version 1,
page-range interface, grammar and synthetic evaluation remain unchanged by K6.

## Native KiCad arrangement

This installation has `kicad-cli` 10.0.5 and KiCad Python 3.11.5 AMD64. Its `pcbnew`
binding reports 10.0.5-rc1. The CPython 3.11 native extension cannot be imported into
the CPython 3.12 project venv. Do not install PyPI pcbnew or add KiCad site-packages
to the core venv. Run native operations with KiCad's supported interpreter instead:

```powershell
$KiCad = 'C:\Users\mm2ma\AppData\Local\Programs\KiCad\10.0'
& "$KiCad/bin/kicad-cli.exe" --version
& "$KiCad/bin/python.exe" scripts/native-kicad-smoke.py --source "$PWD/tests/fixtures/kicad/synthetic/pair.kicad_pcb" --work-dir "$PWD/local/dev-verify/native"
python -m pytest tests/test_kicad_cli.py -q --basetemp=local/dev-verify/native-cli-tmp
```

The native smoke uses only the installed KiCad Python and its bundled pcbnew. It
loads a staging copy, exports DSN, runs the real zone filler, saves/reloads, and
checks the source fixture hash. It does not install the >=3.12 project in Python
3.11. Core CLI subprocess calls use the configured executable and KiCad library
variables. `L2B_KICAD_LOG_FILE` confines application logs; conftest further isolates
native pytest logs per test. The existing routing module's separate Linux-oriented
pcbnew proxy is not a supported Windows in-process binding adapter. Full autorouting
also needs Java and Freerouting; SPICE needs a PySpice-compatible ngspice native library and resource configuration.
KiCad ships a private ngspice.dll, but the tested PySpice 1.5 default lookup fails;
that private DLL was not adopted as a supported project simulation runtime.
Those tools are not installed by this Python setup. Missing tools, real-model tests,
and older engineering regressions remain explicit failures/limitations in the new
verification handoff; do not weaken gates or treat DEFERRED as PASS.
