"""Logic2Board CLI package."""
import os as _os

# Silence HF Hub telemetry and progress bars before any heavy import
_os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
_os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
_os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")
_os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
_os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from src.cli._stderr_filter import install as _install_stderr_filter

_install_stderr_filter()

from src.cli.main import main  # noqa: E402

__all__ = ["main"]
