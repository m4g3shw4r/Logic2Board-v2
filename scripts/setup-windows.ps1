param([string]$Python)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows-paths.ps1')
$projectRoot = Get-LocalCPath (Split-Path -Parent $PSScriptRoot)
Set-ProjectEnvironment $projectRoot
$projectPython = Get-LocalCPath (Join-Path $projectRoot '.venv\Scripts\python.exe')
if ($Python) {
    $Python = Get-LocalCPath $Python
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "Python executable not found: $Python" }
    & $Python -I -c 'import sys,struct; sys.exit(0 if sys.version_info[:2] == (3,12) and struct.calcsize("P") == 8 else 1)'
    if ($LASTEXITCODE) { throw 'Core development requires CPython 3.12, 64 bit; KiCad Python is separate.' }
}
if (-not (Test-Path -LiteralPath $projectPython)) {
    if (-not $Python) { throw 'For first setup, pass -Python with an existing C: CPython 3.12 executable.' }
    & $Python -I -m venv (Join-Path $projectRoot '.venv')
    if ($LASTEXITCODE) { throw 'Project venv creation failed.' }
}
# Reject a moved/replaced environment before starting its interpreter.
$venvConfig = Get-Content -LiteralPath (Get-LocalCPath (Join-Path $projectRoot '.venv\pyvenv.cfg'))
$homeEntry = $venvConfig | Where-Object { $_ -match '^home = ' } | Select-Object -First 1
if (-not $homeEntry) { throw 'The existing venv has no base interpreter location.' }
$null = Get-LocalCPath ($homeEntry -replace '^home = ', '')
& $projectPython -I -c 'import sys,struct; sys.exit(0 if sys.version_info[:2] == (3,12) and struct.calcsize("P") == 8 and sys.prefix != sys.base_prefix else 1)'
if ($LASTEXITCODE) { throw 'The existing .venv is not an isolated CPython 3.12, 64-bit environment.' }
$uv = Get-LocalCPath (Join-Path $projectRoot '.venv\Scripts\uv.exe')
$uvVersion = if (Test-Path -LiteralPath $uv) { & $uv --version } else { '' }
if ($uvVersion -notmatch '^uv 0\.13\.1(?:\s|$)') {
    & $projectPython -I -m pip --isolated install --disable-pip-version-check --cache-dir $env:PIP_CACHE_DIR --only-binary=:all: --no-deps 'uv==0.13.1'
    if ($LASTEXITCODE) { throw 'Pinned uv bootstrap failed.' }
}
Push-Location -LiteralPath $projectRoot
try {
    # Keep only bootstrap pip/uv outside the project lock; never request retrieval.
    & $uv sync --locked --extra dev --inexact --python $projectPython
    if ($LASTEXITCODE) { throw 'Locked development synchronization failed.' }
    & $projectPython -I -m pip check
    if ($LASTEXITCODE) { throw 'Dependency consistency check failed.' }
    & $projectPython -I -c 'import importlib.util,sys; names=[n for n in ("torch","transformers","sentence_transformers") if importlib.util.find_spec(n)]; print("Unexpected optional packages:",names) if names else None; sys.exit(bool(names))'
    if ($LASTEXITCODE) { throw 'This core environment contains optional ML packages. Use a separate retrieval environment.' }
} finally {
    Pop-Location
}
Write-Output 'Dependencies synchronized. Dot-source scripts/activate-windows.ps1 for this shell; activation does not install anything.'
