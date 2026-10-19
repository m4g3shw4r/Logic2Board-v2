param(
    [Parameter(Mandatory=$true)][string]$Python,
    [string]$KiCadRoot
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
foreach ($candidate in @($projectRoot, $Python) + @($KiCadRoot | Where-Object { $_ })) {
    if ($candidate -notmatch '^C:[\\/]') { throw 'This setup route requires explicit C: paths.' }
}
Set-Location -LiteralPath $projectRoot
# Changes apply only to this PowerShell process; global PATH/Python are untouched.
$env:PATH = (($env:PATH -split ';' | Where-Object { $_ -match '^C:\\' }) -join ';')
$localArtifacts = Join-Path $projectRoot 'local\dev-verify'
$env:UV_CACHE_DIR = Join-Path $localArtifacts 'uv-cache'
$env:UV_PYTHON_DOWNLOADS = 'never'
# Outside checkout for tests asserting cwd independence; still inside the C: workspace.
$env:TEMP = Join-Path (Split-Path -Parent $projectRoot) 'l2b-k6-temp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
$env:PYTHONPATH = $null
$env:PYTHONUTF8 = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    & $Python -m venv .venv
    if ($LASTEXITCODE) { throw 'venv creation failed' }
}
$projectPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
& $projectPython -m pip install 'uv==0.13.1'
if ($LASTEXITCODE) { throw 'uv bootstrap failed' }
& '.\.venv\Scripts\uv.exe' sync --locked --extra dev --inexact --python $projectPython
if ($LASTEXITCODE) { throw 'locked development sync failed' }
& $projectPython -m pip check
if ($LASTEXITCODE) { throw 'dependency consistency check failed' }
if ($KiCadRoot) {
    $env:L2B_KICAD_CLI = Join-Path $KiCadRoot 'bin\kicad-cli.exe'
    $env:KICAD10_SYMBOL_DIR = Join-Path $KiCadRoot 'share\kicad\symbols'
    $env:KICAD10_FOOTPRINT_DIR = Join-Path $KiCadRoot 'share\kicad\footprints'
    $env:L2B_KICAD_LOG_FILE = Join-Path $localArtifacts 'kicad-cli.log'
    $env:PATH = (Join-Path $KiCadRoot 'bin') + ';' + $env:PATH
}
Write-Output 'Ready. Activate .venv in this session and use docs/windows-development.md.'
