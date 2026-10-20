"""K6 synthetic stored PDF windows; no private corpus or online access."""
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

import pytest
from src.knowledge.catalog import Catalog
from src.knowledge.navigation import Navigation
from src.knowledge.proposals import Proposals

ROOT = Path(__file__).resolve().parents[1]


def setup_pdf(tmp_path, texts=None, count=100):
    from pypdf import PdfWriter
    source = tmp_path / 'generated.pdf'
    writer = PdfWriter()
    for _ in range(count):
        writer.add_blank_page(width=100, height=100)
    writer.write(source)
    cat = Catalog(tmp_path/'library')
    doc = cat.add(source)['document']['id']
    nav = Navigation(cat.root)
    texts = texts or {}
    units = [dict(unit=p, text=texts.get(p, f'page {p}\n'),
                  status='text' if texts.get(p, f'page {p}\n').strip() else 'no-text', printed_label=None)
             for p in range(1,count+1)]
    with patch('src.knowledge.navigation._run_pdf', return_value=units):
        ext = nav.extract(doc)['extraction']['id']
    return cat, nav, doc, ext, units


def window(nav, doc, ext, start=89, end=None, **kw):
    return nav.source_window(doc, extraction_id=ext, page_start=start,
                             page_end=start if end is None else end, **kw)


@pytest.mark.parametrize('start,end', [(38,38),(38,39),(89,89),(80,95)])
def test_late_windows_and_count_ceilings(tmp_path,start,end):
    _,nav,d,e,_ = setup_pdf(tmp_path)
    r=window(nav,d,e,start,end,context_before=2,context_after=2)
    assert r['target_access']['complete'] and r['context_access']['complete']
    assert r['target_access']['returned_pages']==list(range(start,end+1))
    assert r['resources']['units_accessed']==end-start+5
    assert not r['resources']['truncated']
    assert [u['page'] for u in r['units']]==list(range(start-2,end+3))
    assert r['context_contract']['parser_state']=='unknown'
    assert r['context_contract']['engineering_applicability']=='unknown'


@pytest.mark.parametrize('page,missing,reason',[(1,[-1,0],'document-start'),(100,[101,102],'document-end')])
def test_real_boundaries(tmp_path,page,missing,reason):
    _,nav,d,e,_=setup_pdf(tmp_path)
    r=window(nav,d,e,page,context_before=2,context_after=2)
    assert r['unavailable_context']==[dict(page=p,reason=reason) for p in missing]
    assert r['context_access']['complete']
    assert not r['context_access']['all_requested_neighbors_available']
    assert not r['resources']['truncated']


def test_empty_pages_keep_status_and_exact_empty_spans(tmp_path):
    _,nav,d,e,_=setup_pdf(tmp_path,{88:'',89:'',90:'x\n'})
    r=window(nav,d,e)
    assert r['target_access']['complete'] and r['context_access']['complete']
    assert [(u['page'],u['role'],u['page_status']) for u in r['units']]==[
        (88,'context','no-text'),(89,'target','no-text'),(90,'context','text')]
    for unit in r['units'][:2]:
        assert unit['locator']['start']==unit['locator']['end']==0
        loc=unit['locator']; assert nav.read(d,extraction_id=e,page=loc['page'],start=0,end=0)['text']==''
    r=window(nav,d,e,context_before=0,context_after=0)
    assert r['resources']['units_accessed']==1 and r['context_access']['complete']


@pytest.mark.parametrize('options',[
    dict(start=0),dict(start=5,end=4),dict(start=101),dict(start=1,end=17),
    dict(start=80,end=96),dict(context_before=3),dict(context_after=-1),
    dict(context_before=True),dict(start=89.0),dict(max_chars=0),dict(max_chars=65537),dict(max_chars=True)])
def test_invalid_ranges_and_budgets(tmp_path,options):
    _,nav,d,e,_=setup_pdf(tmp_path)
    with pytest.raises(ValueError): window(nav,d,e,**options)


def test_explicit_ownership_and_pdf_only(tmp_path):
    cat,nav,d,e,_=setup_pdf(tmp_path)
    source=tmp_path/'other.txt'; source.write_text('unchanged\n',encoding='utf-8')
    other=cat.add(source)['document']['id']; other_ext=nav.extract(other)['extraction']['id']
    with pytest.raises(ValueError,match='not found'): window(nav,other,e)
    with pytest.raises(ValueError,match='PDF'): window(nav,other,other_ext,start=1)
    with pytest.raises(ValueError,match='Explicit'): window(nav,d,None)
    with pytest.raises(ValueError,match='not found'): window(nav,d,'a'*64)
    with closing(cat._connect()) as conn,conn:
        conn.execute("UPDATE navigation_v1_extractions SET status='failed' WHERE id=?",(e,))
    with pytest.raises(ValueError,match='Successful'): window(nav,d,e)


def test_target_budget_before_context_and_unicode_continuations(tmp_path):
    _,nav,d,e,_=setup_pdf(tmp_path,{88:'p'*100,89:'\u03b1\U0001f600\ne\u0301 tail\n',90:'after\n'})
    r=window(nav,d,e,max_chars=5)
    by_page={u['page']:u for u in r['units']}
    target=by_page[89]
    assert target['text']=='\u03b1\U0001f600\ne\u0301' and target['locator']['end']==5
    assert r['resources']['characters_accessed']==5
    assert not r['target_access']['complete'] and not r['context_access']['complete']
    assert target['structure']['trailing_line_partial']
    assert by_page[88]['text']==by_page[90]['text']==''
    assert nav.resolve_exact(target['locator'],target['text'])['status']=='exact-match'
    loc=target['continuation']['locator']
    assert loc['start']==5
    tail=nav.read(d,**{k:v for k,v in loc.items() if k!='document_id'})
    assert tail['text']==' tail\n'
    r=window(nav,d,e,max_chars=12)
    assert r['target_access']['complete'] and not r['context_access']['complete']
    assert r['resources']['truncated']
    assert [(u['page'],u['returned_chars']) for u in r['units']]==[(88,1),(89,11),(90,0)]


def test_budget_multiple_targets_and_empty_after_exhaustion(tmp_path):
    _,nav,d,e,_=setup_pdf(tmp_path,{88:'context',89:'abc',90:'defgh',91:''})
    r=window(nav,d,e,89,90,max_chars=5)
    assert r['target_access']['incomplete_pages']==[90]
    assert [(u['page'],u['text'],u['access_complete']) for u in r['units']]==[
        (88,'',False),(89,'abc',True),(90,'de',False),(91,'',True)]
    assert r['context_access']['incomplete_pages']==[88]


def test_context_priority_distance_and_before_tie(tmp_path):
    _,nav,d,e,_=setup_pdf(tmp_path,{87:'far',88:'before',89:'x',90:'after',91:'far'})
    r=window(nav,d,e,max_chars=9,context_before=2,context_after=2)
    assert [(u['page'],u['text']) for u in r['units']]==[(87,''),(88,'before'),(89,'x'),(90,'af'),(91,'')]


def test_full_budget_is_not_truncation_when_selected_text_fits(tmp_path):
    _,nav,d,e,_=setup_pdf(tmp_path,{89:'x'*65536})
    r=window(nav,d,e,context_before=0,context_after=0)
    assert r['target_access']['complete'] and not r['resources']['truncated']
    assert r['resources']['characters_accessed']==65536


def test_identity_metadata_active_extraction_and_policy(tmp_path):
    cat,nav,d,e,units=setup_pdf(tmp_path)
    a=window(nav,d,e); cat.edit(d,title='Changed')
    with patch('src.knowledge.navigation._run_pdf',return_value=units):
        second=nav.extract(d,limits={'pages':101})['extraction']['id']
    assert second!=e
    assert window(nav,d,e)==a
    assert window(nav,d,second)['window_id']!=a['window_id']
    assert window(nav,d,e,context_before=0)['window_id']!=a['window_id']
    assert window(nav,d,e,max_chars=65535)['window_id']!=a['window_id']
    assert window(nav,d,e,start=90)['window_id']!=a['window_id']


@pytest.mark.parametrize('missing',[False,True])
def test_original_integrity_before_and_after(tmp_path,missing):
    cat,nav,d,e,_=setup_pdf(tmp_path)
    original=Path(cat.show(d)['stored_location'])
    real=nav.verify_original; calls=[]
    def check(*args):
        calls.append(1)
        if len(calls)==2:
            if missing: original.unlink()
            else: original.write_bytes(b'tampered')
        return real(*args)
    with patch.object(nav,'verify_original',side_effect=check):
        with pytest.raises((ValueError,OSError)): window(nav,d,e)
    assert len(calls)==2
    with pytest.raises((ValueError,OSError)): window(nav,d,e)


def test_bounded_indexed_retrieval_no_prefix_or_all_units(tmp_path):
    cat,nav,d,e,_=setup_pdf(tmp_path,{p:'z'*20000 for p in range(1,88)})
    statements=[]; real=nav.catalog._connect
    def connect():
        conn=real(); conn.set_trace_callback(statements.append); return conn
    with patch.object(nav.catalog,'_connect',side_effect=connect),patch.object(nav,'_units',side_effect=AssertionError('all units forbidden')):
        r=window(nav,d,e,max_chars=5)
        nav.resolve_exact(r['units'][1]['locator'],r['units'][1]['text'])
    queries=[s for s in statements if 'FROM navigation_v1_units' in s]
    assert len(queries)==5 # range metadata, three bounded slices, exact read
    assert 'unit BETWEEN 88 AND 90' in queries[0]
    assert all('unit=' in q or 'unit BETWEEN' in q for q in queries)
    assert all('substr(text,1,' in q for q in queries[1:4])
    with closing(real()) as conn:
        plan=conn.execute('EXPLAIN QUERY PLAN SELECT unit,length(text) FROM navigation_v1_units WHERE extraction_id=? AND unit BETWEEN ? AND ?',(e,88,90)).fetchall()
    assert any('SEARCH' in row[3] and 'INDEX' in row[3] for row in plan)
    assert r['resources']['characters_accessed']==5


def test_corrupt_missing_or_nul_unit(tmp_path):
    cat,nav,d,e,_=setup_pdf(tmp_path)
    with closing(cat._connect()) as conn,conn:
        conn.execute('UPDATE navigation_v1_units SET text=? WHERE extraction_id=? AND unit=89',('x\x00hidden',e))
    with pytest.raises(ValueError,match='NUL'): window(nav,d,e)
    with closing(cat._connect()) as conn,conn:
        conn.execute('DELETE FROM navigation_v1_units WHERE extraction_id=? AND unit=89',(e,))
    with pytest.raises(ValueError,match='missing'): window(nav,d,e)


def test_legacy_prefix_and_k4_still_unchanged(tmp_path):
    cat,nav,d,e,_=setup_pdf(tmp_path)
    assert nav.source_units(d,e)['partial']
    assert len(nav.source_units(d,e)['units'])==32
    with pytest.raises(ValueError): Proposals(cat.root).propose(d,extraction_id=e,page_start=89,page_end=89)
    with closing(cat._connect()) as conn:
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'candidate%'").fetchall()


def test_public_cli_and_service_offline_outside_checkout(tmp_path):
    cat,nav,d,e,_=setup_pdf(tmp_path)
    code=r"""import importlib.abc,socket,sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        if fullname.split('.')[0] in {'torch','transformers','sentence_transformers','sqlite_vec','pypdf','fitz','pymupdf','pydantic','httpx','requests','numpy','PySpice','pcbnew'} or fullname.startswith(('src.emit','src.propose','src.kicad','src.knowledge.proposals','src.knowledge.extractors','src.knowledge.library')):
            raise AssertionError('Forbidden import '+fullname)
sys.meta_path.insert(0,Block())
def blocked(*a,**k): raise AssertionError('Network forbidden')
socket.socket=blocked
socket.create_connection=blocked
socket.getaddrinfo=blocked
from src.knowledge.navigation import Navigation
from src.knowledge.catalog import Catalog
Navigation.extract=blocked
Catalog.add=blocked
from src.cli.main import main
sys.argv=['l2b','kb','docs']+sys.argv[1:]
main()
"""
    # No source data is copied; only the subprocess working directory is outside the checkout.
    unrelated=tempfile.TemporaryDirectory(prefix='l2b-k6-cli-')
    with unrelated:
        _check_cli(Path(unrelated.name),cat,nav,d,e,code)


def _check_cli(unrelated,cat,nav,d,e,code):
    assert not unrelated.resolve().is_relative_to(ROOT)
    args=['window',d,'--extraction-id',e,'--page-start','89','--page-end','89','--library-dir',str(cat.root),'--json']
    proc=subprocess.run([sys.executable,'-c',code,*args],cwd=unrelated,
        env=dict(os.environ,PYTHONPATH=str(ROOT)),capture_output=True,text=True,timeout=20)
    assert proc.returncode==0,proc.stderr
    r=json.loads(proc.stdout)
    assert r==window(nav,d,e)
    missing=args.copy(); del missing[2:4]
    proc=subprocess.run([sys.executable,'-c',code,*missing],cwd=unrelated,
        env=dict(os.environ,PYTHONPATH=str(ROOT)),capture_output=True,text=True,timeout=20)
    assert proc.returncode==2 and '--extraction-id' in proc.stderr
    # Also exercise the public module route (the console script delegates here).
    proc=subprocess.run([sys.executable,'-m','src.cli','kb','docs',*args],cwd=unrelated,
        env=dict(os.environ,PYTHONPATH=str(ROOT)),capture_output=True,text=True,timeout=20)
    assert proc.returncode==0,proc.stderr
    assert json.loads(proc.stdout)['window_id']==r['window_id']


@pytest.fixture
def replay_module():
    import importlib.util
    spec=importlib.util.spec_from_file_location('k6_test_replay',ROOT/'docs/K6-replay.py')
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def test_replay_rejects_changed_manifest_without_fetching(tmp_path,replay_module):
    manifest=tmp_path/'manifest.json'; manifest.write_bytes(b'{}')
    with pytest.raises(ValueError,match='manifest hash mismatch'):
        replay_module.run(manifest,tmp_path/'missing-library',tmp_path/'missing-baseline')


def test_replay_bounded_inputs(tmp_path,replay_module):
    path=tmp_path/'bounded'; path.write_bytes(b'12345')
    with pytest.raises(ValueError,match='bounded size'): replay_module.bounded_read(path,4)
    assert replay_module.bounded_read(path,5)==b'12345'


def test_replay_missing_library_never_recreates_it(tmp_path,replay_module):
    import hashlib
    raw=b'{"documents":[]}'
    manifest=tmp_path/'manifest.json'; manifest.write_bytes(raw)
    baseline=tmp_path/'baseline.json'; baseline.write_bytes(b'{}')
    missing=tmp_path/'missing-library'
    with patch.object(replay_module,'FROZEN_SHA256',hashlib.sha256(raw).hexdigest()):
        with pytest.raises(ValueError,match='library missing'):
            replay_module.run(manifest,missing,baseline)
    assert not missing.exists()
