
"""Orchestrate document -> markdown with vision-described figures."""
from __future__ import annotations

import io
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from PIL import Image

from .extract import ExtractedDocument, Figure, extract_document
from .vision import FigureDescription, describe_figure, health_check, warm_up


@dataclass
class FigureInfo:
    index: int
    page: int
    filename: str
    kind: str
    description: str
    confidence: float
    needs_review: bool
    model: str


@dataclass
class ConversionReport:
    source: Path
    output_dir: Path
    markdown_path: Path
    figures_dir: Path
    figures_yaml_path: Path
    figure_count: int
    figure_infos: list[FigureInfo] = field(default_factory=list)
    duration_s: float = 0.0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"Source:   {self.source}",
            f"Output:   {self.output_dir}",
            f"Markdown: {self.markdown_path.name}",
            f"Figures:  {self.figure_count} ({self.figures_dir.name}/)",
            f"Duration: {self.duration_s:.1f}s",
        ]
        if self.errors:
            lines.append(f"Errors:   {len(self.errors)}")
            for err in self.errors[:5]:
                lines.append(f"  - {err}")
        review_count = sum(1 for f in self.figure_infos if f.needs_review)
        if self.figure_infos:
            lines.append(f"Needs review: {review_count}/{len(self.figure_infos)}")
        return "\n".join(lines)


def _normalize_image(data: bytes, target_name: str) -> tuple[bytes, str]:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        return data, target_name
    out = io.BytesIO()
    if img.mode not in ("RGB", "RGBA", "L"):
        img = img.convert("RGBA")
    img.save(out, format="PNG")
    return out.getvalue(), target_name


def _figure_filename(index: int) -> str:
    return f"{index:03d}.png"


def _log(quiet: bool, msg: str) -> None:
    if not quiet:
        print(msg, file=sys.stderr, flush=True)


def convert(
    input_path: Path,
    output_dir: Path,
    *,
    model: str = "qwen2.5vl:7b",
    skip_vision: bool = False,
    vision_timeout_s: float = 180.0,
    quiet: bool = False,
    max_figures: int | None = None,
) -> ConversionReport:
    start = time.time()
    input_path = Path(input_path).resolve()
    output_dir = Path(output_dir).resolve()
    figures_dir = output_dir / "figures"
    output_dir.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)

    _log(quiet, f"[1/4] extracting {input_path.name}...")
    doc = extract_document(input_path, on_progress=lambda m: _log(quiet, m))
    _log(quiet, f"      {len(doc.pages)} pages, {len(doc.figures)} figures found")

    figs = doc.figures
    if max_figures is not None and max_figures < len(figs):
        _log(quiet, f"      capping at {max_figures} figures (of {len(figs)})")
        figs = figs[:max_figures]
    total = len(figs)

    if not skip_vision and figs:
        ok, msg = health_check(model)
        if not ok:
            raise RuntimeError(f"vision not available: {msg}")
        _log(quiet, f"[2/4] warming up {model} (first call loads 6GB into RAM, may take 30-60s)...")
        warm_up(model, timeout_s=vision_timeout_s)
        _log(quiet, "      model ready")

    report = ConversionReport(
        source=input_path,
        output_dir=output_dir,
        markdown_path=output_dir / "document.md",
        figures_dir=figures_dir,
        figures_yaml_path=output_dir / "figures.yaml",
        figure_count=0,
    )

    figure_infos: list[FigureInfo] = []

    if skip_vision:
        _log(quiet, "[2/4] vision skipped")
    else:
        _log(quiet, f"[3/4] describing {total} figures...")

    for i, fig in enumerate(figs, start=1):
        filename = _figure_filename(fig.index)
        norm_bytes, _ = _normalize_image(fig.data, filename)
        (figures_dir / filename).write_bytes(norm_bytes)

        if skip_vision:
            desc = FigureDescription(
                kind="unknown",
                description="(vision skipped)",
                confidence=0.0,
                model="none",
                needs_review=True,
            )
        else:
            t0 = time.time()
            _log(quiet, f"      [{i}/{total}] figure {fig.index} (page {fig.page})...")
            try:
                desc = describe_figure(
                    norm_bytes, model=model, timeout_s=vision_timeout_s
                )
            except Exception as e:
                report.errors.append(f"figure {fig.index}: {e}")
                desc = FigureDescription(
                    kind="unknown",
                    description=f"(vision error: {e})",
                    confidence=0.0,
                    model=model,
                    needs_review=True,
                )
            _log(quiet, f"            kind={desc.kind}  conf={desc.confidence:.2f}  ({time.time()-t0:.1f}s)")

        figure_infos.append(FigureInfo(
            index=fig.index,
            page=fig.page,
            filename=filename,
            kind=desc.kind,
            description=desc.description,
            confidence=desc.confidence,
            needs_review=desc.needs_review,
            model=desc.model,
        ))

    report.figure_count = len(figure_infos)
    report.figure_infos = figure_infos

    _log(quiet, "[4/4] writing markdown and manifest...")

    md_parts: list[str] = [f"# {doc.title}\n"]
    figures_by_page: dict[int, list[FigureInfo]] = {}
    for fi in figure_infos:
        figures_by_page.setdefault(fi.page, []).append(fi)

    for page in doc.pages:
        text = page.text.strip()
        page_figs = figures_by_page.get(page.number, [])
        if not text and not page_figs:
            continue
        md_parts.append(f"\n## Page {page.number}\n")
        if text:
            md_parts.append(text)
            md_parts.append("")
        if page_figs:
            md_parts.append("### Figures\n")
            for fi in page_figs:
                md_parts.append(f"![Figure {fi.index}](figures/{fi.filename})")
                md_parts.append("")
                marker = " _(needs review)_" if fi.needs_review else ""
                md_parts.append(
                    f"**Figure {fi.index}** — `{fi.kind}` "
                    f"(confidence {fi.confidence:.2f}){marker}"
                )
                md_parts.append("")
                md_parts.append(fi.description)
                md_parts.append("")

    report.markdown_path.write_text("\n".join(md_parts), encoding="utf-8")

    manifest = {
        "source": str(input_path),
        "model": model,
        "figure_count": len(figure_infos),
        "figures": [
            {
                "index": fi.index,
                "page": fi.page,
                "file": f"figures/{fi.filename}",
                "kind": fi.kind,
                "description": fi.description,
                "confidence": fi.confidence,
                "needs_review": fi.needs_review,
                "model": fi.model,
            }
            for fi in figure_infos
        ],
    }
    report.figures_yaml_path.write_text(
        yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )

    report.duration_s = time.time() - start
    return report
