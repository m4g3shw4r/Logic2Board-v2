"""Versioned local text navigation; independent of legacy semantic retrieval."""
from __future__ import annotations

from contextlib import closing
from datetime import UTC, datetime
import hashlib
import importlib.metadata
import io
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from .catalog import Catalog
from .formats import NAVIGATION_EXTENSIONS

SCHEMA = "navigation-v1"
NORMALIZATION = "utf8-sig-strict-lf-v1"
LIMITS = dict(input_bytes=32 * 1024 * 1024, pages=2000, text_chars=4_000_000,
              output_bytes=32 * 1024 * 1024, seconds=30, lines=100000, outline_entries=10000)
LIMITATIONS = ["Text only; no engineering understanding or approval",
                "No diagram, formula, table-layout or reading-order fidelity",
                "No OCR; empty PDF pages may require OCR"]


def _hash(path, maximum):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while block := source.read(1024 * 1024):
            size += len(block)
            if size > maximum:
                raise ValueError("Input size policy limit exceeded")
            digest.update(block)
    return digest.hexdigest(), size


def _bounded_source(path, limits, expected_hash):
    with path.open("rb") as source:
        raw = source.read(limits["input_bytes"] + 1)
    if len(raw) > limits["input_bytes"]:
        raise ValueError("Input size policy limit exceeded")
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError("Managed original changed during extraction")
    return raw


def _lines(text):
    # LF alone defines a line; a terminal LF does not create a phantom line.
    parts = text.split("\n")
    return [part + "\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def _headings(text):
    entries, stack = [], []
    fence = None
    offset = 0
    lines = _lines(text)
    for number, line in enumerate(lines, 1):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line.rstrip("\n"))
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
        elif marker:
            fence = marker[1]
        else:
            heading = re.match(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$", line.rstrip("\n"))
            if heading:
                level = len(heading[1])
                while stack and stack[-1][0] >= level:
                    stack.pop()
                entries.append(dict(title=heading[2][:200], title_truncated=len(heading[2]) > 200, level=level,
                                    parent=stack[-1][1] if stack else None,
                                    unit=1, line_start=number, line_end=number,
                                    start=offset, end=offset + len(line),
                                    origin="markdown-atx"))
                if len(entries) > LIMITS["outline_entries"]:
                    raise ValueError("Markdown outline entry policy limit exceeded")
                stack.append((level, len(entries) - 1))
        offset += len(line)
    return entries


def _pdf_worker(path, output, limits):
    """Worker writes bounded JSON lines. Parent owns termination and cleanup."""
    import pypdf
    raw = _bounded_source(path, limits, limits["source_sha256"])
    reader = pypdf.PdfReader(io.BytesIO(raw), strict=True)
    if reader.is_encrypted:
        raise ValueError("Encrypted PDF unsupported; supply a decrypted local original")
    if len(reader.pages) > limits["pages"]:
        raise ValueError("PDF page policy limit exceeded")
    total = written = 0
    with open(output, "wb") as stream:
        for number, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            total += len(text)
            if total > limits["text_chars"]:
                raise ValueError("Extracted text policy limit exceeded")
            row = dict(unit=number, text=text, status="text" if text.strip() else "no-text",
                       printed_label=None)
            data = (json.dumps(row, ensure_ascii=True) + "\n").encode("utf-8")
            written += len(data)
            if written > limits["output_bytes"]:
                raise ValueError("Worker output policy limit exceeded")
            stream.write(data)


def _run_pdf(path, limits):
    # No pipe buffering deadlock; stdout/stderr are discarded, worker errors are bounded.
    with tempfile.TemporaryDirectory(prefix="l2b-navigation-") as temporary:
        output = Path(temporary) / "pages.jsonl"
        error = Path(temporary) / "error.json"
        process = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("navigation_worker.py")),
             str(path), str(output), str(error), json.dumps(limits)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            process.wait(timeout=limits["seconds"])
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise ValueError("PDF extraction duration policy limit exceeded") from None
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        if process.returncode:
            detail = error.read_text("utf-8")[:1000] if error.exists() else "worker exited unexpectedly"
            raise ValueError("PDF extraction failed: " + detail)
        if not output.exists() or output.stat().st_size > limits["output_bytes"]:
            raise ValueError("Worker output missing or policy limit exceeded")
        units = [json.loads(line) for line in output.read_text("utf-8").splitlines()]
        if len(units) > limits["pages"] or sum(len(u["text"]) for u in units) > limits["text_chars"]:
            raise ValueError("Worker result policy limit exceeded")
        return units


class Navigation:
    def __init__(self, library_dir):
        self.catalog = Catalog(library_dir)
        with closing(self.catalog._connect()) as conn, conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS navigation_v1_extractions (
                    id TEXT PRIMARY KEY, document_id TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL, context_json TEXT NOT NULL,
                    created_at TEXT NOT NULL, status TEXT NOT NULL,
                    coverage_json TEXT NOT NULL, outline_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS navigation_v1_units (
                    extraction_id TEXT NOT NULL, unit INTEGER NOT NULL,
                    text TEXT NOT NULL, status TEXT NOT NULL, printed_label TEXT,
                    PRIMARY KEY(extraction_id, unit));
                CREATE TABLE IF NOT EXISTS navigation_v1_active (
                    document_id TEXT PRIMARY KEY, extraction_id TEXT NOT NULL);
            """)

    def extract(self, document_id, *, limits=None):
        policy = dict(LIMITS)
        if limits:
            if set(limits) - set(policy) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or (k != "seconds" and not isinstance(v, int)) or v <= 0 or v > LIMITS[k] for k, v in limits.items()):
                raise ValueError("Limits may only lower positive policy defaults")
            policy.update(limits)
        started = time.perf_counter()
        record = self.catalog.show(document_id)
        extension = Path(record["original_filename"]).suffix.lower()
        if extension not in NAVIGATION_EXTENSIONS:
            raise ValueError("Registered format unsupported for navigation: " + extension)
        path = Path(record["stored_location"])
        expected = (record["sha256"], record["byte_size"])
        if _hash(path, policy["input_bytes"]) != expected:
            raise ValueError("Managed original size/hash mismatch")
        version = "1"
        if extension == ".pdf":
            try:
                version = importlib.metadata.version("pypdf")
            except importlib.metadata.PackageNotFoundError:
                raise ValueError("PDF navigation requires the optional pypdf dependency") from None
        context = dict(schema=SCHEMA, normalization="pypdf-text-unmodified-v1" if extension == ".pdf" else NORMALIZATION,
                       extractor="pypdf" if extension == ".pdf" else "l2b-text",
                       extractor_version=version, format=extension, options=policy,
                       parse_options=dict(strict=True, extraction_mode="plain", encryption="reject") if extension == ".pdf" else
                       dict(encoding="utf-8-sig", errors="strict", newlines="LF",
                            headings="ATX-outside-fences" if extension in {".md", ".markdown"} else "none"))
        encoded = json.dumps(context, sort_keys=True)
        identity = hashlib.sha256((document_id + encoded).encode()).hexdigest()
        with closing(self.catalog._connect()) as conn:
            existing = conn.execute("SELECT id FROM navigation_v1_extractions WHERE id=?", (identity,)).fetchone()
        if existing:
            return dict(reused=True, extraction=self._summary(document_id, identity))
        if extension == ".pdf":
            remaining = dict(policy, seconds=max(0.001, policy["seconds"] - (time.perf_counter() - started)))
            units = _run_pdf(path, dict(remaining, source_sha256=document_id))
            outline = []  # No typographic chapter inference.
        else:
            try:
                text = _bounded_source(path, policy, document_id).decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
            except UnicodeDecodeError:
                raise ValueError("Invalid UTF-8; convert the source to UTF-8 and register it again") from None
            if "\x00" in text:
                raise ValueError("NUL text unsupported; supply a UTF-8 text document")
            if len(text) > policy["text_chars"]:
                raise ValueError("Extracted text policy limit exceeded")
            if text.count("\n") + int(bool(text) and not text.endswith("\n")) > policy["lines"]:
                raise ValueError("Text line policy limit exceeded")
            units = [dict(unit=1, text=text, status="text" if text.strip() else "no-text", printed_label=None)]
            outline = _headings(text) if extension in {".md", ".markdown"} else []
            if len(outline) > policy["outline_entries"]:
                raise ValueError("Markdown outline entry policy limit exceeded")
        if _hash(path, policy["input_bytes"]) != expected:
            raise ValueError("Managed original changed during extraction")
        if time.perf_counter() - started > policy["seconds"]:
            raise ValueError("Extraction duration policy limit exceeded")
        empty = [u["unit"] for u in units if u["status"] == "no-text"]
        coverage = dict(total_units=len(units), text_units=len(units) - len(empty),
                        no_text_units=empty, text_available=any(u["text"].strip() for u in units),
                        ocr_may_be_required=extension == ".pdf" and bool(empty),
                        limitations=LIMITATIONS)
        # Parsing holds no write transaction. Publish all text and active pointer together.
        with closing(self.catalog._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            # A concurrent publisher may have completed this same context first.
            # Never supplement or rewrite its immutable units.
            published = conn.execute("SELECT id FROM navigation_v1_extractions WHERE id=?", (identity,)).fetchone()
            if published is None:
                conn.execute("INSERT INTO navigation_v1_extractions VALUES (?,?,?,?,?,?,?,?)",
                             (identity, document_id, record["sha256"], encoded, datetime.now(UTC).isoformat(),
                              "success", json.dumps(coverage), json.dumps(outline)))
                conn.executemany("INSERT INTO navigation_v1_units VALUES (?,?,?,?,?)",
                                 [(identity, u["unit"], u["text"], u["status"], u["printed_label"]) for u in units])
            conn.execute("INSERT OR REPLACE INTO navigation_v1_active VALUES (?,?)", (document_id, identity))
        return dict(reused=published is not None, extraction=self._summary(document_id, identity))

    def _summary(self, document_id, extraction_id):
        extraction = self._select(document_id, extraction_id)[0]
        extraction["outline_entries"] = len(extraction.pop("outline"))
        return extraction

    def _select(self, document_id, extraction_id=None):
        record = self.catalog.show(document_id)
        if Path(record["original_filename"]).suffix.lower() not in NAVIGATION_EXTENSIONS:
            raise ValueError("Registered format unsupported for navigation")
        defaulted = extraction_id is None
        with closing(self.catalog._connect()) as conn:
            if defaulted:
                row = conn.execute("SELECT extraction_id FROM navigation_v1_active WHERE document_id=?", (document_id,)).fetchone()
                extraction_id = row[0] if row else None
            row = conn.execute("SELECT * FROM navigation_v1_extractions WHERE id=? AND document_id=?",
                               (extraction_id, document_id)).fetchone()
        if row is None:
            raise ValueError("Successful extraction not found; run docs extract first")
        result = dict(row)
        for key in ("context", "coverage", "outline"):
            result[key] = json.loads(result.pop(key + "_json"))
        return result, defaulted

    def _units(self, extraction):
        with closing(self.catalog._connect()) as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM navigation_v1_units WHERE extraction_id=? ORDER BY unit", (extraction["id"],))]

    @staticmethod
    def _locator(extraction, unit, start, end):
        locator = dict(document_id=extraction["document_id"], extraction_id=extraction["id"],
                       start=start, end=end)
        if extraction["context"]["format"] == ".pdf":
            locator["page"] = unit["unit"]
        else:
            text = unit["text"]
            locator.update(line_start=text.count("\n", 0, start) + 1,
                           line_end=text.count("\n", 0, max(start, end - 1)) + 1)
        return locator

    def outline(self, document_id, extraction_id=None, *, limit=50, offset=0):
        if not 1 <= limit <= 200 or not 0 <= offset <= 100000:
            raise ValueError("outline limit must be 1..200 and offset 0..100000")
        extraction, defaulted = self._select(document_id, extraction_id)
        entries = []
        units = {u["unit"]: u for u in self._units(extraction)}
        all_entries = extraction.pop("outline")
        for index, entry in enumerate(all_entries[offset:offset + limit], offset):
            entries.append({k: v for k, v in entry.items() if k not in {"unit", "start", "end", "line_start", "line_end"}} |
                           dict(index=index, locator=self._locator(extraction, units[entry["unit"]], entry["start"], entry["end"])))
        return dict(extraction=extraction, defaulted_to_active=defaulted, entries=entries,
                    outline_status="available" if all_entries else "no-outline-available",
                    total_entries=len(all_entries), limit=limit, offset=offset,
                    has_more=offset + len(entries) < len(all_entries))

    def read(self, document_id, *, extraction_id=None, page=None, line_start=None,
             line_end=None, start=None, end=None, max_chars=8000):
        if not 1 <= max_chars <= 16000:
            raise ValueError("max_chars must be 1..16000")
        extraction, defaulted = self._select(document_id, extraction_id)
        pdf = extraction["context"]["format"] == ".pdf"
        if pdf:
            if page is None or line_start is not None or line_end is not None:
                raise ValueError("PDF read requires --page and rejects line locators")
            total = extraction["coverage"]["total_units"]
            if not 1 <= page <= total:
                raise ValueError("Physical page out of range")
            with closing(self.catalog._connect()) as conn:
                row = conn.execute("SELECT * FROM navigation_v1_units WHERE extraction_id=? AND unit=?",
                                   (extraction["id"], page)).fetchone()
            if row is None:
                raise ValueError("Stored source unit missing")
            unit = dict(row)
            lower, upper = 0, len(unit["text"])
            extent = dict(pages=total, unit_chars=upper, page_status=unit["status"], printed_label=unit["printed_label"])
        else:
            if page is not None or line_start is None or line_end is None:
                raise ValueError("Text read requires --line-start and --line-end; pages unsupported")
            unit = self._units(extraction)[0]
            lines = _lines(unit["text"])
            if not 1 <= line_start <= line_end <= len(lines):
                raise ValueError("Line range out of range")
            lower = sum(map(len, lines[:line_start - 1]))
            upper = lower + sum(map(len, lines[line_start - 1:line_end]))
            extent = dict(lines=len(lines), unit_chars=len(unit["text"]))
        begin = lower if start is None else start
        finish = upper if end is None else end
        if not lower <= begin <= finish <= upper:
            raise ValueError("Offsets outside selected structural range")
        actual = min(finish, begin + max_chars)
        return dict(text=unit["text"][begin:actual], locator=self._locator(extraction, unit, begin, actual),
                    total_extent=extent, truncation=dict(truncated=actual < finish, requested_end=finish,
                    returned_end=actual, omitted_chars=finish - actual),
                    defaulted_to_active=defaulted, extraction_id=extraction["id"], limitations=LIMITATIONS)

    def source_window(self, document_id, *, extraction_id, page_start, page_end,
                      context_before=1, context_after=1, max_chars=65536):
        """Public K6 bounded PDF source view; never a producer/parser input."""
        from .source_windows import source_window
        return source_window(self, document_id, extraction_id=extraction_id,
            page_start=page_start, page_end=page_end, context_before=context_before,
            context_after=context_after, max_chars=max_chars)

    def source_units(self, document_id, extraction_id, *, max_units=32, max_chars=65536):
        """Bounded stored-source prefix, retaining physical empty pages.

        Explicit ownership is checked; callers needing byte integrity also use
        verify_original. Text is never rewritten. A truncated final unit is
        explicitly flagged; its unfinished line must not be treated as complete.
        This API reads at most max_chars code points and max_units source units.
        """
        if not extraction_id:
            raise ValueError("Explicit extraction_id required")
        if type(max_units) is not int or not 1 <= max_units <= 32 or type(max_chars) is not int or not 1 <= max_chars <= 65536:
            raise ValueError("source limits: units 1..32, chars 1..65536")
        extraction, _ = self._select(document_id, extraction_id)
        units, remaining = [], max_chars
        with closing(self.catalog._connect()) as conn:
            total = conn.execute("SELECT count(*) FROM navigation_v1_units WHERE extraction_id=?", (extraction_id,)).fetchone()[0]
            for number in range(1, min(total, max_units) + 1):
                row = conn.execute("SELECT unit, substr(text,1,?), length(text), status, instr(text,char(0)) FROM navigation_v1_units WHERE extraction_id=? AND unit=?",
                                   (remaining, extraction_id, number)).fetchone()
                if row is None:
                    raise ValueError("Stored source unit missing")
                if row[4]:
                    raise ValueError("Stored source contains unsupported NUL text")
                text, length = row[1], row[2]
                units.append(dict(unit=number, text=text, total_chars=length, status=row[3], truncated=len(text) < length))
                remaining -= len(text)
                if len(text) < length or remaining == 0 and number < total:
                    break
        partial = len(units) < total or any(u["truncated"] for u in units)
        return dict(document_id=document_id, extraction_id=extraction_id,
                    format=extraction["context"]["format"], total_units=total, units=units,
                    partial=partial, limit_reason="source_chars_or_units" if partial else None)

    def verify_original(self, document_id, extraction_id):
        """Recheck catalog identity and managed bytes for an explicit extraction."""
        if not extraction_id:
            raise ValueError("Explicit extraction_id required")
        extraction, _ = self._select(document_id, extraction_id)
        record = self.catalog.show(document_id)
        if extraction["source_sha256"] != record["sha256"] or record["id"] != record["sha256"]:
            raise ValueError("Extraction source identity differs from catalog")
        if _hash(Path(record["stored_location"]), LIMITS["input_bytes"]) != (record["sha256"], record["byte_size"]):
            raise ValueError("Managed original size/hash mismatch")
        return dict(status="valid", document_id=document_id, extraction_id=extraction_id)

    def resolve_exact(self, locator, quote):
        """Resolve a complete K2 locator, never an active pointer or truncated read.

        Structural coordinates must equal the canonical coordinates of the selected
        passage, not merely enclose a matching substring. All offsets are Unicode
        code points, zero-based and half-open. Quote snapshots are bounded to 8000.
        """
        if not isinstance(locator, dict):
            raise ValueError("locator must be an object")
        base = {"document_id", "extraction_id", "start", "end"}
        keys = set(locator)
        if keys not in (base | {"page"}, base | {"line_start", "line_end"}):
            raise ValueError("Exact locator requires document_id, explicit extraction_id, start/end and page OR line_start/line_end")
        for key in ("document_id", "extraction_id"):
            value = locator[key]
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError(key + " must be a full lowercase SHA-256")
        if any(type(locator[k]) is not int or locator[k] < 0 for k in keys - {"document_id", "extraction_id"}):
            raise ValueError("Locator coordinates must be nonnegative integers")
        if not isinstance(quote, str) or not quote.strip() or len(quote) > 8000:
            raise ValueError("quote must be a nonempty passage of at most 8000 code points")
        if locator["end"] - locator["start"] != len(quote):
            raise ValueError("Quote length differs from exact offset range")
        self.verify_original(locator["document_id"], locator["extraction_id"])
        result = self.read(locator["document_id"], **{k: v for k, v in locator.items() if k != "document_id"}, max_chars=8000)
        if result["truncation"]["truncated"] or result["locator"] != locator:
            raise ValueError("Structural coordinates differ from exact passage locator")
        if result["text"] != quote:
            raise ValueError("Expected quote does not exactly match selected text")
        return dict(locator=result["locator"], quote=result["text"], status="exact-match")

    def search(self, document_id, query, *, extraction_id=None, limit=20, offset=0):
        if not query or len(query) > 1000:
            raise ValueError("query must contain 1..1000 Unicode code points")
        if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
            raise ValueError("limit must be 1..100 and offset 0..10000")
        extraction, defaulted = self._select(document_id, extraction_id)
        hits, seen, more = [], 0, False
        for unit in self._units(extraction):
            position = 0
            while True:
                found = unit["text"].find(query, position)
                if found < 0:
                    break
                position = found + len(query)
                if seen >= offset:
                    if len(hits) == limit:
                        more = True
                        break
                    a, b = max(0, found - 80), min(len(unit["text"]), position + 80)
                    hits.append(dict(text=query, locator=self._locator(extraction, unit, found, position),
                                     snippet=unit["text"][a:b], snippet_locator=self._locator(extraction, unit, a, b)))
                seen += 1
            if more:
                break
        return dict(document_id=document_id, extraction_id=extraction["id"],
                    defaulted_to_active=defaulted, case_sensitive=True, hits=hits,
                    limit=limit, offset=offset, has_more=more,
                    next_offset=offset + len(hits) if more else None)
