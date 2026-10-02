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
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time
from typing import Any, Optional, Union
import uuid
from pydantic import BaseModel, ConfigDict, Field


class FreeroutingNotFoundError(FileNotFoundError):
    """Raised when Freerouting JAR or executable cannot be located."""
    pass


class FreeroutingExecutionError(RuntimeError):
    """Raised when Freerouting execution fails or produces corrupt output."""
    pass


class FreeroutingOptions(BaseModel):
    """Configuration options for Freerouting autorouting execution."""

    model_config = ConfigDict(populate_by_name=True)

    jar_path: Optional[Union[str, Path]] = Field(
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
    routing_summary: Optional[dict[str, Any]] = Field(
        default=None,
        alias="routingSummary",
        description="Parsed routing statistics (score, unrouted count, violations count)",
    )


def discover_freerouting_jar(explicit_path: Optional[str | Path] = None) -> Path:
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


def parse_routing_summary(text: str) -> Optional[dict[str, Any]]:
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


def run_freerouting(
    dsn_path: Path | str,
    output_ses_path: Path | str,
    options: Optional[FreeroutingOptions] = None,
) -> FreeroutingResult:
    """Run Freerouting autorouter subprocess on a Specctra DSN file to produce an SES file.

    Guarantees:
    - Target SES output is produced via atomic rename from isolated staging.
    - Subprocess timeouts kill the entire process group to prevent orphaned JVMs.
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

    start_time = time.time()
    proc = None
    stdout = ""
    stderr = ""
    return_code = -1

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,  # Isolate process group for clean killpg
        )
        stdout, stderr = proc.communicate(timeout=opts.timeout_seconds)
        return_code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        if proc:
            pgid = None
            try:
                pgid = os.getpgid(proc.pid)
            except OSError:
                pgid = proc.pid
            if pgid:
                try:
                    os.killpg(pgid, signal.SIGTERM)
                    proc.wait(timeout=2.0)
                except Exception:
                    try:
                        os.killpg(pgid, signal.SIGKILL)
                    except Exception:
                        pass
        staged_ses.unlink(missing_ok=True)
        duration = time.time() - start_time
        raise TimeoutError(
            f"Freerouting timed out after {opts.timeout_seconds} seconds"
        ) from exc
    except Exception as e:
        staged_ses.unlink(missing_ok=True)
        duration = time.time() - start_time
        return FreeroutingResult(
            ses_path=target_ses,
            return_code=-1,
            stdout=stdout,
            stderr=f"{stderr}\n{e}".strip(),
            duration_seconds=round(duration, 3),
            success=False,
            routing_summary=None,
        )

    duration = time.time() - start_time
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
