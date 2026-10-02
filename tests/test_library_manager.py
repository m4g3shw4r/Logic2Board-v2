from pathlib import Path
from src.library.manager import LibraryIndex, LibraryEntry

def test_library_manager(tmp_path: Path):
    idx = LibraryIndex(tmp_path / "index.db")
    
    e = LibraryEntry(
        mpn="TEST-MPN",
        provenance="skeleton",
        acquired_at="2023-01-01"
    )
    
    idx.add(e)
    assert idx.get("TEST-MPN") is not None
    assert idx.get("test-mpn") is not None
    
    assert len(idx.list_all()) == 1
    
    res = idx.search("TEST")
    assert len(res) == 1
    
    idx.remove("TEST-MPN")
    assert idx.get("TEST-MPN") is None
