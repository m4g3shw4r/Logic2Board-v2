"""Suppress KiCad SWIG C++ assertion noise on stderr."""
from __future__ import annotations

import os
import re
import threading

KICAD_ASSERT_RE = re.compile(
    rb"property\.h\(\d+\): assert \"m_choices\.GetCount\(\) > 0\" failed"
)


def install() -> None:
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
            if KICAD_ASSERT_RE.search(line):
                continue
            try:
                os.write(real_stderr, line)
            except OSError:
                break

    t = threading.Thread(target=pump, daemon=True)
    t.start()
