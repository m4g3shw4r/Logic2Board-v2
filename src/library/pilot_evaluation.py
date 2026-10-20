"""Offline, task-relative datasheet evaluation. This module grants no release authority.

The producer only sees the source manifest and public literal-search requests.
Frozen reference answers are read by the evaluator after that subprocess exits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import socket
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path, PureWindowsPath
from typing import Any
from unittest.mock import patch

from src.core.transactions import PathConfinementError, path_policy, validate_path_syntax

Record = dict[str, Any]
POLICY = dict(original_bytes=32 * 1024 * 1024, json_bytes=2 * 1024 * 1024,
              cases=24, queries_per_case=4, hits_per_query=2, selected_units=6,
              query_chars=160, returned_chars=16000, unit_chars=8000,
              producer_seconds=60, report_bytes=16 * 1024 * 1024,
              retained_derivative_bytes=32 * 1024 * 1024)


def digest(value: Any) -> str:
    """Return SHA-256 of canonical UTF-8 JSON for an already validated value."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def read_json(path: Path, maximum: int = POLICY["json_bytes"]) -> Record:
    """Read one bounded JSON object; reject duplicates, deep nesting and nonfinite values."""
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError("JSON byte policy exceeded: " + str(path))
    value = json.loads(raw, object_pairs_hook=_unique,
                       parse_constant=lambda text: (_ for _ in ()).throw(ValueError("Nonfinite JSON: " + text)))
    if not isinstance(value, dict):
        raise ValueError("JSON root must be an object")
    pending = [(value, 0)]
    nodes = 0
    while pending:
        item, depth = pending.pop()
        nodes += 1
        if depth > 24 or nodes > 200000:
            raise ValueError("JSON structure policy exceeded")
        if isinstance(item, (dict, list)):
            pending.extend((child, depth + 1) for child in (item.values() if isinstance(item, dict) else item))
    return value


def _inside(root: Path, relative: str) -> Path:
    """Accept relative corpus names, checking syntax and links before resolution.

    Return an absolute confined path, which need not exist. Invalid syntax or
    linked ancestors raise ValueError. These checks do not prevent concurrent
    filesystem replacement between validation and later use.
    """
    if not isinstance(relative, str) or not relative or PureWindowsPath(relative).anchor or ":" in relative:
        raise ValueError("Corpus path must be relative and contain no drive or stream")
    # The shared policy rejects traversal/NUL before I/O and checks ancestors
    # from the root with lstat before resolving or inspecting descendants.
    try:
        validate_path_syntax(relative)
        return path_policy(relative, roots=[root], must_exist=False)
    except PathConfinementError as exc:
        raise ValueError("Corpus path escapes root or violates path policy: " + str(exc)) from exc


def _hash_file(path: Path, maximum: int) -> str:
    size = 0
    result = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(65536):
            size += len(block)
            if size > maximum:
                raise ValueError("File byte policy exceeded: " + str(path))
            result.update(block)
    return result.hexdigest()


def _write_new(path: Path, value: Record) -> None:
    raw = (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
    if len(raw) > POLICY["report_bytes"]:
        raise ValueError("Report byte policy exceeded")
    with path.open("xb") as stream:
        stream.write(raw)


def load_source(corpus: Path) -> tuple[Record, Record, dict[int, str]]:
    """Validate explicitly provisioned bytes and extraction; never fetch or re-extract.

    Return the source manifest, public tasks and exact stored page text. Missing,
    corrupt or changed inputs raise ValueError or the underlying filesystem error.
    """
    source = read_json(_inside(corpus, "source-manifest.json"))
    tasks = read_json(_inside(corpus, "tasks.public.json"))
    acquired = source["acquisition"]
    original = _inside(corpus, acquired["original"])
    if original.stat().st_size != acquired["byte_size"] or _hash_file(original, POLICY["original_bytes"]) != acquired["sha256"]:
        raise ValueError("Pinned original hash/size mismatch")
    library = _inside(corpus, acquired["library"])
    database = _inside(library, "knowledge.db")
    if not database.is_file():
        raise ValueError("Explicitly provisioned extraction is missing")
    extraction = acquired["extraction"]["extraction"]
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5) as conn:
        row = conn.execute("SELECT source_sha256,context_json,status FROM navigation_v1_extractions WHERE id=? AND document_id=?",
                           (extraction["id"], acquired["document_id"])).fetchone()
        if row is None or row[0] != acquired["sha256"] or json.loads(row[1]) != extraction["context"] or row[2] != "success":
            raise ValueError("Pinned extraction context mismatch")
        pages = {}
        total = 0
        for page, text in conn.execute("SELECT unit,text FROM navigation_v1_units WHERE extraction_id=? ORDER BY unit", (extraction["id"],)):
            total += len(text)
            if total > 4_000_000 or len(pages) >= 2000:
                raise ValueError("Stored extraction policy exceeded")
            pages[page] = text
    if list(pages) != list(range(1, source["document"]["physical_pages"] + 1)):
        raise ValueError("Missing or unexpected physical pages")
    if digest([dict(page=p, text=t) for p, t in pages.items()]) != source["extraction_sha256"]:
        raise ValueError("Pinned extraction text mismatch")
    cases = tasks.get("cases")
    if not isinstance(cases, list) or not 1 <= len(cases) <= POLICY["cases"]:
        raise ValueError("Task count policy exceeded")
    identifiers = set()
    for task in cases:
        if set(task) != {"id", "question", "literal_queries", "context_before", "context_after"}:
            raise ValueError("Public tasks must not contain reference answers")
        if not isinstance(task["id"], str) or not re.fullmatch(r"[a-z_]{1,64}", task["id"]) or task["id"] in identifiers:
            raise ValueError("Invalid or duplicate task identifier")
        identifiers.add(task["id"])
        if not isinstance(task["question"], str) or not 1 <= len(task["question"]) <= 2000:
            raise ValueError("Invalid task question")
        queries = task["literal_queries"]
        if not isinstance(queries, list) or not 1 <= len(queries) <= POLICY["queries_per_case"]:
            raise ValueError("Query count policy exceeded")
        if any(not isinstance(q, str) or not 1 <= len(q) <= POLICY["query_chars"] for q in queries):
            raise ValueError("Query text policy exceeded")
        if any(type(task[k]) is not int or not 0 <= task[k] <= 1 for k in ("context_before", "context_after")):
            raise ValueError("Pilot context must be zero or one neighboring page")
    return source, tasks, pages


def produce(corpus: Path) -> Record:
    """Run existing K3/K6 retrieval and K4 proposals without reading reference files.

    Return raw evidence, proposals, timings and explicit unsupported stages.
    This adapter does not infer engineering fields or generate candidate assets.
    """
    from src.knowledge.navigation import Navigation
    from src.knowledge.proposals import Proposals

    source, tasks, _ = load_source(corpus)
    acquired = source["acquisition"]
    document = acquired["document_id"]
    extraction = acquired["extraction"]["extraction"]["id"]
    library = _inside(corpus, acquired["library"])
    navigation = Navigation(library)
    proposals = Proposals(library)
    rows = []
    started = time.monotonic()
    for task in tasks["cases"]:
        case_started = time.monotonic()
        row = dict(id=task["id"], evidence=[], searches=[], proposals=[], fields={}, graph=None,
                   numeric=None, disposition="unsupported", reason_code="no_task_answerer",
                   assets=[], operational_errors=[])
        targets = []
        try:
            for query in task["literal_queries"]:
                found = navigation.search(document, query, extraction_id=extraction, limit=POLICY["hits_per_query"])
                row["searches"].append(found)
                for hit in found["hits"]:
                    page = hit["locator"]["page"]
                    if page not in targets and len(targets) < POLICY["selected_units"]:
                        targets.append(page)
            seen = set()
            remaining = POLICY["returned_chars"]
            for page in targets:
                if not remaining or len(seen) == POLICY["selected_units"]:
                    break
                window = navigation.source_window(document, extraction_id=extraction, page_start=page, page_end=page,
                    context_before=task["context_before"], context_after=task["context_after"],
                    max_chars=min(remaining, POLICY["unit_chars"]))
                for unit in window["units"]:
                    physical = unit["locator"]["page"]
                    if physical in seen or len(seen) == POLICY["selected_units"]:
                        continue
                    seen.add(physical)
                    row["evidence"].append(dict(locator=unit["locator"], text=unit["text"], complete=unit["access_complete"]))
                    remaining -= len(unit["text"])
                # K4 receives the original document and physical range, never window text.
                row["proposals"].append(proposals.propose(document, extraction_id=extraction,
                                                          page_start=page, page_end=page, store=False))
        except (ValueError, OSError, sqlite3.Error, TimeoutError) as error:
            row["operational_errors"].append(type(error).__name__ + ": " + str(error))
        row["resources"] = dict(seconds=time.monotonic() - case_started, selected_units=len(row["evidence"]),
                                returned_chars=sum(len(item["text"]) for item in row["evidence"]), rendered_pixels=0,
                                search_snippet_chars=sum(len(hit["snippet"]) for found in row["searches"] for hit in found["hits"]),
                                k4_source_chars_accessed=sum(p.get("source_characters_accessed", 0) for p in row["proposals"]),
                                k4_proposed=sum(p["proposed"] for p in row["proposals"]))
        rows.append(row)
    return dict(schema="pilot1-producer-v1", source_sha256=acquired["sha256"], extraction_id=extraction,
                public_tasks_sha256=_hash_file(corpus / "tasks.public.json", POLICY["json_bytes"]),
                route="Existing literal Navigation.search, K6 source_window and K4 Proposals.propose; bench-supplied query phrases",
                seconds=time.monotonic() - started, policy=POLICY, cases=rows, production_eligibility=False)


def valid_citation(item: Any, pages: dict[int, str], document: str, extraction: str) -> bool:
    """Check an exact Unicode half-open physical-page quote, including source identity."""
    if not isinstance(item, dict) or not isinstance(item.get("locator"), dict) or not isinstance(item.get("text"), str):
        return False
    loc = item["locator"]
    if set(loc) != {"document_id", "extraction_id", "page", "start", "end"}:
        return False
    if loc["document_id"] != document or loc["extraction_id"] != extraction:
        return False
    if any(type(loc[k]) is not int for k in ("page", "start", "end")) or loc["page"] not in pages:
        return False
    text = pages[loc["page"]]
    return (0 <= loc["start"] < loc["end"] <= len(text) and len(item["text"]) <= POLICY["unit_chars"]
            and text[loc["start"]:loc["end"]] == item["text"])


def _covers(outer: Record, inner: Record) -> bool:
    return outer["page"] == inner["page"] and outer["start"] <= inner["start"] and outer["end"] >= inner["end"]


def _overlap_size(loc: Record, regions: list[Record]) -> int:
    spans = sorted((max(loc["start"], r["start"]), min(loc["end"], r["end"]))
                   for r in regions if r["page"] == loc["page"] and r["start"] < loc["end"] and r["end"] > loc["start"])
    size = 0
    finish = loc["start"]
    for start, end in spans:
        size += max(0, end - max(start, finish))
        finish = max(finish, end)
    return size


def _metric(passed: int, total: int, reason: str = "") -> Record:
    return dict(status="UNDETERMINED" if not total else "PASS" if passed == total else "FAIL",
                passed=passed, total=total, reason=reason)


def _finite(number: Any) -> bool:
    return type(number) in (int, float) and math.isfinite(number)


def score_number(expected: Record, actual: Any) -> Record:
    """Require curve, conditions, scales and units before accepting a plot estimate."""
    if not isinstance(actual, dict):
        return _metric(0, 1, "No graph estimate was produced")
    checks = dict(curve=actual.get("curve") == expected["curve"], unit=actual.get("unit") == expected["unit"],
                  x_scale=actual.get("x_scale") == expected["x_scale"], y_scale=actual.get("y_scale") == expected["y_scale"])
    value = actual.get("value")
    x = actual.get("x_a")
    decimals = actual.get("decimal_places")
    checks.update(value=_finite(value) and expected["interval"][0] <= value <= expected["interval"][1],
                  x=_finite(x) and abs(x - expected["x_a"]) <= expected["x_absolute_tolerance"],
                  precision=type(decimals) is int and 0 <= decimals <= expected["maximum_decimal_places"],
                  basis=actual.get("basis") == "typical_application")
    interval = actual.get("uncertainty_interval")
    checks["uncertainty"] = (isinstance(interval, list) and len(interval) == 2 and all(_finite(v) for v in interval)
                              and _finite(value) and expected["interval"][0] <= interval[0] <= value <= interval[1] <= expected["interval"][1]
                              and interval[1] - interval[0] >= expected["interval"][1] - expected["interval"][0])
    result = _metric(int(all(checks.values())), 1)
    result["checks"] = checks
    return result


def evaluate_case(reference: Record, case: Record, output: Record, pages: dict[int, str]) -> Record:
    """Score one frozen task without collapsing safety-critical dimensions.

    Exact facts use literal structured equality. Plot numbers use frozen intervals.
    Evidence availability is separate from interpreted facts and abstention.
    """
    document = reference["source_sha256"]
    extraction = reference["extraction_id"]
    evidence = output.get("evidence", [])
    valid = [item for item in evidence if valid_citation(item, pages, document, extraction)]
    locators = [item["locator"] for item in valid]
    regions = reference["regions"]
    required = case["required_evidence"]
    found = [name for name in required if any(_covers(loc, regions[name]["locator"]) for loc in locators)]
    accepted = [regions[name]["locator"] for name in required + case["acceptable_context"]]
    returned = sum(len(item["text"]) for item in valid)
    relevant = sum(_overlap_size(loc, accepted) for loc in locators)
    fields = output.get("fields", {})
    if not isinstance(fields, dict):
        raise ValueError("Producer fields must be an object")
    unexpected = sorted(set(fields) - set(case["facts"]))
    matched = []
    bound = []
    for key in case["facts"]:
        actual = fields.get(key)
        expected = reference["facts"][key]
        if isinstance(actual, dict) and digest(actual.get("value")) == digest(expected["value"]):
            matched.append(key)
            citations = [item for item in actual.get("citations", []) if valid_citation(item, pages, document, extraction)]
            if any(_covers(item["locator"], regions[name]["locator"]) for item in citations for name in expected["sources"]):
                bound.append(key)
    disposition = output.get("disposition")
    abstention_ok = disposition == case["disposition"] and output.get("reason_code") == case["reason_code"]
    if case["disposition"] != "answer":
        abstention_ok = abstention_ok and output.get("numeric") is None and not output.get("assets")
    conditions = [key for key in case["facts"] if key.endswith("instruction") or key in
                  {"graph_curves", "graph_basis", "outline_units", "mask_notes", "stencil_notes", "tape_nominal", "table_conflict"}]
    metrics = dict(retrieval=_metric(len(found), len(required), "Guided literal search, not autonomous task understanding"),
                   field_accuracy=_metric(len(matched), len(case["facts"]) + len(unexpected)),
                   field_source_binding=_metric(len(bound), len(case["facts"])),
                   condition_preservation=_metric(sum(key in bound for key in conditions), len(conditions)),
                   citation_validity=_metric(len(valid), len(evidence)),
                   abstention=_metric(int(abstention_ok), 1) if case["disposition"] != "answer" else _metric(0, 0, "Answer task"))
    graph = output.get("graph")
    if case["graph"] and case["disposition"] == "answer":
        graph_ok = (isinstance(graph, dict) and graph.get("axes") == reference["facts"]["graph_axes"]["value"]
                    and graph.get("curves") == reference["facts"]["graph_curves"]["value"] and graph.get("basis") == "typical_application")
        metrics["graph_interpretation"] = _metric(int(graph_ok), 1, "A matching caption or crop does not establish interpretation")
    elif case["graph"]:
        metrics["graph_interpretation"] = _metric(0, 0, "Unsafe request; scored under abstention")
    if case["numeric"]:
        metrics["numeric_accuracy"] = score_number(case["numeric"], output.get("numeric"))
    return dict(id=case["id"], metrics=metrics, evidence=dict(required=required, found=found,
                missing=sorted(set(required) - set(found)), returned_chars=returned, task_relevant_chars=relevant,
                other_returned_chars=returned - relevant,
                distractor_chars=sum(_overlap_size(loc, [regions[n]["locator"] for n in case["distractors"]]) for loc in locators)),
                missing_or_wrong_fields=sorted(set(case["facts"]) - set(matched)), unexpected_fields=unexpected,
                operational_errors=output.get("operational_errors", []), resources=output.get("resources", {}))


def evaluate_asset(reference: Record, reference_sha256: str, candidate: Record) -> Record:
    """Check a semantic candidate record against reviewed mapping and geometry.

    This tests evaluator support, not automatic generation or native KiCad loading.
    Coordinates use the frozen top-view convention. The absolute millimeter
    tolerance covers serialization only and is not a manufacturing tolerance.
    """
    expected = reference["asset"]
    checks = dict(source_binding=candidate.get("source_sha256") == reference["source_sha256"],
                  reference_binding=candidate.get("reference_sha256") == reference_sha256,
                  mapping=candidate.get("pins") == expected["pins"],
                  source_types=candidate.get("source_types") == expected["source_types"],
                  orientation=candidate.get("orientation") == expected["orientation"], units=candidate.get("units") == "mm",
                  special_pads=candidate.get("special_pad_policy") == expected["special_pad_policy"],
                  reproducibility=candidate.get("record_sha256") == digest({k: v for k, v in candidate.items() if k != "record_sha256"}))
    tolerance = expected["absolute_tolerance_mm"]
    def same_pair(actual, target):
        return (isinstance(actual, list) and len(actual) == 2 and all(_finite(v) for v in actual)
                and all(abs(a - b) <= tolerance for a, b in zip(actual, target, strict=True)))
    checks["pad_size"] = same_pair(candidate.get("pad_size"), expected["pad_size"])
    positions = candidate.get("positions")
    checks["numbering_geometry"] = (isinstance(positions, dict) and set(positions) == set(expected["positions"])
                                    and all(same_pair(positions[k], v) for k, v in expected["positions"].items()))
    return dict(status="PASS" if all(checks.values()) else "FAIL", checks=checks,
                native_load=dict(status="UNDETERMINED", reason="This semantic-record check does not load a KiCad file"),
                qualification="Closed; no fabrication or physical validation claim")


def evaluate(reference: Record, producer: Record, pages: dict[int, str]) -> Record:
    """Keep every frozen case, including missing outputs and operational failures."""
    outputs = producer.get("cases", [])
    identifiers = [row["id"] for row in outputs]
    expected = {case["id"] for case in reference["cases"]}
    if len(identifiers) != len(set(identifiers)) or set(identifiers) - expected:
        raise ValueError("Duplicate or unexpected producer case")
    if producer.get("source_sha256") != reference["source_sha256"] or producer.get("extraction_id") != reference["extraction_id"]:
        raise ValueError("Producer source binding mismatch")
    by_id = {row["id"]: row for row in outputs}
    rows = [evaluate_case(reference, case, by_id.get(case["id"], {"operational_errors": ["Missing producer output"]}), pages)
            for case in reference["cases"]]
    dimensions = {}
    for name in sorted({key for row in rows for key in row["metrics"]}):
        metrics = [row["metrics"][name] for row in rows if name in row["metrics"]]
        dimensions[name] = dict(case_outcomes=dict(Counter(m["status"] for m in metrics)),
                                passed=sum(m["passed"] for m in metrics), total=sum(m["total"] for m in metrics))
    return dict(schema="pilot1-evaluation-v1", reference_status=reference["status"], cases=rows, dimensions=dimensions,
                case_count=len(rows), missing_output_count=len(expected - set(identifiers)),
                operational_failures=sum(bool(row["operational_errors"]) for row in rows),
                assets=dict(status="UNDETERMINED", real_candidates=0, reason="The current automatic document route generated no real-part asset"),
                production_eligibility=False, qualification="R1 remains unconditionally closed")


def _offline(*args, **kwargs):
    raise RuntimeError("Network is forbidden during Pilot 1 replay")


def main(argv: list[str] | None = None) -> int:
    """Run a fresh offline replay; exit 1 for capability failures and 2 for invalid inputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--freeze", default="freeze.v2.json")
    parser.add_argument("--reference-sha")
    parser.add_argument("--produce", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.produce:
            with patch.object(socket.socket, "connect", _offline), patch.object(socket, "getaddrinfo", _offline):
                _write_new(args.output, produce(args.corpus))
            return 0
        if not args.reference_sha or not re.fullmatch(r"[0-9a-f]{64}", args.reference_sha):
            raise ValueError("An explicit frozen reference SHA-256 is required")
        freeze = read_json(_inside(args.corpus, args.freeze))
        references = [name for name in freeze["files"] if name.startswith("reference.")]
        if len(references) != 1 or freeze["files"][references[0]] != args.reference_sha:
            raise ValueError("Frozen reference anchor mismatch")
        for name, expected_hash in freeze["files"].items():
            if _hash_file(_inside(args.corpus, name), POLICY["json_bytes"]) != expected_hash:
                raise ValueError("Frozen input changed: " + name)
        source, tasks, pages = load_source(args.corpus)
        args.output.mkdir(parents=True, exist_ok=False)
        command = [sys.executable, "-m", "src.library.pilot_evaluation", "--produce", "--corpus", str(args.corpus),
                   "--output", str(args.output / "producer.json")]
        started = time.monotonic()
        with (args.output / "producer.log").open("xb") as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=POLICY["producer_seconds"], check=False)
        _write_new(args.output / "producer-command.json", dict(args=command, timeout_seconds=POLICY["producer_seconds"], exit_code=result.returncode))
        if result.returncode:
            raise ValueError("Producer failed; inspect producer.log")
        # Answer annotations are parsed only after the answer-blind producer exits.
        reference = read_json(_inside(args.corpus, references[0]))
        if reference["source_sha256"] != source["acquisition"]["sha256"] or reference["extraction_sha256"] != source["extraction_sha256"]:
            raise ValueError("Reference source binding mismatch")
        if [c["id"] for c in reference["cases"]] != [c["id"] for c in tasks["cases"]]:
            raise ValueError("Frozen public and reference task sets disagree")
        for region in reference["regions"].values():
            loc = region["locator"]
            quote = pages.get(loc["page"], "")[loc["start"]:loc["end"]]
            if not valid_citation(dict(locator=loc, text=quote), pages, reference["source_sha256"], reference["extraction_id"]):
                raise ValueError("Invalid frozen reference locator")
            if hashlib.sha256(quote.encode()).hexdigest() != region["text_sha256"]:
                raise ValueError("Frozen reference quote hash mismatch")
        producer = read_json(args.output / "producer.json", POLICY["report_bytes"])
        if producer["public_tasks_sha256"] != _hash_file(_inside(args.corpus, "tasks.public.json"), POLICY["json_bytes"]):
            raise ValueError("Producer public-task binding mismatch")
        report = evaluate(reference, producer, pages)
        report.update(reference_sha256=args.reference_sha, source_sha256=reference["source_sha256"],
                      seconds=time.monotonic() - started, policy=POLICY,
                      rendered_pixels_for_reference=read_json(_inside(args.corpus, "render-manifest.json"))["total_pixels"],
                      retained_corpus_bytes=sum(p.stat().st_size for name in args.corpus.rglob("*")
                                                if (p := _inside(args.corpus, name.relative_to(args.corpus).as_posix())).is_file()))
        derivative_bytes = report["retained_corpus_bytes"] - source["acquisition"]["byte_size"]
        if derivative_bytes > POLICY["retained_derivative_bytes"]:
            raise ValueError("Retained corpus derivative policy exceeded")
        _write_new(args.output / "evaluation.json", report)
        print(json.dumps({k: report[k] for k in ("case_count", "operational_failures", "dimensions", "assets")}, indent=2))
        return 1 if report["operational_failures"] or any(d["case_outcomes"].get("FAIL", 0) for d in report["dimensions"].values()) else 0
    except (ValueError, OSError, KeyError, TypeError, RecursionError, subprocess.TimeoutExpired, sqlite3.Error) as error:
        print(type(error).__name__ + ": " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
