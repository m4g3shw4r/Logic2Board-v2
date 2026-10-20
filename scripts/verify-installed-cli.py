"""Exercise installed K1-K6 commands with disposable synthetic data outside the checkout."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sysconfig
import tempfile
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--temp-root', type=Path, required=True)
    args = parser.parse_args()
    checkout = Path(__file__).resolve().parents[1]
    parent = args.temp_root.absolute()
    if os.name == 'nt' and parent.drive.upper() != 'C:':
        raise ValueError('Windows verification temp-root must be on C:')
    if parent.is_relative_to(checkout):
        raise ValueError('temp-root must be outside the checkout')
    parent.mkdir(parents=True, exist_ok=True)
    cli = Path(sysconfig.get_path('scripts')) / ('l2b.exe' if os.name == 'nt' else 'l2b')
    calls = []
    with tempfile.TemporaryDirectory(dir=parent, prefix='installed-cli-') as tmp:
        work = Path(tmp)
        library = work / 'disposable-library'
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        def run(*arguments):
            command = [str(cli), 'kb', *map(str, arguments), '--library-dir', str(library), '--json']
            result = subprocess.run(command, cwd=work, env=env, capture_output=True, text=True, timeout=60)
            calls.append({'command': arguments[:2], 'exit_code': result.returncode})
            if result.returncode:
                raise RuntimeError(result.stderr)
            return json.loads(result.stdout)
        source = work / 'synthetic.txt'
        source.write_text('# Formulas\n\nV = I * R\n\nVoltage must not exceed 5 V.\n', encoding='utf-8')
        doc = run('docs', 'add', source)['document']['id']
        assert not run('docs', 'add', source)['created']
        assert run('docs', 'show', doc)['id'] == doc
        assert len(run('docs', 'list')['documents']) == 1
        run('docs', 'edit', doc, '--title', 'Disposable synthetic example')
        ext = run('docs', 'extract', doc)['extraction']['id']
        run('docs', 'outline', doc, '--extraction-id', ext)
        hit = run('docs', 'search', doc, '--extraction-id', ext, '--query', 'V = I * R')['hits'][0]
        assert hit['text'] == 'V = I * R'
        run('docs', 'read', doc, '--extraction-id', ext, '--line-start', 3, '--line-end', 3)
        preview = run('candidates', 'propose', doc, '--extraction-id', ext)
        assert preview['proposed'] == 2
        assert not run('candidates', 'list')['candidates']
        stored = run('candidates', 'propose', doc, '--extraction-id', ext, '--store')
        assert stored['created'] == 2
        assert run('candidates', 'propose', doc, '--extraction-id', ext, '--store')['reused'] == 2
        for item in stored['stored']:
            run('candidates', 'show', item['id'])
            validation = run('candidates', 'validate', item['id'])
            assert validation['evidence'][0]['status'] == 'exact-match'
            assert validation['production_eligibility'] is False
        pdf = work / 'generated.pdf'
        writer = PdfWriter()
        for number in range(1, 91):
            page = writer.add_blank_page(width=612, height=792)
            font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
            page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
            stream = DecodedStreamObject()
            stream.set_data(f'BT /F1 12 Tf 72 720 Td (Synthetic page {number}.) Tj ET'.encode('ascii'))
            page[NameObject('/Contents')] = writer._add_object(stream)
        writer.write(pdf)
        pdf_doc = run('docs', 'add', pdf)['document']['id']
        pdf_ext = run('docs', 'extract', pdf_doc)['extraction']['id']
        window = run('docs', 'window', pdf_doc, '--extraction-id', pdf_ext, '--page-start', 89, '--page-end', 89)
        assert window['target_access']['complete'] and window['context_access']['complete']
        assert [u['page'] if 'page' in u else u['locator']['page'] for u in window['units']] == [88, 89, 90]
        assert run('docs', 'read', pdf_doc, '--extraction-id', pdf_ext, '--page', 89)['text'].strip() == 'Synthetic page 89.'
        print(json.dumps({'console_script': str(cli), 'outside_checkout': True, 'temporary_pythonpath': False, 'calls': calls,
            'synthetic_candidates_created': 2, 'production_eligibility': False, 'k6_pages': [88, 89, 90],
            'retained_k5_used': False}, indent=2))

if __name__ == '__main__':
    main()
