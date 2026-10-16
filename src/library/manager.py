from typing import Literal
# pyrefly: ignore [missing-import]
from pydantic import BaseModel, Field
import sqlite3
from pathlib import Path
import json
from datetime import datetime, UTC
import shutil

class LibraryEntry(BaseModel):
    mpn: str
    manufacturer: str | None = None
    lcsc_code: str | None = None
    package: str | None = None
    pin_count: int | None = None
    datasheet_path: str | None = None
    symbol_path: str | None = None
    footprint_path: str | None = None
    provenance: Literal["easyeda", "ipc7351", "datasheet_parsed", "kb_extracted", "skeleton", "manual", "mixed"]
    acquired_at: str
    warnings: list[str] = Field(default_factory=list)

def resolve_paths(library_root: Path, mpn: str, package: str | None, manufacturer: str | None = None) -> dict[str, Path]:
    safe_mpn = mpn.replace("/", "_").replace("\\", "_").replace(":", "_").replace(" ", "_")
    mfr_dir = (manufacturer or "Unknown").replace("/", "_").replace("\\", "_").replace(" ", "_")
    pkg_dir = (package or "Unknown").replace("/", "_").replace("\\", "_").replace(" ", "_")
    
    return {
        "datasheet": library_root / "datasheets" / f"{safe_mpn}.pdf",
        "extracted": library_root / "extracted" / f"{safe_mpn}.json",
        "symbol": library_root / "symbols" / mfr_dir / f"{safe_mpn}.kicad_sym",
        "skeleton_symbol": library_root / "skeletons" / f"{safe_mpn}.kicad_sym",
        "footprint": library_root / "footprints" / f"{pkg_dir}.pretty" / f"{pkg_dir}.kicad_mod",
        "skeleton_footprint": library_root / "footprints" / "Skeleton.pretty" / f"{safe_mpn}.kicad_mod"
    }

class LibraryIndex:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self):
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS entries (
                mpn TEXT PRIMARY KEY,
                manufacturer TEXT,
                lcsc_code TEXT,
                package TEXT,
                pin_count INTEGER,
                datasheet_path TEXT,
                symbol_path TEXT,
                footprint_path TEXT,
                provenance TEXT,
                acquired_at TEXT,
                warnings TEXT
            )
        """)
        self.conn.commit()

    def add(self, entry: LibraryEntry) -> None:
        warnings_json = json.dumps(entry.warnings)
        self.conn.execute("""
            INSERT OR REPLACE INTO entries (
                mpn, manufacturer, lcsc_code, package, pin_count,
                datasheet_path, symbol_path, footprint_path,
                provenance, acquired_at, warnings
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            entry.mpn, entry.manufacturer, entry.lcsc_code, entry.package, entry.pin_count,
            entry.datasheet_path, entry.symbol_path, entry.footprint_path,
            entry.provenance, entry.acquired_at, warnings_json
        ))
        self.conn.commit()

    def get(self, mpn: str) -> LibraryEntry | None:
        cursor = self.conn.execute("SELECT * FROM entries WHERE mpn COLLATE NOCASE = ?", (mpn,))
        row = cursor.fetchone()
        if not row:
            return None
        return self._row_to_entry(row)

    def search(self, keywords: str) -> list[LibraryEntry]:
        kw = f"%{keywords}%"
        cursor = self.conn.execute("""
            SELECT * FROM entries 
            WHERE mpn LIKE ? OR manufacturer LIKE ? OR package LIKE ? OR lcsc_code LIKE ?
        """, (kw, kw, kw, kw))
        return [self._row_to_entry(row) for row in cursor.fetchall()]

    def list_all(self) -> list[LibraryEntry]:
        cursor = self.conn.execute("SELECT * FROM entries")
        return [self._row_to_entry(row) for row in cursor.fetchall()]

    def remove(self, mpn: str) -> bool:
        cursor = self.conn.execute("DELETE FROM entries WHERE mpn = ?", (mpn,))
        self.conn.commit()
        return cursor.rowcount > 0

    def _row_to_entry(self, row) -> LibraryEntry:
        d = dict(row)
        d["warnings"] = json.loads(d["warnings"])
        return LibraryEntry(**d)
