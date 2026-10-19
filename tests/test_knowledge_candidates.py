"""Synthetic K3 evidence and CLI regressions; no private books or hardware."""
from contextlib import closing
from copy import deepcopy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import patch

import pytest
from src.knowledge.catalog import Catalog
from src.knowledge.navigation import Navigation
from src.knowledge.candidates import Candidates, canonical, parse_json, MAX_BYTES

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def setup(tmp_path):
    catalog = Catalog(tmp_path / 'library')
    source = tmp_path / 'synthetic.md'
    source.write_text('# Synthetic teaching source\n\u03b1\U0001f600 = strange(unit)\nSecond passage.\n', encoding='utf-8')
    doc = catalog.add(source)['document']['id']
    nav = Navigation(catalog.root)
    extraction = nav.extract(doc)['extraction']['id']
    hit = nav.search(doc, '\u03b1\U0001f600 = strange(unit)', extraction_id=extraction)['hits'][0]
    c = dict(schema_version='candidate-v1', kind='formula', title='Synthetic notation',
             statement='An unverified interpretation', domain_tags=[], basis='unknown',
             applicability=dict(scope='unknown', conditions=[], unknown_conditions=[dict(text='Temperature unknown')]),
             assumptions=[dict(text='Notation meaning unknown', evidence_refs=[0])],
             unresolved=[dict(text='Needs interpretation')],
             evidence=[dict(locator=hit['locator'], quote=hit['text'])],
             producer=dict(type='manual', name=None, version=None),
             payload=dict(expression='__import__("os").system("not executed")',
                          variables=[dict(symbol='\u03b1', meaning=None, units='strange(unit)')], output_quantity=None))
    return catalog, nav, Candidates(catalog.root), c


def test_all_kinds_and_unknowns(setup):
    _, _, service, c = setup
    payloads = dict(formula=c['payload'], constraint=dict(quantity=None, operator=None, limit=None, units=None),
                    procedure=dict(steps=['Inspect source', 'Record unknowns'], preconditions=None, expected_outcome=None),
                    failure_mode=dict(trigger=None, effect=None, mitigation=None))
    for kind, payload in payloads.items():
        candidate = dict(c, kind=kind, payload=payload)
        added = service.add(candidate)
        assert added['created']
        assert added['candidate']['content'] == candidate
        v = added['validation']
        assert v['schema_validity'] == 'valid'
        assert v['evidence'][0]['status'] == 'exact-match'
        assert v['managed_original_integrity'][0]['status'] == 'valid'
        assert v['completeness_issues']
        assert v['mathematical_dimensional_validation'] == 'not performed'
        assert v['semantic_engineering_validation'] == 'not performed'
        assert v['production_eligibility'] is False
    assert len(service.list()['candidates']) == 4


def test_unicode_resolver_and_structural_consistency(setup):
    _, nav, service, c = setup
    e = c['evidence'][0]
    assert e['locator']['end'] - e['locator']['start'] == len(e['quote'])
    assert nav.resolve_exact(e['locator'], e['quote'])['quote'] == e['quote']
    # A wider line range encloses a valid substring but is not its exact locator.
    bad = deepcopy(c)
    bad['evidence'][0]['locator']['line_start'] = 1
    with pytest.raises(ValueError, match='Structural coordinates'):
        service.add(bad)
    for field, value in [('start', 99999), ('end', 99999), ('line_end', 900), ('page', 1),
                         ('extraction_id', '0'*64), ('document_id', '0'*64), ('start', True)]:
        bad = deepcopy(c)
        bad['evidence'][0]['locator'][field] = value
        with pytest.raises(ValueError):
            service.add(bad)
    bad = deepcopy(c)
    bad['evidence'][0]['quote'] = 'x' * len(e['quote'])
    with pytest.raises(ValueError, match='exactly match'):
        service.add(bad)
    bad = deepcopy(c)
    del bad['evidence'][0]['locator']['extraction_id']
    with pytest.raises(ValueError, match='extraction_id'):
        service.add(bad)
    with pytest.raises(ValueError):
        nav.resolve_exact(dict(e['locator'], start=1.0), e['quote'])


def test_ownership_older_extractions_and_metadata(setup, tmp_path):
    catalog, nav, service, c = setup
    doc = c['evidence'][0]['locator']['document_id']
    old = c['evidence'][0]['locator']['extraction_id']
    path = tmp_path / 'other.txt'; path.write_text('Different document')
    other = catalog.add(path)['document']['id']
    nav.extract(other)
    bad = deepcopy(c); bad['evidence'][0]['locator']['document_id'] = other
    with pytest.raises(ValueError, match='extraction not found'):
        service.add(bad)
    new = nav.extract(doc, limits={'text_chars': 1000})['extraction']['id']
    assert old != new
    assert nav.search(doc, 'strange')['extraction_id'] == new
    registered = service.add(c)['candidate']
    catalog.edit(doc, title='Edited metadata', tags=['anything'])
    assert service.validate(registered['id'])['evidence'][0]['status'] == 'exact-match'
    assert service.show(registered['id'])['content']['evidence'][0]['locator']['extraction_id'] == old


@pytest.mark.parametrize('mutation', ['missing', 'tampered'])
def test_current_integrity_vs_history(setup, mutation):
    catalog, _, service, c = setup
    registered = service.add(c)['candidate']
    original = Path(catalog.show(c['evidence'][0]['locator']['document_id'])['stored_location'])
    if mutation == 'missing':
        original.unlink()
    else:
        original.write_bytes(b'changed')
    historical = service.show(registered['id'])
    assert historical == registered
    assert 'not revalidated' in historical['evidence_status']
    v = service.validate(registered['id'])
    assert v['evidence'][0]['status'] == 'invalid_or_unavailable'
    assert v['managed_original_integrity'][0]['status'] == 'invalid_or_unavailable'
    assert len(service.list()['candidates']) == 1
    with pytest.raises(ValueError):
        service.add(c)


def test_identity_corrections_and_ordering(setup):
    _, _, service, c = setup
    first = service.add(c)['candidate']
    assert service.add(json.loads(json.dumps(c, sort_keys=True))) == dict(
        created=False, candidate=first, validation=service.add(c)['validation'])
    corrected = dict(c, statement='A changed interpretation', supersedes=first['id'])
    second = service.add(corrected)['candidate']
    assert second['id'] != first['id']
    assert service.show(first['id']) == first
    bad = dict(c, supersedes='0'*64)
    with pytest.raises(ValueError, match='supersedes candidate not found'):
        service.add(bad)
    with patch('src.knowledge.candidates.hashlib.sha256') as digest:
        digest.return_value.hexdigest.return_value = first['id']
        with pytest.raises(ValueError, match='self'):
            service.add(dict(c, supersedes=first['id']))
    a = dict(c, kind='procedure', payload={'steps':['one','two']})
    b = dict(a, payload={'steps':['two','one']})
    assert service.add(a)['candidate']['id'] != service.add(b)['candidate']['id']
    e = deepcopy(c); e['evidence'] *= 2
    assert service.add(e)['candidate']['id'] != first['id']
    assert first['id'] == hashlib.sha256(canonical(c).encode('ascii')).hexdigest()


def test_atomic_bad_second_and_insert_failure(setup):
    catalog, _, service, c = setup
    bad = deepcopy(c); bad['evidence'] *= 2
    bad['evidence'][1] = deepcopy(bad['evidence'][1]); bad['evidence'][1]['quote'] = 'x'*len(bad['evidence'][1]['quote'])
    with pytest.raises(ValueError):
        service.add(bad)
    assert service.list()['candidates'] == []
    with closing(catalog._connect()) as conn, conn:
        conn.execute("CREATE TRIGGER reject_evidence BEFORE INSERT ON candidate_v1_evidence BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
    with pytest.raises(sqlite3.Error):
        service.add(c)
    with closing(catalog._connect()) as conn:
        assert conn.execute('SELECT count(*) FROM candidates_v1').fetchone()[0] == 0
        assert conn.execute('SELECT count(*) FROM candidate_v1_evidence').fetchone()[0] == 0


@pytest.mark.parametrize('raw', [b'{', b'{}', b'[]', b'\xff', b'{"a":1,"a":2}', b'{"x":NaN}',
    b'{"x":Infinity}', b'{"x":-Infinity}', b'['*10000+b']'*10000, b' '* (MAX_BYTES+1), b'{"x":1e999}'], ids=['malformed','empty-object','array','utf8','duplicate','nan','infinity','negative-infinity','deep','oversized','overflow'])
def test_malformed_bounded_json(raw):
    with pytest.raises(ValueError):
        parse_json(raw)


@pytest.mark.parametrize('change', ['unknown','payload','producer','app','deep','quote','evidence','title','refs','types','steps','surrogate','tags'])
def test_strict_schema_bounds(setup, change):
    _, _, service, c = setup
    c = deepcopy(c)
    if change == 'unknown': c['authority'] = 10
    if change == 'payload': c['payload']['extra'] = 'no'
    if change == 'producer': c['producer']['confidence'] = 1
    if change == 'app': c['applicability']['scope'] = 'conditional'
    if change == 'deep':
        d=c
        for _ in range(20): d['nested']={}; d=d['nested']
    if change == 'quote': c['evidence'][0]['quote']='x'*8001
    if change == 'evidence': c['evidence']*=17
    if change == 'title': c['title']='x'*201
    if change == 'refs': c['assumptions'][0]['evidence_refs']=[1]
    if change == 'types': c['domain_tags']='domain'
    if change == 'steps': c.update(kind='procedure',payload={'steps':[]})
    if change == 'surrogate': c['statement']='\ud800'
    if change == 'tags': c['domain_tags']=['x']*33
    with pytest.raises(ValueError): service.add(c)
    assert service.list()['candidates'] == []


def test_literal_filters_pagination_and_production_isolation(setup):
    catalog, _, service, c = setup
    before={p: p.read_bytes() for p in (ROOT/'src/knowledge').glob('*.py') if p.name in {'loader.py','facts.py','predicate.py','query.py'}}
    seed=ROOT/'books/_facts_seed.yaml'; seed_bytes=seed.read_bytes()
    with closing(catalog._connect()) as conn, conn:
        for table in ('books','sources','chunks'):
            conn.execute('CREATE TABLE '+table+' (value TEXT)')
            conn.execute('INSERT INTO '+table+' VALUES (?)',('legacy',))
    c.update(title="x %_ ' OR 1=1 --",domain_tags=['synthetic'])
    service.add(c); service.add(dict(c, title='Other'))
    assert len(service.list(query="%_ ' OR 1=1 --")['candidates'])==1
    assert service.list(query="' OR 1=1 -- DROP TABLE candidates_v1")['candidates']==[]
    assert len(service.list(domain_tag='synthetic',kind='formula',basis='unknown')['candidates'])==2
    first=service.list(limit=1); assert first['has_more']
    assert len(service.list(limit=1,offset=first['next_offset'])['candidates'])==1
    for options in ({'limit':101},{'offset':10001},{'limit':True},{'query':'x'*1001}):
        with pytest.raises(ValueError): service.list(**options)
    with closing(catalog._connect()) as conn:
        for table in ('books','sources','chunks'):
            assert conn.execute('SELECT value FROM '+table).fetchone()[0]=='legacy'
    assert seed.read_bytes()==seed_bytes
    assert all(p.read_bytes()==data for p,data in before.items())
    # Existing production loader is YAML-only, with no candidate table integration.
    import ast
    tree=ast.parse((ROOT/'src/knowledge/loader.py').read_text())
    assert not any(isinstance(n, ast.Constant) and isinstance(n.value,str) and 'candidates_v1' in n.value for n in ast.walk(tree))


def test_public_cli_guarded_lifecycle(setup, tmp_path):
    catalog, _, _, c = setup
    path=tmp_path/'candidate.json'; path.write_text(json.dumps(c),encoding='utf-8')
    code=r"""import importlib.abc,sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        if fullname.split('.')[0] in {'torch','transformers','sentence_transformers','sqlite_vec','pypdf','pydantic','httpx'} or fullname.startswith(('src.synthesis','src.emit','src.reviewer','src.models','src.propose','src.verification','src.routing','src.kicad','src.knowledge.facts','src.knowledge.expr','src.knowledge.loader','src.knowledge.retriever')):
            raise AssertionError('Forbidden import '+fullname)
sys.meta_path.insert(0,Block())
def guard(event,args):
    if event in {'socket.__new__','socket.connect','socket.getaddrinfo'}: raise AssertionError('Network forbidden')
sys.addaudithook(guard)
from src.cli.main import main
sys.argv=['l2b','kb','candidates']+sys.argv[1:]
main()
"""
    def cli(*args, error=False):
        result=subprocess.run([sys.executable,'-c',code,*map(str,args),'--library-dir',str(catalog.root),'--json'],
            cwd=tmp_path,env=dict(os.environ,PYTHONPATH=str(ROOT)),capture_output=True,text=True,timeout=20)
        assert result.returncode==(2 if error else 0),result.stderr
        return json.loads(result.stderr if error else result.stdout)
    added=cli('add','--file',path); identity=added['candidate']['id']
    assert not cli('add','--file',path)['created']
    assert cli('list','--kind','formula')['candidates'][0]['id']==identity
    assert 'historical' in cli('show',identity)['evidence_status']
    assert cli('validate',identity)['evidence'][0]['status']=='exact-match'
    path.write_text('{"duplicate":1,"duplicate":2}')
    assert 'duplicate' in cli('add','--file',path,error=True)['error']
    result=subprocess.run([sys.executable,'-m','src.cli','kb','candidates','show',identity,'--library-dir',str(catalog.root),'--json'],
        cwd=tmp_path,env=dict(os.environ,PYTHONPATH=str(ROOT)),capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['id']==identity


@pytest.mark.skipif(importlib.util.find_spec('pypdf') is None, reason='optional pypdf unavailable')
def test_pdf_exact_page_and_wrong_page(setup, tmp_path):
    from tests.test_document_navigation import PDFNavigationTests
    catalog, nav, service, c = setup
    helper=PDFNavigationTests(); helper.work=tmp_path; helper.catalog=catalog
    doc=helper.pdf(); eid=nav.extract(doc)['extraction']['id']
    hit=nav.search(doc,'third',extraction_id=eid)['hits'][0]
    c=deepcopy(c); c['evidence']=[dict(locator=hit['locator'],quote=hit['text'])]
    stored=service.add(c)['candidate']
    with patch('src.knowledge.navigation.importlib.metadata.version',return_value='k3-test-version'), patch(
            'src.knowledge.navigation._run_pdf',return_value=[dict(unit=1,text='different',status='text',printed_label=None)]):
        newer=nav.extract(doc)['extraction']['id']
    assert newer!=eid
    assert nav.read(doc,page=1)['text']=='different'
    assert service.validate(stored['id'])['evidence'][0]['status']=='exact-match'
    c['evidence'][0]['locator']['page']=1
    with pytest.raises(ValueError): service.add(c)
    c['evidence'][0]['locator']['page']=4
    with pytest.raises(ValueError): service.add(c)


def test_global_assertion_unsupported_conditions_and_evidence_order(setup):
    _, nav, service, c = setup
    c=deepcopy(c)
    c['applicability']=dict(scope='global_assertion', conditions=[], unknown_conditions=[{'text':'Unmodeled humidity', 'evidence_refs':[]}])
    added=service.add(c)
    assert any('unverified assertion' in i['detail'] for i in added['validation']['completeness_issues'])
    assert any(i['detail']=='Unmodeled humidity' for i in added['validation']['completeness_issues'])
    loc=c['evidence'][0]['locator']
    hit=nav.search(loc['document_id'],'Second passage.',extraction_id=loc['extraction_id'])['hits'][0]
    c['evidence'].append(dict(locator=hit['locator'],quote=hit['text']))
    first=service.add(c)['candidate']['id']
    c['evidence'].reverse()
    assert service.add(c)['candidate']['id'] != first
    assert service.add(dict(c,statement=c['statement']+' '))['candidate']['id'] != service.add(c)['candidate']['id']


def test_navigation_rejects_truncation_and_wrong_coordinate_types(setup):
    _, nav, _, c=setup
    e=c['evidence'][0]
    fake=nav.read(e['locator']['document_id'],**{k:v for k,v in e['locator'].items() if k!='document_id'})
    fake['truncation']['truncated']=True
    with patch.object(nav,'read',return_value=fake):
        with pytest.raises(ValueError,match='Structural'):
            nav.resolve_exact(e['locator'],e['quote'])
    with pytest.raises(ValueError): nav.resolve_exact(dict(e['locator'],end=True),e['quote'])


def test_input_byte_limits_file_loading_and_unknown_producer(setup, tmp_path):
    from src.knowledge.candidates import load_json, validate_schema
    _, _, service, c=setup
    path=tmp_path/'large.json'
    path.write_bytes(b' '*(MAX_BYTES+1))
    with pytest.raises(ValueError,match='262144'): load_json(path)
    c=deepcopy(c); c['producer']={'type':'automated'}
    assert service.add(c)['candidate']['content']['producer']=={'type':'automated'}
    # Canonical escaping is bounded independently of the UTF-8 input bytes.
    c['evidence']*=16
    for e in c['evidence']:
        e['quote']='\u03b1'*8000
        e['locator']['end']=e['locator']['start']+8000
    with pytest.raises(ValueError,match='canonical JSON'): validate_schema(c)


def test_exact_resolver_is_reusable_for_integrity_and_quote_limits(setup):
    catalog, nav, _, c=setup
    loc=c['evidence'][0]['locator']; quote=c['evidence'][0]['quote']
    assert nav.verify_original(loc['document_id'],loc['extraction_id'])['status']=='valid'
    for bad in ({k:v for k,v in loc.items() if k!='extraction_id'},dict(loc,unexpected=True)):
        with pytest.raises(ValueError): nav.resolve_exact(bad,quote)
    for bad_quote in ('', ' '*len(quote),'x'*8001):
        with pytest.raises(ValueError): nav.resolve_exact(loc,bad_quote)
    original=Path(catalog.show(loc['document_id'])['stored_location'])
    original.write_bytes(b'x'*original.stat().st_size)
    with pytest.raises(ValueError,match='hash mismatch'): nav.resolve_exact(loc,quote)


def test_candidate_imports_have_no_production_side_effects(setup):
    _, _, service, c=setup
    identity=service.add(c)['candidate']['id']
    # The candidate implementation itself never imports any production Fact,
    # reviewer or synthesis module, even while adding/validating candidates.
    import ast
    tree=ast.parse((ROOT/'src/knowledge/candidates.py').read_text())
    imports=[n.module for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
    assert all(not name or not any(word in name for word in ('facts','loader','predicate','expr','review','synth')) for name in imports)
    assert service.validate(identity)['production_eligibility'] is False
    # No production source path references the newly introduced table or service.
    for directory in ('src/knowledge','src/reviewer','src/emit','src/propose'):
        location=ROOT/directory
        for source in location.rglob('*.py') if location.exists() else []:
            if source.name=='candidates.py': continue
            assert 'candidates_v1' not in source.read_text(encoding='utf-8')
