"""Test-only cross-process OS lock; no application or platform imports at load time."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import math
import os
from pathlib import Path
import time


@contextmanager
def file_lock(lock_file: Path, timeout: float = 300.0, poll_interval: float = 0.05):
    """Exclusive persistent-file lock, bounded contention, release even on exceptions.

    timeout=0 attempts once. Only lock-contention errors are retried. The file
    is never truncated or unlinked; all participants must use this same path.
    OS close/process exit releases ownership. This is not a production utility.
    """
    if not math.isfinite(timeout) or timeout < 0:
        raise ValueError("Lock timeout must be finite and nonnegative")
    if not math.isfinite(poll_interval) or poll_interval <= 0:
        raise ValueError("Lock poll interval must be finite and positive")
    lock_file = Path(lock_file)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with lock_file.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            def acquire():
                # Windows byte-range locks can extend beyond EOF.
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)

            def release():
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        elif os.name == "posix":
            import fcntl

            def acquire():
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            def release():
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        else:
            raise RuntimeError(f"Unsupported test locking platform: {os.name}")

        deadline = time.perf_counter() + timeout
        while True:
            try:
                acquire()
                break
            except OSError as error:
                if error.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    raise TimeoutError(f"Timed out acquiring shared fixture lock: {lock_file}") from error
                time.sleep(min(poll_interval, remaining))
        try:
            yield
        finally:
            release()
