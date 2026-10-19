# Shared path checks run before filesystem access; never follow a reparse point.
function Get-LocalCPath([string]$Value) {
    if ($Value -notmatch '^C:[\\/]') { throw "An explicit C: path is required: $Value" }
    $fullPath = [IO.Path]::GetFullPath($Value)
    $ancestors = New-Object 'System.Collections.Generic.List[string]'
    $current = $fullPath
    while ($current) {
        $ancestors.Add($current)
        $current = [IO.Path]::GetDirectoryName($current)
    }
    $ancestors.Reverse()
    foreach ($ancestor in $ancestors) {
        if (Test-Path -LiteralPath $ancestor) {
            $attributes = (Get-Item -LiteralPath $ancestor -Force).Attributes
            if ($attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Reparse points are not permitted in this scoped route: $ancestor"
            }
        }
    }
    return $fullPath
}

# These settings affect only the calling process and its children.
function Set-ProjectEnvironment([string]$ProjectRoot) {
    $root = Get-LocalCPath $ProjectRoot
    $artifacts = Get-LocalCPath (Join-Path $root 'local\dev-verify')
    $temporary = Get-LocalCPath (Join-Path (Split-Path -Parent $root) 'l2b-k6-temp')
    New-Item -ItemType Directory -Path $artifacts, $temporary -Force | Out-Null
    $env:PATH = (($env:PATH -split ';' | Where-Object { $_ -match '^C:\\' } | Select-Object -Unique) -join ';')
    $env:UV_CACHE_DIR = Join-Path $artifacts 'uv-cache'
    $env:PIP_CACHE_DIR = Join-Path $artifacts 'pip-cache'
    $env:UV_PYTHON_DOWNLOADS = 'never'
    $env:TEMP = $temporary
    $env:TMP = $temporary
    $env:PYTHONPATH = $null
    $env:PYTHONNOUSERSITE = '1'
    $env:PYTHONUTF8 = '1'
    $env:HF_HUB_OFFLINE = '1'
    $env:TRANSFORMERS_OFFLINE = '1'
}
