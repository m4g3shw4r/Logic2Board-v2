"""Synthetic K2 tests; no private library inputs or network."""
from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from src.knowledge.catalog import Catalog
from src.knowledge.navigation import Navigation, LIMITS, _run_pdf

ROOT = Path(__file__).resolve().parents[1]
HAS_PDF = importlib.util.find_spec("pypdf") is not None


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.catalog = Catalog(self.work / "library")
        self.navigation = Navigation(self.catalog.root)

    def add(self, text, name="source.md"):
        path = self.work / name
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return self.catalog.add(path)["document"]["id"]

    def test_unicode_newlines_outline_and_exact_locators(self):
        document = self.add("\ufeff# Title\r\nStraÃŸe ðŸ˜€\r\n~~~python\r\n# fake\r\n~~~\r\n## Child\rtext 100%_ ' OR 1=1 --\n")
        result = self.navigation.extract(document)
        identity = result["extraction"]["id"]
        outline = self.navigation.outline(document)
        self.assertEqual([e["title"] for e in outline["entries"]], ["Title", "Child"])
        self.assertEqual(outline["entries"][1]["parent"], 0)
        expected = "# Title\nStraÃŸe ðŸ˜€\n~~~python\n# fake\n~~~\n## Child\ntext 100%_ ' OR 1=1 --\n"
        for query in ("StraÃŸe ðŸ˜€", "100%_ ' OR 1=1 --", "# fake", "\n"):
            for hit in self.navigation.search(document, query)["hits"]:
                locator = hit["locator"]
                self.assertEqual(expected[locator["start"]:locator["end"]], hit["text"])
                read = self.navigation.read(document, extraction_id=identity,
                    line_start=locator["line_start"], line_end=locator["line_end"],
                    start=locator["start"], end=locator["end"])
                self.assertEqual(read["text"], query)
                snippet = hit["snippet_locator"]
                self.assertEqual(expected[snippet["start"]:snippet["end"]], hit["snippet"])
        self.assertFalse(self.navigation.search(document, "STRASSE")["hits"])
        read = self.navigation.read(document, line_start=2, line_end=2, max_chars=3)
        self.assertEqual(read["text"], "Str")
        self.assertTrue(read["truncation"]["truncated"])
        self.assertTrue(read["defaulted_to_active"])
        self.assertEqual(read["total_extent"]["lines"], 7)

    def test_identity_reuse_metadata_and_old_locators(self):
        document = self.add("one two\n")
        first = self.navigation.extract(document)["extraction"]["id"]
        self.catalog.edit(document, title="Changed")
        self.assertTrue(self.navigation.extract(document)["reused"])
        second = self.navigation.extract(document, limits={"text_chars": 100})["extraction"]["id"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.navigation.read(document, line_start=1, line_end=1)["extraction_id"], second)
        old = self.navigation.read(document, extraction_id=first, line_start=1, line_end=1)
        self.assertEqual(old["text"], "one two\n")
        self.assertFalse(old["defaulted_to_active"])
        with closing(self.catalog._connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM navigation_v1_units").fetchone()[0], 2)
        other = self.add("other", "other.txt")
        with self.assertRaisesRegex(ValueError, "not found"):
            self.navigation.read(other, extraction_id=first, line_start=1, line_end=1)

    def test_outline_pagination_and_structure_limits(self):
        document = self.add("# Root\n## A\n## B\n")
        self.navigation.extract(document)
        page = self.navigation.outline(document, limit=1, offset=1)
        self.assertEqual(page["total_entries"], 3)
        self.assertEqual(page["entries"][0]["index"], 1)
        self.assertEqual(page["entries"][0]["parent"], 0)
        self.assertTrue(page["has_more"])
        self.assertEqual(self.navigation.outline(document, offset=3)["outline_status"], "available")
        for limits in ({"lines": 1}, {"outline_entries": 1}):
            with self.assertRaisesRegex(ValueError, "policy limit"):
                self.navigation.extract(document, limits=limits)
        self.assertEqual(self.navigation.outline(document)["total_entries"], 3)

    def test_parsing_holds_no_write_lock(self):
        document = self.add("# Title\n")
        from src.knowledge.navigation import _headings
        def edit_while_parsing(text):
            self.catalog.edit(document, title="Edited during parsing")
            return _headings(text)
        with patch("src.knowledge.navigation._headings", side_effect=edit_while_parsing):
            self.navigation.extract(document)
        self.assertEqual(self.catalog.show(document)["metadata"]["title"], "Edited during parsing")

    def test_missing_and_tampered_originals(self):
        for missing in (False, True):
            document = self.add(b"original" + bytes([int(missing)]), "source.txt")
            managed = Path(self.catalog.show(document)["stored_location"])
            if missing:
                managed.unlink()
            else:
                managed.write_bytes(b"tampered")
            with self.assertRaises((ValueError, OSError)):
                self.navigation.extract(document)

    def test_strict_decoding_and_unsupported_formats(self):
        for content in (b"bad\xff", b"binary\x00"):
            document = self.add(content, "invalid.txt")
            with self.assertRaisesRegex(ValueError, "UTF-8|NUL"):
                self.navigation.extract(document)
        for extension in ("epub", "html", "rst", "org"):
            document = self.add(extension, "source." + extension)
            with self.assertRaisesRegex(ValueError, "unsupported for navigation"):
                self.navigation.extract(document)
            self.assertEqual(self.catalog.show(document)["id"], document)
            for operation in (lambda: self.navigation.outline(document),
                              lambda: self.navigation.read(document, line_start=1, line_end=1),
                              lambda: self.navigation.search(document, "x")):
                with self.assertRaisesRegex(ValueError, "unsupported for navigation"):
                    operation()

    def test_bom_only_text_has_zero_lines(self):
        document = self.add(b"\xef\xbb\xbf", "bom.txt")
        self.navigation.extract(document)
        self.assertFalse(self.navigation.search(document, "x")["hits"])
        with self.assertRaisesRegex(ValueError, "Line range"):
            self.navigation.read(document, line_start=1, line_end=1)

    def test_plain_text_no_outline_and_locator_errors(self):
        document = self.add("a\nb\n", "plain.txt")
        with self.assertRaisesRegex(ValueError, "extract"):
            self.navigation.outline(document)
        self.navigation.extract(document)
        self.assertEqual(self.navigation.outline(document)["outline_status"], "no-outline-available")
        for args in ({}, {"page": 1}, {"line_start": 0, "line_end": 1},
                     {"line_start": 1, "line_end": 3},
                     {"line_start": 1, "line_end": 1, "start": 3},
                     {"line_start": 1, "line_end": 1, "max_chars": 16001}):
            with self.assertRaises(ValueError):
                self.navigation.read(document, **args)

    def test_search_pagination_is_literal_and_bounded(self):
        document = self.add("x x x %_ %_ ' OR 1=1 --", "query.txt")
        self.navigation.extract(document)
        first = self.navigation.search(document, "x", limit=2)
        self.assertTrue(first["has_more"])
        second = self.navigation.search(document, "x", limit=2, offset=first["next_offset"])
        self.assertEqual(len(second["hits"]), 1)
        self.assertFalse(second["has_more"])
        self.assertEqual(len(self.navigation.search(document, "%_")["hits"]), 2)
        for args in ({"query": ""}, {"query": "x", "limit": 101}, {"query": "x", "offset": -1}):
            with self.assertRaises(ValueError):
                self.navigation.search(document, **args)

    def test_failures_preserve_active_and_no_partial_rows(self):
        document = self.add("a long enough text\n", "plain.txt")
        first = self.navigation.extract(document)["extraction"]["id"]
        for limits in ({"input_bytes": 1.5}, {"seconds": float("nan")}, {"pages": True}):
            with self.assertRaises(ValueError):
                self.navigation.extract(document, limits=limits)
        for limits in ({"text_chars": 1}, {"input_bytes": 1}, {"seconds": 0.000001}):
            with self.assertRaises(ValueError):
                self.navigation.extract(document, limits=limits)
            self.assertEqual(self.navigation.read(document, line_start=1, line_end=1)["extraction_id"], first)
        with closing(self.catalog._connect()) as conn, conn:
            conn.execute("CREATE TRIGGER reject_navigation BEFORE INSERT ON navigation_v1_units BEGIN SELECT RAISE(ABORT,'test failure'); END")
        with self.assertRaises(sqlite3.Error):
            self.navigation.extract(document, limits={"text_chars": 100})
        with closing(self.catalog._connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM navigation_v1_extractions").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM navigation_v1_units").fetchone()[0], 1)

    def test_source_growth_between_hash_and_parse_is_bounded(self):
        document = self.add("stable", "growth.txt")
        managed = Path(self.catalog.show(document)["stored_location"])
        from src.knowledge.navigation import _hash
        def grow(path, maximum):
            result = _hash(path, maximum)
            managed.write_bytes(b"x" * 100)
            return result
        with patch("src.knowledge.navigation._hash", side_effect=grow):
            with self.assertRaisesRegex(ValueError, "Input size policy"):
                self.navigation.extract(document, limits={"input_bytes": 10})
        with closing(self.catalog._connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM navigation_v1_active").fetchone()[0], 0)

    def test_mutation_during_processing_not_published(self):
        document = self.add("stable")
        managed = Path(self.catalog.show(document)["stored_location"])
        from src.knowledge.navigation import _headings
        def mutate(text):
            managed.write_bytes(b"change")
            return _headings(text)
        with patch("src.knowledge.navigation._headings", side_effect=mutate):
            with self.assertRaisesRegex(ValueError, "changed"):
                self.navigation.extract(document)
        with closing(self.catalog._connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM navigation_v1_active").fetchone()[0], 0)

    def test_legacy_and_originals_unchanged(self):
        with closing(self.catalog._connect()) as conn, conn:
            for name in ("books", "sources", "chunks"):
                conn.execute("CREATE TABLE " + name + " (id TEXT, text TEXT)")
                conn.execute("INSERT INTO " + name + " VALUES ('legacy','untouched')")
        document = self.add("# Source\nEvidence")
        managed = Path(self.catalog.show(document)["stored_location"])
        original = managed.read_bytes()
        self.navigation.extract(document)
        self.navigation.search(document, "Evidence")
        self.assertEqual(managed.read_bytes(), original)
        with closing(self.catalog._connect()) as conn:
            for name in ("books", "sources", "chunks"):
                self.assertEqual(tuple(conn.execute("SELECT * FROM " + name).fetchone()), ("legacy", "untouched"))

    def test_missing_pdf_dependency_does_not_affect_text(self):
        document = self.add("not pdf", "fake.pdf")
        with patch("src.knowledge.navigation.importlib.metadata.version", side_effect=__import__("importlib.metadata").metadata.PackageNotFoundError):
            with self.assertRaisesRegex(ValueError, "optional pypdf"):
                self.navigation.extract(document)
        text = self.add("hello", "plain.txt")
        self.navigation.extract(text)

    def test_public_cli_offline_unrelated_directory(self):
        code = """import importlib.abc,socket,sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        if fullname.split('.')[0] in {'torch','transformers','sentence_transformers','sqlite_vec','pypdf','pydantic','httpx'}:
            raise AssertionError('Forbidden import '+fullname)
sys.meta_path.insert(0,Block())
def blocked(*a,**k): raise AssertionError('Network forbidden')
socket.socket=blocked
socket.create_connection=blocked
from src.cli.main import main
sys.argv=['l2b','kb','docs']+sys.argv[1:]
main()
"""
        source = self.work / "cli.markdown"
        source.write_bytes(b"# Title\nhello %_\n")
        def cli(*args):
            result = subprocess.run([sys.executable, "-c", code, *map(str, args),
                "--library-dir", str(self.catalog.root), "--json"], cwd=self.work,
                env=dict(os.environ, PYTHONPATH=str(ROOT)), capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        document = cli("add", source)["document"]["id"]
        cli("edit", document, "--title", "Revised")
        cli("list")
        cli("show", document)
        extraction = cli("extract", document)["extraction"]["id"]
        result = subprocess.run([sys.executable, "-m", "src.cli", "kb", "docs", "read", document,
            "--line-start", "2", "--line-end", "2", "--library-dir", str(self.catalog.root), "--json"],
            cwd=self.work, env=dict(os.environ, PYTHONPATH=str(ROOT)), capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["text"], "hello %_\n")
        self.assertEqual(len(cli("outline", document)["entries"]), 1)
        self.assertEqual(cli("read", document, "--line-start", 2, "--line-end", 2, "--extraction-id", extraction)["text"], "hello %_\n")
        self.assertEqual(cli("search", document, "--query", "%_")["hits"][0]["text"], "%_")


@unittest.skipUnless(HAS_PDF, "optional pypdf not installed")
class PDFNavigationTests(unittest.TestCase):
    setUp = NavigationTests.setUp
    add = NavigationTests.add
    def pdf(self, encrypted=False, blank=False):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
        writer = PdfWriter()
        for text in (("first", "", "third") if not blank else ("",)):
            page = writer.add_blank_page(width=200, height=200)
            if text:
                font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
                page[NameObject("/Resources")] = DictionaryObject({
                    NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
                stream = DecodedStreamObject()
                stream.set_data(("BT /F1 12 Tf 10 100 Td (" + text + ") Tj ET").encode())
                page[NameObject("/Contents")] = writer._add_object(stream)
        if blank:
            # A real image XObject without a text layer.
            image = DecodedStreamObject()
            image.set_data(b"\xff\x00\x00")
            image.update({NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"), NameObject("/Width"): __import__("pypdf.generic", fromlist=["NumberObject"]).NumberObject(1),
                NameObject("/Height"): __import__("pypdf.generic", fromlist=["NumberObject"]).NumberObject(1),
                NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                NameObject("/BitsPerComponent"): __import__("pypdf.generic", fromlist=["NumberObject"]).NumberObject(8)})
            page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject({
                NameObject("/Im0"): writer._add_object(image)})})
            stream = DecodedStreamObject()
            stream.set_data(b"q 100 0 0 100 0 0 cm /Im0 Do Q")
            page[NameObject("/Contents")] = writer._add_object(stream)
        if encrypted:
            writer.encrypt("secret")
        source = self.work / ("locked.pdf" if encrypted else "test.pdf")
        writer.write(source)
        return self.catalog.add(source)["document"]["id"]

    def test_real_pdf_hash_path_empty_pages_and_exact_hits(self):
        document = self.pdf()
        record = self.catalog.show(document)
        self.assertEqual(Path(record["stored_location"]).suffix, "")
        result = self.navigation.extract(document)
        self.assertEqual(result["extraction"]["coverage"]["no_text_units"], [2])
        self.assertEqual(self.navigation.read(document, page=2)["text"], "")
        hit = self.navigation.search(document, "third")["hits"][0]
        self.assertEqual(hit["locator"]["page"], 3)
        locator = dict(hit["locator"])
        locator.pop("document_id")
        self.assertEqual(self.navigation.read(document, **locator)["text"], "third")
        self.assertTrue(self.navigation.extract(document)["reused"])
        for args in ({}, {"page": 4}, {"page": 1, "line_start": 1}):
            with self.assertRaises(ValueError):
                self.navigation.read(document, **args)

    def test_malformed_encrypted_and_no_text(self):
        bad = self.add(b"not a valid PDF", "bad.pdf")
        for document in (bad, self.pdf(encrypted=True)):
            with self.assertRaisesRegex(ValueError, "PDF extraction failed"):
                self.navigation.extract(document)
        blank = self.pdf(blank=True)
        result = self.navigation.extract(blank)["extraction"]
        self.assertFalse(result["coverage"]["text_available"])
        self.assertTrue(result["coverage"]["ocr_may_be_required"])
        self.assertEqual(self.navigation.read(blank, page=1)["total_extent"]["pages"], 1)

    def test_pdf_failures_do_not_replace_active(self):
        document = self.pdf()
        first = self.navigation.extract(document)["extraction"]["id"]
        for limits in ({"pages": 1}, {"output_bytes": 1}, {"output_bytes": 120}, {"text_chars": 1}):
            with self.assertRaises(ValueError):
                self.navigation.extract(document, limits=limits)
        for failure in (ValueError("parser failed"), ValueError("timeout")):
            with patch("src.knowledge.navigation._run_pdf", side_effect=failure):
                with self.assertRaises(ValueError):
                    self.navigation.extract(document, limits={"seconds": 20})
        self.assertEqual(self.navigation.read(document, page=1)["extraction_id"], first)
        with closing(self.catalog._connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM navigation_v1_extractions").fetchone()[0], 1)

    def test_new_extractor_version_preserves_old_text(self):
        document = self.pdf()
        first = self.navigation.extract(document)["extraction"]["id"]
        with patch("src.knowledge.navigation.importlib.metadata.version", return_value="test-new-version"), patch(
                "src.knowledge.navigation._run_pdf", return_value=[
                    dict(unit=1, text="different text", status="text", printed_label=None)]):
            second = self.navigation.extract(document)["extraction"]["id"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.navigation.read(document, page=1)["text"], "different text")
        old = self.navigation.read(document, extraction_id=first, page=1)
        self.assertIn("first", old["text"])
        self.assertEqual(old["total_extent"]["pages"], 3)

    def test_parent_timeout_terminates_and_cleans_worker(self):
        real_popen = subprocess.Popen
        children = []
        outputs = []
        def slow(command, **kwargs):
            outputs.append(Path(command[3]).parent)
            child = real_popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
            children.append(child)
            return child
        with patch("src.knowledge.navigation.subprocess.Popen", side_effect=slow):
            with self.assertRaisesRegex(ValueError, "duration"):
                _run_pdf(self.work / "irrelevant", dict(LIMITS, seconds=0.05))
        self.assertIsNotNone(children[0].poll())
        self.assertFalse(outputs[0].exists())


if __name__ == "__main__":
    unittest.main()
