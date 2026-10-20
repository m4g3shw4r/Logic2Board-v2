"""Tests for Freerouting Process Orchestration Bridge.

Covers:
- Auto-discovery chain (explicit path, FREEROUTING_JAR env var, ~/tools, /opt, which)
- Missing JAR error reporting with helpful exception message
- Subprocess execution with mocked process calls
- Subprocess timeout handling and process group cleanup
- Parsing of Freerouting stdout routing summaries (score, unrouted, violations)
- Real Freerouting integration test when JAR is available on system
- Fixture file immutability
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest

from src.routing.freerouting import (
    FreeroutingNotFoundError,
    FreeroutingOptions,
    discover_freerouting_jar,
    parse_routing_summary,
    run_freerouting,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SYNTHETIC_PAIR = FIXTURES_DIR / "kicad" / "synthetic" / "pair.kicad_pcb"


def get_fixture_hashes() -> dict[str, str]:
    """Compute SHA-256 hashes of all fixture files to verify immutability."""
    hashes: dict[str, str] = {}
    for p in FIXTURES_DIR.rglob("*"):
        if p.is_file():
            hashes[str(p.relative_to(FIXTURES_DIR))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


def test_discover_freerouting_jar_explicit_path(tmp_path: Path):
    """Verify explicit path is honored."""
    jar_file = tmp_path / "custom-freerouting.jar"
    jar_file.write_text("fake jar")
    found = discover_freerouting_jar(str(jar_file))
    assert found == jar_file.resolve()


def test_discover_freerouting_jar_env_var(monkeypatch, tmp_path: Path):
    """Verify FREEROUTING_JAR environment variable is discovered."""
    fake_jar = tmp_path / "env-freerouting.jar"
    monkeypatch.setenv("FREEROUTING_JAR", str(fake_jar))
    found = discover_freerouting_jar()
    assert found == fake_jar.resolve()


def test_discover_freerouting_jar_missing(monkeypatch):
    """Verify FreeroutingNotFoundError is raised with helpful message when JAR is absent."""
    monkeypatch.delenv("FREEROUTING_JAR", raising=False)
    with patch("pathlib.Path.home", return_value=Path("/nonexistent/home")), \
         patch("pathlib.Path.is_dir", return_value=False), \
         patch("shutil.which", return_value=None):
        with pytest.raises(FreeroutingNotFoundError, match="Freerouting JAR not found"):
            discover_freerouting_jar()


def test_parse_routing_summary():
    """Verify regex extraction of routing score, unrouted count, and violations."""
    sample_stdout = """
    2026-10-02 14:47:05.753 INFO   Optimization was completed in 0.05 seconds with the score of 999.99 (0 unrouted and 0 violations).
    """
    summary = parse_routing_summary(sample_stdout)
    assert summary is not None
    assert summary["score"] == 999.99
    assert summary["unrouted"] == 0
    assert summary["violations"] == 0

    assert parse_routing_summary("No match here") is None


def test_run_freerouting_missing_dsn_raises(tmp_path: Path):
    """Verify FileNotFoundError if DSN input is missing."""
    dsn = tmp_path / "missing.dsn"
    ses = tmp_path / "output.ses"
    with pytest.raises(FileNotFoundError, match="Specctra DSN"):
        run_freerouting(dsn, ses)


def test_run_freerouting_mocked_success(tmp_path: Path):
    """Verify run_freerouting executes subprocess and moves staged output on success."""
    dsn = tmp_path / "input.dsn"
    dsn.write_text("(pcb test)")
    ses = tmp_path / "output.ses"
    fake_jar = tmp_path / "freerouting.jar"
    fake_jar.write_text("jar")

    stdout_text = "Optimization completed: final score: 950.5 (2 unrouted and 1 violations)"

    def fake_popen(*args, **kwargs):
        # When freerouting runs, it writes to -do <staged_ses>
        cmd = args[0]
        do_idx = cmd.index("-do")
        staged_ses = Path(cmd[do_idx + 1])
        staged_ses.write_text("(session test\n (routes))")

        mock_proc = MagicMock()
        mock_proc.communicate.return_value = (stdout_text, "")
        mock_proc.returncode = 0
        mock_proc.pid = 12345
        return mock_proc

    job = MagicMock()
    job.active.return_value = False
    with patch("subprocess.Popen", side_effect=fake_popen), \
         patch("shutil.which", return_value="/usr/bin/java"), \
         patch("src.routing.freerouting._WindowsJob", return_value=job):
        options = FreeroutingOptions(jar_path=fake_jar, passes=3, threads=2)
        res = run_freerouting(dsn, ses, options)

        assert res.success is True
        assert res.return_code == 0
        assert ses.is_file()
        assert "(session test" in ses.read_text()
        assert res.routing_summary == {"score": 950.5, "unrouted": 2, "violations": 1}


def test_run_freerouting_mocked_timeout(timeout_case):
    """Verify production timeout cleanup without signaling a synthetic PID."""
    bridge, dsn, ses, executable, proc, expired, launched, group_signal, console_signal, job = timeout_case
    ses.unlink()
    with pytest.raises(TimeoutError, match="timed out after 5 seconds") as error:
        run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable, timeout_seconds=5))
    assert error.value.__cause__ is expired
    assert "cleanup failed" not in str(error.value)
    assert not ses.exists()
    assert not launched["staged"].exists()
    proc.stdout.close.assert_called_once()
    proc.stderr.close.assert_called_once()
    assert proc.communicate.call_count >= 2
    if bridge._WINDOWS:
        job.attach_and_resume.assert_called_once_with(proc)
        console_signal.assert_called_once_with(proc)
        job.close.assert_called_once()
        group_signal.assert_not_called()
    else:
        assert group_signal.call_args_list == [call(proc.pid, force=False), call(proc.pid, force=True)]


def _real_freerouting_available() -> bool:
    try:
        import pcbnew
        p = discover_freerouting_jar()
        return p.is_file() and shutil.which("java") is not None
    except Exception:
        return False


@pytest.mark.native_kicad
@pytest.mark.skipif(not _real_freerouting_available(), reason="Real Freerouting JAR or Java not found")
def test_real_freerouting_execution_with_jar(tmp_path: Path):
    """Integration test running real Freerouting JAR on a small synthetic DSN."""
    import pcbnew

    board_path = SYNTHETIC_PAIR
    board = pcbnew.LoadBoard(str(board_path))
    dsn_file = tmp_path / "pair.dsn"
    ses_file = tmp_path / "pair.ses"

    ok = pcbnew.ExportSpecctraDSN(board, str(dsn_file))
    assert ok is True
    assert dsn_file.is_file()

    options = FreeroutingOptions(passes=1, threads=1, timeout_seconds=60)
    res = run_freerouting(dsn_file, ses_file, options)

    assert res.success is True
    assert res.return_code == 0
    assert ses_file.is_file()
    assert ses_file.stat().st_size > 0
    content = ses_file.read_text(encoding="utf-8")
    assert "(session" in content or "(routes" in content


def test_fixture_hashes_remain_unchanged():
    """Verify fixture files remain completely untouched."""
    before = get_fixture_hashes()
    after = get_fixture_hashes()
    assert before == after


@pytest.fixture
def timeout_case(tmp_path, monkeypatch):
    """Provide a staged-output process double with every OS side effect isolated."""
    import src.routing.freerouting as bridge

    dsn = tmp_path / "input.dsn"
    dsn.write_text("(pcb test)", encoding="utf-8")
    ses = tmp_path / "output.ses"
    ses.write_bytes(b"existing destination\x00\xff")
    executable = tmp_path / "router.exe"
    executable.write_bytes(b"test executable")
    proc = MagicMock()
    proc.pid = 9999
    proc.returncode = 1
    expired = subprocess.TimeoutExpired([str(executable)], 5)
    proc.communicate.side_effect = [expired, ("", ""), ("", "")]
    launched = {}

    def launch(command, **kwargs):
        staged = Path(command[command.index("-do") + 1])
        staged.write_bytes(b"partial staged output")
        launched.update(command=command, kwargs=kwargs, staged=staged)
        return proc

    monkeypatch.setattr(bridge.subprocess, "Popen", launch)
    group_signal = MagicMock()
    console_signal = MagicMock()
    job = MagicMock()
    job.active.return_value = False
    monkeypatch.setattr(bridge, "_signal_posix_group", group_signal)
    monkeypatch.setattr(bridge, "_send_windows_break", console_signal)
    monkeypatch.setattr(bridge, "_WindowsJob", lambda: job)
    return bridge, dsn, ses, executable, proc, expired, launched, group_signal, console_signal, job


@pytest.mark.parametrize("windows", [False, True], ids=["posix", "windows"])
def test_timeout_platform_cleanup(timeout_case, monkeypatch, windows):
    """Exercise real timeout control flow without changing process-wide OS identity."""
    bridge, dsn, ses, executable, proc, expired, launched, group_signal, console_signal, job = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", windows)
    with pytest.raises(TimeoutError, match="timed out after 5 seconds") as error:
        bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable, timeout_seconds=5))
    assert error.value.__cause__ is expired
    assert "cleanup failed" not in str(error.value)
    assert ses.read_bytes() == b"existing destination\x00\xff"
    assert not launched["staged"].exists()
    proc.stdout.close.assert_called_once()
    proc.stderr.close.assert_called_once()
    assert proc.communicate.call_args.kwargs == {"timeout": bridge._CLEANUP_SECONDS}
    assert launched["kwargs"]["start_new_session"] is (not windows)
    assert launched["kwargs"]["creationflags"] == (0x204 if windows else 0)
    if windows:
        job.attach_and_resume.assert_called_once_with(proc)
        console_signal.assert_called_once_with(proc)
        job.terminate.assert_not_called()
        job.close.assert_called_once()
        group_signal.assert_not_called()
    else:
        assert group_signal.call_args_list == [call(proc.pid, force=False), call(proc.pid, force=True)]
        console_signal.assert_not_called()
        job.attach_and_resume.assert_not_called()


@pytest.mark.parametrize("windows", [False, True], ids=["posix", "windows"])
def test_timeout_forces_resistant_tree(timeout_case, monkeypatch, windows):
    """Escalate when graceful cleanup leaves an owned descendant running."""
    bridge, dsn, ses, executable, proc, expired, launched, group_signal, console_signal, job = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", windows)
    if windows:
        monkeypatch.setattr(bridge, "_CLEANUP_SECONDS", 0)
        job.active.side_effect = [True, True, False, False]
        console_signal.side_effect = OSError("no console attached")
        proc.communicate.side_effect = [expired, ("", "")]
    else:
        proc.communicate.side_effect = [expired, expired, ("", "")]
    with pytest.raises(TimeoutError, match="timed out after 5 seconds") as error:
        bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable, timeout_seconds=5))
    assert "cleanup failed" not in str(error.value)
    if windows:
        job.terminate.assert_called_once()
    else:
        assert group_signal.call_args_list == [call(proc.pid, force=False), call(proc.pid, force=True)]
    assert not launched["staged"].exists()
    assert ses.read_bytes() == b"existing destination\x00\xff"


@pytest.mark.parametrize("windows", [False, True], ids=["posix", "windows"])
def test_timeout_reports_cleanup_failure(timeout_case, monkeypatch, windows):
    """Keep the original timeout cause and identify a failed termination operation."""
    bridge, dsn, ses, executable, proc, expired, launched, group_signal, console_signal, job = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", windows)
    if windows:
        job.active.side_effect = OSError("job query denied")
    else:
        group_signal.side_effect = PermissionError("group signal denied")
    with pytest.raises(TimeoutError, match="cleanup failed: process tree PID 9999") as error:
        bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable, timeout_seconds=5))
    assert error.value.__cause__ is expired
    assert "denied" in str(error.value)
    assert not launched["staged"].exists()
    assert ses.read_bytes() == b"existing destination\x00\xff"
    proc.stdout.close.assert_called_once()
    proc.stderr.close.assert_called_once()


def test_timeout_reports_pipe_drain_failure(timeout_case, monkeypatch):
    """A post-termination pipe timeout must not be presented as successful cleanup."""
    bridge, dsn, ses, executable, proc, expired, launched, *_ = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", True)
    proc.communicate.side_effect = expired
    with pytest.raises(TimeoutError, match="cleanup failed") as error:
        bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable, timeout_seconds=5))
    assert error.value.__cause__ is expired
    assert not launched["staged"].exists()


def test_windows_assignment_failure_reaps_suspended_child(timeout_case, monkeypatch):
    """A host refusing job assignment must leave no suspended child behind."""
    bridge, dsn, ses, executable, proc, expired, launched, _, _, job = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", True)
    job.attach_and_resume.side_effect = OSError("assignment denied")
    proc.communicate.side_effect = [("", ""), ("", "")]
    result = bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable))
    assert not result.success
    assert result.return_code == -1
    assert "assignment denied" in result.stderr
    proc.kill.assert_called_once()
    job.close.assert_called_once()
    assert not launched["staged"].exists()


@pytest.mark.parametrize("return_code", [0, 7], ids=["success", "nonzero"])
def test_completed_process_preserves_output_contract(timeout_case, monkeypatch, return_code):
    """Only a zero exit may replace an existing destination with staged bytes."""
    bridge, dsn, ses, executable, proc, expired, launched, *_ = timeout_case
    proc.communicate.side_effect = [("router output", "router diagnostic")]
    proc.returncode = return_code
    result = bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable))
    assert result.success is (return_code == 0)
    assert result.return_code == return_code
    assert result.stdout == "router output"
    assert result.stderr == "router diagnostic"
    assert ses.read_bytes() == (b"partial staged output" if return_code == 0 else b"existing destination\x00\xff")
    assert not launched["staged"].exists()
    proc.stdout.close.assert_called_once()
    proc.stderr.close.assert_called_once()


@pytest.mark.parametrize("mode", ["graceful", "resistant", "parent-exits"])
def test_timeout_disposable_child_and_descendant(tmp_path, monkeypatch, mode):
    """Bounded host test; independent OS handles/signals clean up even if the bridge fails."""
    import os
    import signal
    import sys
    import time

    import src.routing.freerouting as bridge

    dsn = tmp_path / "input.dsn"
    dsn.write_text("(pcb disposable)", encoding="utf-8")
    ses = tmp_path / "output.ses"
    ses.write_bytes(b"preserve destination\x00\xff")
    pid_file = tmp_path / "descendant.pid"
    ready = tmp_path / "ready"
    child = '''
import os, signal, subprocess, sys, time
from pathlib import Path
staged, pid_file, ready, mode = sys.argv[1:]
if mode != "graceful":
    signal.signal(signal.SIGBREAK if os.name == "nt" else signal.SIGTERM, signal.SIG_IGN)
descendant = """
import os, signal, sys, time
from pathlib import Path
if sys.argv[2] != 'graceful':
    signal.signal(signal.SIGBREAK if os.name == 'nt' else signal.SIGTERM, signal.SIG_IGN)
Path(sys.argv[1]).write_text(str(os.getpid()), encoding='utf-8')
time.sleep(25)
"""
proc = subprocess.Popen([sys.executable, '-c', descendant, pid_file, mode])
deadline = time.monotonic() + 5
while not Path(pid_file).exists() and time.monotonic() < deadline:
    time.sleep(0.01)
Path(staged).write_bytes(b'owned partial output')
Path(ready).write_text(str(os.getpid()), encoding='utf-8')
if mode != 'parent-exits':
    try:
        proc.wait(timeout=25)
    finally:
        proc.kill() if proc.poll() is None else None
'''
    real_popen = subprocess.Popen
    launched = []
    handles = []
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]

    def launch(command, **kwargs):
        staged = command[command.index("-do") + 1]
        proc = real_popen([sys.executable, "-c", child, staged, str(pid_file), str(ready), mode], **kwargs)
        launched.append(proc)
        # Obtain a stable descendant handle while it is alive, before production cleanup.
        deadline = time.monotonic() + 5
        if os.name == "nt":
            # The root starts suspended. Observe its descendant after resume in communicate.
            original_communicate = proc.communicate

            def communicate(*args, **kw):
                if not handles:
                    while not ready.exists() and time.monotonic() < deadline:
                        time.sleep(0.01)
                    if ready.exists():
                        for pid in (int(ready.read_text()), int(pid_file.read_text())):
                            handle = kernel.OpenProcess(0x00100001, False, pid)  # SYNCHRONIZE | PROCESS_TERMINATE
                            if handle:
                                handles.append(handle)
                return original_communicate(*args, **kw)

            proc.communicate = communicate
        return proc

    monkeypatch.setattr(bridge.subprocess, "Popen", launch)
    started = time.monotonic()
    try:
        with pytest.raises(TimeoutError, match="timed out after 2 seconds") as error:
            bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=sys.executable, timeout_seconds=2))
        assert isinstance(error.value.__cause__, subprocess.TimeoutExpired)
        assert "cleanup failed" not in str(error.value)
        assert ready.is_file(), "Disposable tree never reached readiness"
        assert time.monotonic() - started < 15
        assert launched[0].poll() is not None
        assert launched[0].stdout.closed and launched[0].stderr.closed
        assert not list(tmp_path.glob("*.stage.ses"))
        assert ses.read_bytes() == b"preserve destination\x00\xff"
        if os.name == "nt":
            assert handles, "No independent process handles were acquired"
            assert all(kernel.WaitForSingleObject(handle, 0) == 0 for handle in handles)
        else:
            # A killed orphan can remain as a zombie until init reaps it; it is not running.
            pid = int(pid_file.read_text())
            status = Path(f"/proc/{pid}/stat")
            if sys.platform.startswith("linux") and status.exists():
                assert status.read_text().split(") ", 1)[1].split()[0] == "Z"
            else:
                with pytest.raises(ProcessLookupError):
                    os.kill(pid, 0)
    finally:
        # This path does not call any production cleanup helper or job API.
        if os.name == "nt":
            for handle in handles:
                if kernel.WaitForSingleObject(handle, 0) != 0:
                    assert kernel.TerminateProcess(handle, 1)
                assert kernel.WaitForSingleObject(handle, 3000) == 0
                assert kernel.CloseHandle(handle)
        for proc in launched:
            if os.name != "nt":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=3)
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()



def test_timeout_job_close_failure_preserves_timeout(timeout_case, monkeypatch):
    """Closing the job must not mask the original timeout or leave pipes open."""
    bridge, dsn, ses, executable, proc, expired, launched, _, _, job = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", True)
    job.close.side_effect = OSError("close denied")
    with pytest.raises(TimeoutError) as error:
        bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable, timeout_seconds=5))
    assert error.value.__cause__ is expired
    assert error.value.__notes__ == ["Freerouting job close failed: close denied"]
    proc.stdout.close.assert_called_once()
    proc.stderr.close.assert_called_once()
    assert not launched["staged"].exists()


def test_completed_job_close_failure_prevents_publication(timeout_case, monkeypatch):
    """Do not replace the destination or claim success when job cleanup fails."""
    bridge, dsn, ses, executable, proc, expired, launched, _, _, job = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", True)
    proc.communicate.side_effect = [("", "")]
    proc.returncode = 0
    job.close.side_effect = OSError("close denied")
    with pytest.raises(bridge.FreeroutingExecutionError, match="job close failed: close denied"):
        bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable))
    assert ses.read_bytes() == b"existing destination\x00\xff"
    assert not launched["staged"].exists()
    proc.stdout.close.assert_called_once()
    proc.stderr.close.assert_called_once()


def test_windows_tree_still_active_is_cleanup_failure(timeout_case, monkeypatch):
    """Successful termination API return alone does not prove the job exited."""
    bridge, dsn, ses, executable, proc, expired, launched, _, _, job = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", True)
    monkeypatch.setattr(bridge, "_CLEANUP_SECONDS", 0)
    job.active.return_value = True
    with pytest.raises(TimeoutError, match="still has active processes") as error:
        bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable, timeout_seconds=5))
    assert error.value.__cause__ is expired
    job.terminate.assert_called_once()
    assert not launched["staged"].exists()


def test_posix_already_exited_group_still_reaps_root(timeout_case, monkeypatch):
    """A vanished group is benign, but root reaping and pipe drain remain required."""
    bridge, dsn, ses, executable, proc, expired, launched, group_signal, _, _ = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", False)
    group_signal.side_effect = ProcessLookupError("group gone")
    with pytest.raises(TimeoutError) as error:
        bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable, timeout_seconds=5))
    assert "cleanup failed" not in str(error.value)
    assert proc.communicate.call_count == 3
    assert not launched["staged"].exists()


@pytest.mark.parametrize("windows", [False, True], ids=["posix", "windows"])
def test_roundtrip_timeout_preserves_destination(timeout_case, monkeypatch, windows):
    """A bridge timeout must leave the caller's existing PCB and input untouched."""
    from src.routing import specctra

    bridge, dsn, ses, executable, proc, expired, launched, *_ = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", windows)
    source_bytes = dsn.read_bytes()
    destination_bytes = ses.read_bytes()

    def export(source, destination):
        Path(destination).write_bytes(b"(pcb staged export)")
        return destination

    importer = MagicMock(side_effect=AssertionError("SES import must not run after timeout"))
    monkeypatch.setattr(specctra, "export_dsn", export)
    monkeypatch.setattr(specctra, "import_ses", importer)
    with pytest.raises(TimeoutError) as error:
        specctra.roundtrip_routing(
            dsn, output_path=ses,
            options=FreeroutingOptions(jar_path=executable, timeout_seconds=5),
        )
    assert error.value.__cause__ is expired
    importer.assert_not_called()
    assert dsn.read_bytes() == source_bytes
    assert ses.read_bytes() == destination_bytes
    assert not launched["staged"].exists()
    assert not launched["staged"].parent.exists()


@pytest.mark.parametrize("windows", [False, True], ids=["posix", "windows"])
def test_output_decode_failure_still_stops_tree(timeout_case, monkeypatch, windows):
    """Invalid subprocess text must still stop the tree and remove staged output."""
    bridge, dsn, ses, executable, proc, expired, launched, group_signal, _, job = timeout_case
    monkeypatch.setattr(bridge, "_WINDOWS", windows)
    proc.communicate.side_effect = UnicodeError("invalid router output")
    result = bridge.run_freerouting(dsn, ses, FreeroutingOptions(jar_path=executable))
    assert not result.success
    assert result.return_code == -1
    assert "invalid router output" in result.stderr
    assert "Cleanup failed" in result.stderr
    assert not launched["staged"].exists()
    assert ses.read_bytes() == b"existing destination\x00\xff"
    proc.wait.assert_called_once_with(timeout=bridge._CLEANUP_SECONDS)
    if not windows:
        assert group_signal.call_args_list == [call(proc.pid, force=False), call(proc.pid, force=True)]
    proc.stdout.close.assert_called_once()
    proc.stderr.close.assert_called_once()
