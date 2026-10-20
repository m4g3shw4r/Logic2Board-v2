"""K4 synthetic regression tests. No authoritative design guidance."""
from contextlib import closing
from copy import deepcopy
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
from src.knowledge.candidates import Candidates, canonical, validate_schema
from src.knowledge.proposals import Proposals, LIMITS
from src.knowledge.proposal_evaluation import compare

ROOT=Path(__file__).resolve().parents[1]
CASES=json.loads((ROOT/'tests/k4_evaluation.json').read_text('utf-8'))['cases']


def setup_source(tmp_path, text='V = I * R\n\nVoltage must not exceed 5 V.\n', suffix='.txt'):
    path=tmp_path/('synthetic'+suffix); path.write_text(text,encoding='utf-8')
    catalog=Catalog(tmp_path/'library'); doc=catalog.add(path)['document']['id']
    nav=Navigation(catalog.root); eid=nav.extract(doc)['extraction']['id']
    return catalog,nav,Proposals(catalog.root),doc,eid


@pytest.mark.parametrize('case',CASES,ids=[c['id'] for c in CASES])
def test_independent_labels(tmp_path,case):
    _,_,p,d,e=setup_source(tmp_path,case['source'])
    result=compare([case],[p.propose(d,extraction_id=e)])
    assert result['operational_failures']==0
    assert result['missed_supported_proposals']==result['spurious_proposals']==0
    assert result['field_evidence_mismatches']==0


def test_preview_store_exact_and_reuse(tmp_path):
    catalog,nav,p,d,e=setup_source(tmp_path)
    before=catalog.show(d)
    report=p.propose(d,extraction_id=e)
    assert report['status']=='completed' and report['proposed']==2
    with closing(catalog._connect()) as conn:
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name='candidates_v1'").fetchall()
    service=Candidates(catalog.root)
    for item in report['proposals']:
        c=item['candidate']; validate_schema(c)
        for evidence in c['evidence']:
            assert nav.resolve_exact(evidence['locator'],evidence['quote'])['status']=='exact-match'
        assert c['basis']=='unknown' and c['applicability']['scope']=='unknown'
        assert c['producer']['type']=='automated' and c['unresolved']
        assert 'supersedes' not in c
    first=p.propose(d,extraction_id=e,store=True); second=p.propose(d,extraction_id=e,store=True)
    assert (first['created'],first['reused'])==(2,0)
    assert (second['created'],second['reused'])==(0,2)
    assert [s['id'] for s in first['stored']]==[s['id'] for s in second['stored']]
    assert first['proposals']==report['proposals']
    for stored in first['stored']:
        validation=service.validate(stored['id'])
        assert validation['evidence'][0]['status']=='exact-match'
        assert validation['production_eligibility'] is False
    assert catalog.show(d)==before


def test_explicit_extraction_and_ownership(tmp_path):
    catalog,nav,p,d,e=setup_source(tmp_path)
    old=p.propose(d,extraction_id=e)
    newer=nav.extract(d,limits={'text_chars':1000})['extraction']['id']
    assert newer!=e and nav.search(d,'V')['extraction_id']==newer
    assert p.propose(d,extraction_id=e)['proposals']==old['proposals']
    with pytest.raises(ValueError,match='Explicit'): p.propose(d,extraction_id=None)
    other=tmp_path/'other.txt'; other.write_text('other')
    oid=catalog.add(other)['document']['id']
    assert p.propose(oid,extraction_id=e)['status']=='operational_failure'


@pytest.mark.parametrize('mutation',['missing','tampered'])
def test_original_integrity(tmp_path,mutation):
    catalog,nav,p,d,e=setup_source(tmp_path)
    original=Path(catalog.show(d)['stored_location'])
    if mutation=='missing': original.unlink()
    else: original.write_bytes(b'changed')
    result=p.propose(d,extraction_id=e,store=True)
    assert result['status']=='operational_failure' and result['stored']==[]


def test_integrity_checked_at_return_and_interrupt(tmp_path):
    _,nav,p,d,e=setup_source(tmp_path)
    real=p.navigation.verify_original
    calls=0
    def fail_last(*args):
        nonlocal calls
        calls+=1
        if calls>=3: raise OSError('changed before returning')
        return real(*args)
    with patch.object(p.navigation,'verify_original',side_effect=fail_last):
        result=p.propose(d,extraction_id=e)
    assert result['status']=='operational_failure'
    with patch.object(p.navigation,'source_units',side_effect=OSError('interrupted source read')):
        assert p.propose(d,extraction_id=e)['status']=='operational_failure'
    with patch('src.knowledge.proposals.time.perf_counter',side_effect=[0,20]):
        result=p.propose(d,extraction_id=e)
    assert result['status']=='operational_failure' and 'duration' in result['error']


def test_storage_failure_and_batch_prevalidation(tmp_path):
    catalog,nav,p,d,e=setup_source(tmp_path)
    real=Candidates.add; calls=[]
    def add(service,c):
        if calls: raise sqlite3.OperationalError('injected later insertion failure')
        result=real(service,c); calls.append(result); return result
    with patch.object(Candidates,'add',add):
        result=p.propose(d,extraction_id=e,store=True)
    assert result['status']=='operational_failure'
    assert result['created']==1 and len(result['stored'])==1
    assert len(Candidates(catalog.root).list()['candidates'])==1
    with patch.object(p.navigation,'resolve_exact',side_effect=ValueError('bad batch')), patch.object(Candidates,'add') as insert:
        assert p.propose(d,extraction_id=e,store=True)['status']=='operational_failure'
        insert.assert_not_called()


@pytest.mark.parametrize('limits,reason',[({'proposals':1},'proposals'),({'lines':1},'lines'),({'chars':5},'source_chars_or_units')])
def test_explicit_partial_limits(tmp_path,limits,reason):
    _,_,p,d,e=setup_source(tmp_path)
    r=p.propose(d,extraction_id=e,limits=limits)
    assert r['status']=='partial' and r['limit_stopped'] and r['limit_reason']==reason
    assert r['stopping_position'] is not None
    if reason=='proposals':
        assert r['proposed']==1 and r['continuation']['line']==3
        following=p.propose(d,extraction_id=e,line_start=3,line_end=3)
        assert following['proposed']==1
    if reason=='source_chars_or_units': assert r['proposed']==0


def test_output_limit_and_observation_bounds(tmp_path):
    text='\n\n'.join(f'\u03b1{i} = '+ ' + '.join(['\u03b2'*30]*5) for i in range(12))+'\n'
    _,_,p,d,e=setup_source(tmp_path,text)
    r=p.propose(d,extraction_id=e,limits={'output_bytes':32768})
    assert r['status']=='partial' and r['limit_reason']=='output_bytes'
    assert len(canonical(r).encode('ascii'))<=32768
    _,_,p,d,e=setup_source(tmp_path,'unsupported\n'*100)
    r=p.propose(d,extraction_id=e)
    assert len(r['observations'])==32 and r['observations_omitted']==68
    assert r['status']=='completed' and r['proposed']==0
    assert len(canonical(r).encode('ascii'))<=LIMITS['output_bytes']


def test_ranges_unicode_and_fence_prefix(tmp_path):
    text='```\n\n\u03b1 = \u03b2 / 2\n\n```\n\n# Formulas\n\nV = I * R\n'
    _,_,p,d,e=setup_source(tmp_path,text,'.md')
    assert p.propose(d,extraction_id=e,line_start=3,line_end=3)['proposed']==0
    # Neutral headings cannot erase preceding qualifications or code context.
    assert p.propose(d,extraction_id=e)['proposed']==0
    _,nav,p,d,e=setup_source(tmp_path,'# Formulas\n\n\u03b1 = \u03b2 / 2\n\nV = I * R\n')
    r=p.propose(d,extraction_id=e,line_start=3,line_end=3)
    assert r['status']=='completed' and r['proposed']==1
    ev=r['proposals'][0]['candidate']['evidence'][0]
    assert ev['locator']['line_start']==3 and ev['locator']['start']==12
    assert nav.resolve_exact(ev['locator'],ev['quote'])['quote']=='\u03b1 = \u03b2 / 2\n'
    assert p.propose(d,extraction_id=e,line_start=99,line_end=99)['status']=='operational_failure'
    with pytest.raises(ValueError): p.propose(d,extraction_id=e,line_start=2)
    with pytest.raises(ValueError): p.propose(d,extraction_id=e,page_start=1,page_end=33)


def test_public_source_boundaries(tmp_path):
    _,nav,p,d,e=setup_source(tmp_path,'\u03b1 = \u03b2\n')
    result=nav.source_units(d,e,max_chars=2)
    assert result['partial'] and result['units'][0]['text']=='\u03b1 '
    with pytest.raises(ValueError): nav.source_units(d,None)
    with pytest.raises(ValueError): nav.source_units(d,e,max_chars=65537)
    assert p.propose(d,extraction_id=e,page_start=1,page_end=1)['status']=='operational_failure'


def test_pdf_empty_pages_and_exact_evidence(tmp_path):
    pytest.importorskip('pypdf')
    from tests.test_document_navigation import PDFNavigationTests
    catalog=Catalog(tmp_path/'library'); helper=PDFNavigationTests(); helper.work=tmp_path; helper.catalog=catalog
    d=helper.pdf(); nav=Navigation(catalog.root)
    # Generated PDF supplies managed bytes; controlled extractor isolates PDF text grammar.
    units=[dict(unit=1,text='\u03b1 = \u03b2 / 2\n',status='text',printed_label=None),
           dict(unit=2,text='',status='no-text',printed_label=None),
           dict(unit=3,text='Voltage must not exceed 5 V.\n',status='text',printed_label=None)]
    with patch('src.knowledge.navigation._run_pdf',return_value=units):
        e=nav.extract(d)['extraction']['id']
    assert [u['unit'] for u in nav.source_units(d,e)['units']]==[1,2,3]
    p=Proposals(catalog.root); r=p.propose(d,extraction_id=e)
    assert r['status']=='completed' and r['proposed']==2
    assert r['units_inspected']==3
    for item,page in zip(r['proposals'],[1,3],strict=True):
        ev=item['candidate']['evidence'][0]; assert ev['locator']['page']==page
        assert nav.resolve_exact(ev['locator'],ev['quote'])['status']=='exact-match'
    assert p.propose(d,extraction_id=e,page_start=2,page_end=2)['proposed']==0
    assert p.propose(d,extraction_id=e,limits={'units':1})['status']=='partial'
    assert p.propose(d,extraction_id=e,page_start=1,page_end=1,limits={'units':1})['status']=='completed'


def test_evaluator_reports_semantic_false_positive_and_mismatch(tmp_path):
    _,_,p,d,e=setup_source(tmp_path,'V = I * R\n')
    report=p.propose(d,extraction_id=e)
    # Exact K3 evidence and schema do not establish a correct interpretation.
    abstain=dict(id='negative-control',split='held-out',expected=[])
    r=compare([abstain],[report]); assert r['spurious_proposals']==1 and r['recall']['value'] is None
    label=CASES[0]; bad=deepcopy(report); bad['proposals'][0]['candidate']['payload']['expression']='wrong'
    r=compare([label],[bad])
    assert r['field_evidence_mismatches']==r['missed_supported_proposals']==r['spurious_proposals']==1
    r=compare([abstain],[dict(report,proposals=[])])
    assert r['precision']['value'] is None and r['recall']['value'] is None


def test_cli_outside_checkout_with_guards(tmp_path):
    catalog,_,_,d,e=setup_source(tmp_path)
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
    def cli(*args,expected=0):
        r=subprocess.run([sys.executable,'-c',code,*map(str,args),'--library-dir',str(catalog.root),'--json'],cwd=tmp_path,
            env=dict(os.environ,PYTHONPATH=str(ROOT)),capture_output=True,text=True,timeout=20)
        assert r.returncode==expected,r.stderr
        output=r.stdout or r.stderr
        return json.loads(output) if output.lstrip().startswith('{') else {'argument_error': output}
    preview=cli('propose',d,'--extraction-id',e)
    assert preview['proposed']==2 and preview['created']==0
    assert cli('list')['candidates']==[]
    first=cli('propose',d,'--extraction-id',e,'--store'); assert first['created']==2
    assert cli('propose',d,'--extraction-id',e,'--store')['reused']==2
    assert cli('validate',first['stored'][0]['id'])['production_eligibility'] is False
    assert '--extraction-id' in cli('propose',d,expected=2)['argument_error']
    error=cli('propose',d,'--extraction-id','0'*64,expected=2)
    assert error['status']=='operational_failure'


def test_long_lines_default_proposal_limit_and_unknown_following_context(tmp_path):
    _,_,p,d,e=setup_source(tmp_path, 'x = ' + 'y'*1000 + '\n')
    r=p.propose(d,extraction_id=e)
    assert r['status']=='completed' and r['proposed']==0 and r['observations']
    _,_,p,d,e=setup_source(tmp_path, '\n\n'.join('x = y + '+str(i) for i in range(20)))
    r=p.propose(d,extraction_id=e)
    assert r['status']=='partial' and r['proposed']==16 and r['continuation']
    for suffix in ('Only when hot.', 'For example.', 'when cold.', 'See Table 2.'):
        _,_,p,d,e=setup_source(tmp_path, 'Voltage must not exceed 5 V.\n\n'+suffix+'\n')
        assert p.propose(d,extraction_id=e)['proposed']==0


def test_unicode_superscript_and_output_budget_validation(tmp_path):
    for text in ('xÃ‚Â² = y\n', 'x = yÃ‚Â²\n', 'Voltage must not exceed 5 VÃ‚Â²\n'):
        _,_,p,d,e=setup_source(tmp_path,text)
        assert p.propose(d,extraction_id=e)['proposed']==0
    with pytest.raises(ValueError,match='Output budget'):
        p.propose(d,extraction_id=e,limits={'output_bytes':100})


def test_commit_then_acknowledgement_failure_is_explicit(tmp_path):
    catalog,_,p,d,e=setup_source(tmp_path)
    real=Candidates.add
    def lost_ack(service,content):
        real(service,content)
        raise OSError('acknowledgement lost after commit')
    with patch.object(Candidates,'add',lost_ack):
        r=p.propose(d,extraction_id=e,store=True)
    assert r['status']=='operational_failure' and r['stored']==[]
    uncertain=r['unconfirmed_storage']
    assert 'unknown' in uncertain['outcome']
    assert Candidates(catalog.root).show(uncertain['id'])['content']==r['proposals'][0]['candidate']


def test_nul_source_fails_instead_of_silently_truncating(tmp_path):
    pytest.importorskip('pypdf')
    from tests.test_document_navigation import PDFNavigationTests
    catalog=Catalog(tmp_path/'library'); helper=PDFNavigationTests(); helper.work=tmp_path; helper.catalog=catalog
    d=helper.pdf(); nav=Navigation(catalog.root)
    with patch('src.knowledge.navigation._run_pdf',return_value=[dict(unit=1,text='x = y\x00hidden',status='text',printed_label=None)]):
        e=nav.extract(d)['extraction']['id']
    r=Proposals(catalog.root).propose(d,extraction_id=e)
    assert r['status']=='operational_failure' and 'NUL' in r['error']
    assert r['proposed']==0


@pytest.mark.parametrize('qualification',['typically','may','when','if','only'])
def test_trailing_qualification_is_not_a_unit(tmp_path,qualification):
    _,_,p,d,e=setup_source(tmp_path,'Voltage must not exceed 5 '+qualification+'.\n')
    r=p.propose(d,extraction_id=e)
    assert r['status']=='completed' and r['proposed']==0 and r['observations']
