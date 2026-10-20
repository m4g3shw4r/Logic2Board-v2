"""Run with KiCad's own Python; no project import or third-party dependency install."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import pcbnew

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source', type=Path, required=True)
parser.add_argument('--work-dir', type=Path, required=True)
args = parser.parse_args()
for path in (args.source, args.work_dir):
    if sys.platform == 'win32' and path.absolute().drive.upper() != 'C:':
        raise ValueError('Native verification paths must be on C:')
args.work_dir.mkdir(parents=True, exist_ok=True)
before = hashlib.sha256(args.source.read_bytes()).hexdigest()
with tempfile.TemporaryDirectory(dir=args.work_dir, prefix='native-') as tmp:
    staged = Path(tmp) / 'pair.kicad_pcb'
    shutil.copy2(args.source, staged)
    board = pcbnew.LoadBoard(str(staged))
    assert board is not None
    assert {fp.GetReference() for fp in board.GetFootprints()} == {'R1'}
    dsn = Path(tmp) / 'pair.dsn'
    assert pcbnew.ExportSpecctraDSN(board, str(dsn)) and dsn.stat().st_size > 0
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    saved = Path(tmp) / 'saved.kicad_pcb'
    assert pcbnew.SaveBoard(str(saved), board)
    assert pcbnew.LoadBoard(str(saved)) is not None
assert hashlib.sha256(args.source.read_bytes()).hexdigest() == before
print(json.dumps({'python': sys.executable, 'python_version': sys.version, 'architecture_bits': struct.calcsize('P') * 8,
    'pcbnew': pcbnew.__file__, 'pcbnew_version': pcbnew.GetBuildVersion(), 'load_export_fill_save_reload': 'passed',
    'source_sha256_unchanged': before}, indent=2))
