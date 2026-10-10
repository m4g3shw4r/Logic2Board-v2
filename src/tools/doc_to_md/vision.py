"""Figure description via a local vision model through ollama."""
from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx


OLLAMA_URL = "http://localhost:11434/api/generate"
DEFAULT_MODEL = "qwen2.5vl:7b"
DEFAULT_TIMEOUT_S = 180.0
CONFIDENCE_THRESHOLD = 0.7


_PROMPT = """You are reading a figure from an engineering document. \
Describe what you actually see. Do not invent labels or values.

Return a single JSON object with exactly these fields:
{
  "kind": "block_diagram" | "schematic" | "plot" | "table" | "mechanical" | "equation" | "photo" | "unknown",
  "description": "2-4 sentences. Include: component designations (R1, U2, C3), axis labels and ranges if a plot, row/column headers if a table, and any legible numeric values.",
  "confidence": 0.0
}

Rules:
- "confidence" is your own estimate of how well you understood the figure. Use < 0.5 if the figure is unreadable, blurry, or outside your competence.
- If you cannot tell what the figure is, set kind to "unknown" and confidence below 0.4.
- Do NOT add fields. Do NOT add prose before or after the JSON.
"""


@dataclass
class FigureDescription:
    kind: str
    description: str
    confidence: float
    model: str
    needs_review: bool = True
    raw_response: str = ""
    parse_failed: bool = False


_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def _parse_response(text: str) -> dict[str, Any] | None:
    """Extract a JSON object from the model output.

    Models sometimes wrap JSON in prose despite instructions. We pull the
    first {...} block and parse it; if that fails, return None.
    """
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    match = _JSON_BLOCK.search(stripped)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def describe_figure(
    image_bytes: bytes,
    model: str = DEFAULT_MODEL,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> FigureDescription:
    payload = {
        "model": model,
        "prompt": _PROMPT,
        "images": [base64.b64encode(image_bytes).decode("ascii")],
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_predict": 400,
        },
    }

    try:
        with httpx.Client(timeout=timeout_s) as client:
            r = client.post(OLLAMA_URL, json=payload)
            r.raise_for_status()
            body = r.json()
    except httpx.HTTPError as e:
        return FigureDescription(
            kind="unknown",
            description=f"Vision request failed: {e}",
            confidence=0.0,
            model=model,
            needs_review=True,
            raw_response="",
            parse_failed=True,
        )

    raw = body.get("response", "") or ""
    parsed = _parse_response(raw)
    if parsed is None:
        return FigureDescription(
            kind="unknown",
            description=raw.strip()[:500] or "(empty response)",
            confidence=0.0,
            model=model,
            needs_review=True,
            raw_response=raw,
            parse_failed=True,
        )

    kind = str(parsed.get("kind", "unknown")).strip() or "unknown"
    description = str(parsed.get("description", "")).strip()
    try:
        confidence = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    return FigureDescription(
        kind=kind,
        description=description,
        confidence=confidence,
        model=model,
        needs_review=confidence < CONFIDENCE_THRESHOLD,
        raw_response=raw,
        parse_failed=False,
    )


def health_check(model: str = DEFAULT_MODEL) -> tuple[bool, str]:
    """Verify ollama is reachable and the model is available."""
    try:
        with httpx.Client(timeout=5.0) as client:
            r = client.get("http://localhost:11434/api/tags")
            r.raise_for_status()
            tags = r.json()
    except httpx.HTTPError as e:
        return False, f"ollama not reachable at localhost:11434: {e}"
    names = {m.get("name", "") for m in tags.get("models", [])}
    if model not in names:
        return False, f"model {model!r} not in ollama tags: {sorted(names)}"
    return True, ""

def warm_up(model: str = DEFAULT_MODEL, timeout_s: float = 300.0) -> None:
    """Send a trivial request to force ollama to load the model into RAM.

    The first real inference call otherwise silently pays this cost, which
    on CPU can be 30-60 seconds.
    """
    payload = {
        "model": model,
        "prompt": "ok",
        "stream": False,
        "options": {"num_predict": 1},
    }
    with httpx.Client(timeout=timeout_s) as client:
        r = client.post(OLLAMA_URL, json=payload)
        r.raise_for_status()
