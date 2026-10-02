import pytest
import sqlite3
from pathlib import Path
from src.knowledge.ingest import update_knowledge_base
from src.knowledge.search import search

def test_conflicts_detection(tmp_path):
    books_dir = tmp_path / "books"
    books_dir.mkdir()
    db_path = tmp_path / "data.db"
    
    # Exact duplicate
    (books_dir / "a.txt").write_text("Unique specific text that should be a duplicate")
    (books_dir / "b.txt").write_text("Unique specific text that should be a duplicate")
    
    update_knowledge_base(books_dir, db_path)
    
    conn = sqlite3.connect(db_path)
    count = conn.execute("SELECT COUNT(*) FROM conflicts WHERE kind = 'duplicate'").fetchone()[0]
    assert count >= 1
    
    hits = search("Unique specific text that should be a duplicate", db_path)
    # The duplicate should be filtered from main results, so only 1 result should return that text
    texts = [h.text for h in hits]
    assert texts.count("Unique specific text that should be a duplicate") == 1
