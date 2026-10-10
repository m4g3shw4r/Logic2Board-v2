
"""Extract text and figures from documents.

Formats supported in v1:
    .pdf     — PyMuPDF (faster and more reliable than pypdf)
    .epub    — zipfile + HTML stripper + inline images
    .docx    — zipfile + XML parse (no python-docx dependency)
    .txt .md .markdown .rst .org .html .htm — text only

For every format we return an ordered list of Page objects. Each Page has
text and an optional list of Figure objects.
"""
from __future__ import annotations

import hashlib
import re
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

import pymupdf

from src.knowledge.extractors import SUPPORTED_EXTENSIONS as KB_EXTS
from src.knowledge.extractors import extract_pages as kb_extract_pages


TEXT_EXTS = {".txt", ".md", ".markdown", ".rst", ".org", ".html", ".htm"}

# --- Figure filtering heuristics ---
# Calibrated against datasheets and engineering books. Tune as real-world
# false positives/negatives accumulate.
MIN_FIGURE_DIMENSION_PX = 150
MIN_FIGURE_AREA_PX = 40000
MAX_ASPECT_RATIO = 6.0
MIN_FIGURE_BYTES = 3000


@dataclass
class Figure:
    index: int
    page: int
    name: str
    data: bytes
    mime: str
    width: int = 0
    height: int = 0


@dataclass
class Page:
    number: int
    text: str
    figures: list[Figure] = field(default_factory=list)


@dataclass
class ExtractedDocument:
    source_path: Path
    title: str
    pages: list[Page] = field(default_factory=list)

    @property
    def figures(self) -> list[Figure]:
        return [f for p in self.pages for f in p.figures]


def _guess_mime(name: str) -> str:
    low = name.lower()
    if low.endswith(".jpg") or low.endswith(".jpeg"):
        return "image/jpeg"
    if low.endswith(".gif"):
        return "image/gif"
    if low.endswith(".webp"):
        return "image/webp"
    if low.endswith(".bmp"):
        return "image/bmp"
    return "image/png"


def _extract_pdf(path: Path, on_progress=None) -> ExtractedDocument:
    doc = ExtractedDocument(source_path=path, title=path.stem)
    pdf = pymupdf.open(str(path))
    fig_idx = 0
    seen_hashes: set[str] = set()
    total_pages = pdf.page_count
    if on_progress:
        on_progress(f"  extracting text and images from {total_pages} pages...")

    for page_num in range(total_pages):
        page = pdf[page_num]
        text = page.get_text("text").strip()
        figures: list[Figure] = []
        for img_info in page.get_images(full=True):
            xref = img_info[0]
            try:
                base = pdf.extract_image(xref)
            except Exception:
                continue
            data = base.get("image")
            ext = base.get("ext", "png")
            w = base.get("width", 0)
            h = base.get("height", 0)
            if not data:
                continue
            if w < MIN_FIGURE_DIMENSION_PX or h < MIN_FIGURE_DIMENSION_PX:
                continue
            if w * h < MIN_FIGURE_AREA_PX:
                continue
            if len(data) < MIN_FIGURE_BYTES:
                continue
            aspect = max(w / h, h / w) if h > 0 and w > 0 else 1.0
            if aspect > MAX_ASPECT_RATIO:
                continue
            digest = hashlib.sha256(bytes(data)).hexdigest()
            if digest in seen_hashes:
                continue
            seen_hashes.add(digest)
            fig_idx += 1
            name = f"page{page_num + 1}_xref{xref}.{ext}"
            figures.append(Figure(
                index=fig_idx,
                page=page_num + 1,
                name=name,
                data=bytes(data),
                mime=_guess_mime(name),
                width=w,
                height=h,
            ))
        doc.pages.append(Page(number=page_num + 1, text=text, figures=figures))

    pdf.close()
    return doc


def _extract_epub(path: Path) -> ExtractedDocument:
    doc = ExtractedDocument(source_path=path, title=path.stem)
    fig_idx = 0
    with zipfile.ZipFile(str(path)) as z:
        html_names = sorted(
            n for n in z.namelist()
            if n.lower().endswith((".html", ".xhtml", ".htm"))
        )
        image_names = sorted(
            n for n in z.namelist()
            if n.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"))
        )
        for page_num, name in enumerate(html_names, start=1):
            raw = z.read(name)
            text = _strip_html(raw)
            doc.pages.append(Page(number=page_num, text=text, figures=[]))
        if doc.pages and image_names:
            last = doc.pages[-1]
            for name in image_names:
                fig_idx += 1
                data = z.read(name)
                last.figures.append(Figure(
                    index=fig_idx,
                    page=last.number,
                    name=Path(name).name,
                    data=data,
                    mime=_guess_mime(name),
                ))
    return doc


def _strip_html(raw: bytes) -> str:
    class _Stripper(HTMLParser):
        def __init__(self):
            super().__init__()
            self.parts: list[str] = []
            self.skip = False

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style"):
                self.skip = True
            elif tag in ("p", "br", "div", "h1", "h2", "h3", "h4", "li"):
                self.parts.append("\n")

        def handle_endtag(self, tag):
            if tag in ("script", "style"):
                self.skip = False

        def handle_data(self, data):
            if not self.skip:
                self.parts.append(data)

    try:
        text = raw.decode("utf-8", errors="replace")
    except Exception:
        text = raw.decode("latin-1", errors="replace")
    stripper = _Stripper()
    stripper.feed(text)
    result = "".join(stripper.parts)
    return re.sub(r"\n{3,}", "\n\n", result).strip()


def _extract_docx(path: Path) -> ExtractedDocument:
    doc = ExtractedDocument(source_path=path, title=path.stem)
    fig_idx = 0
    with zipfile.ZipFile(str(path)) as z:
        xml_bytes = z.read("word/document.xml")
        rels_bytes = None
        try:
            rels_bytes = z.read("word/_rels/document.xml.rels")
        except KeyError:
            pass

        rel_map: dict[str, str] = {}
        if rels_bytes:
            ns = {"r": "http://schemas.openxmlformats.org/package/2006/relationships"}
            rels_root = ET.fromstring(rels_bytes)
            for rel in rels_root.findall("r:Relationship", ns):
                rid = rel.get("Id")
                target = rel.get("Target")
                if rid and target and "media/" in target:
                    rel_map[rid] = "word/" + target.lstrip("/")

        ns_w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        ns_r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        ns_a = "http://schemas.openxmlformats.org/drawingml/2006/main"
        root = ET.fromstring(xml_bytes)

        text_parts: list[str] = []
        figures: list[Figure] = []
        for p in root.iter(f"{{{ns_w}}}p"):
            para_text = "".join(
                (t.text or "") for t in p.iter(f"{{{ns_w}}}t")
            )
            if para_text.strip():
                text_parts.append(para_text)
            for blip in p.iter(f"{{{ns_a}}}blip"):
                embed = blip.get(f"{{{ns_r}}}embed")
                if embed and embed in rel_map:
                    media_path = rel_map[embed]
                    try:
                        data = z.read(media_path)
                    except KeyError:
                        continue
                    fig_idx += 1
                    figures.append(Figure(
                        index=fig_idx,
                        page=1,
                        name=Path(media_path).name,
                        data=data,
                        mime=_guess_mime(media_path),
                    ))

        doc.pages.append(Page(number=1, text="\n\n".join(text_parts), figures=figures))
    return doc


def _extract_textlike(path: Path) -> ExtractedDocument:
    pages = kb_extract_pages(path)
    doc = ExtractedDocument(source_path=path, title=path.stem)
    for page_num, text in pages:
        doc.pages.append(Page(number=page_num, text=text, figures=[]))
    return doc


def extract_document(path: Path, on_progress=None) -> ExtractedDocument:
    path = Path(path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"{path} not found")
    ext = path.suffix.lower()

    if ext == ".pdf":
        return _extract_pdf(path, on_progress=on_progress)
    if ext == ".epub":
        return _extract_epub(path)
    if ext == ".docx":
        return _extract_docx(path)
    if ext in TEXT_EXTS:
        return _extract_textlike(path)
    if ext in KB_EXTS:
        return _extract_textlike(path)
    raise ValueError(
        f"Unsupported format {ext!r}. Supported: pdf, epub, docx, "
        f"{", ".join(sorted(TEXT_EXTS))}"
    )
