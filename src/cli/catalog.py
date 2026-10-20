"""Thin, dependency-free document CLI adapter."""
import argparse
import json
import sqlite3
import sys

from src.knowledge.catalog import Catalog, KINDS


def main(argv=None):
    parser = argparse.ArgumentParser(prog='l2b kb docs', description='Register and navigate local documents; local text access without engineering verification.')
    actions = parser.add_subparsers(dest='action', required=True)
    for action in ('add', 'list', 'show', 'edit', 'extract', 'outline', 'read', 'search', 'window'):
        command = actions.add_parser(action)
        command.add_argument('--library-dir', required=True)
        command.add_argument('--json', action='store_true')
        if action == 'add':
            command.add_argument('path')
        if action in ('show', 'edit', 'extract', 'outline', 'read', 'search', 'window'):
            command.add_argument('document_id')
        if action in ('outline', 'read', 'search'):
            command.add_argument('--extraction-id')
        if action == 'window':
            command.add_argument('--extraction-id', required=True)
            command.add_argument('--page-start', type=int, required=True)
            command.add_argument('--page-end', type=int, required=True)
            command.add_argument('--context-before', type=int, default=1)
            command.add_argument('--context-after', type=int, default=1)
        if action == 'read':
            command.add_argument('--page', type=int)
            command.add_argument('--line-start', type=int)
            command.add_argument('--line-end', type=int)
            command.add_argument('--start', type=int)
            command.add_argument('--end', type=int)
            command.add_argument('--max-chars', type=int, default=8000)
        if action in ('search', 'outline'):
            if action == 'search':
                command.add_argument('--query', required=True)
            command.add_argument('--limit', type=int, default=20)
            command.add_argument('--offset', type=int, default=0)
        if action == 'list':
            command.add_argument('--query', default='')
            command.add_argument('--limit', type=int, default=50)
            command.add_argument('--offset', type=int, default=0)
        if action in ('add', 'edit'):
            command.add_argument('--title')
            command.add_argument('--author', dest='authors', action='append')
            command.add_argument('--kind', choices=KINDS)
            command.add_argument('--revision')
            command.add_argument('--language')
            command.add_argument('--tag', dest='tags', action='append')
            command.add_argument('--source-url')
            if action == 'edit':
                command.add_argument('--clear', action='append', choices=('title', 'authors', 'kind', 'revision', 'language', 'tags', 'source_url'), default=[])
    args = parser.parse_args(argv)
    try:
        catalog = Catalog(args.library_dir)
        metadata = {field: getattr(args, field) for field in ('title', 'authors', 'kind', 'revision', 'language', 'tags', 'source_url') if getattr(args, field, None) is not None}
        for field in getattr(args, 'clear', []):
            if field in metadata:
                raise ValueError(f'Cannot supply and clear {field}')
            metadata[field] = [] if field in ('authors', 'tags') else None
        if args.action in ('extract', 'outline', 'read', 'search', 'window'):
            from src.knowledge.navigation import Navigation
            navigation = Navigation(args.library_dir)
            if args.action == 'extract':
                result = navigation.extract(args.document_id)
            elif args.action == 'window':
                result = navigation.source_window(args.document_id, **{key: getattr(args, key) for key in
                    ('extraction_id', 'page_start', 'page_end', 'context_before', 'context_after')})
            elif args.action == 'outline':
                result = navigation.outline(args.document_id, args.extraction_id, limit=args.limit, offset=args.offset)
            elif args.action == 'read':
                result = navigation.read(args.document_id, **{key: getattr(args, key) for key in
                    ('extraction_id', 'page', 'line_start', 'line_end', 'start', 'end', 'max_chars')})
            else:
                result = navigation.search(args.document_id, args.query, extraction_id=args.extraction_id,
                                           limit=args.limit, offset=args.offset)
        elif args.action == 'add':
            result = catalog.add(args.path, **metadata)
        elif args.action == 'edit':
            result = catalog.edit(args.document_id, **metadata)
        elif args.action == 'show':
            result = catalog.show(args.document_id)
        else:
            result = {'documents': catalog.list(args.query, args.limit, args.offset), 'limit': args.limit, 'offset': args.offset}
        # Readable JSON is also the machine-readable convention; all navigation fields remain visible.
        print(json.dumps(result, ensure_ascii=True, indent=None if args.json else 2))
    except (ValueError, OSError, sqlite3.Error) as error:
        if args.json:
            print(json.dumps({'error': str(error)}), file=sys.stderr)
        else:
            print(f'Error: {error}', file=sys.stderr)
        raise SystemExit(2)
