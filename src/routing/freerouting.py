"""Freerouting Process Orchestration Bridge.

Runs the Freerouting autorouter as an isolated subprocess:
- Accepts Specctra DSN exports from KiCad
- Runs the Freerouting JAR or CLI wrapper
- Produces Specctra SES session files
- Implements prioritized auto-discovery for Freerouting JAR
- Handles process timeouts, cleanup of orphaned JVM processes, and execution metrics
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class FreeroutingNotFoundError(FileNotFoundError):
    """Raised when Freerouting JAR or executable cannot be located."""


class FreeroutingExecutionError(RuntimeError):
    """Raised when Freerouting execution fails or produces corrupt output."""


class FreeroutingOptions(BaseModel):
    """Configuration options for Freerouting autorouting execution."""

    model_config = ConfigDict(populate_by_name=True)

    jar_path: str | Path | None = Field(
        default=None,
        alias="jarPath",
        description="Explicit path to freerouting.jar or wrapper executable",
    )
    passes: int = Field(default=5, description="Maximum number of autorouting passes")
    threads: int = Field(default=1, description="Number of threads for route optimization")
    timeout_seconds: int = Field(
        default=120,
        alias="timeoutSeconds",
        description="Subprocess timeout in seconds",
    )
    extra_args: list[str] = Field(
        default_factory=list,
        alias="extraArgs",
        description="Additional command-line arguments to pass to Freerouting",
    )
    language: str = Field(default="en", description="Interface/logging language (en, de, zh)")


class FreeroutingResult(BaseModel):
    """Outcome and execution metrics of a Freerouting autorouter run."""

    model_config = ConfigDict(populate_by_name=True)

    ses_path: Path = Field(alias="sesPath", description="Path to generated Specctra SES session file")
    return_code: int = Field(alias="returnCode", description="Subprocess return code")
    stdout: str = Field(description="Captured standard output")
    stderr: str = Field(description="Captured standard error")
    duration_seconds: float = Field(alias="durationSeconds", description="Execution duration in seconds")
    success: bool = Field(description="Whether routing completed and valid SES was produced")
    routing_summary: dict[str, Any] | None = Field(
        default=None,
        alias="routingSummary",
        description="Parsed routing statistics (score, unrouted count, violations count)",
    )


def discover_freerouting_jar(explicit_path: str | Path | None = None) -> Path:
    """Discover Freerouting JAR or wrapper executable using a prioritized search chain.

    Priority:
    1. options.jar_path / explicit_path (if provided)
    2. FREEROUTING_JAR environment variable
    3. ~/tools/freerouting/*.jar
    4. /opt/freerouting/*.jar
    5. which freerouting (wrapper script on PATH)
    6. Raise FreeroutingNotFoundError
    """
    # 1. Explicit path
    if explicit_path:
        p = Path(explicit_path).expanduser().resolve()
        if p.exists() or explicit_path:
            return p
        raise FreeroutingNotFoundError(f"Specified Freerouting path does not exist: {explicit_path}")

    # 2. FREEROUTING_JAR environment variable
    env_path = os.environ.get("FREEROUTING_JAR")
    if env_path:
        return Path(env_path).expanduser().resolve()

    # 3. ~/tools/freerouting/*.jar
    home_tools = Path.home() / "tools" / "freerouting"
    if home_tools.is_dir():
        jars = sorted(home_tools.glob("*.jar"))
        if jars:
            return jars[0].resolve()

    # 4. /opt/freerouting/*.jar
    opt_tools = Path("/opt/freerouting")
    if opt_tools.is_dir():
        jars = sorted(opt_tools.glob("*.jar"))
        if jars:
            return jars[0].resolve()

    # 5. which freerouting
    which_bin = shutil.which("freerouting")
    if which_bin:
        return Path(which_bin).resolve()

    raise FreeroutingNotFoundError(
        "Freerouting JAR not found. Search order exhausted:\n"
        "  1. options.jar_path\n"
        "  2. FREEROUTING_JAR environment variable\n"
        "  3. ~/tools/freerouting/*.jar\n"
        "  4. /opt/freerouting/*.jar\n"
        "  5. 'freerouting' on PATH\n"
        "Please install Freerouting or set the FREEROUTING_JAR environment variable."
    )


def parse_routing_summary(text: str) -> dict[str, Any] | None:
    """Parse Freerouting standard output for final score and routing metrics."""
    match = re.search(
        r"(?:final score:?|score of)\s*([0-9.]+)\s*\(([0-9]+)\s+unrouted\s+and\s+([0-9]+)\s+violations\)",
        text or "",
        re.IGNORECASE,
    )
    if match:
        return {
            "score": float(match.group(1)),
            "unrouted": int(match.group(2)),
            "violations": int(match.group(3)),
        }
    return None


_WINDOWS = os.name == "nt"
# Each grace, forced-exit, and pipe-drain wait is bounded by two seconds.
# Win32 process creation flags: CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP.
_WINDOWS_CREATION_FLAGS = 0x00000004 | 0x00000200
_CLEANUP_SECONDS = 2.0


class _WindowsJob:
    """Own one Freerouting tree; attach its suspended root before it can spawn.

    Win32 contracts and structure layouts:
    https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects
    https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_extended_limit_information
    https://learn.microsoft.com/en-us/windows/win32/api/tlhelp32/ns-tlhelp32-threadentry32
    """

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                ("flags", wintypes.DWORD), ("minimum", ctypes.c_size_t),
                ("maximum", ctypes.c_size_t), ("active_limit", wintypes.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD),
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("basic", BasicLimits), ("io", ctypes.c_uint64 * 6),
                ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t),
            ]

        class Accounting(ctypes.Structure):
            _fields_ = [
                ("times", ctypes.c_int64 * 4), ("faults", wintypes.DWORD),
                ("total", wintypes.DWORD), ("active", wintypes.DWORD),
                ("terminated", wintypes.DWORD),
            ]

        class ThreadEntry(ctypes.Structure):
            _fields_ = [
                ("size", wintypes.DWORD), ("usage", wintypes.DWORD),
                ("thread_id", wintypes.DWORD), ("process_id", wintypes.DWORD),
                ("priority", wintypes.LONG), ("delta", wintypes.LONG),
                ("flags", wintypes.DWORD),
            ]

        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.ctypes = ctypes
        self.accounting_type = Accounting
        self.thread_type = ThreadEntry
        self.api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.api.CreateJobObjectW.restype = wintypes.HANDLE
        self.api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.api.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.api.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
        ]
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.api.OpenProcess.restype = wintypes.HANDLE
        self.api.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        self.api.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        self.api.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
        self.api.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
        self.api.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.api.OpenThread.restype = wintypes.HANDLE
        self.api.ResumeThread.argtypes = [wintypes.HANDLE]
        self.api.ResumeThread.restype = wintypes.DWORD
        self.handle = self.api.CreateJobObjectW(None, None)
        self._check(self.handle, "create Freerouting job")
        limits = ExtendedLimits()
        # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; breakaway remains disabled.
        limits.basic.flags = 0x2000
        try:
            self._check(self.api.SetInformationJobObject(
                self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits),
            ), "configure Freerouting job")
        except OSError:
            self.close()
            raise

    def _check(self, result: object, operation: str) -> None:
        """Raise a contextual Windows error instead of suppressing lifecycle failure."""
        if not result:
            raise OSError(f"{operation}: {self.ctypes.WinError(self.ctypes.get_last_error())}")

    def attach_and_resume(self, proc: subprocess.Popen[str]) -> None:
        """Assign the suspended root to the job, then resume its primary thread."""
        # PROCESS_SET_QUOTA | PROCESS_TERMINATE, required by AssignProcessToJobObject.
        process = self.api.OpenProcess(0x0101, False, proc.pid)
        self._check(process, "open suspended Freerouting process")
        try:
            self._check(self.api.AssignProcessToJobObject(self.handle, process), "assign Freerouting job")
        finally:
            self._check(self.api.CloseHandle(process), "close Freerouting assignment handle")
        # TH32CS_SNAPTHREAD. Only open/resume the suspended root's own thread.
        snapshot = self.api.CreateToolhelp32Snapshot(0x00000004, 0)
        if snapshot == self.ctypes.c_void_p(-1).value:
            self._check(False, "snapshot suspended Freerouting thread")
        try:
            entry = self.thread_type()
            entry.size = self.ctypes.sizeof(entry)
            found = self.api.Thread32First(snapshot, self.ctypes.byref(entry))
            while found:
                if entry.process_id == proc.pid:
                    thread = self.api.OpenThread(0x0002, False, entry.thread_id)  # THREAD_SUSPEND_RESUME
                    self._check(thread, "open suspended Freerouting thread")
                    try:
                        if self.api.ResumeThread(thread) == 0xFFFFFFFF:
                            self._check(False, "resume Freerouting thread")
                    finally:
                        self._check(self.api.CloseHandle(thread), "close Freerouting thread handle")
                    return
                found = self.api.Thread32Next(snapshot, self.ctypes.byref(entry))
            self._check(False, "find suspended Freerouting thread")
        finally:
            self._check(self.api.CloseHandle(snapshot), "close Freerouting thread snapshot")

    def active(self) -> bool:
        """Return whether the owned job still contains active processes."""
        data = self.accounting_type()
        self._check(self.api.QueryInformationJobObject(
            self.handle, 1, self.ctypes.byref(data), self.ctypes.sizeof(data), None,
        ), "query Freerouting job")
        return bool(data.active)

    def terminate(self) -> None:
        """Force termination of every process in this job only."""
        self._check(self.api.TerminateJobObject(self.handle, 1), "terminate Freerouting job")

    def close(self) -> None:
        """Confirm exit of any remaining descendants, then release the job handle."""
        try:
            if self.active():
                self.terminate()
                deadline = time.monotonic() + _CLEANUP_SECONDS
                while self.active() and time.monotonic() < deadline:
                    time.sleep(0.01)
                if self.active():
                    raise OSError("Freerouting job still active while closing")
        finally:
            # Kill-on-close remains a fallback if querying or termination fails.
            self._check(self.api.CloseHandle(self.handle), "close Freerouting job")


def _stop_process_tree(proc: subprocess.Popen[str], job: _WindowsJob | None) -> None:
    """Stop the owned tree, reap its root, and drain pipes within bounded waits.

    Windows console groups support CTRL_BREAK; hosts without a console fall back
    to the job's forced termination. POSIX descendants inherit the new session's
    process group. Descendants that deliberately detach are outside that contract.
    Raises OSError or TimeoutExpired if cleanup cannot be confirmed.
    """
    if job is not None:
        try:
            _send_windows_break(proc)
        except OSError:
            # Services and GUI hosts may have no console; the job still owns the tree.
            pass
        deadline = time.monotonic() + _CLEANUP_SECONDS
        while job.active() and time.monotonic() < deadline:
            time.sleep(0.01)
        if job.active():
            job.terminate()
        deadline = time.monotonic() + _CLEANUP_SECONDS
        while job.active() and time.monotonic() < deadline:
            time.sleep(0.01)
        if job.active():
            raise OSError(f"Freerouting job for PID {proc.pid} still has active processes")
    else:
        try:
            _signal_posix_group(proc.pid, force=False)
        except ProcessLookupError:
            pass  # The entire owned group has already exited.
        try:
            proc.communicate(timeout=_CLEANUP_SECONDS)
        except (subprocess.TimeoutExpired, UnicodeError, ValueError):
            pass  # Still force the group if pipe draining or decoding fails.
        try:
            _signal_posix_group(proc.pid, force=True)
        except ProcessLookupError:
            pass
    proc.wait(timeout=_CLEANUP_SECONDS)
    proc.communicate(timeout=_CLEANUP_SECONDS)


def _signal_posix_group(pid: int, *, force: bool) -> None:
    """Signal only the new session's owned group; never look up another group."""
    os.killpg(pid, signal.SIGKILL if force else signal.SIGTERM)


def _send_windows_break(proc: subprocess.Popen[str]) -> None:
    """Request graceful exit from the owned Windows console group."""
    proc.send_signal(signal.CTRL_BREAK_EVENT)


def run_freerouting(
    dsn_path: Path | str,
    output_ses_path: Path | str,
    options: FreeroutingOptions | None = None,
) -> FreeroutingResult:
    """Run Freerouting autorouter subprocess on a Specctra DSN file to produce an SES file.

    Guarantees:
    - Target SES output is produced via atomic rename from isolated staging.
    - Timeouts stop the owned Windows job or POSIX process group and close pipes.
    - Raises TimeoutError from TimeoutExpired, with cleanup failures in its message.
    - POSIX descendants must retain their inherited process group.
    - Returns structured FreeroutingResult with timing and parsed score.
    """
    opts = options or FreeroutingOptions()
    dsn = Path(dsn_path).resolve()
    target_ses = Path(output_ses_path).resolve()

    if not dsn.is_file():
        raise FileNotFoundError(f"Specctra DSN file does not exist: {dsn}")

    target_ses.parent.mkdir(parents=True, exist_ok=True)

    jar_path = discover_freerouting_jar(opts.jar_path)
    if not jar_path.exists():
        raise FreeroutingNotFoundError(f"Freerouting executable does not exist: {jar_path}")

    java_bin = shutil.which("java")
    is_jar = jar_path.suffix.lower() == ".jar"

    if is_jar and not java_bin:
        raise RuntimeError(
            "Java runtime executable 'java' not found on PATH. Java is required to run Freerouting JAR."
        )

    # Isolated staging output with mandatory .ses suffix for Freerouting format recognition
    staged_ses = target_ses.parent / f"{target_ses.stem}.{uuid.uuid4().hex}.stage.ses"

    if is_jar:
        cmd = [
            java_bin,
            "-jar",
            str(jar_path),
            "-de",
            str(dsn),
            "-do",
            str(staged_ses),
            "-mp",
            str(opts.passes),
            "-mt",
            str(opts.threads),
            "-l",
            opts.language,
        ] + opts.extra_args
    else:
        cmd = [
            str(jar_path),
            "-de",
            str(dsn),
            "-do",
            str(staged_ses),
            "-mp",
            str(opts.passes),
            "-mt",
            str(opts.threads),
            "-l",
            opts.language,
        ] + opts.extra_args

    start_time = time.monotonic()
    proc = None
    job = None
    stdout = ""
    stderr = ""
    return_code = -1

    try:
        job = _WindowsJob() if _WINDOWS else None
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            # Suspend Windows execution until the job owns the entire future tree.
            creationflags=_WINDOWS_CREATION_FLAGS if _WINDOWS else 0,
            start_new_session=not _WINDOWS,  # Isolate the POSIX process group for clean killpg.
        )
        if job is not None:
            try:
                job.attach_and_resume(proc)
            except OSError:
                # Assignment can fail under restrictive host jobs; never leave a suspended root.
                proc.kill()
                proc.communicate(timeout=_CLEANUP_SECONDS)
                raise
        stdout, stderr = proc.communicate(timeout=opts.timeout_seconds)
        return_code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        failures = []
        if proc is not None:
            try:
                _stop_process_tree(proc, job)
            except (OSError, subprocess.TimeoutExpired, UnicodeError, ValueError) as cleanup_error:
                failures.append(f"process tree PID {proc.pid}: {cleanup_error}")
        try:
            staged_ses.unlink(missing_ok=True)
        except OSError as cleanup_error:
            failures.append(f"remove staging {staged_ses}: {cleanup_error}")
        message = f"Freerouting timed out after {opts.timeout_seconds} seconds"
        if failures:
            message += "; cleanup failed: " + "; ".join(failures)
        raise TimeoutError(message) from exc
    except Exception as e:
        if proc is not None:
            try:
                _stop_process_tree(proc, job)
            except (OSError, subprocess.TimeoutExpired, UnicodeError, ValueError) as cleanup_error:
                e.add_note(f"Freerouting cleanup failed for PID {proc.pid}: {cleanup_error}")
                stderr += f"\nCleanup failed: {cleanup_error}"
        staged_ses.unlink(missing_ok=True)
        duration = time.monotonic() - start_time
        return FreeroutingResult(
            ses_path=target_ses,
            return_code=-1,
            stdout=stdout,
            stderr=f"{stderr}\n{e}".strip(),
            duration_seconds=round(duration, 3),
            success=False,
            routing_summary=None,
        )
    finally:
        pending_error = sys.exception()
        try:
            if job is not None:
                try:
                    job.close()
                except OSError as cleanup_error:
                    if pending_error is not None:
                        pending_error.add_note(f"Freerouting job close failed: {cleanup_error}")
                    else:
                        staged_ses.unlink(missing_ok=True)
                        raise FreeroutingExecutionError(f"Freerouting job close failed: {cleanup_error}") from cleanup_error
        finally:
            if proc is not None:
                for stream in (proc.stdout, proc.stderr):
                    if stream is not None:
                        stream.close()

    duration = time.monotonic() - start_time
    summary = parse_routing_summary(stdout)

    success = return_code == 0 and staged_ses.is_file() and staged_ses.stat().st_size > 0
    if success:
        os.replace(staged_ses, target_ses)
    else:
        staged_ses.unlink(missing_ok=True)

    return FreeroutingResult(
        ses_path=target_ses,
        return_code=return_code,
        stdout=stdout,
        stderr=stderr,
        duration_seconds=round(duration, 3),
        success=success,
        routing_summary=summary,
    )
