"""Synthetic-only pilot guard tests; no copyrighted fixtures."""
import importlib.util
from pathlib import Path
import hashlib
import pytest
spec=importlib.util.spec_from_file_location("k5", Path(__file__).parents[1]/"docs"/"K5-pilot.py")
k5=importlib.util.module_from_spec(spec); spec.loader.exec_module(k5)

def test_range():
    assert k5.classify(32)=="eligible"
    assert k5.classify(33)=="inaccessible"

def test_missing(tmp_path):
    with pytest.raises(ValueError, match="Missing source"):
        k5.preflight({"documents":[{"source":"missing.pdf"}]}, tmp_path)

def test_mismatch(tmp_path):
    (tmp_path/"a.pdf").write_bytes(b"synthetic")
    with pytest.raises(ValueError, match="mismatch"):
        k5.preflight({"documents":[{"source":"a.pdf","byte_size":9,"sha256":"0"*64}]}, tmp_path)

def test_output():
    with pytest.raises(ValueError, match="output budget"):
        k5.bounded_json({"x":"a"*100}, 20)

def test_accounting():
    result=k5.compare([{"id":"synthetic","split":"pilot","expected":[]}],[{"proposals":[],"status":"completed"}])
    assert result["precision"]["denominator"]==0
    assert result["recall"]["value"] is None
    assert result["operational_failures"]==0


def test_extractor_version(tmp_path, monkeypatch):
    (tmp_path/"a.pdf").write_bytes(b"synthetic")
    d={"source":"a.pdf","byte_size":9,"sha256":hashlib.sha256(b"synthetic").hexdigest(),"extraction":{"context":{"extractor_version":"frozen"}}}
    monkeypatch.setattr(k5.importlib.metadata,"version",lambda name:"different")
    with pytest.raises(ValueError,match="Extractor version mismatch"):
        k5.preflight({"documents":[d]},tmp_path)
    def absent(name):
        raise k5.importlib.metadata.PackageNotFoundError(name)
    monkeypatch.setattr(k5.importlib.metadata,"version",absent)
    with pytest.raises(ValueError,match="extractor unavailable"):
        k5.preflight({"documents":[d]},tmp_path)


def test_partial_and_inaccessible_accounting(tmp_path, monkeypatch):
    class Cat:
        def __init__(self,*args): pass
        def add(self,*args): return {"document":{"id":"d"}}
    class Nav:
        def __init__(self,*args): pass
        def extract(self,*args): return {"extraction":{"id":"e"}}
        def read(self,*args,**kwargs): return {"text":"synthetic", "truncation":{"truncated":False}}
    class Producer:
        def __init__(self,*args): pass
        def propose(self,*args,**kwargs): return {"status":"partial" if kwargs["page_start"]==1 else "completed","proposals":[]}
    monkeypatch.setattr(k5,"preflight",lambda *args:None)
    monkeypatch.setattr(k5,"Catalog",Cat)
    monkeypatch.setattr(k5,"Navigation",Nav)
    monkeypatch.setattr(k5,"Proposals",Producer)
    m={"estimated_total_bytes":0,"budget_bytes":100000000,"documents":[{"source":"synthetic","document_id":"d","extraction":{"id":"e"},"pages":[1,2,33]}],"annotations":[]}
    a=k5.run(m,tmp_path,tmp_path,tmp_path)["accounting"]
    assert a["incomplete_scans"]==1
    assert a["operational_failures"]==0
    assert a["abstentions"]==1
    assert a["inaccessible_pages"]==1
    assert a["actual_proposals"]==0
