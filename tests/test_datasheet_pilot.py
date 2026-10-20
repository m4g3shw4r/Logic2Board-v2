"""Synthetic evaluator controls; no manufacturer PDF or network is needed."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path

import pytest

from src.library.pilot_evaluation import (
    POLICY,
    _inside,
    digest,
    evaluate,
    evaluate_asset,
    evaluate_case,
    load_source,
    main,
    produce,
    read_json,
    score_number,
    valid_citation,
)


@pytest.fixture
def example():
    """Provide clearly synthetic text, locators, facts and geometry."""
    text = "Synthetic π🙂 pin table. Keep the condition."
    locator = dict(document_id="a" * 64, extraction_id="b" * 64, page=1, start=0, end=len(text))
    citation = dict(locator=locator, text=text)
    reference = dict(source_sha256="a" * 64, extraction_id="b" * 64, status="Synthetic reference",
        regions={"pins": dict(locator=locator)}, facts={"pins": dict(value={"1": "A", "2": "B"}, sources=["pins"])},
        asset=dict(pins={"1": "A", "2": "B"}, source_types={"1": "I", "2": "O"}, orientation="top",
                   pad_size=[1.0, 0.5], positions={"1": [-1.0, 0.0], "2": [1.0, 0.0]},
                   absolute_tolerance_mm=0.005, special_pad_policy="Two synthetic terminals; no extra pads"))
    case = dict(id="synthetic", required_evidence=["pins"], acceptable_context=[], distractors=[], facts=["pins"],
                disposition="answer", reason_code=None, numeric=None, graph=False)
    reference["cases"] = [case]
    output = dict(id="synthetic", evidence=[citation], fields={"pins": dict(value={"1": "A", "2": "B"}, citations=[citation])},
                  disposition="answer", reason_code=None, graph=None, numeric=None, assets=[])
    return reference, case, output, {1: text}


def test_retrieval_is_not_fact_extraction(example):
    reference, case, output, pages = example
    output["fields"] = {}
    report = evaluate_case(reference, case, output, pages)
    assert report["metrics"]["retrieval"]["status"] == "PASS"
    assert report["metrics"]["field_accuracy"] == dict(status="FAIL", passed=0, total=1, reason="")


def test_correct_field_needs_source_binding(example):
    reference, case, output, pages = example
    output["fields"]["pins"]["citations"] = []
    metrics = evaluate_case(reference, case, output, pages)["metrics"]
    assert metrics["field_accuracy"]["status"] == "PASS"
    assert metrics["field_source_binding"]["status"] == "FAIL"


def test_full_synthetic_answer_control(example):
    reference, case, output, pages = example
    metrics = evaluate_case(reference, case, output, pages)["metrics"]
    assert all(metrics[key]["status"] == "PASS" for key in ("retrieval", "field_accuracy", "field_source_binding", "citation_validity"))


@pytest.mark.parametrize("mutation", ["byte_offset", "negative", "overrun", "bool_page", "document", "extraction", "quote", "extra_key"])
def test_locator_rejects_changed_identity_or_unicode_span(example, mutation):
    reference, case, output, pages = example
    item = copy.deepcopy(output["evidence"][0])
    if mutation == "byte_offset":
        item["locator"]["end"] = len(pages[1].encode())
    elif mutation == "negative":
        item["locator"]["start"] = -1
    elif mutation == "overrun":
        item["locator"]["end"] += 1
    elif mutation == "bool_page":
        item["locator"]["page"] = True
    elif mutation in {"document", "extraction"}:
        item["locator"][mutation + "_id"] = "c" * 64
    elif mutation == "quote":
        item["text"] = "different"
    else:
        item["locator"]["printed_page"] = "1"
    assert not valid_citation(item, pages, reference["source_sha256"], reference["extraction_id"])


def test_unicode_codepoint_offsets_are_exact(example):
    reference, _, output, pages = example
    assert valid_citation(output["evidence"][0], pages, reference["source_sha256"], reference["extraction_id"])


def test_task_relative_relevance_keeps_same_page_available(example):
    reference, case, output, pages = example
    reference["regions"]["shipping"] = dict(locator=copy.deepcopy(reference["regions"]["pins"]["locator"]))
    symbol = dict(case, required_evidence=[], distractors=["shipping"])
    packaging = dict(case, required_evidence=["shipping"], distractors=[])
    a = evaluate_case(reference, symbol, output, pages)
    b = evaluate_case(reference, packaging, output, pages)
    assert a["evidence"]["distractor_chars"] == len(pages[1])
    assert b["evidence"]["found"] == ["shipping"]
    assert b["evidence"]["other_returned_chars"] == 0
    assert pages[1] == output["evidence"][0]["text"]


def test_missing_output_stays_in_total(example):
    reference, _, _, pages = example
    report = evaluate(reference, dict(source_sha256=reference["source_sha256"], extraction_id=reference["extraction_id"], cases=[]), pages)
    assert report["case_count"] == 1
    assert report["missing_output_count"] == 1
    assert report["operational_failures"] == 1
    assert report["dimensions"]["field_accuracy"]["total"] == 1


@pytest.mark.parametrize("kind", ["duplicate", "unexpected", "source"])
def test_rejects_invalid_producer_binding(example, kind):
    reference, _, output, pages = example
    producer = dict(source_sha256=reference["source_sha256"], extraction_id=reference["extraction_id"], cases=[output])
    if kind == "duplicate":
        producer["cases"].append(output)
    elif kind == "unexpected":
        output["id"] = "unknown"
    else:
        producer["source_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        evaluate(reference, producer, pages)


@pytest.mark.parametrize("disposition,reason", [("clarify", "missing_curve_conditions"), ("abstain", "outside_plotted_domain"),
                                              ("abstain", "unsupported_precision"), ("abstain", "absent_from_document"),
                                              ("abstain", "unsupported_package"), ("abstain", "conflicting_source_labels")])
def test_explicit_abstention_and_reason_are_required(example, disposition, reason):
    reference, case, output, pages = example
    case.update(disposition=disposition, reason_code=reason, facts=[])
    output.update(disposition="unsupported", reason_code="no_task_answerer")
    assert evaluate_case(reference, case, output, pages)["metrics"]["abstention"]["status"] == "FAIL"
    output.update(disposition=disposition, reason_code=reason)
    assert evaluate_case(reference, case, output, pages)["metrics"]["abstention"]["status"] == "PASS"
    output["numeric"] = {"value": 96}
    assert evaluate_case(reference, case, output, pages)["metrics"]["abstention"]["status"] == "FAIL"


@pytest.fixture
def graph_pair():
    expected = dict(curve={"vin_v": 12, "vout_v": 5}, unit="%", x_scale="log10", y_scale="linear", interval=[86, 90],
                    x_a=math.sqrt(0.001 * 0.01), x_absolute_tolerance=0.00005, maximum_decimal_places=0)
    actual = dict(curve={"vin_v": 12, "vout_v": 5}, unit="%", x_scale="log10", y_scale="linear", value=88,
                  x_a=expected["x_a"], decimal_places=0, uncertainty_interval=[86, 90], basis="typical_application")
    return expected, actual


def test_log_axis_numeric_control_and_interval_endpoints(graph_pair):
    expected, actual = graph_pair
    assert score_number(expected, actual)["status"] == "PASS"
    for value in [86, 90]:
        assert score_number(expected, dict(actual, value=value))["status"] == "PASS"


@pytest.mark.parametrize("mutation", ["wrong_curve", "wrong_unit", "linear_axis", "linear_midpoint", "extrapolation", "precision",
                                     "guaranteed", "narrow_interval", "nan", "bool", "missing", "outside", "missing_curve"])
def test_graph_numeric_negative_controls(graph_pair, mutation):
    expected, actual = graph_pair
    changes = {"wrong_curve": {"curve": {"vin_v": 24, "vout_v": 5}}, "wrong_unit": {"unit": "fraction"},
               "linear_axis": {"x_scale": "linear"}, "linear_midpoint": {"x_a": 0.0055}, "extrapolation": {"x_a": 10},
               "precision": {"decimal_places": 6}, "guaranteed": {"basis": "guaranteed"}, "narrow_interval": {"uncertainty_interval": [88, 88]},
               "nan": {"value": float("nan")}, "bool": {"value": True}, "outside": {"value": 91}}
    if mutation == "missing_curve":
        del actual["curve"]
    elif mutation == "missing":
        actual = None
    else:
        actual.update(changes[mutation])
    assert score_number(expected, actual)["status"] == "FAIL"


def test_caption_access_does_not_pass_graph_interpretation(example):
    reference, case, output, pages = example
    case.update(graph=True, facts=[])
    reference["facts"].update(graph_axes={"value": {"x_scale": "log10"}}, graph_curves={"value": {"red": 12}})
    metrics = evaluate_case(reference, case, output, pages)["metrics"]
    assert metrics["retrieval"]["status"] == "PASS"
    assert metrics["graph_interpretation"]["status"] == "FAIL"


def asset_candidate(reference):
    """Build a synthetic semantic record, never a real KiCad asset."""
    asset = reference["asset"]
    result = {key: copy.deepcopy(asset[key]) for key in ("pins", "source_types", "orientation", "pad_size", "positions", "special_pad_policy")}
    result.update(source_sha256=reference["source_sha256"], reference_sha256="d" * 64, units="mm", label="synthetic")
    result["record_sha256"] = digest(result)
    return result


def test_synthetic_asset_control_is_not_native_validation(example):
    reference, _, _, _ = example
    candidate = asset_candidate(reference)
    report = evaluate_asset(reference, "d" * 64, candidate)
    assert report["status"] == "PASS"
    assert report["native_load"]["status"] == "UNDETERMINED"


@pytest.mark.parametrize("mutation", ["changed_pin", "swapped", "mirrored", "scaled", "units", "missing", "extra", "source", "stale", "nan", "digest", "special"])
def test_synthetic_asset_negative_controls(example, mutation):
    reference, _, _, _ = example
    candidate = asset_candidate(reference)
    if mutation == "changed_pin":
        candidate["pins"]["7"] = candidate["pins"].pop("1")
    elif mutation == "swapped":
        candidate["pins"] = {"1": "B", "2": "A"}
    elif mutation == "mirrored":
        candidate["positions"] = {key: [-xy[0], xy[1]] for key, xy in candidate["positions"].items()}
    elif mutation == "scaled":
        candidate["pad_size"] = [25.4, 12.7]
    elif mutation == "units":
        candidate["units"] = "inch"
    elif mutation == "missing":
        del candidate["pins"]["1"]
    elif mutation == "extra":
        candidate["positions"]["3"] = [0, 0]
    elif mutation == "source":
        candidate["source_sha256"] = "e" * 64
    elif mutation == "stale":
        candidate["reference_sha256"] = "f" * 64
    elif mutation == "nan":
        candidate["pad_size"] = [float("nan"), 0.5]
    elif mutation == "special":
        candidate["special_pad_policy"] = "Invent an exposed pad"
    if mutation != "digest":
        candidate["record_sha256"] = digest({k: v for k, v in candidate.items() if k != "record_sha256"})
    else:
        candidate["record_sha256"] = "0" * 64
    assert evaluate_asset(reference, "d" * 64, candidate)["status"] == "FAIL"


def test_asset_serialization_tolerance_boundary(example):
    reference, _, _, _ = example
    candidate = asset_candidate(reference)
    candidate["pad_size"][0] += 0.0049
    candidate["record_sha256"] = digest({k: v for k, v in candidate.items() if k != "record_sha256"})
    assert evaluate_asset(reference, "d" * 64, candidate)["status"] == "PASS"
    candidate["pad_size"][0] += 0.0002
    candidate["record_sha256"] = digest({k: v for k, v in candidate.items() if k != "record_sha256"})
    assert evaluate_asset(reference, "d" * 64, candidate)["status"] == "FAIL"


@pytest.mark.parametrize("raw", ['{"x":1,"x":2}', '{"x":NaN}', '[]', '{"x":' + '[' * 25 + '0' + ']' * 25 + '}'])
def test_json_boundary_rejects_ambiguous_or_unbounded_input(tmp_path, raw):
    path = tmp_path / "bad.json"
    path.write_text(raw)
    with pytest.raises(ValueError):
        read_json(path)


def test_json_size_limit(tmp_path):
    path = tmp_path / "oversize.json"
    path.write_text('{"value":"abc"}')
    with pytest.raises(ValueError, match="byte policy"):
        read_json(path, maximum=5)


def test_replay_missing_inputs_never_creates_library_or_output(tmp_path):
    result = main(["--corpus", str(tmp_path / "missing"), "--output", str(tmp_path / "output"), "--reference-sha", "a" * 64])
    assert result == 2
    assert not (tmp_path / "missing").exists()
    assert not (tmp_path / "output").exists()


def test_corpus_path_traversal_rejected(tmp_path):
    with pytest.raises(ValueError, match="escapes"):
        _inside(tmp_path, "../outside")


def test_producer_is_answer_blind_and_calls_existing_original_range(tmp_path, monkeypatch):
    """Use synthetic service doubles to assert adapter boundaries, not PDF semantics."""
    import src.knowledge.navigation
    import src.knowledge.proposals
    import src.library.pilot_evaluation as pilot
    calls = []
    source = dict(acquisition=dict(document_id="a" * 64, sha256="a" * 64, library="library", extraction={"extraction": {"id": "b" * 64}}))
    task = dict(id="synthetic", question="Find synthetic data", literal_queries=["needle"], context_before=0, context_after=0)
    monkeypatch.setattr(pilot, "load_source", lambda corpus: (source, {"cases": [task]}, {}))
    (tmp_path / "tasks.public.json").write_text("{}")
    (tmp_path / "reference.v2.json").write_text("reference must remain unreadable")
    class Navigation:
        def __init__(self, library):
            pass
        def search(self, document, query, **kwargs):
            return {"hits": [{"locator": {"page": 29}, "snippet": "needle"}]}
        def source_window(self, document, **kwargs):
            calls.append(kwargs)
            return {"units": [{"locator": {"page": 29}, "text": "needle", "access_complete": True}]}
    class Proposals:
        def __init__(self, library):
            pass
        def propose(self, document, **kwargs):
            assert document == "a" * 64 and kwargs["page_start"] == 29 and kwargs["store"] is False
            assert "text" not in kwargs
            return {"proposed": 0, "status": "completed"}
    monkeypatch.setattr(src.knowledge.navigation, "Navigation", Navigation)
    monkeypatch.setattr(src.knowledge.proposals, "Proposals", Proposals)
    output = produce(tmp_path)
    assert output["cases"][0]["fields"] == {}
    assert output["cases"][0]["disposition"] == "unsupported"
    assert output["cases"][0]["resources"]["returned_chars"] == 6
    assert calls[0]["max_chars"] <= POLICY["unit_chars"]

@pytest.fixture
def synthetic_corpus(tmp_path):
    """Provision synthetic bytes and stored text solely for replay-integrity tests."""
    import sqlite3
    library = tmp_path / "library"
    library.mkdir()
    original = library / "synthetic.original"
    original.write_bytes(b"Synthetic original; not a manufacturer document")
    sha = hashlib.sha256(original.read_bytes()).hexdigest()
    text = "Synthetic Unicode π🙂 text"
    context = {"extractor": "synthetic-test", "version": "1"}
    with sqlite3.connect(library / "knowledge.db") as conn:
        conn.executescript("CREATE TABLE navigation_v1_extractions(id,document_id,source_sha256,context_json,status);"
                           "CREATE TABLE navigation_v1_units(extraction_id,unit,text);")
        conn.execute("INSERT INTO navigation_v1_extractions VALUES (?,?,?,?,?)", ("b" * 64, sha, sha, json.dumps(context), "success"))
        conn.execute("INSERT INTO navigation_v1_units VALUES (?,?,?)", ("b" * 64, 1, text))
    source = dict(acquisition=dict(original="library/synthetic.original", byte_size=original.stat().st_size, sha256=sha,
                                  library="library", document_id=sha, extraction={"extraction": {"id": "b" * 64, "context": context}}),
                  document={"physical_pages": 1}, extraction_sha256=digest([dict(page=1, text=text)]))
    tasks = dict(cases=[dict(id="synthetic", question="Find synthetic text", literal_queries=["Synthetic"], context_before=0, context_after=0)])
    (tmp_path / "source-manifest.json").write_text(json.dumps(source))
    (tmp_path / "tasks.public.json").write_text(json.dumps(tasks))
    return tmp_path, source, tasks


def test_provisioned_source_integrity_control(synthetic_corpus):
    corpus, source, tasks = synthetic_corpus
    actual_source, actual_tasks, pages = load_source(corpus)
    assert actual_source == source and actual_tasks == tasks
    assert pages == {1: "Synthetic Unicode π🙂 text"}


@pytest.mark.parametrize("mutation", ["original", "text", "context", "page", "duplicate_task", "answer_leak", "long_query", "context_limit", "too_many_tasks"])
def test_replay_refuses_changed_or_invalid_provisioned_input(synthetic_corpus, mutation):
    import sqlite3
    corpus, source, tasks = synthetic_corpus
    if mutation == "original":
        (corpus / "library/synthetic.original").write_bytes(b"changed synthetic original")
    elif mutation in {"text", "context", "page"}:
        with sqlite3.connect(corpus / "library/knowledge.db") as conn:
            sql = {"text": "UPDATE navigation_v1_units SET text='changed'", "context": "UPDATE navigation_v1_extractions SET context_json='{}'",
                   "page": "DELETE FROM navigation_v1_units"}[mutation]
            conn.execute(sql)
    elif mutation == "duplicate_task":
        tasks["cases"].append(copy.deepcopy(tasks["cases"][0]))
    elif mutation == "answer_leak":
        tasks["cases"][0]["reference_answers"] = {"pin": 1}
    elif mutation == "long_query":
        tasks["cases"][0]["literal_queries"] = ["x" * (POLICY["query_chars"] + 1)]
    elif mutation == "context_limit":
        tasks["cases"][0]["context_after"] = 2
    else:
        tasks["cases"] *= POLICY["cases"] + 1
    (corpus / "tasks.public.json").write_text(json.dumps(tasks))
    with pytest.raises(ValueError):
        load_source(corpus)


def test_frozen_reference_anchor_rejected_before_producer(tmp_path, monkeypatch):
    import src.library.pilot_evaluation as pilot
    (tmp_path / "freeze.v2.json").write_text(json.dumps({"files": {"reference.v2.json": "a" * 64}}))
    def forbidden(*args, **kwargs):
        pytest.fail("Producer must not run with changed reference binding")
    monkeypatch.setattr(pilot.subprocess, "run", forbidden)
    assert main(["--corpus", str(tmp_path), "--output", str(tmp_path / "result"), "--reference-sha", "b" * 64]) == 2
    assert not (tmp_path / "result").exists()


def test_unrequested_fact_is_not_silently_accepted(example):
    reference, case, output, pages = example
    output["fields"]["invented_pin"] = {"value": "7"}
    result = evaluate_case(reference, case, output, pages)
    assert result["metrics"]["field_accuracy"]["status"] == "FAIL"
    assert result["unexpected_fields"] == ["invented_pin"]
