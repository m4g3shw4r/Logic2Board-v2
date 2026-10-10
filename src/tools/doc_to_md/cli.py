
"""Command-line entry point: l2b-doc-to-md."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .pipeline import convert


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="l2b-doc-to-md",
        description="Convert a document to markdown, describing figures via a local vision model.",
    )
    p.add_argument("input", type=Path, help="Input file (pdf, epub, docx, txt, md, ...)")
    p.add_argument("-o", "--output", type=Path, required=True,
                   help="Output directory (created if missing)")
    p.add_argument("--model", default="qwen2.5vl:7b",
                   help="Ollama model name (default: qwen2.5vl:7b)")
    p.add_argument("--no-vision", action="store_true",
                   help="Skip the vision step; figures are extracted but not described")
    p.add_argument("--timeout", type=float, default=180.0,
                   help="Per-figure vision timeout in seconds (default: 180)")
    p.add_argument("--max-figures", type=int, default=None,
                   help="Cap the number of figures processed (useful for testing)")
    p.add_argument("-q", "--quiet", action="store_true")
    args = p.parse_args(argv)

    try:
        report = convert(
            input_path=args.input,
            output_dir=args.output,
            model=args.model,
            skip_vision=args.no_vision,
            vision_timeout_s=args.timeout,
            quiet=args.quiet,
            max_figures=args.max_figures,
        )
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    if not args.quiet:
        print(report.summary())
    return 0


if __name__ == "__main__":
    sys.exit(main())
