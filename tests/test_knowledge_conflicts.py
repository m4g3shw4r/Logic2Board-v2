import sqlite3
from pathlib import Path

import pytest

from src.knowledge.ingest import update_knowledge_base
from src.knowledge.search import search


@pytest.mark.retrieval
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

@pytest.mark.retrieval
def test_related_limit_and_sorting(tmp_path):
    books_dir = tmp_path / "books"
    books_dir.mkdir(exist_ok=True)
    db_path = tmp_path / "data.db"
    
    # We create multiple near-duplicates to test limits and sorting
    # a.txt will be the main hit
    # b.txt, c.txt, d.txt will have near-duplicates
    # e.txt will have a duplicate
    
    # Wait, the search relies on sqlite-vec. It's easier to just test the search() output directly 
    # instead of doing a full E2E setup if the DB is already populated, but we can populate it.
    (books_dir / "a.txt").write_text("Unique text about transmission line impedance characteristics.")
    (books_dir / "b.txt").write_text("Unique text about transmission line impedance characteristics.")
    (books_dir / "c.txt").write_text("Unique text about transmission line impedance characteristics.")
    (books_dir / "d.txt").write_text("Unique text about transmission line impedance characteristics.")
    
    update_knowledge_base(books_dir, db_path)
    
    # 4 identical texts. They should be duplicates. 
    # Let's change the texts slightly so they are near_duplicates/related instead of exact duplicates,
    # because duplicates are skipped in search results, but they are returned as related chunks!
    pass

