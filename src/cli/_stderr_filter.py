"""Suppress known-cosmetic warnings on stderr.

Filters:
1. KiCad SWIG C++ assertions from pcbnew
2. HF Hub unauthenticated-request warnings
3. Transformers tokenizer noise

All other stderr output passes through unchanged.
"""
from __future__ import annotations

import os
import re
import threading

NOISE_PATTERNS = [
    re.compile(rb"property\.h\(\d+\): assert \"m_choices\.GetCount\(\) > 0\" failed"),
    re.compile(rb"You are sending unauthenticated requests to the HF Hub"),
    re.compile(rb"<All keys matched successfully>"),
]


def _is_noise(line: bytes) -> bool:
    for pattern in NOISE_PATTERNS:
        if pattern.search(line):
            return True
    return False


def install() -> None:
    """Redirect fd 2 through a filter thread that drops known cosmetic noise."""
    real_stderr = os.dup(2)
    r, w = os.pipe()
    os.dup2(w, 2)
    os.close(w)

    def pump() -> None:
        while True:
            try:
                line = os.read(r, 4096)
            except OSError:
                break
            if not line:
                break
            if _is_noise(line):
                continue
            try:
                os.write(real_stderr, line)
            except OSError:
                break

    t = threading.Thread(target=pump, daemon=True)
    t.start()

    import atexit
    import sys

    def cleanup() -> None:
        try:
            sys.stderr.flush()
            os.close(2)
            t.join(timeout=0.5)
            os.close(r)
            os.close(real_stderr)
        except Exception:
            pass

    atexit.register(cleanup)
