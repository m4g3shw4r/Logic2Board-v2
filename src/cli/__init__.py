"""Logic2Board CLI package.

Installs a stderr filter BEFORE heavy imports so KiCad SWIG assertion
noise is suppressed from the very first import onward.
"""
from src.cli._stderr_filter import install as _install_stderr_filter

_install_stderr_filter()

from src.cli.main import main  # noqa: E402

__all__ = ["main"]
