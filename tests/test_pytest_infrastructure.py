"""Portable fixture regression checks; no routing/native commands are executed."""
from __future__ import annotations

import errno
import importlib
import multiprocessing
import os
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

import pytest

from tests._file_lock import file_lock

ROOT = Path(__file__).resolve().parents[1]


def _holder(path, ready, release, finished):
    with file_lock(Path(path), timeout=5):
        ready.set()
        if not release.wait(10):
            raise RuntimeError("Parent did not release holder")
    finished.set()


def _contender(path, attempted, retry, entered, results):
    attempted.set()
    started = time.perf_counter()
    try:
        with file_lock(Path(path), timeout=0.2, poll_interval=0.01):
            results.put(("unexpected-entry", 0))
            return
    except TimeoutError:
        results.put(("timed-out", time.perf_counter() - started))
    if not retry.wait(10):
        raise RuntimeError("Parent did not allow retry")
    with file_lock(Path(path), timeout=5):
        entered.set()
    results.put(("entered-after-release", 0))


def _exception_holder(path, released, stop):
    try:
        with file_lock(Path(path), timeout=5):
            raise RuntimeError("intentional critical-section failure")
    except RuntimeError:
        released.set()
    if not stop.wait(10):
        raise RuntimeError("Parent did not finish exception test")


def _finish(*processes):
    for process in processes:
        if process.pid is not None:
            process.join(3)
            if process.is_alive():
                process.terminate()
                process.join(3)
            if process.is_alive():
                process.kill()
                process.join(3)


def test_spawned_process_exclusion_timeout_then_progress(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    ready, release, finished = (ctx.Event() for _ in range(3))
    attempted, retry, entered = (ctx.Event() for _ in range(3))
    results = ctx.Queue()
    path = tmp_path / "shared.lock"
    path.write_bytes(b"persistent sentinel")
    inode = path.stat().st_ino
    holder = ctx.Process(target=_holder, args=(str(path), ready, release, finished))
    contender = ctx.Process(target=_contender, args=(str(path), attempted, retry, entered, results))
    try:
        holder.start()
        assert ready.wait(8), "holder failed to enter"
        contender.start()
        assert attempted.wait(8), "contender failed to start"
        status, elapsed = results.get(timeout=8)
        assert status == "timed-out", "contender entered while holder still owned lock"
        assert 0.15 <= elapsed < 5
        assert not entered.is_set()
        assert not finished.is_set()
        release.set()
        assert finished.wait(8)
        retry.set()
        assert entered.wait(8)
        assert results.get(timeout=8)[0] == "entered-after-release"
        holder.join(5)
        contender.join(5)
        assert holder.exitcode == contender.exitcode == 0
        assert path.read_bytes() == b"persistent sentinel"
        assert path.stat().st_ino == inode
    finally:
        release.set()
        retry.set()
        _finish(holder, contender)
        results.close()
        results.join_thread()


def test_lock_released_after_exception_while_owner_still_alive(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    released, stop = ctx.Event(), ctx.Event()
    path = tmp_path / "exception.lock"
    child = ctx.Process(target=_exception_holder, args=(str(path), released, stop))
    try:
        child.start()
        assert released.wait(8)
        assert child.is_alive()
        with file_lock(path, timeout=1):
            assert child.is_alive(), "prove release came from context exit, not process death"
        stop.set()
        child.join(5)
        assert child.exitcode == 0
        assert path.exists()
    finally:
        stop.set()
        _finish(child)


def test_immediate_contention_and_unexpected_os_errors(tmp_path, monkeypatch):
    path = tmp_path / "single.lock"
    with file_lock(path):
        with pytest.raises(TimeoutError):
            with file_lock(path, timeout=0):
                pytest.fail("second handle acquired an owned lock")
    module = importlib.import_module("msvcrt" if os.name == "nt" else "fcntl")
    method = "locking" if os.name == "nt" else "flock"

    def bad_descriptor(*args):
        raise OSError(errno.EBADF, "injected bad descriptor")

    monkeypatch.setattr(module, method, bad_descriptor)
    with pytest.raises(OSError) as error:
        with file_lock(path, timeout=0):
            pytest.fail("unexpected OS errors must propagate")
    assert error.value.errno == errno.EBADF


@pytest.mark.parametrize("options", [{"timeout": -1}, {"timeout": float("inf")},
                                    {"poll_interval": 0}, {"poll_interval": float("nan")}])
def test_invalid_lock_policy(tmp_path, options):
    with pytest.raises(ValueError):
        with file_lock(tmp_path / "invalid.lock", **options):
            pytest.fail("invalid lock policy accepted")


def _python(code, *args, timeout=60, extra_env=None):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH", "")])),
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    if extra_env:
        env.update(extra_env)
    return subprocess.run([sys.executable, "-c", code, *map(str, args)], cwd=ROOT,
                          env=env, capture_output=True, text=True, timeout=timeout)


IMPORT_GUARD = """
import builtins, sys
original_import = builtins.__import__
forbidden = ('src.emit','src.propose','src.verification','src.kicad','src.routing',
             'src.knowledge.ingest','src.knowledge.search','torch','transformers',
             'sentence_transformers','sqlite_vec','pydantic','httpx')
def guarded(name, *args, **kwargs):
    if any(name == prefix or name.startswith(prefix + '.') for prefix in forbidden):
        raise AssertionError('Forbidden eager import: ' + name)
    return original_import(name, *args, **kwargs)
builtins.__import__ = guarded
"""


def test_root_configuration_import_is_lightweight():
    result = _python("import pytest\n" + IMPORT_GUARD + """
forbidden += ("fcntl", "msvcrt")
import runpy
runpy.run_path('tests/conftest.py')
assert not any(name.startswith(('src.emit', 'src.verification', 'src.kicad')) for name in sys.modules)
print('root configuration imported without engineering dependencies')
""")
    assert result.returncode == 0, result.stdout + result.stderr


def test_normal_document_matrix_with_engineering_and_network_blocked():
    # pypdf is allowed: its real integration tests run when already installed.
    result = _python("""
import pytest, socket
""" + IMPORT_GUARD + """
def audit(event, args):
    if event in {"socket.__new__", "socket.connect", "socket.getaddrinfo"}:
        raise AssertionError("Network forbidden: " + event)
sys.addaudithook(audit)
raise SystemExit(pytest.main(['tests/test_document_catalog.py',
    'tests/test_document_navigation.py', 'tests/test_knowledge_extractors.py', '-q']))
""")
    assert result.returncode == 0, result.stdout + result.stderr


def _probe(source, prelude="", after="", expected=0):
    # Child tests inherit the real tests/conftest.py and repository pyproject.
    with tempfile.TemporaryDirectory(prefix="_infra_probe_", dir=ROOT / "tests") as folder:
        path = Path(folder) / "test_probe.py"
        path.write_text(source, encoding="utf-8")
        result = _python(prelude + """
import pytest, sys
status = pytest.main([sys.argv[1], '-q'])
""" + after + """
raise SystemExit(status)
""", path, extra_env={"PYTEST_XDIST_WORKER": "gw-proof"})
    assert result.returncode == expected, result.stdout + result.stderr
    return result


NATIVE_STUB = """
import importlib.abc, importlib.util, types
from pathlib import Path
class NativeLoader(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {'src.kicad', 'src.kicad.cli'}:
            return importlib.util.spec_from_loader(fullname, self, is_package=fullname == 'src.kicad')
    def create_module(self, spec):
        return None
    def exec_module(self, module):
        module.DEFAULT_LOG_FILE = Path('original.log')
import sys
sys.meta_path.insert(0, NativeLoader())
"""
NATIVE_PROBE = """
import sys
from pathlib import Path
import pytest
{collection}
{marker}
def test_native_logging(tmp_path):
    import src.kicad
    import src.kicad.cli
    expected = tmp_path / 'kicad-cli-gw-proof.log'
    assert src.kicad.DEFAULT_LOG_FILE == expected
    assert src.kicad.cli.DEFAULT_LOG_FILE == expected
    # Dispatch check only. No native invocation or gate result is fabricated.
    src.kicad.cli.DEFAULT_LOG_FILE.write_text('warning', encoding='utf-8')
    assert expected.read_text('utf-8') == 'warning'
"""


@pytest.mark.parametrize("deferred", [False, True])
def test_logging_isolation_for_loaded_and_explicit_native_tests(deferred):
    collection = "assert 'src.kicad' not in sys.modules" if deferred else "import src.kicad.cli"
    marker = "@pytest.mark.native_kicad" if deferred else ""
    _probe(NATIVE_PROBE.format(collection=collection, marker=marker), prelude=NATIVE_STUB, after="""
assert sys.modules['src.kicad'].DEFAULT_LOG_FILE == Path('original.log')
assert sys.modules['src.kicad.cli'].DEFAULT_LOG_FILE == Path('original.log')
""")


@pytest.mark.parametrize("fixture,missing", [
    ("baseline_por_circuits", "src.emit.circuit"),
    ("per_worker_kicad_log", "src.kicad"),
])
def test_required_fixture_import_errors_are_not_hidden(fixture, missing):
    prelude = """
import builtins
original = builtins.__import__
def fail_required(name, *args, **kwargs):
    if name == MISSING:
        raise ModuleNotFoundError('required fixture dependency unavailable: ' + name, name=name)
    return original(name, *args, **kwargs)
builtins.__import__ = fail_required
""".replace("MISSING", repr(missing))
    marker = "@pytest.mark.native_kicad" if fixture == "per_worker_kicad_log" else ""
    result = _probe("import pytest\n" + marker + "\ndef test_requires(" + fixture + "):\n    pytest.fail('body must not run')\n",
                    prelude=prelude, expected=1)
    assert "required fixture dependency unavailable: " + missing in result.stdout
    assert "1 error" in result.stdout
    assert "1 skipped" not in result.stdout


def test_engineering_fixture_dispatch_and_gate_assertion(tmp_path, monkeypatch):
    # Exercise unchanged fixture bodies using controlled dependencies, not tools.
    from tests import conftest

    circuit_module = types.ModuleType("src.emit.circuit")
    specs = []
    circuit_module.synthesize_circuit = lambda spec: {"spec": spec}
    model_module = types.ModuleType("src.propose.models")

    def design_spec(**fields):
        specs.append(fields)
        return fields

    model_module.DesignSpec = design_spec
    pcb_module = types.ModuleType("src.emit.pcb")
    sch_module = types.ModuleType("src.emit.schematic")
    pcb_module.emit_pcb = lambda circuit, path: path.write_text("pcb", encoding="utf-8")
    sch_module.emit_schematic = lambda circuit, path: path.write_text("sch", encoding="utf-8")
    gate_module = types.ModuleType("src.verification.gates")
    gate_calls = []

    def gates(**kwargs):
        gate_calls.append(kwargs)
        return {"all_passed": False}

    gate_module.run_all_gates = gates
    for module in (circuit_module, model_module, pcb_module, sch_module, gate_module):
        monkeypatch.setitem(sys.modules, module.__name__, module)

    class Factory:
        def getbasetemp(self):
            return tmp_path / "worker"

        def mktemp(self, name):
            path = tmp_path / name
            path.mkdir()
            return path

    circuits = conftest.baseline_por_circuits.__wrapped__()
    assert list(circuits) == ["buck", "boost", "ldo"]
    assert [spec["topology"] for spec in specs] == ["buck", "boost", "ldo"]
    emitted = conftest.emitted_baselines.__wrapped__(Factory(), circuits)
    assert emitted["buck"]["pcb"].read_text("utf-8") == "pcb"
    assert emitted["buck"]["sch"].read_text("utf-8") == "sch"
    with pytest.raises(AssertionError, match="Routed baseline failed gates"):
        conftest.routed_baseline.__wrapped__(Factory(), emitted)
    assert len(gate_calls) == 1
    assert gate_calls[0]["route_if_unrouted"] is True
    assert gate_calls[0]["circuit"] is circuits["buck"]


@pytest.mark.parametrize("operation", ["dns", "connect", "connect_ex"])
def test_default_network_boundary_blocks_external_access(operation):
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        with pytest.raises(RuntimeError, match="External network disabled"):
            if operation == "dns":
                socket.getaddrinfo("example.invalid", 443)
            elif operation == "connect":
                connection.connect(("192.0.2.1", 443))
            else:
                connection.connect_ex(("192.0.2.1", 443))


def test_offline_http_policy_reaches_child_processes():
    result = _python("""
import os
import httpx
from unittest.mock import patch

def refused_proxy(address, *args, **kwargs):
    assert address == ('127.0.0.1', 9), address
    raise ConnectionRefusedError('test local proxy')

assert os.environ['HTTPS_PROXY'] == 'http://127.0.0.1:9'
try:
    with patch('socket.create_connection', side_effect=refused_proxy):
        httpx.get('https://example.invalid', timeout=2)
except httpx.ConnectError:
    print('child HTTP confined to local proxy')
else:
    raise AssertionError('offline child unexpectedly connected')
""")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "child HTTP confined" in result.stdout


def test_selecting_live_test_still_requires_explicit_permission():
    with tempfile.TemporaryDirectory(prefix="_infra_probe_", dir=ROOT / "tests") as folder:
        path = Path(folder) / "test_live_permission.py"
        path.write_text("import pytest\n@pytest.mark.network\ndef test_live():\n    pytest.fail('body must not run')\n", encoding="utf-8")
        result = _python("import pytest,sys; raise SystemExit(pytest.main([sys.argv[1], '-q', '-m', 'network']))", path)
    assert result.returncode == 1
    assert "Live tests require both -m network and --allow-network" in result.stdout
    assert "FAILED" not in result.stdout
