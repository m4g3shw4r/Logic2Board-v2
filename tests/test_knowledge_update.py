import sqlite3
from pathlib import Path

import pytest

from src.knowledge.ingest import update_knowledge_base


@pytest.mark.retrieval
def test_incremental_update(tmp_path):
    books_dir = tmp_path / "books"
    books_dir.mkdir()
    db_path = tmp_path / "data.db"
    
    # First ingest
    p1 = books_dir / "book1.txt"
    p1.write_text("This is book 1")
    report1 = update_knowledge_base(books_dir, db_path)
    assert report1.files_added == 1
    
    # Second ingest (idempotent)
    report2 = update_knowledge_base(books_dir, db_path)
    assert report2.files_unchanged == 1
    assert report2.files_added == 0
    
    # Update file
    p1.write_text("This is book 1 updated")
    report3 = update_knowledge_base(books_dir, db_path)
    assert report3.files_updated == 1
    
    # Delete file
    p1.unlink()
    report4 = update_knowledge_base(books_dir, db_path)
    assert report4.files_deleted == 1
    
@pytest.mark.retrieval
def test_authority(tmp_path):
    books_dir = tmp_path / "books"
    books_dir.mkdir()
    db_path = tmp_path / "data.db"
    
    (books_dir / "_sources.yaml").write_text("authority:\n  'Signal': 10\ndefault: 5")
    p1 = books_dir / "Signal_Integrity.txt"
    p1.write_text("Signal integrity matters.")
    update_knowledge_base(books_dir, db_path)
    
    conn = sqlite3.connect(db_path)
    auth = conn.execute("SELECT authority FROM sources WHERE path = 'Signal_Integrity.txt'").fetchone()[0]
    assert auth == 10
