"""Public release refusal regressions. Raw rendering is not release approval."""
import re
import shutil
import sys
from pathlib import Path

import pytest

from src.emit import release
from src.tools import format_convert
from src.tools.format_convert import cli as convert_cli
from src.tools.format_convert import pipeline
from src.tools.format_convert.kicad_cli import CliResult

REASON = (
    "Fabrication release is unavailable: qualification of the final design and "
    "manufacturing artifacts has not been established. Use draft design or raw "
    "conversion commands for inspection; their outputs are not fabrication-qualified."
)


def inventory(root: Path) -> dict[str, bytes | None]:
    """Capture directories and file bytes without creating a missing root."""
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
        for path in root.rglob("*")
    }


@pytest.fixture
def board(tmp_path):
    """Copy immutable input so all reproduction writes stay in owned scratch."""
    path = tmp_path / "board.kicad_pcb"
    shutil.copy2("tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb", path)
    return path


@pytest.fixture
def existing_output(tmp_path):
    """Keep plausible prior deliverables, a nested file, and an empty directory."""
    output = tmp_path / "existing"
    output.mkdir()
    for name in (
        "L2B_Gerber_board_20261020.zip", "L2B_BOM_board_20261020.csv",
        "L2B_PnP_board_20261020.csv", "conversion_report.yaml", "report.json",
    ):
        (output / name).write_bytes(b"existing sentinel\x00\xff\r\n")
    (output / "nested").mkdir()
    (output / "nested" / "notes.txt").write_bytes(b"preserve me")
    (output / "empty").mkdir()
    return output


@pytest.mark.parametrize("existing", [False, True], ids=["absent-output", "existing-output"])
def test_public_release_refuses_without_writes(board, existing_output, tmp_path, monkeypatch, existing):
    output = existing_output if existing else tmp_path / "absent"
    before = inventory(output)
    # Keep the pre-repair reproduction independent of installed native tools.
    monkeypatch.setattr(release.shutil, "which", lambda *_: None)
    with pytest.raises(RuntimeError, match=re.escape(REASON)) as caught:
        release.package_fab_release(
            board, output, author="L2B", project_name="board", date_code="20261020",
            include_lcsc=True, strict_lcsc=False,
        )
    from src.core.release_policy import FabricationReleaseUnavailable
    assert type(caught.value) is FabricationReleaseUnavailable
    assert inventory(output) == before
    assert output.exists() is existing


def test_public_release_does_not_inspect_or_render(tmp_path, mocker):
    """Even missing input must refuse before parsing, provenance, or tool work."""
    from src.verification import provenance

    spies = [
        mocker.patch.object(release, "read_file", side_effect=AssertionError("parsed board")),
        mocker.patch.object(provenance, "check_provenance_gate", side_effect=AssertionError("checked provenance")),
        mocker.patch.object(release.shutil, "which", side_effect=AssertionError("discovered tools")),
        mocker.patch.object(release.subprocess, "run", side_effect=AssertionError("ran subprocess")),
        mocker.patch.object(release.tempfile, "TemporaryDirectory", side_effect=AssertionError("created export temp")),
        mocker.patch.object(release, "_generate_gerber_copper", side_effect=AssertionError("rendered copper")),
    ]
    spies.append(mocker.patch.object(
        release, "_render_unqualified_fab_bundle", side_effect=AssertionError("rendered bundle"),
    ))
    output = tmp_path / "absent"
    with pytest.raises(RuntimeError, match=re.escape(REASON)):
        release.package_fab_release(tmp_path / "missing.kicad_pcb", output)
    for spy in spies:
        spy.assert_not_called()
    assert not output.exists()


@pytest.mark.parametrize("as_json", [False, True], ids=["text", "json"])
def test_l2b_release_refuses(board, existing_output, monkeypatch, capsys, as_json):
    from src.cli.main import main

    before = inventory(existing_output)
    monkeypatch.setattr(release.shutil, "which", lambda *_: None)
    args = ["l2b", "release", str(board), "-o", str(existing_output)]
    monkeypatch.setattr(sys, "argv", args + (["--json"] if as_json else []))
    with pytest.raises(SystemExit) as caught:
        main()
    assert caught.value.code == 2
    captured = capsys.readouterr()
    assert REASON in captured.err
    assert captured.out == ""
    assert inventory(existing_output) == before


@pytest.mark.parametrize("route", ["text", "por", "flags", "json"])
def test_l2b_build_refuses_before_generation(tmp_path, existing_output, monkeypatch, mocker, capsys, route):
    from src.cli.main import main
    from src.emit import intent, por

    output = existing_output if route == "flags" else tmp_path / "build"
    output_before = inventory(output)
    por_path = tmp_path / "input.yaml"
    por_path.write_text("invalid: [", encoding="utf-8")
    before = por_path.read_bytes()
    spies = [
        mocker.patch.object(intent, "parse_text_to_por", side_effect=AssertionError("parsed intent")),
        mocker.patch.object(por, "build_from_por_file", side_effect=AssertionError("generated project")),
        mocker.patch.object(por.yaml, "safe_load", side_effect=AssertionError("parsed POR")),
        mocker.patch.object(release, "package_fab_release", side_effect=AssertionError("packaged output")),
    ]
    routes = {
        "text": ["12V to 3.3V 1A buck"],
        "por": [str(por_path)],
        "flags": ["--vin", "12", "--vout", "3.3", "--iout", "1"],
        "json": ["12V to 3.3V 1A buck", "--json"],
    }
    monkeypatch.setattr(sys, "argv", ["l2b", "build", *routes[route], "-o", str(output)])
    with pytest.raises(SystemExit) as caught:
        main()
    assert caught.value.code == 2
    captured = capsys.readouterr()
    assert REASON in captured.err
    assert captured.out == ""
    assert inventory(output) == output_before
    assert output.exists() is (route == "flags")
    assert por_path.read_bytes() == before
    for spy in spies:
        spy.assert_not_called()


@pytest.mark.parametrize("reexport", [False, True], ids=["pipeline", "public-reexport"])
def test_converter_fab_refuses_without_exports(tmp_path, existing_output, mocker, reexport):
    output = existing_output if reexport else tmp_path / "absent"
    before = inventory(output)
    # A successful external boundary must never authorize public packaging.
    export = mocker.patch.object(
        pipeline, "export_pcb", return_value=CliResult(["mock-kicad"], 0, "", ""),
    )
    render = mocker.patch.object(
        pipeline, "_render_unqualified_fab_package", side_effect=AssertionError("rendered exports"),
    )
    report = mocker.patch.object(pipeline, "_write_report", side_effect=AssertionError("wrote report"))
    package = format_convert.fab_package if reexport else pipeline.fab_package
    result = package(tmp_path / "missing.kicad_pcb", output)
    assert not result.ok
    assert result.errors == [REASON]
    assert result.steps == []
    export.assert_not_called()
    assert inventory(output) == before
    assert output.exists() is reexport
    render.assert_not_called()
    report.assert_not_called()


def test_converter_fab_refuses_before_path_resolution(tmp_path, monkeypatch):
    """Refusal needs no filesystem inspection or normalized input paths."""
    def forbidden(*args, **kwargs):
        raise AssertionError("resolved paths")
    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "resolve", forbidden)
        result = pipeline.fab_package(tmp_path / "missing", tmp_path / "absent")
    assert not result.ok
    assert result.errors == [REASON]
    assert result.steps == []
    assert not (tmp_path / "absent").exists()


@pytest.mark.parametrize("quiet", [False, True], ids=["normal", "quiet"])
def test_converter_cli_reports_refusal(tmp_path, mocker, capsys, quiet):
    export = mocker.patch.object(
        pipeline, "export_pcb", return_value=CliResult(["mock-kicad"], 0, "", ""),
    )
    output = tmp_path / "fab"
    args = ["fab", str(tmp_path / "missing"), "-o", str(output)]
    status = convert_cli.main(args + (["--quiet"] if quiet else []))
    assert status == 1
    captured = capsys.readouterr()
    assert REASON in captured.err
    assert captured.out == ""
    assert not output.exists()
    export.assert_not_called()


def test_raw_conversion_remains_available(tmp_path, mocker, capsys):
    """Conversion completion permits inspection, without granting release approval."""
    export = mocker.patch.object(
        pipeline, "export_pcb", return_value=CliResult(["mock-kicad"], 0, "", ""),
    )
    output = tmp_path / "raw" / "board.svg"
    assert convert_cli.main(["export", str(tmp_path / "board"), "--to", "svg", "-o", str(output)]) == 0
    export.assert_called_once_with((tmp_path / "board").resolve(), "svg", output=output.resolve())
    assert (output.parent / "conversion_report.yaml").is_file()
    assert "Operation: export:svg" in capsys.readouterr().out


def test_draft_plan_remains_available(tmp_path, monkeypatch, capsys):
    from src.cli.main import main

    output = tmp_path / "draft.yaml"
    monkeypatch.setattr(sys, "argv", [
        "l2b", "plan", "12V to 3.3V 1A buck", "-o", str(output), "--json",
    ])
    main()
    assert output.is_file()
    assert '"rails"' in capsys.readouterr().out
