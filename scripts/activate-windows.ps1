param([string]$KiCadRoot, [string]$Java, [string]$FreeroutingJar)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows-paths.ps1')
$projectRoot = Get-LocalCPath (Split-Path -Parent $PSScriptRoot)
Set-ProjectEnvironment $projectRoot
$activate = Get-LocalCPath (Join-Path $projectRoot '.venv\Scripts\Activate.ps1')
if (-not (Test-Path -LiteralPath $activate)) { throw 'Run scripts/setup-windows.ps1 before activation.' }
# Validate all supplied native paths before invoking any of them.
$nativePaths = @{}
if ($KiCadRoot) {
    $KiCadRoot = Get-LocalCPath $KiCadRoot
    $nativePaths['L2B_KICAD_CLI'] = Get-LocalCPath (Join-Path $KiCadRoot 'bin\kicad-cli.exe')
    $nativePaths['L2B_KICAD_PYTHON'] = Get-LocalCPath (Join-Path $KiCadRoot 'bin\python.exe')
    $nativePaths['KICAD10_SYMBOL_DIR'] = Get-LocalCPath (Join-Path $KiCadRoot 'share\kicad\symbols')
    $nativePaths['KICAD10_FOOTPRINT_DIR'] = Get-LocalCPath (Join-Path $KiCadRoot 'share\kicad\footprints')
}
if ($Java) { $nativePaths['L2B_JAVA'] = Get-LocalCPath $Java }
if ($FreeroutingJar) { $nativePaths['FREEROUTING_JAR'] = Get-LocalCPath $FreeroutingJar }
foreach ($path in $nativePaths.Values) {
    if (-not (Test-Path -LiteralPath $path)) { throw "Configured native path does not exist: $path" }
}
foreach ($name in @('L2B_KICAD_CLI','L2B_KICAD_PYTHON','KICAD10_SYMBOL_DIR','KICAD10_FOOTPRINT_DIR','L2B_JAVA','FREEROUTING_JAR')) {
    Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
}
foreach ($name in $nativePaths.Keys) { Set-Item -LiteralPath "Env:$name" -Value $nativePaths[$name] }
$env:L2B_KICAD_LOG_FILE = Join-Path $projectRoot 'local\dev-verify\kicad-cli.log'
if ($KiCadRoot) { $env:PATH = (Join-Path $KiCadRoot 'bin') + ';' + $env:PATH }
if ($Java) { $env:PATH = (Split-Path -Parent $Java) + ';' + $env:PATH }
. $activate
Write-Output 'Core .venv activated. Native tools are available only at the explicitly configured paths.'
