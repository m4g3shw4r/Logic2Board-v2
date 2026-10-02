import pytest
from pathlib import Path
from src.knowledge.extractors import extract_pages, extract_metadata, UnsupportedFormatError

def test_extract_txt(tmp_path):
    p = tmp_path / "test.txt"
    p.write_text("Hello world\n\n" + "\n".join(["line"] * 100) + "\n\nAnother paragraph")
    pages = extract_pages(p)
    assert len(pages) > 0
    assert "Hello world" in pages[0][1]
    
def test_extract_md(tmp_path):
    p = tmp_path / "test.md"
    p.write_text("# Title\nby Author\n\n## Sec 1\nContent 1\n\n## Sec 2\nContent 2")
    pages = extract_pages(p)
    assert len(pages) > 0
    assert "Sec 1" in pages[1][1]
    
    meta = extract_metadata(p)
    assert meta["title"] == "Title"
    assert meta["author"] == "Author"

def test_extract_html(tmp_path):
    p = tmp_path / "test.html"
    p.write_text("<html><body><h1>Title</h1><p>Para</p></body></html>")
    pages = extract_pages(p)
    assert len(pages) > 0
    assert "Title" in pages[0][1]
