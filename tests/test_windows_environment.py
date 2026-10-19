"""Ordinary Windows PowerShell activation, without invoking Codex or package installs."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
POWERSHELL = Path("C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell integration; Linux runtime is validated separately")


def test_ordinary_powershell_activation_is_repeatable_without_installation():
    env = dict(os.environ)
    # A PowerShell 7 parent must not select its incompatible modules for 5.1.
    env["PSModulePath"] = str(POWERSHELL.parent / "Modules")
    policy = subprocess.run([str(POWERSHELL), "-NoProfile", "-NonInteractive", "-Command", "Get-ExecutionPolicy"],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=15, check=True).stdout.strip()
    if policy == "Restricted":
        pytest.skip("Ordinary PowerShell blocks local scripts; user retained policy. Fresh-session activation is UNDETERMINED.")
    script = str(ROOT / "scripts/activate-windows.ps1").replace("'", "''")
    command = f"""
$ErrorActionPreference = 'Stop'
$uvBefore = (Get-Item -LiteralPath '{ROOT.as_posix()}/.venv/Scripts/uv.exe').LastWriteTimeUtc.Ticks
. '{script}'
. '{script}'
$python = (Get-Command python).Source
$version = & $python -I -c 'import sys; print(sys.version.split()[0])'
[PSCustomObject]@{{python=$python;version=$version;uvUnchanged=($uvBefore -eq (Get-Item -LiteralPath '{ROOT.as_posix()}/.venv/Scripts/uv.exe').LastWriteTimeUtc.Ticks);pythonPath=$env:PYTHONPATH;path=$env:PATH;temporary=$env:TEMP}} | ConvertTo-Json -Compress
"""
    env.pop("VIRTUAL_ENV", None)
    result = subprocess.run([str(POWERSHELL), "-NoProfile", "-NonInteractive", "-Command", command],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30, check=True)
    state = json.loads(result.stdout.splitlines()[-1])
    assert Path(state["python"]) == ROOT / ".venv/Scripts/python.exe"
    assert state["version"].startswith("3.12.")
    assert state["uvUnchanged"] is True
    assert not state["pythonPath"]
    assert all(path.lower().startswith("c:\\") for path in state["path"].split(";") if path)
    assert not Path(state["temporary"]).is_relative_to(ROOT)
