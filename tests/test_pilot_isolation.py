"""Behavioral controls for native staging and untrusted offline corpus paths."""
from __future__ import annotations

import shutil
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.emit.release as release
from src.library.pilot_evaluation import _inside, load_source, main


@pytest.mark.parametrize("board_name", ["board", "release_test"])
def test_renderer_keeps_native_reports_and_sidecars_in_stage(tmp_path, monkeypatch, board_name):
    """Model KiCad's default CWD report and relative sidecars through the renderer."""
    caller = tmp_path / "caller"
    caller.mkdir()
    source = tmp_path / f"{board_name}.kicad_pcb"
    fixture = Path(__file__).parent / "fixtures/kicad/synthetic/pair.kicad_pcb"
    shutil.copyfile(fixture, source)
    source_bytes = source.read_bytes()
    sentinels = {f"{board_name}-drc.rpt": b"existing report\x00\xff\r\n",
                 "gerbers.sidecar": b"existing gerber sidecar",
                 "drill.sidecar": b"existing drill sidecar", "pos.sidecar": b"existing position sidecar"}
    for name, content in sentinels.items():
        (caller / name).write_bytes(content)
    monkeypatch.chdir(caller)
    calls = []
    writes = []

    def cli(command, **options):
        # A controlled CLI substitute: default DRC reports go in the child CWD.
        cwd = Path(options.get("cwd", Path.cwd()))
        board = Path(command[-1])
        calls.append((command, options, board.parent))
        if command[1:3] == ["pcb", "drc"]:
            report = Path(command[command.index("-o") + 1]) if "-o" in command else cwd / f"{board.stem}-drc.rpt"
            report = report if report.is_absolute() else cwd / report
            report.write_bytes(b"controlled DRC report")
            board.write_bytes(board.read_bytes() + b"\n")
            writes.extend([report, board])
        else:
            kind = command[3]
            destination = Path(command[command.index("-o") + 1])
            destination = destination if destination.is_absolute() else cwd / destination
            output = destination / f"{board.stem}.{kind}"
            output.write_bytes(b"controlled native output")
            sidecar = cwd / f"{kind}.sidecar"
            sidecar.write_bytes(b"controlled relative sidecar")
            writes.extend([output, sidecar])
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(release.shutil, "which", lambda name: str(tmp_path / "controlled-kicad-cli"))
    monkeypatch.setattr(release.subprocess, "run", cli)
    # Geometry validation is independent of output confinement. Keep the native
    # path active while avoiding claims about these synthetic native bytes.
    monkeypatch.setattr(release, "cross_check_gerbers", lambda *args: (True, "synthetic control", 0.0, True))
    monkeypatch.setattr(release, "validate_gerber_reimport", lambda *args: (False, "not evaluated", {}))
    release._render_unqualified_fab_bundle(source, tmp_path / "inspection")

    assert {p.name: p.read_bytes() for p in caller.iterdir()} == sentinels
    assert source.read_bytes() == source_bytes
    assert len(calls) == 4
    stage = calls[0][2]
    assert stage.is_absolute() and stage != caller and not stage.exists()
    assert all(path.is_relative_to(stage) for path in writes)
    assert all(Path(command[-1]).is_absolute() and Path(options["cwd"]) == stage for command, options, _ in calls)
    assert [options["check"] for _, options, _ in calls] == [False, True, True, False]
    assert all(options["timeout"] == 60 for _, options, _ in calls)


@pytest.mark.parametrize("relative", [
    "E:foreign.json", "F:/foreign.json", "C:relative.json", "C:/absolute.json", "C:\\absolute.json",
    "/rooted.json", "\\rooted.json", "\\\\server\\share\\file", "//server/share/file",
    "\\\\?\\C:\\device", "\\\\.\\device", "../outside", "nested/../outside", "nested\\..\\outside",
    "nested/file:stream", "nul\x00name", "", None,
], ids=["foreign-drive-relative", "foreign-absolute", "drive-relative", "drive-absolute", "drive-backslash",
        "posix-rooted", "windows-rooted", "unc", "unc-slash", "device-extended", "device-dot",
        "parent", "nested-parent", "backslash-parent", "stream", "nul", "empty", "non-string"])
def test_corpus_syntax_rejected_before_filesystem_access(tmp_path, monkeypatch, relative):
    """Foreign drive strings remain in memory; every filesystem operation is a spy."""
    touched = []

    def forbidden(path, *args, **kwargs):
        touched.append(str(path))
        raise AssertionError("Unsafe syntax reached filesystem access")

    with monkeypatch.context() as patch:
        for name in ("resolve", "lstat", "stat", "exists", "open", "is_symlink", "is_junction"):
            if hasattr(Path, name):
                patch.setattr(Path, name, forbidden)
        with pytest.raises(ValueError):
            _inside(tmp_path, relative)
    assert touched == []


@pytest.mark.parametrize("kind", ["symlink", "reparse"])
@pytest.mark.parametrize("location", ["root-parent", "root", "nested", "leaf"])
def test_corpus_checks_linked_ancestors_before_descendants(tmp_path, monkeypatch, kind, location):
    """Use lstat metadata models; never follow the modeled link or resolve below it."""
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "nested").mkdir()
    target = root / "nested/file.json"
    link = {"root-parent": tmp_path, "root": root, "nested": root / "nested", "leaf": target}[location]
    original_lstat = Path.lstat
    original_resolve = Path.resolve
    inspected = []

    def lstat(path, *args, **kwargs):
        assert not (path != link and path.is_relative_to(link)), "Descendant inspected before rejecting linked ancestor"
        inspected.append(path)
        if path == link:
            return SimpleNamespace(st_mode=stat.S_IFLNK if kind == "symlink" else stat.S_IFDIR,
                                   st_file_attributes=0 if kind == "symlink" else stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return original_lstat(path, *args, **kwargs)

    def resolve(path, *args, **kwargs):
        assert not path.is_relative_to(link), "Resolved through a linked ancestor"
        return original_resolve(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "lstat", lstat)
        patch.setattr(Path, "resolve", resolve)
        with pytest.raises(ValueError, match="[Ll]ink|[Rr]eparse"):
            _inside(root, "nested/file.json")
    assert link in inspected
    assert target not in inspected if target != link else inspected[-1] == target


def test_corpus_valid_nested_path_and_missing_leaf(tmp_path):
    nested = tmp_path / "nested path/Unicode-λ"
    nested.mkdir(parents=True)
    path = nested / "value.json"
    path.write_bytes(b"valid corpus bytes")
    assert _inside(tmp_path, "nested path/Unicode-λ/value.json").read_bytes() == b"valid corpus bytes"
    assert _inside(tmp_path, "nested path/Unicode-λ/missing/new.json") == nested / "missing/new.json"


def test_public_replay_refuses_unsafe_freeze_before_reading(tmp_path, monkeypatch):
    read = []

    def forbidden(path, *args, **kwargs):
        read.append(path)
        raise AssertionError("Replay opened an unsafe freeze path")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", forbidden)
        assert main(["--corpus", str(tmp_path), "--freeze", "C:foreign.json", "--output", str(tmp_path / "output"),
                     "--reference-sha", "a" * 64]) == 2
    assert read == []
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("filename", ["source-manifest.json", "tasks.public.json"])
def test_load_source_checks_fixed_input_links_before_open(tmp_path, monkeypatch, filename):
    """Fixed corpus names need the same ancestor checks as manifest-supplied names."""
    import src.library.pilot_evaluation as pilot

    read = []
    original_lstat = Path.lstat

    def lstat(path, *args, **kwargs):
        if path == tmp_path / filename:
            return SimpleNamespace(st_mode=stat.S_IFLNK, st_file_attributes=0)
        return original_lstat(path, *args, **kwargs)

    def read_json(path, *args, **kwargs):
        assert path != tmp_path / filename, "Opened a linked fixed corpus input"
        read.append(path.name)
        return {}

    monkeypatch.setattr(Path, "lstat", lstat)
    monkeypatch.setattr(pilot, "read_json", read_json)
    with pytest.raises(ValueError, match="[Ll]ink|[Rr]eparse"):
        load_source(tmp_path)
    assert filename not in read
