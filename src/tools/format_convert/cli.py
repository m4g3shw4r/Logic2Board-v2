"""Command-line entry point: l2b-convert."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .kicad_cli import (
    PCB_EXPORT_FORMATS,
    PCB_IMPORT_FORMATS,
    SCH_EXPORT_FORMATS,
    version,
)
from .pipeline import (
    export_raw,
    fab_package,
    import_board,
    mech_package,
)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="l2b-convert",
        description=("Convert between EDA formats via KiCad's native importers and exporters. "
                     "Raw success means conversion completed; outputs are not fabrication-qualified "
                     "and no raw command grants release approval."),
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("import", help="Import a non-KiCad PCB into .kicad_pcb")
    pi.add_argument("input", type=Path)
    pi.add_argument("-o", "--output-dir", type=Path, required=True)
    pi.add_argument("--format", default="auto",
                    choices=sorted(PCB_IMPORT_FORMATS))
    pi.add_argument("--name", default=None,
                    help="Override output filename (default: <input-stem>.kicad_pcb)")
    pi.add_argument("-q", "--quiet", action="store_true")

    pf = sub.add_parser(
        "fab", help="Unavailable pending final-artifact qualification",
        description="Fabrication packaging is unavailable pending final-artifact qualification. Use raw conversions for unqualified inspection.",
    )
    pf.add_argument("input", type=Path, help=".kicad_pcb file")
    pf.add_argument("-o", "--output-dir", type=Path, required=True)
    pf.add_argument("-q", "--quiet", action="store_true")

    pm = sub.add_parser("mech", help="Export mechanical package: step, stpz, brep")
    pm.add_argument("input", type=Path, help=".kicad_pcb file")
    pm.add_argument("-o", "--output-dir", type=Path, required=True)
    pm.add_argument("-q", "--quiet", action="store_true")

    pe = sub.add_parser("export", help="Raw single-format export")
    pe.add_argument("input", type=Path)
    pe.add_argument("--to", required=True)
    pe.add_argument("-o", "--output", type=Path, required=True)
    pe.add_argument("--schematic", action="store_true",
                    help="Treat input as a schematic (.kicad_sch)")
    pe.add_argument("-q", "--quiet", action="store_true")

    sub.add_parser("formats", help="List available formats")

    args = p.parse_args(argv)

    if args.cmd == "formats":
        try:
            v = version()
        except Exception as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(f"kicad-cli version: {v}")
        print()
        print("PCB import:")
        for f in sorted(PCB_IMPORT_FORMATS):
            print(f"  {f}")
        print()
        print("PCB export:")
        for f in sorted(PCB_EXPORT_FORMATS):
            print(f"  {f}")
        print()
        print("Schematic export:")
        for f in sorted(SCH_EXPORT_FORMATS):
            print(f"  {f}")
        return 0

    if args.cmd == "import":
        result = import_board(
            args.input, args.output_dir,
            input_format=args.format,
            output_name=args.name,
        )
    elif args.cmd == "fab":
        result = fab_package(args.input, args.output_dir)
    elif args.cmd == "mech":
        result = mech_package(args.input, args.output_dir)
    elif args.cmd == "export":
        result = export_raw(
            args.input, args.to, args.output,
            is_schematic=args.schematic,
        )
    else:
        print(f"unknown command: {args.cmd}", file=sys.stderr)
        return 2

    if args.cmd == "fab" and not result.ok:
        for error in result.errors:
            print(f"error: {error}", file=sys.stderr)
        return 1
    if not args.quiet:
        print(result.summary())
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
