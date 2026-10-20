"""Local evidence registration. No parsing, retrieval, or engineering approval."""
from __future__ import annotations

import hashlib
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from datetime import UTC, datetime

from .formats import SUPPORTED_EXTENSIONS

KINDS = ('book', 'datasheet', 'application note', 'standard', 'reference design', 'project document', 'other')
FIELDS = {'title', 'authors', 'kind', 'revision', 'language', 'tags', 'source_url'}


class Catalog:
    """Additive catalog in the knowledge database; legacy rows are never inferred or edited."""

    def __init__(self, library_dir):
        self.root = Path(library_dir).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self._managed('knowledge.db')
        with closing(self._connect()) as conn, conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS catalog_documents (
                id TEXT PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE,
                byte_size INTEGER NOT NULL CHECK(byte_size > 0),
                stored_relative_path TEXT NOT NULL UNIQUE,
                original_filename TEXT NOT NULL, registered_at TEXT NOT NULL,
                origin TEXT NOT NULL CHECK(origin = 'local-upload'), original_path TEXT NOT NULL,
                metadata_json TEXT NOT NULL)''')

    def _managed(self, relative):
        path = self.root / relative
        if not path.resolve().is_relative_to(self.root) or path.is_symlink():
            raise ValueError('Managed storage path escapes library')
        return path

    def _connect(self):
        conn = sqlite3.connect(self.db, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.create_function('casefold', 1, lambda value: str(value).casefold(), deterministic=True)
        return conn

    @staticmethod
    def _metadata(changes):
        if set(changes) - FIELDS:
            raise ValueError('Unknown metadata field')
        if 'kind' in changes and changes['kind'] is not None and changes['kind'] not in KINDS:
            raise ValueError('Unsupported document kind')
        for field, value in changes.items():
            if field in ('tags', 'authors'):
                if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
                    raise ValueError(f'{field} must be a list of strings')
            elif value is not None and not isinstance(value, str):
                raise ValueError(f'{field} must be text or unknown')
        if changes.get('title') == '':
            raise ValueError('Display title cannot be empty')
        return changes

    def _record(self, row):
        if row is None:
            raise ValueError('Document not found')
        result = dict(row)
        result['metadata'] = json.loads(result.pop('metadata_json'))
        result['stored_location'] = str(self._managed(result['stored_relative_path']))
        result['status'] = 'registered; not parsed or engineering-verified'
        return result

    @staticmethod
    def _identifier(document_id):
        if not re.fullmatch(r'[0-9a-f]{64}', document_id):
            raise ValueError('Document ID must be a full lowercase SHA-256')

    def show(self, document_id):
        self._identifier(document_id)
        with closing(self._connect()) as conn, conn:
            return self._record(conn.execute('SELECT * FROM catalog_documents WHERE id=?', (document_id,)).fetchone())

    def list(self, query='', limit=50, offset=0):
        if not 1 <= limit <= 200 or offset < 0:
            raise ValueError('limit must be 1..200 and offset nonnegative')
        # instr treats SQL wildcard characters literally. Python casefold supports Unicode.
        with closing(self._connect()) as conn, conn:
            rows = conn.execute('''SELECT * FROM catalog_documents WHERE
                instr(casefold(json_extract(metadata_json, '$.title')), casefold(?)) > 0 OR
                EXISTS (SELECT 1 FROM json_each(metadata_json, '$.authors')
                        WHERE instr(casefold(value), casefold(?)) > 0) OR
                instr(casefold(original_filename), casefold(?)) > 0 OR
                EXISTS (SELECT 1 FROM json_each(metadata_json, '$.tags')
                        WHERE instr(casefold(value), casefold(?)) > 0)
                ORDER BY registered_at, id LIMIT ? OFFSET ?''', (query, query, query, query, limit, offset))
            return [self._record(row) for row in rows]

    def edit(self, document_id, **changes):
        self._identifier(document_id)
        self._metadata(changes)
        with closing(self._connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM catalog_documents WHERE id=?', (document_id,)).fetchone()
            record = self._record(row)
            metadata = record['metadata']
            metadata.update(changes)
            if 'title' in changes:
                metadata['title_origin'] = 'supplied' if changes['title'] is not None else 'filename-fallback'
                metadata['title'] = changes['title'] if changes['title'] is not None else Path(record['original_filename']).stem
            conn.execute('UPDATE catalog_documents SET metadata_json=? WHERE id=?',
                         (json.dumps(metadata, ensure_ascii=False), document_id))
        return self.show(document_id)

    def add(self, source, **changes):
        self._metadata(changes)
        source = Path(source).expanduser().resolve()
        if not source.is_file():
            raise ValueError('Input must be an existing regular file')
        if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError('Unsupported document extension')
        digest = hashlib.sha256()
        size = 0
        with source.open('rb') as original:
            while block := original.read(1024 * 1024):
                digest.update(block)
                size += len(block)
        if not size:
            raise ValueError('Empty documents are not supported')
        document_id = digest.hexdigest()
        stage = None
        published = None
        conn = None
        try:
            conn = self._connect()
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM catalog_documents WHERE id=?', (document_id,)).fetchone()
            if row is not None:
                result = self._record(row)
                conn.rollback()
                return {'created': False, 'document': result}
            stage_dir = self._managed('documents/.staging')
            stage_dir.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(dir=stage_dir)
            stage = Path(temporary)
            copied_digest = hashlib.sha256()
            copied_size = 0
            with os.fdopen(fd, 'wb') as output, source.open('rb') as original:
                while block := original.read(1024 * 1024):
                    copied_digest.update(block)
                    copied_size += len(block)
                    output.write(block)
                output.flush()
                os.fsync(output.fileno())
            if copied_digest.hexdigest() != document_id or copied_size != size:
                raise ValueError('Source changed during registration; retry with a stable file')
            relative = f'documents/{document_id[:2]}/{document_id}'
            destination = self._managed(relative)
            destination.parent.mkdir(parents=True, exist_ok=True)
            # Never overwrite an orphan or preexisting managed file.
            os.link(stage, destination)
            published = destination
            metadata = dict(title=source.stem, title_origin='filename-fallback', authors=[],
                            kind=None, revision=None, language=None, tags=[], source_url=None)
            metadata.update(changes)
            if changes.get('title') is not None:
                metadata['title_origin'] = 'supplied'
            else:
                metadata['title'] = source.stem
            conn.execute('INSERT INTO catalog_documents VALUES (?,?,?,?,?,?,?,?,?)',
                         (document_id, document_id, size, relative, source.name,
                          datetime.now(UTC).isoformat(), 'local-upload', str(source),
                          json.dumps(metadata, ensure_ascii=False)))
            result = self._record(conn.execute('SELECT * FROM catalog_documents WHERE id=?', (document_id,)).fetchone())
            conn.commit()
            published = None
            return {'created': True, 'document': result}
        except BaseException:
            if conn is not None:
                conn.rollback()
            if published is not None:
                published.unlink()
            raise
        finally:
            if conn is not None:
                conn.close()
            if stage is not None:
                stage.unlink(missing_ok=True)
