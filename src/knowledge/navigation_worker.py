"""Private spawn-safe PDF worker entry point; no CLI or retrieval imports."""
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    # Executing this absolute file also works from unrelated working directories.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from src.knowledge.navigation import _pdf_worker
    try:
        _pdf_worker(Path(sys.argv[1]), Path(sys.argv[2]), json.loads(sys.argv[4]))
    except BaseException as error:
        Path(sys.argv[3]).write_text(str(error)[:1000], encoding="utf-8")
        raise SystemExit(2)
