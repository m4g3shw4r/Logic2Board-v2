"""K1 stdlib tests; runnable directly without the repository's pytest conftest."""
import concurrent.futures
from contextlib import closing
import hashlib
import json
import io
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from src.knowledge.catalog import Catalog

ROOT = Path(__file__).resolve().parents[1]


class DocumentCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.library = self.work / 'library space'
        self.source = self.work / '工程 sample.txt'
        self.source.write_bytes(b'synthetic evidence\x00\xff')
        self.catalog = Catalog(self.library)

    def cli(self, *arguments, success=True):
        # Block imports and networking before loading the public entry point.
        code = '''import importlib.abc, runpy, socket, sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'torch','sentence_transformers','transformers','sqlite_vec','pypdf','pydantic','httpx'}:
            raise AssertionError('Forbidden dependency: ' + fullname)
sys.meta_path.insert(0, Block())
def blocked(*args, **kwargs):
    raise AssertionError('Networking forbidden')
socket.socket = blocked
socket.create_connection = blocked
from src.cli.main import main
sys.argv = ['l2b', 'kb', 'docs'] + sys.argv[1:]
main()
'''
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        result = subprocess.run([sys.executable, '-c', code, *map(str, arguments), '--library-dir', str(self.library), '--json'],
                                cwd=self.work, env=env, capture_output=True, text=True, timeout=20)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('error', json.loads(result.stderr))

    def test_public_cli_lifecycle_offline_unrelated_cwd(self):
        added = self.cli('add', self.source, '--title', '../../bad: / 标题', '--kind', 'datasheet', '--tag', '电源', '--author', 'Maker', '--source-url', 'https://invalid.example/no-fetch')
        doc = added['document']
        identity = doc['id']
        self.assertEqual(identity, hashlib.sha256(self.source.read_bytes()).hexdigest())
        self.assertTrue(Path(doc['stored_location']).is_relative_to(self.library))
        self.assertEqual(self.cli('show', identity)['id'], identity)
        edited = self.cli('edit', identity, '--title', 'Corrected', '--revision', 'B')
        self.assertEqual(edited['metadata']['title_origin'], 'supplied')
        self.assertEqual(edited['id'], identity)
        self.assertEqual(Path(edited['stored_location']).read_bytes(), self.source.read_bytes())
        self.assertEqual(len(self.cli('list', '--query', 'maker')['documents']), 1)
        self.assertEqual(len(self.cli('list', '--query', '电源')['documents']), 1)
        self.assertEqual(self.cli('edit', identity, '--clear', 'title')['metadata']['title_origin'], 'filename-fallback')
        for module in ('src.cli', 'src.cli.main'):
            result = subprocess.run([sys.executable, '-m', module, 'kb', 'docs', 'show', identity,
                                     '--library-dir', str(self.library), '--json'], cwd=self.work,
                                    env=dict(os.environ, PYTHONPATH=str(ROOT)), capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['id'], identity)

    def test_dedup_does_not_overwrite_metadata(self):
        first = self.catalog.add(self.source, title='First')
        second = self.work / 'renamed.pdf'
        second.write_bytes(self.source.read_bytes())
        with patch('src.knowledge.catalog.tempfile.mkstemp', side_effect=AssertionError('Duplicate must not be copied')):
            result = self.catalog.add(second, title='Ignored')
        self.assertFalse(result['created'])
        self.assertEqual(first['document'], result['document'])
        self.assertEqual(len(list((self.library / 'documents').glob('*/*'))), 1)

    def test_different_bytes_same_title(self):
        first = self.catalog.add(self.source, title='Same')['document']
        self.source.write_bytes(b'changed edition')
        second = self.catalog.add(self.source, title='Same')['document']
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(Path(first['stored_location']).read_bytes(), b'synthetic evidence\x00\xff')

    def test_pagination_and_literal_unicode_search(self):
        self.catalog.add(self.source, title='Straße 100%_')
        self.source.write_bytes(b'next')
        self.catalog.add(self.source, title='Else')
        self.assertEqual(len(self.catalog.list('STRASSE')), 1)
        self.assertEqual(len(self.catalog.list('%_')), 1)
        self.assertEqual(len(self.catalog.list('missing')), 0)
        self.assertEqual(self.catalog.list(limit=1) + self.catalog.list(limit=1, offset=1), self.catalog.list())
        with self.assertRaises(ValueError):
            self.catalog.list(limit=201)

    def test_invalid_inputs_cli(self):
        empty = self.work / 'empty.txt'
        empty.touch()
        unsupported = self.work / 'program.exe'
        unsupported.write_bytes(b'no')
        for source in (empty, unsupported, self.work / 'missing.txt', self.work):
            self.cli('add', source, success=False)
        self.cli('show', '../escape', success=False)
        self.assertEqual(self.catalog.list(), [])

    def test_copy_failure_cleanup(self):
        with patch('src.knowledge.catalog.os.fsync', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.catalog.add(self.source)
        self.assertEqual(self.catalog.list(), [])
        self.assertEqual(list((self.library / 'documents/.staging').iterdir()), [])

    def test_publication_failure_cleanup(self):
        with patch('src.knowledge.catalog.os.link', side_effect=OSError('publication failed')):
            with self.assertRaises(OSError):
                self.catalog.add(self.source)
        self.assertEqual(self.catalog.list(), [])

    def test_database_failure_removes_published_content(self):
        with closing(sqlite3.connect(self.catalog.db)) as conn, conn:
            conn.execute("CREATE TRIGGER reject_catalog BEFORE INSERT ON catalog_documents BEGIN SELECT RAISE(ABORT, 'failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.catalog.add(self.source)
        self.cli('add', self.source, success=False)
        self.assertEqual(self.catalog.list(), [])
        self.assertEqual(list((self.library / 'documents').glob('*/*')), [])

    def test_commit_failure_removes_published_content(self):
        original = self.catalog._connect
        class FailedCommit:
            def __init__(self):
                self.conn = original()
            def __getattr__(self, name):
                return getattr(self.conn, name)
            def commit(self):
                raise sqlite3.OperationalError('commit failed')
        with patch.object(self.catalog, '_connect', side_effect=FailedCommit):
            with self.assertRaises(sqlite3.OperationalError):
                self.catalog.add(self.source)
        self.assertEqual(self.catalog.list(), [])
        self.assertEqual(list((self.library / 'documents').glob('*/*')), [])

    def test_concurrent_duplicates(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: Catalog(self.library).add(self.source), range(3)))
        self.assertEqual(sum(result['created'] for result in results), 1)
        self.assertEqual(len({result['document']['id'] for result in results}), 1)

    def test_legacy_rows_unchanged(self):
        with closing(sqlite3.connect(self.catalog.db)) as conn, conn:
            conn.executescript("CREATE TABLE books(id INTEGER PRIMARY KEY,path TEXT,file_hash TEXT); INSERT INTO books VALUES(17,'legacy','unknown'); CREATE TABLE sources(id INTEGER PRIMARY KEY,path TEXT,sha256 TEXT); INSERT INTO sources VALUES(9,'legacy','unknown'); CREATE TABLE chunks(id INTEGER PRIMARY KEY,source_id INTEGER,text TEXT); INSERT INTO chunks VALUES(42,9,'citation');")
            snapshots = {name: conn.execute(f'SELECT * FROM {name}').fetchall() for name in ('books', 'sources', 'chunks')}
        self.catalog.add(self.source)
        with closing(sqlite3.connect(self.catalog.db)) as conn, conn:
            for name, rows in snapshots.items():
                self.assertEqual(conn.execute(f'SELECT * FROM {name}').fetchall(), rows)

    def test_invalid_metadata_and_id(self):
        for changes in ({'kind': 'approved'}, {'authors': 'invented'}, {'title': ''}):
            with self.assertRaises(ValueError):
                self.catalog.add(self.source, **changes)
        with self.assertRaises(ValueError):
            self.catalog.edit('../escape', title='hostile')

    def test_source_changes_during_copy(self):
        original_open = Path.open
        reads = 0
        source = self.source
        def changing_open(path, *args, **kwargs):
            nonlocal reads
            if path == source:
                reads += 1
                if reads == 2:
                    return io.BytesIO(b'concurrent change')
            return original_open(path, *args, **kwargs)
        with patch.object(Path, 'open', changing_open):
            with self.assertRaisesRegex(ValueError, 'Source changed'):
                self.catalog.add(self.source)
        self.assertEqual(self.catalog.list(), [])

    def test_existing_managed_file_is_not_overwritten(self):
        digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        orphan = self.library / 'documents' / digest[:2] / digest
        orphan.parent.mkdir(parents=True)
        orphan.write_bytes(b'existing orphan')
        with self.assertRaises(FileExistsError):
            self.catalog.add(self.source)
        self.assertEqual(orphan.read_bytes(), b'existing orphan')
        self.assertEqual(self.catalog.list(), [])


if __name__ == '__main__':
    unittest.main()
