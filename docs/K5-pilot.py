"""Local real-document replay. No producer tuning, annotation generation, or storage."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import time

from src.knowledge.catalog import Catalog
from src.knowledge.navigation import Navigation
from src.knowledge.proposals import Proposals
from src.knowledge.proposal_evaluation import compare

MAX_MANIFEST = 262144
MAX_OUTPUT = 2 * 1024**2


def classify(page):
    return "inaccessible" if page > 32 else "eligible"


def preflight(manifest, source_root):
    originals = 0
    for d in manifest["documents"]:
        path = (Path(source_root) / d["source"]).resolve()
        if not path.is_file():
            raise ValueError("Missing source: " + d["source"])
        if path.stat().st_size != d["byte_size"] or hashlib.sha256(path.read_bytes()).hexdigest() != d["sha256"]:
            raise ValueError("Source size/hash mismatch: " + d["source"])
        if path.stat().st_size > 32 * 1024**2:
            raise ValueError("K2 original input exceeds 32 MiB")
        version = d["extraction"]["context"]["extractor_version"]
        try:
            actual = importlib.metadata.version("pypdf")
        except importlib.metadata.PackageNotFoundError:
            raise ValueError("Required extractor unavailable: pypdf " + version) from None
        if actual != version:
            raise ValueError("Extractor version mismatch: need pypdf " + version + "; found " + actual)
        originals += path.stat().st_size
    if originals + manifest["estimated_total_bytes"] > manifest["budget_bytes"]:
        raise ValueError("Pilot estimate exceeds budget; stopped before copying")


def bounded_json(value, maximum=MAX_OUTPUT):
    raw = json.dumps(value, indent=2, ensure_ascii=True)
    if len(raw.encode("ascii")) > maximum:
        raise ValueError("Pilot output budget exceeded")
    return raw


def footprint(directory):
    return sum(p.stat().st_size for p in Path(directory).rglob("*") if p.is_file())


def run(manifest, source_root, library, pilot_root):
    preflight(manifest, source_root)
    if footprint(pilot_root) + manifest["estimated_total_bytes"] > manifest["budget_bytes"]:
        raise ValueError("Insufficient remaining pilot budget")
    nav = Navigation(library)
    cat = Catalog(library)
    producer = Proposals(library)
    results = []
    started = time.perf_counter()
    for d in manifest["documents"]:
        doc = cat.add(Path(source_root) / d["source"])["document"]["id"]
        ext = nav.extract(doc)["extraction"]
        if doc != d["document_id"] or ext["id"] != d["extraction"]["id"]:
            raise ValueError("Extraction identity mismatch; annotations must not be regenerated")
        for page in d["pages"]:
            text = nav.read(doc, extraction_id=ext["id"], page=page, max_chars=16000)
            if text["truncation"]["truncated"]:
                raise ValueError("Selected-page navigation truncated")
            labels = [a for a in manifest["annotations"] if a["locator"]["document_id"] == doc and a["locator"]["page"] == page]
            for a in labels:
                nav.resolve_exact(a["locator"], a["quote"])
            row = dict(document_id=doc, extraction_id=ext["id"], page=page, annotations=[a["id"] for a in labels], text_available=bool(text["text"].strip()), access=classify(page))
            if row["access"] == "inaccessible":
                row["boundary"] = "K4 requested physical pages must be 1..32; no producer execution for this range"
            else:
                row["report"] = producer.propose(doc, extraction_id=ext["id"], page_start=page, page_end=page, store=False)
            results.append(row)
        if footprint(pilot_root) + MAX_OUTPUT > manifest["budget_bytes"]:
            raise ValueError("Pilot footprint ceiling reached; stop")
    # Existing strict comparator is safe for this corpus only because frozen labels
    # contain no supported opportunities. Do not silently use it for positive PDF labels.
    if any(a["grammar_supported"] for a in manifest["annotations"]):
        raise ValueError("Positive labels require PDF-aware semantic adjudication adapter")
    reports = [r["report"] for r in results if "report" in r]
    accounting = compare([dict(id=str(i), split="real-local", expected=[]) for i in range(len(reports))], reports)
    accounting["incomplete_scans"] = sum(r["status"] == "partial" for r in reports)
    accounting["operational_failures"] = sum(r["status"] == "operational_failure" for r in reports)
    accounting["abstentions"] = sum(r["status"] == "completed" and not r["proposals"] for r in reports)
    accounting["inaccessible_pages"] = sum(r["access"] == "inaccessible" for r in results)
    accounting["zero_proposal_incomplete_scans"] = sum(r["status"] == "partial" and not r["proposals"] for r in reports)
    for case, report in zip(accounting["cases"], reports, strict=True):
        case["abstained"] = report["status"] == "completed" and not report["proposals"]
    accounting["limitation"] = "No supported annotated opportunities; grammar recall undefined. Proposals require manual review for unannotated statements before claiming semantic false positives."
    return dict(pages=results, accounting=accounting, elapsed_seconds=time.perf_counter()-started, footprint_before_output=footprint(pilot_root), labels="provisional; frozen before execution", production_writes=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--annotation-sha256", required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--library", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.manifest.stat().st_size > MAX_MANIFEST:
            raise ValueError("Manifest byte ceiling exceeded")
        raw = args.manifest.read_bytes()
        if hashlib.sha256(raw).hexdigest() != args.annotation_sha256:
            raise ValueError("Frozen annotation hash mismatch")
        result = run(json.loads(raw), args.source_root, args.library, args.manifest.parent)
        print(bounded_json(result))
    except (ValueError, OSError) as exc:
        print(json.dumps({"status":"operational_failure", "error":str(exc)[:1000]}))
        raise SystemExit(2)

if __name__ == "__main__":
    main()
