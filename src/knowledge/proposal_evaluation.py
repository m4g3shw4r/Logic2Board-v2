"""Repeatable independent synthetic labels; never generates expected answers."""
import argparse
import json
from pathlib import Path
import tempfile

from .catalog import Catalog
from .navigation import Navigation
from .proposals import Proposals


def compare(cases, reports):
    counts = dict(correct_proposals=0, missed_supported_proposals=0, spurious_proposals=0,
                  field_evidence_mismatches=0, abstentions=0, operational_failures=0,
                  expected_proposals=0, actual_proposals=0)
    details=[]
    for case, report in zip(cases, reports, strict=True):
        expected=case["expected"]; actual=report["proposals"]
        counts["expected_proposals"] += len(expected); counts["actual_proposals"] += len(actual)
        counts["abstentions"] += not actual
        if report["status"] != "completed": counts["operational_failures"] += 1
        remaining=list(expected); correct=0; mismatches=0
        for item in actual:
            c=item["candidate"]; e=c["evidence"][0]; loc=e["locator"]
            equivalent = next((label for label in remaining if c["kind"] == label["kind"] and c["payload"] == label["payload"]
                and e["quote"] == label["quote"] and loc["start"] == label["start"] and loc["end"] == label["end"]
                and loc.get("line_start") == label["line"] and loc.get("line_end") == label["line"]
                and item["matched_span"]["start"] == label["start"]
                and item["matched_span"]["end"] == label["start"] + len(label["matched"])), None)
            if equivalent is not None:
                remaining.remove(equivalent); correct+=1
            elif any(loc["start"] == label["start"] for label in remaining):
                mismatches+=1
        missed=len(expected)-correct; spurious=len(actual)-correct
        counts["correct_proposals"]+=correct; counts["missed_supported_proposals"]+=missed
        counts["spurious_proposals"]+=spurious; counts["field_evidence_mismatches"]+=mismatches
        details.append(dict(id=case["id"], split=case["split"], correct=correct, missed=missed, spurious=spurious,
                            mismatches=mismatches, abstained=not actual, status=report["status"]))
    tp=counts["correct_proposals"]; actual=counts["actual_proposals"]; expected=counts["expected_proposals"]
    return dict(**counts, precision=dict(numerator=tp, denominator=actual, value=tp/actual if actual else None),
                recall=dict(numerator=tp, denominator=expected, value=tp/expected if expected else None),
                undefined="null when denominator is zero; mismatches count as both spurious and missed",
                cases=details, limitation="Synthetic grammar coverage only, not arbitrary textbook accuracy")


def evaluate(corpus, split=None):
    cases=json.loads(Path(corpus).read_text("utf-8"))["cases"]
    if split: cases=[c for c in cases if c["split"] == split]
    reports=[]
    with tempfile.TemporaryDirectory(prefix="l2b-k4-evaluation-") as work:
        root=Path(work); library=root/"library"; catalog=Catalog(library); nav=Navigation(library)
        for case in cases:
            path=root/(case["id"]+".txt"); path.write_text(case["source"],encoding="utf-8")
            doc=catalog.add(path)["document"]["id"]; eid=nav.extract(doc)["extraction"]["id"]
            reports.append(Proposals(library).propose(doc, extraction_id=eid))
    return compare(cases,reports)


def main():
    parser=argparse.ArgumentParser(description="Independent synthetic K4 evaluation; no engineering authority")
    parser.add_argument("--corpus",required=True); parser.add_argument("--split",choices=("tuning","held-out"))
    args=parser.parse_args(); result=evaluate(args.corpus,args.split)
    print(json.dumps(result,indent=2))
    if any(result[k] for k in ("missed_supported_proposals","spurious_proposals","operational_failures")):
        raise SystemExit(1)

if __name__ == "__main__": main()
