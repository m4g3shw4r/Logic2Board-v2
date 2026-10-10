"""Tests for the doc_to_md tool.

Vision tests are marked `network` (they hit local ollama) and skipped by
default via pytest addopts -m 'not network'.
"""
from pathlib import Path

import pytest

from src.tools.doc_to_md.extract import extract_document
from src.tools.doc_to_md.pipeline import convert
from src.tools.doc_to_md.vision import _parse_response, health_check


FIXTURES = Path("tests/fixtures/doc_to_md")


# --- extraction (offline) --------------------------------------------------

def test_extract_txt(tmp_path: Path):
    src = tmp_path / "sample.txt"
    src.write_text("Hello world.\n\nSecond paragraph.\n")
    doc = extract_document(src)
    assert doc.title == "sample"
    assert any("Hello world" in p.text for p in doc.pages)


def test_extract_md(tmp_path: Path):
    src = tmp_path / "sample.md"
    src.write_text("# Title\n\nSome body text.\n")
    doc = extract_document(src)
    assert any("Some body text" in p.text for p in doc.pages)


def test_extract_missing_file(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        extract_document(tmp_path / "nope.txt")


def test_extract_unsupported_format(tmp_path: Path):
    src = tmp_path / "weird.xyz"
    src.write_text("hi")
    with pytest.raises(ValueError, match="Unsupported format"):
        extract_document(src)


# --- vision helpers (offline) ----------------------------------------------

def test_parse_response_plain_json():
    raw = '{"kind": "plot", "description": "A Bode plot.", "confidence": 0.8}'
    parsed = _parse_response(raw)
    assert parsed is not None
    assert parsed["kind"] == "plot"


def test_parse_response_with_prose_prefix():
    raw = 'Here is the JSON:\n{"kind": "table", "description": "x", "confidence": 0.5}\nEnd.'
    parsed = _parse_response(raw)
    assert parsed is not None
    assert parsed["kind"] == "table"


def test_parse_response_invalid():
    assert _parse_response("no json here") is None
    assert _parse_response("{broken json") is None


# --- pipeline (offline) ----------------------------------------------------

def test_convert_txt_no_vision(tmp_path: Path):
    src = tmp_path / "doc.txt"
    src.write_text("Line one.\n\nLine two.\n")
    out = tmp_path / "out"
    report = convert(src, out, skip_vision=True)
    assert report.markdown_path.exists()
    assert report.figures_yaml_path.exists()
    assert report.figure_count == 0
    assert "Line one" in report.markdown_path.read_text()


def test_convert_txt_produces_yaml_manifest(tmp_path: Path):
    src = tmp_path / "doc.txt"
    src.write_text("Only text.\n")
    out = tmp_path / "out"
    report = convert(src, out, skip_vision=True)
    text = report.figures_yaml_path.read_text()
    assert "source:" in text
    assert "figure_count: 0" in text


# --- vision health (network) -----------------------------------------------

@pytest.mark.network
def test_vision_health_reports_model_available():
    ok, msg = health_check("qwen2.5vl:7b")
    assert ok, msg
