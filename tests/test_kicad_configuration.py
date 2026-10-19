"""KiCad configuration is explicit and process-local; never probe an alternate drive."""
import json
import os
from pathlib import Path
import subprocess
import sys


def test_explicit_cli_library_and_log_configuration(tmp_path):
    env = dict(os.environ, L2B_KICAD_CLI=str(tmp_path / 'kicad-cli.exe'),
               KICAD10_SYMBOL_DIR=str(tmp_path / 'symbols'),
               KICAD10_FOOTPRINT_DIR=str(tmp_path / 'footprints'),
               L2B_KICAD_LOG_FILE=str(tmp_path / 'native.log'))
    code = """import json
from src.kicad.cli import DEFAULT_KICAD_CLI, DEFAULT_LOG_FILE, get_kicad_env
env = get_kicad_env()
print(json.dumps([DEFAULT_KICAD_CLI, str(DEFAULT_LOG_FILE), env['KICAD10_SYMBOL_DIR'], env['KICAD10_FOOTPRINT_DIR']]))
"""
    result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, check=True, timeout=20)
    assert json.loads(result.stdout) == [env['L2B_KICAD_CLI'], env['L2B_KICAD_LOG_FILE'], env['KICAD10_SYMBOL_DIR'], env['KICAD10_FOOTPRINT_DIR']]
