"""Executable synthetic K1 -> K2 -> K4 -> K3 example. No engineering guidance."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="l2b-k4-example-") as work:
        root=Path(work); library=root/"library"
        source=root/"synthetic.txt"
        source.write_text("# Formulas\n\nV = I * R\n\nVoltage must not exceed 5 V.\n",encoding="utf-8")
        def cli(*args):
            result=subprocess.run([sys.executable,"-m","src.cli","kb",*map(str,args),"--library-dir",str(library),"--json"],
                cwd=root,env=dict(os.environ,PYTHONPATH=str(ROOT)),capture_output=True,text=True,check=True,timeout=20)
            return json.loads(result.stdout)
        document=cli("docs","add",source)["document"]["id"]
        extraction=cli("docs","extract",document)["extraction"]["id"]
        preview=cli("candidates","propose",document,"--extraction-id",extraction)
        assert preview["status"]=="completed" and preview["proposed"]==2
        assert cli("candidates","list")["candidates"]==[]
        stored=cli("candidates","propose",document,"--extraction-id",extraction,"--store")
        repeated=cli("candidates","propose",document,"--extraction-id",extraction,"--store")
        assert (stored["created"],repeated["reused"])==(2,2)
        validations=[cli("candidates","validate",item["id"]) for item in stored["stored"]]
        assert all(v["evidence"][0]["status"]=="exact-match" and not v["production_eligibility"] for v in validations)
        print(json.dumps(dict(document_id=document,extraction_id=extraction,preview_proposed=preview["proposed"],
            preview_candidate_writes=0,created=stored["created"],reused=repeated["reused"],stored=stored["stored"],
            first_evidence=preview["proposals"][0]["candidate"]["evidence"][0],
            evidence_status=[v["evidence"][0]["status"] for v in validations],production_eligibility=False),indent=2))

if __name__ == "__main__": main()
