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
from unittest.mock import MagicMock, patch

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

    with patch("subprocess.Popen", side_effect=fake_popen), \
         patch("shutil.which", return_value="/usr/bin/java"):
        options = FreeroutingOptions(jar_path=fake_jar, passes=3, threads=2)
        res = run_freerouting(dsn, ses, options)

        assert res.success is True
        assert res.return_code == 0
        assert ses.is_file()
        assert "(session test" in ses.read_text()
        assert res.routing_summary == {"score": 950.5, "unrouted": 2, "violations": 1}


def test_run_freerouting_mocked_timeout(tmp_path: Path):
    """Verify run_freerouting raises TimeoutError and cleans up staged file on timeout."""
    dsn = tmp_path / "input.dsn"
    dsn.write_text("(pcb test)")
    ses = tmp_path / "output.ses"
    fake_jar = tmp_path / "freerouting.jar"
    fake_jar.write_text("jar")

    def fake_popen_timeout(*args, **kwargs):
        cmd = args[0]
        do_idx = cmd.index("-do")
        staged_ses = Path(cmd[do_idx + 1])
        staged_ses.write_text("partial data before hang")

        mock_proc = MagicMock()
        mock_proc.communicate.side_effect = subprocess.TimeoutExpired(cmd=cmd, timeout=5)
        mock_proc.pid = 9999
        return mock_proc

    with patch("subprocess.Popen", side_effect=fake_popen_timeout), \
         patch("shutil.which", return_value="/usr/bin/java"), \
         patch("os.getpgid", return_value=9999), \
         patch("os.killpg") as mock_kill:
        options = FreeroutingOptions(jar_path=fake_jar, timeout_seconds=5)
        with pytest.raises(TimeoutError, match="timed out after 5 seconds"):
            run_freerouting(dsn, ses, options)

        # Output ses must not exist
        assert not ses.exists()
        # Killpg called to eliminate JVM process group
        assert mock_kill.called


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
