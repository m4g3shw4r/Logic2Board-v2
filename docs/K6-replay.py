"""Bounded K6 comparison of retained K5 sources. Never register or extract."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path

from src.knowledge.navigation import Navigation

FROZEN_SHA256 = 'eb70fbe48cec326a084f2d9b6cbe6a9e9af8e6258937171f74bb130ae927bd7f'
MAX_MANIFEST = 262144
MAX_REPORT = 131072


def bounded_read(path, maximum):
    with Path(path).open('rb') as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError('Replay input exceeds bounded size: ' + str(path))
    return raw


def summarize(result):
    # Deliberately retain no source text: the extraction remains the sole store.
    return {key: value for key,value in result.items() if key != 'units'} | dict(
        units=[{key:value for key,value in unit.items() if key!='text'} for unit in result['units']])


def run(manifest_path, library, baseline_path):
    manifest_raw = bounded_read(manifest_path, MAX_MANIFEST)
    if hashlib.sha256(manifest_raw).hexdigest() != FROZEN_SHA256:
        raise ValueError('Frozen K5 annotation manifest hash mismatch; labels must not be recreated')
    manifest = json.loads(manifest_raw)
    baseline_raw = bounded_read(baseline_path, 2*1024**2)
    baseline = json.loads(baseline_raw)
    library = Path(library)
    if not (library/'knowledge.db').is_file():
        raise ValueError('Retained K5 library missing; no registration or extraction permitted')
    db_before = hashlib.sha256((library/'knowledge.db').read_bytes()).hexdigest()
    nav = Navigation(library)
    rows, probes, replays = [], [], []
    for document in manifest['documents']:
        doc, ext = document['document_id'], document['extraction']['id']
        for page in document['pages']:
            result = nav.source_window(doc, extraction_id=ext, page_start=page, page_end=page)
            prior = next(p for p in baseline['pages'] if p['document_id']==doc and p['page']==page)
            rows.append(dict(document_key=document['key'], page=page,
                k5_access=prior['access'], k5_status=prior['report']['status'] if prior.get('report') else 'inaccessible',
                k6=summarize(result)))
            target = next(u for u in result['units'] if u['role']=='target')
            for annotation in manifest['annotations']:
                loc = annotation['locator']
                if loc['document_id']!=doc or loc['page']!=page:
                    continue
                resolved = nav.resolve_exact(loc, annotation['quote'])
                if target['text'][loc['start']:loc['end']] != annotation['quote']:
                    raise ValueError('Frozen annotation not represented in target window')
                replays.append(dict(annotation_id=annotation['id'], locator=loc,
                    status=resolved['status'], represented_in_window=True,
                    quote_chars=len(annotation['quote']),
                    quote_sha256=hashlib.sha256(annotation['quote'].encode()).hexdigest()))
        total = document['extraction']['coverage']['total_units']
        for page in (1,total):
            probes.append(dict(document_key=document['key'], boundary_page=page,
                window=summarize(nav.source_window(doc, extraction_id=ext, page_start=page, page_end=page))))
    with closing(nav.catalog._connect()) as conn:
        candidate_tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%candidate%'")]
    db_after = hashlib.sha256((library/'knowledge.db').read_bytes()).hexdigest()
    if db_before != db_after:
        raise ValueError('Replay unexpectedly changed retained library database')
    if len(rows)!=10 or len(replays)!=24:
        raise ValueError('Frozen replay denominators differ; no labels recreated')
    return dict(schema='k6-local-comparison-v1', frozen_annotation_sha256=FROZEN_SHA256,
        k5_results_sha256=hashlib.sha256(baseline_raw).hexdigest(),
        library_database_sha256_before=db_before, library_database_sha256_after=db_after,
        candidate_tables=candidate_tables, producer_invoked=False, candidates_stored=0,
        interpretation='Improved source-window access only; K4 version 1 recognition and page 1..32 interface unchanged',
        selected_windows=rows, annotation_replays=replays, boundary_probes=probes,
        totals=dict(selected_pages=len(rows), exact_annotations=len(replays),
            target_access_complete=sum(r['k6']['target_access']['complete'] for r in rows),
            context_access_complete=sum(r['k6']['context_access']['complete'] for r in rows),
            units_accessed=sum(r['k6']['resources']['units_accessed'] for r in rows),
            characters_accessed=sum(r['k6']['resources']['characters_accessed'] for r in rows),
            annotation_replay_characters=sum(r['quote_chars'] for r in replays),
            resource_truncated_windows=sum(r['k6']['resources']['truncated'] for r in rows)),
        resource_accounting='Counts sum returned extraction slices, including repeated neighbors; boundary probes and exact-annotation reads are separate. Original integrity hashing reads managed PDF bytes, bounded by existing K2 policy. No timing or memory performance claim.',
        storage='Report retains locators/digests/statuses only, no copied books or source text; byte footprint recorded in K6-HANDOFF.md')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',required=True)
    parser.add_argument('--library',required=True)
    parser.add_argument('--baseline',required=True)
    args=parser.parse_args()
    result=run(args.manifest,args.library,args.baseline)
    raw=json.dumps(result,ensure_ascii=True,indent=2)
    if len(raw.encode('ascii'))>MAX_REPORT:
        raise ValueError('K6 report exceeds 128 KiB budget')
    print(raw)


if __name__=='__main__': main()
