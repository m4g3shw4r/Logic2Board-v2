"""Lightweight candidate CLI; JSON data is never executable."""
import argparse
import json
import sqlite3
import sys
from src.knowledge.candidates import Candidates, KINDS, BASES, load_json


def main(argv=None):
    parser = argparse.ArgumentParser(prog='l2b kb candidates', description='Store unverified evidence-backed interpretations; no approval or promotion.')
    actions = parser.add_subparsers(dest='action', required=True)
    for action in ('add', 'list', 'show', 'validate', 'propose'):
        command = actions.add_parser(action)
        command.add_argument('--library-dir', required=True)
        command.add_argument('--json', action='store_true')
        if action == 'propose':
            command.add_argument('document_id')
            command.add_argument('--extraction-id', required=True)
            command.add_argument('--store', action='store_true')
            for coordinate in ('page-start', 'page-end', 'line-start', 'line-end'):
                command.add_argument('--' + coordinate, type=int)
        elif action == 'add':
            command.add_argument('--file', required=True)
        elif action in ('show', 'validate'):
            command.add_argument('candidate_id')
        else:
            command.add_argument('--query', default='')
            command.add_argument('--kind', choices=KINDS)
            command.add_argument('--basis', choices=BASES)
            command.add_argument('--domain-tag')
            command.add_argument('--limit', type=int, default=50)
            command.add_argument('--offset', type=int, default=0)
    args = parser.parse_args(argv)
    try:
        # Reject malformed input before creating even an empty library.
        content = load_json(args.file) if args.action == 'add' else None
        if args.action == 'propose':
            from src.knowledge.proposals import Proposals
            result = Proposals(args.library_dir).propose(args.document_id, extraction_id=args.extraction_id, store=args.store,
                **{k: getattr(args, k) for k in ('page_start', 'page_end', 'line_start', 'line_end')})
            print(json.dumps(result, ensure_ascii=True, indent=None if args.json else 2))
            if result['status'] == 'operational_failure':
                raise SystemExit(2)
            return
        service = Candidates(args.library_dir)
        if args.action == 'add':
            result = service.add(content)
        elif args.action == 'show':
            result = service.show(args.candidate_id)
        elif args.action == 'validate':
            result = service.validate(args.candidate_id)
        else:
            result = service.list(**{k: getattr(args, k) for k in ('query', 'kind', 'basis', 'domain_tag', 'limit', 'offset')})
        print(json.dumps(result, ensure_ascii=True, indent=None if args.json else 2))
    except (ValueError, OSError, sqlite3.Error) as error:
        if args.json:
            print(json.dumps({'error': str(error)}), file=sys.stderr)
        else:
            print(f'Error: {error}', file=sys.stderr)
        raise SystemExit(2)
