"""Immutable interpretations linked to K2 evidence. No production fact imports.

Canonical content is sorted-key compact ASCII JSON, with all text and array
ordering preserved. Null and omitted optional fields are distinct submissions.
Timestamps and validation observations are not part of identity.
"""
from contextlib import closing
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from .navigation import Navigation

SCHEMA = "candidate-v1"
KINDS = ("formula", "constraint", "procedure", "failure_mode")
BASES = ("specification", "empirical", "derived", "heuristic", "manufacturer", "unknown")
MAX_BYTES = 256 * 1024
MAX_DEPTH = 12
MAX_TEXT = 8000
MAX_ITEMS = 64
MAX_EVIDENCE = 16


def _fail(path, message):
    raise ValueError(path + ": " + message)


def _object(value, path, required, optional=()):
    if type(value) is not dict:
        _fail(path, "must be an object")
    missing, extra = set(required) - value.keys(), value.keys() - set(required) - set(optional)
    if missing:
        _fail(path, "missing fields: " + ", ".join(sorted(missing)))
    if extra:
        _fail(path, "unknown fields: " + ", ".join(sorted(extra)))


def _text(value, path, maximum=MAX_TEXT, nullable=False):
    if value is None and nullable:
        return
    if type(value) is not str or not value.strip() or len(value) > maximum:
        _fail(path, f"must be nonempty text (at most {maximum} code points)" + (" or null for unknown" if nullable else ""))
    if any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        _fail(path, "unpaired Unicode surrogates are unsupported")


def _array(value, path, maximum=MAX_ITEMS, minimum=0):
    if type(value) is not list or not minimum <= len(value) <= maximum:
        _fail(path, f"must be an array with {minimum}..{maximum} items")


def _enum(value, path, choices):
    if type(value) is not str or value not in choices:
        _fail(path, "must be one of " + ", ".join(choices))


def _id(value, path):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
        _fail(path, "must be a full lowercase SHA-256")


def _bounded(value, depth=1):
    if type(value) in (dict, list) and depth > MAX_DEPTH:
        _fail("input", f"nesting exceeds {MAX_DEPTH}")
    if type(value) is dict:
        if len(value) > MAX_ITEMS:
            _fail("input", "too many object fields")
        for k, v in value.items():
            _text(k, "object key", 128)
            _bounded(v, depth + 1)
    elif type(value) is list:
        _array(value, "input array")
        for v in value:
            _bounded(v, depth + 1)
    elif type(value) is str:
        # Empty strings are rejected by field validators, not the JSON walker.
        if len(value) > MAX_TEXT or any(0xD800 <= ord(c) <= 0xDFFF for c in value):
            _fail("input", "text exceeds 8000 code points or contains unpaired surrogates")
    elif value is not None and type(value) not in (int, bool):
        _fail("input", "only objects, arrays, strings, integers, booleans and null are supported; values/expressions are inert text")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def parse_json(raw):
    """Strict bounded UTF-8 JSON for CLI and future producer integrations."""
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        _fail("input", f"must be UTF-8 bytes, at most {MAX_BYTES} bytes")
    def pairs(entries):
        result = {}
        for key, value in entries:
            if key in result:
                _fail("JSON", "duplicate object key: " + key[:128])
            result[key] = value
        return result
    def constant(value):
        _fail("JSON", "non-finite value forbidden: " + value)
    # Scan structural depth before parsing, including adversarial nested inputs.
    depth, quoted, escaped = 0, False, False
    try:
        text = raw.decode("utf-8")
        for c in text:
            if quoted:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == '"':
                    quoted = False
            elif c == '"':
                quoted = True
            elif c in "[{":
                depth += 1
                if depth > MAX_DEPTH:
                    _fail("JSON", f"nesting exceeds {MAX_DEPTH}")
            elif c in "]}":
                depth -= 1
        result = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as error:
        raise ValueError("Malformed UTF-8 JSON: " + str(error)[:200]) from None
    validate_schema(result)
    return result


def load_json(path):
    with Path(path).open("rb") as source:
        return parse_json(source.read(MAX_BYTES + 1))


def validate_schema(c):
    _bounded(c)
    if len(canonical(c).encode("ascii")) > MAX_BYTES:
        _fail("input", "canonical JSON exceeds 262144 bytes")
    _object(c, "candidate", ("schema_version", "kind", "title", "statement", "domain_tags", "basis",
                              "applicability", "assumptions", "unresolved", "evidence", "producer", "payload"), ("supersedes",))
    _enum(c["schema_version"], "schema_version", (SCHEMA,))
    _enum(c["kind"], "kind", KINDS)
    _enum(c["basis"], "basis", BASES)
    _text(c["title"], "title", 200)
    _text(c["statement"], "statement")
    _array(c["domain_tags"], "domain_tags", 32)
    for tag in c["domain_tags"]:
        _text(tag, "domain_tags[]", 100)
    _array(c["evidence"], "evidence", MAX_EVIDENCE, 1)
    for i, evidence in enumerate(c["evidence"]):
        p = f"evidence[{i}]"
        _object(evidence, p, ("locator", "quote"))
        _text(evidence["quote"], p + ".quote")
        loc = evidence["locator"]
        _object(loc, p + ".locator", ("document_id", "extraction_id", "start", "end"), ("page", "line_start", "line_end"))
        for k in ("document_id", "extraction_id"):
            _id(loc[k], p + "." + k)
        if (set(loc) - {"document_id", "extraction_id", "start", "end"}) not in ({"page"}, {"line_start", "line_end"}):
            _fail(p, "locator requires page OR line_start and line_end")
        for k in set(loc) - {"document_id", "extraction_id"}:
            if type(loc[k]) is not int or loc[k] < (0 if k in ("start", "end") else 1):
                _fail(p + "." + k, "invalid integer coordinate")
        if loc["end"] <= loc["start"] or loc["end"] - loc["start"] != len(evidence["quote"]):
            _fail(p, "nonempty half-open offset range must equal quote length")
    def notes(value, path):
        _array(value, path)
        for i, note in enumerate(value):
            p = f"{path}[{i}]"
            _object(note, p, ("text",), ("evidence_refs",))
            _text(note["text"], p + ".text", 2000)
            if "evidence_refs" in note:
                _array(note["evidence_refs"], p + ".evidence_refs", MAX_EVIDENCE)
                for ref in note["evidence_refs"]:
                    if type(ref) is not int or not 0 <= ref < len(c["evidence"]):
                        _fail(p, "evidence_refs must index the candidate evidence array (zero-based)")
    app = c["applicability"]
    _object(app, "applicability", ("scope", "conditions", "unknown_conditions"))
    _enum(app["scope"], "applicability.scope", ("unknown", "conditional", "global_assertion"))
    notes(app["conditions"], "applicability.conditions")
    notes(app["unknown_conditions"], "applicability.unknown_conditions")
    if app["scope"] == "conditional" and not app["conditions"]:
        _fail("applicability", "conditional scope requires at least one represented condition")
    notes(c["assumptions"], "assumptions")
    notes(c["unresolved"], "unresolved")
    producer = c["producer"]
    _object(producer, "producer", ("type",), ("name", "version"))
    _enum(producer["type"], "producer.type", ("manual", "automated"))
    for k in ("name", "version"):
        if k in producer:
            _text(producer[k], "producer." + k, 200, nullable=True)
    if c.get("supersedes") is not None:
        _id(c["supersedes"], "supersedes")
    payload = c["payload"]
    fields = {"formula": (("expression",), ("variables", "output_quantity")),
              "constraint": (("quantity", "operator", "limit"), ("units",)),
              "procedure": (("steps",), ("preconditions", "expected_outcome")),
              "failure_mode": (("trigger", "effect"), ("mitigation",))}
    required, optional = fields[c["kind"]]
    _object(payload, "payload", required, optional)
    for k, v in payload.items():
        if k in ("variables", "steps", "preconditions"):
            if v is None and k != "steps":
                continue
            _array(v, "payload." + k, minimum=1 if k == "steps" else 0)
            for item in v:
                if k == "variables":
                    _object(item, "variable", ("symbol",), ("meaning", "units"))
                    _text(item["symbol"], "variable.symbol", 100)
                    for field in ("meaning", "units"):
                        if field in item:
                            _text(item[field], "variable." + field, 2000, nullable=True)
                else:
                    _text(item, "payload." + k + "[]", 2000)
        else:
            # Unknown core quantities are retained as null, including unfamiliar notation.
            _text(v, "payload." + k, nullable=True)
    return c


def completeness(c):
    issues = []
    def issue(path, detail):
        issues.append(dict(field=path, detail=detail))
    if c["basis"] == "unknown":
        issue("basis", "Source basis unknown")
    if not c["domain_tags"]:
        issue("domain_tags", "Domain not specified")
    app = c["applicability"]
    if app["scope"] == "unknown" or not app["conditions"]:
        issue("applicability", "Conditions not established; empty conditions do not imply universal applicability")
    if app["scope"] == "global_assertion":
        issue("applicability.scope", "Global applicability is an unverified assertion")
    for group, notes in (("applicability.unknown_conditions", app["unknown_conditions"]), ("unresolved", c["unresolved"])):
        for note in notes:
            issue(group, note["text"])
    for group, notes in (("applicability.conditions", app["conditions"]), ("assumptions", c["assumptions"])):
        for note in notes:
            if not note.get("evidence_refs"):
                issue(group, "No evidence reference for: " + note["text"])
    if not c["assumptions"]:
        issue("assumptions", "No assumptions recorded; completeness not established")
    expected = {"formula": ("expression", "variables", "output_quantity"),
                "constraint": ("quantity", "operator", "limit", "units"),
                "procedure": ("preconditions", "expected_outcome"),
                "failure_mode": ("trigger", "effect", "mitigation")}[c["kind"]]
    for k in expected:
        if not c["payload"].get(k):
            issue("payload." + k, "Unknown or unspecified")
    for variable in c["payload"].get("variables") or []:
        for k in ("meaning", "units"):
            if variable.get(k) is None:
                issue("payload.variables." + variable["symbol"] + "." + k, "Unknown or unspecified")
    return issues


class Candidates:
    """Reusable manual/automated producer service; never approves or executes content."""
    def __init__(self, library_dir):
        self.navigation = Navigation(library_dir)
        self.catalog = self.navigation.catalog
        with closing(self.catalog._connect()) as conn, conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS candidates_v1 (
                    id TEXT PRIMARY KEY, schema_version TEXT NOT NULL CHECK(schema_version='candidate-v1'),
                    content_json TEXT NOT NULL UNIQUE, registered_at TEXT NOT NULL,
                    supersedes TEXT REFERENCES candidates_v1(id), CHECK(supersedes IS NULL OR supersedes != id));
                CREATE TABLE IF NOT EXISTS candidate_v1_evidence (
                    candidate_id TEXT NOT NULL REFERENCES candidates_v1(id), ordinal INTEGER NOT NULL,
                    locator_json TEXT NOT NULL, quote TEXT NOT NULL,
                    PRIMARY KEY(candidate_id, ordinal));
            """)

    def _check(self, content):
        evidence, integrity = [], []
        for i, item in enumerate(content["evidence"]):
            loc = item["locator"]
            try:
                self.navigation.verify_original(loc["document_id"], loc["extraction_id"])
                integrity.append(dict(index=i, status="valid"))
            except (ValueError, OSError, sqlite3.Error) as error:
                integrity.append(dict(index=i, status="invalid_or_unavailable", error=str(error)))
            try:
                self.navigation.resolve_exact(loc, item["quote"])
                evidence.append(dict(index=i, status="exact-match"))
            except (ValueError, OSError, sqlite3.Error) as error:
                evidence.append(dict(index=i, status="invalid_or_unavailable", error=str(error)))
        return dict(schema_validity="valid", evidence=evidence, managed_original_integrity=integrity,
                    completeness_issues=completeness(content), mathematical_dimensional_validation="not performed",
                    semantic_engineering_validation="not performed", production_eligibility=False)

    def add(self, content):
        validate_schema(content)
        encoded = canonical(content)
        # Snapshot caller-owned containers before checking/publishing.
        content = json.loads(encoded)
        identity = hashlib.sha256(encoded.encode("ascii")).hexdigest()
        supersedes = content.get("supersedes")
        if supersedes == identity:
            raise ValueError("supersedes cannot reference self")
        validation = self._check(content)
        errors = [e for e in validation["evidence"] if e["status"] != "exact-match"]
        if errors or any(e["status"] != "valid" for e in validation["managed_original_integrity"]):
            raise ValueError("Evidence rejected: " + canonical(errors or validation["managed_original_integrity"]))
        with closing(self.catalog._connect()) as conn, conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            if supersedes is not None and conn.execute("SELECT 1 FROM candidates_v1 WHERE id=?", (supersedes,)).fetchone() is None:
                raise ValueError("supersedes candidate not found")
            existing = conn.execute("SELECT 1 FROM candidates_v1 WHERE id=?", (identity,)).fetchone()
            if existing is None:
                conn.execute("INSERT INTO candidates_v1 VALUES (?,?,?,?,?)", (identity, SCHEMA, encoded, datetime.now(UTC).isoformat(), supersedes))
                conn.executemany("INSERT INTO candidate_v1_evidence VALUES (?,?,?,?)", [
                    (identity, i, canonical(e["locator"]), e["quote"]) for i, e in enumerate(content["evidence"])])
        return dict(created=existing is None, candidate=self.show(identity), validation=validation)

    def show(self, candidate_id):
        _id(candidate_id, "candidate_id")
        with closing(self.catalog._connect()) as conn:
            row = conn.execute("SELECT * FROM candidates_v1 WHERE id=?", (candidate_id,)).fetchone()
        if row is None:
            raise ValueError("Candidate not found")
        return dict(id=row["id"], registered_at=row["registered_at"], content=json.loads(row["content_json"]),
                    evidence_status="stored historical snapshots; not revalidated by show",
                    production_eligibility=False)

    def validate(self, candidate_id):
        stored = self.show(candidate_id)
        validate_schema(stored["content"])
        return dict(candidate_id=candidate_id, checked_at=datetime.now(UTC).isoformat(), **self._check(stored["content"]))

    def list(self, *, query="", kind=None, domain_tag=None, basis=None, limit=50, offset=0):
        if type(limit) is not int or type(offset) is not int or not 1 <= limit <= 100 or not 0 <= offset <= 10000:
            raise ValueError("limit must be 1..100 and offset 0..10000")
        if type(query) is not str or len(query) > 1000:
            raise ValueError("query must be text of at most 1000 code points")
        if kind is not None:
            _enum(kind, "kind", KINDS)
        if basis is not None:
            _enum(basis, "basis", BASES)
        if domain_tag is not None:
            _text(domain_tag, "domain_tag", 100)
        with closing(self.catalog._connect()) as conn:
            rows = conn.execute("""SELECT id, registered_at, content_json FROM candidates_v1
                WHERE (? IS NULL OR json_extract(content_json,'$.kind')=?)
                AND (? IS NULL OR json_extract(content_json,'$.basis')=?)
                AND (? IS NULL OR EXISTS(SELECT 1 FROM json_each(content_json,'$.domain_tags') WHERE value=?))
                AND (instr(casefold(json_extract(content_json,'$.title')),casefold(?))>0
                     OR instr(casefold(json_extract(content_json,'$.statement')),casefold(?))>0)
                ORDER BY registered_at,id LIMIT ? OFFSET ?""",
                (kind, kind, basis, basis, domain_tag, domain_tag, query, query, limit + 1, offset)).fetchall()
        results = []
        for row in rows[:limit]:
            c = json.loads(row["content_json"])
            results.append(dict(id=row["id"], registered_at=row["registered_at"], kind=c["kind"], title=c["title"],
                                basis=c["basis"], domain_tags=c["domain_tags"], production_eligibility=False))
        return dict(candidates=results, limit=limit, offset=offset, has_more=len(rows)>limit,
                    next_offset=offset+len(results) if len(rows)>limit and offset+len(results)<=10000 else None,
                    offset_limit_reached=len(rows)>limit and offset+len(results)>10000)
