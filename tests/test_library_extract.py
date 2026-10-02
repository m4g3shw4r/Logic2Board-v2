import pytest
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock, mock_open
from src.library.extract import extract_datasheet_data

def test_extract_high_confidence(tmp_path):
    mock_pypdf = MagicMock()
    mock_reader = MagicMock()
    mock_page = MagicMock()
    mock_page.extract_text.return_value = """
    Pinout SOIC-8
    1 VIN P Power Input
    2 GND P Ground
    3 EN I Enable
    4 NC NC No Connect
    5 SW O Switch Output
    6 FB I Feedback
    7 COMP I Compensation
    8 VOUT P Power Output
    """
    mock_reader.pages = [mock_page]
    mock_pypdf.PdfReader.return_value = mock_reader
    
    with patch.dict(sys.modules, {"pypdf": mock_pypdf}):
        with patch("builtins.open", new_callable=mock_open):
            data = extract_datasheet_data(tmp_path / "test.pdf")
            
    assert data.extraction_confidence == "high"
    assert len(data.pin_table) == 8
    assert data.package == "SOIC-8"
    
    p1 = next(p for p in data.pin_table if p.number == "1")
    assert p1.name == "VIN"
    assert p1.type == "power"
    
def test_extract_no_table(tmp_path):
    mock_pypdf = MagicMock()
    mock_reader = MagicMock()
    mock_page = MagicMock()
    mock_page.extract_text.return_value = "Just some text without pin table SOT-23"
    mock_reader.pages = [mock_page]
    mock_pypdf.PdfReader.return_value = mock_reader
    
    with patch.dict(sys.modules, {"pypdf": mock_pypdf}):
        with patch("builtins.open", new_callable=mock_open):
            data = extract_datasheet_data(tmp_path / "test.pdf")
            
    assert data.extraction_confidence == "none"
    assert data.pin_table is None
    assert data.package == "SOT-23"
