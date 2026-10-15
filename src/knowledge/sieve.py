"""Structural Sieve & Block Classifier for textbook knowledge ingestion.

Deterministic pre-processor for filtering noise and categorizing engineering text
into structured block types (callout rules, equation blocks, parameter tables,
heuristic prose, and general prose) with RRF ranking multipliers.
"""

from __future__ import annotations

import re
from enum import Enum


class BlockType(str, Enum):
    CALLOUT_RULE = "CALLOUT_RULE"
    EQUATION_BLOCK = "EQUATION_BLOCK"
    PARAMETER_TABLE = "PARAMETER_TABLE"
    HEURISTIC_PROSE = "HEURISTIC_PROSE"
    GENERAL_PROSE = "GENERAL_PROSE"


BLOCK_TYPE_WEIGHTS: dict[BlockType, float] = {
    BlockType.CALLOUT_RULE: 2.0,
    BlockType.EQUATION_BLOCK: 1.8,
    BlockType.PARAMETER_TABLE: 1.5,
    BlockType.HEURISTIC_PROSE: 1.2,
    BlockType.GENERAL_PROSE: 1.0,
}


_NOISE_SECTION_PATTERNS = [
    r"\bpreface\b",
    r"\babout\s+the\s+author\b",
    r"\btable\s+of\s+contents\b",
    r"\bcontents\b",
    r"\bindex\b",
    r"\bbibliography\b",
    r"\bcollected\s+references\b",
    r"\breferences\b",
    r"\bpractice\s+questions\b",
    r"\bhomework\s+problems\b",
    r"\bexercises\b",
    r"\breview\s+questions\b",
    r"\banswer\s+key\b",
    r"\banswers\s+to\b",
]

_NOISE_TEXT_START_PATTERNS = [
    r"^\s*table\s+of\s+contents\b",
    r"^\s*about\s+the\s+author\b",
    r"^\s*preface\b",
    r"^\s*index\b",
    r"^\s*bibliography\b",
    r"^\s*collected\s+references\b",
    r"^\s*(?:practice\s+questions|homework\s+problems|review\s+questions|exercises)\b",
]

_ANSWER_KEY_PATTERNS = [
    r"^\s*\d+\.\d+\s+this\s+is\s+a\s+design\s+problem\b",
    r"^\s*\d+\.\d+\s+(?:answer|solution)\b",
    r"\banswers\s+to\s+(?:selected\s+|odd-numbered\s+)?problems\b",
    r"\bthis\s+is\s+a\s+design\s+problem\s+with\s+multiple\s+answers\b",
]

_SPICE_PATTERNS = [
    r"\bfreq\s+im\(v_print",
    r"\bvm\(\$n_",
    r"\bfile=meastdr\b",
    r"\*\*\*\*\s+transient\s+analysis\b",
    r"\*\*\*\*\s+ac\s+analysis\b",
]

_CODE_LISTING_PATTERNS = [
    r"\blibrary\s+ieee\s*;",
    r"\buse\s+ieee\.",
    r"\bendmodule\b",
    r"\bentity\s+\w+\s+is\b",
    r"\barchitecture\s+\w+\s+of\b",
    r">>\s*whos\b",
    r">>\s*syms\b",
    r">>\s*clc\b",
]

_CALLOUT_PATTERNS = [
    r"\bpoints?\s+to\s+remember\b",
    r"\bsummary\s+of\s+(?:the\s+)?(?:key\s+points|best\s+design\s+practices)\b",
    r"\brule\s+of\s+thumb\b",
    r"\b(?:rule|guideline|principle|design\s+rule)\s+(?:#\s*)?\d+\b",
    r"^\s*\[\s*\]\s+(?:must|should|always|never|keep|place|route|ensure|minimize)\b",
    r"^\s*\d+\.\s+(?:must|should|always|never|keep|place|route|ensure|minimize)\b",
]

_EQUATION_NUMBER_PATTERNS = [
    r"[\(\[]\s*(?:eq(?:uation)?\.?\s*)?\d+\.\d+\s*[\)\]]",
    r"\beq(?:uation)?\.?\s*\d+\.\d+\b",
]

_MATH_RELATION_PATTERNS = [
    r"=",
    r"<=",
    r">=",
    r"\\triangleq",
    r"\\approx",
    r"\\equiv",
    r"\\le\b",
    r"\\ge\b",
    r"\\pm\b",
    r"≤",
    r"≥",
    r"≈",
    r"≜",
]

_MATH_CONTEXT_PATTERNS = [
    r"\bwhere\b\s+[a-zA-Z_\\α-ωΑ-Ω]",
    r"\bwith\b\s+[a-zA-Z_\\α-ωΑ-Ω]",
    r"\bdelta_\w+",
    r"\\delta\b",
    r"\\times\b",
    r"\\sqrt\b",
    r"\\pi\b",
    r"Δ[a-zA-Z]",
    r"√",
]

_ENGINEERING_UNITS_PATTERN = re.compile(
    r"\b(ns|ps|us|µs|ms|s|Hz|kHz|MHz|GHz|pF|fF|nF|uF|µF|mF|nH|uH|µH|mH|H|ohm|ohms|kohm|Mohm|Ω|mΩ|kΩ|MΩ|dB|dBm|mm|mil|mils|cm|in|V|mV|uV|µV|kV|A|mA|uA|µA|W|mW|deg\s*C|°C)\b"
)

_HEURISTIC_KEYWORDS = re.compile(
    r"\b(must|should|minimize|minimizing|minimized|scales\s+with|critical\s+length|no-cost-adder|loop\s+inductance|keep\s+short|keep\s+close|as\s+close\s+as\s+possible|return\s+path|current\s+loop|target\s+impedance)\b",
    re.IGNORECASE,
)


def is_noise_chunk(text: str, section_title: str = "") -> bool:
    """Deterministically detect if a chunk is noise (prefaces, indices, questions, code listings)."""
    if not text or len(text.strip()) < 15:
        return True

    text_lower = text.lower().strip()
    sec_lower = section_title.lower().strip() if section_title else ""

    # Check section title against noise patterns
    if sec_lower:
        for pat in _NOISE_SECTION_PATTERNS:
            if re.search(pat, sec_lower):
                return True

    # Check text starts against noise headings
    for pat in _NOISE_TEXT_START_PATTERNS:
        if re.search(pat, text_lower):
            return True

    # Check answer key and homework patterns
    for pat in _ANSWER_KEY_PATTERNS:
        if re.search(pat, text_lower, re.MULTILINE):
            return True

    # Check HDL or MATLAB code listings
    for pat in _CODE_LISTING_PATTERNS:
        if re.search(pat, text_lower, re.IGNORECASE):
            return True

    # Check SPICE/PSpice/QUCS simulation printouts
    for pat in _SPICE_PATTERNS:
        if re.search(pat, text_lower):
            return True

    # Check multi-line alphabetical index lists (3+ consecutive lines)
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    idx_pat = re.compile(r"^[A-Z][A-Za-z0-9\s,\-]+,\s*\d+(-\d+)?$")
    streak = 0
    for line in lines:
        if idx_pat.match(line):
            streak += 1
            if streak >= 3:
                return True
        else:
            streak = 0

    return False


def classify_block(text: str) -> BlockType:
    """Classify surviving chunk text into a structured BlockType enum."""
    text_clean = text.strip()
    text_lower = text_clean.lower()

    # 1. CALLOUT_RULE
    for pat in _CALLOUT_PATTERNS:
        if re.search(pat, text_lower, re.MULTILINE):
            return BlockType.CALLOUT_RULE

    # 2. EQUATION_BLOCK
    has_math_rel = any(re.search(pat, text_clean) for pat in _MATH_RELATION_PATTERNS)
    has_eq_num = any(re.search(pat, text_clean, re.IGNORECASE) for pat in _EQUATION_NUMBER_PATTERNS)
    has_math_ctx = any(re.search(pat, text_clean, re.IGNORECASE) for pat in _MATH_CONTEXT_PATTERNS)

    if (has_math_rel and has_eq_num) or (has_eq_num and has_math_ctx) or (has_math_rel and has_math_ctx and ("=" in text_clean)):
        return BlockType.EQUATION_BLOCK

    # 3. PARAMETER_TABLE
    # Detect Markdown or ASCII table structure: multiple lines containing '|' or table separators
    lines = [line.strip() for line in text_clean.split("\n") if line.strip()]
    pipe_lines = [line for line in lines if "|" in line]
    is_table_structure = len(pipe_lines) >= 2 or any("---" in line and ("+" in line or "|" in line or "-" in line) for line in lines)
    if is_table_structure:
        # Check if contains engineering units
        if _ENGINEERING_UNITS_PATTERN.search(text_clean):
            return BlockType.PARAMETER_TABLE

    # 4. HEURISTIC_PROSE
    if _HEURISTIC_KEYWORDS.search(text_lower):
        return BlockType.HEURISTIC_PROSE

    # 5. GENERAL_PROSE
    return BlockType.GENERAL_PROSE
