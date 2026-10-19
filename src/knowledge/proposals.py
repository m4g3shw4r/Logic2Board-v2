"""Bounded deterministic proposals; all expressions and limits are inert text."""
import math
import hashlib
import json
import re
import sqlite3
import time

from .navigation import Navigation
from .candidates import Candidates, canonical, validate_schema

PRODUCER = dict(type="automated", name="l2b-bounded", version="1")
LIMITS = dict(units=32, chars=65536, lines=2048, line_chars=512,
              proposals=16, observations=32, seconds=10, output_bytes=131072)
LIMITATIONS = ["Synthetic grammar coverage is not textbook accuracy or knowledge coverage",
              "Unknown basis, applicability, variable meanings and complete surrounding context",
              "No mathematics, units, engineering authority or semantic validity established",
              "No procedures, failure modes, tables, figures, OCR or complex notation",
              "Zero proposals does not mean no engineering knowledge; K2 fidelity limits remain"]
SYMBOL = r"[^\W\d_]\w{0,31}"
ATOM = re.compile(SYMBOL + r"|[0-9]+(?:\.[0-9]+)?|[()+*/-]", re.UNICODE)
FORMULA = re.compile(r"(" + SYMBOL + r")[ \t]*=[ \t]*(.+)")
BOUND = re.compile(r"([^\W\d_][\w \t]{0,63}?)[ \t]+(must[ \t]+not[ \t]+exceed|shall[ \t]+be[ \t]+at[ \t]+least)[ \t]+([+-]?[0-9]+(?:\.[0-9]+)?)(?:[ \t]+([^\W\d_][^\W\d_ /]{0,15}(?:/[^\W\d_]{1,8})?))?\.?", re.I)
UNSAFE = re.compile(r"\b(if|when|unless|provided|assuming|example|may|might|can|typically|typical|maximum|absolute|not|required|see|table|figure|section|except|only|quote|hypothetical|recommended|usually|normally|generally|suppose|consider)\b", re.I)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def symbol(text):
    return bool(text) and text[0].isalpha() and all(c.isalpha() or c in "0123456789_" for c in text)


def expression(text):
    # Small token/state recognizer; never parses or executes Python/mathematics.
    pos, atoms, depth, need = 0, 0, 0, True
    previous_symbol = False
    while pos < len(text):
        if text[pos] in " \t":
            pos += 1
            continue
        match = ATOM.match(text, pos)
        if not match:
            return False
        token = match.group(); pos = match.end()
        if token == "(":
            if not need or previous_symbol:
                return False
            depth += 1
            if depth > 4:
                return False
            previous_symbol = False
        elif token == ")":
            if need or depth == 0:
                return False
            depth -= 1; previous_symbol = False
        elif token in ("+", "-", "*", "/"):
            if need and token != "-":
                return False
            need = True; previous_symbol = False
        else:
            if not need:
                return False
            if not (token[0] in "0123456789" or symbol(token)):
                return False
            atoms += 1
            if atoms > 32:
                return False
            need = False; previous_symbol = True
    return atoms > 0 and not need and depth == 0


def recognize(line):
    """Return kind/payload or abstain. Context is enforced separately."""
    if len(line) > LIMITS["line_chars"] or line.startswith((" ", "\t")):
        return None
    text = line.rstrip("\n").rstrip(" \t")
    match = BOUND.fullmatch(text)
    if match:
        quantity, operator, limit, units = match.groups()
        if UNSAFE.search(quantity) or units is not None and UNSAFE.search(units) or not all(c.isalpha() or c in "0123456789_ \t" for c in quantity) or units is not None and not all(c.isalpha() or c == "/" for c in units):
            return None
        return "constraint", dict(quantity=quantity, operator=operator, limit=limit, units=units)
    match = FORMULA.fullmatch(text)
    if match and symbol(match[1]) and not UNSAFE.search(text) and expression(match[2]):
        return "formula", dict(expression=match[2], variables=[dict(symbol=match[1], meaning=None, units=None)], output_quantity=None)
    return None


class Proposals:
    def __init__(self, library_dir):
        self.library_dir = library_dir
        self.navigation = Navigation(library_dir)

    def propose(self, document_id, *, extraction_id, page_start=None, page_end=None,
                line_start=None, line_end=None, store=False, limits=None):
        policy = dict(LIMITS)
        if limits:
            for key, value in limits.items():
                if key not in policy or type(value) not in (int, float) or not math.isfinite(value) or value <= 0 or value > policy[key] or key != "seconds" and type(value) is not int:
                    raise ValueError("Limits may only lower positive policy defaults")
            policy.update(limits)
        if not extraction_id:
            raise ValueError("Explicit extraction_id required")
        if any(type(v) is not str or not re.fullmatch(r"[0-9a-f]{64}", v) for v in (document_id, extraction_id)):
            raise ValueError("Document/extraction IDs must be full lowercase SHA-256")
        if policy["output_bytes"] < 32768:
            raise ValueError("Output budget must be at least 32768 bytes")
        for value in (page_start, page_end, line_start, line_end):
            if value is not None and (type(value) is not int or value < 1):
                raise ValueError("Range coordinates must be positive integers")
        if (page_start is None) != (page_end is None) or (line_start is None) != (line_end is None):
            raise ValueError("Supply both range endpoints")
        if page_start is not None and line_start is not None:
            raise ValueError("Pages and lines are mutually exclusive")
        if page_start is not None and not page_start <= page_end <= LIMITS["units"] or line_start is not None and not line_start <= line_end <= LIMITS["lines"]:
            raise ValueError("Requested range exceeds policy (pages 1..32, lines 1..2048)")
        started = time.perf_counter()
        report = dict(document_id=document_id, extraction_id=extraction_id, producer=dict(PRODUCER),
                      limits=dict(policy), requested=dict(page_start=page_start, page_end=page_end, line_start=line_start, line_end=line_end),
                      inspected=[], units_inspected=0, characters_inspected=0, lines_inspected=0,
                      proposals=[], proposed=0, created=0, reused=0, stored=[], unconfirmed_storage=None, observations=[],
                      observations_omitted=0, status="completed", limit_stopped=False,
                      limit_reason=None, continuation=None, stopping_position=None, empty_units_inspected=[], limitations=list(LIMITATIONS), production_eligibility=False)
        def deadline():
            if time.perf_counter() - started > policy["seconds"]:
                raise TimeoutError("Processing duration exceeded; scan not completed")
        def partial(reason, position):
            report.update(status="partial", limit_stopped=True, limit_reason=reason, stopping_position=position,
                          continuation=position if reason in ("proposals", "output_bytes") else None)
        def observe(position, reason):
            if len(report["observations"]) < policy["observations"]:
                report["observations"].append(dict(position=position, reason=reason))
            else:
                report["observations_omitted"] += 1
        try:
            self.navigation.verify_original(document_id, extraction_id); deadline()
            source = self.navigation.source_units(document_id, extraction_id, max_units=policy["units"], max_chars=policy["chars"])
            report["source_characters_accessed"] = sum(len(u["text"]) for u in source["units"])
            report["source_units_accessed"] = len(source["units"])
            pdf = source["format"] == ".pdf"
            if pdf and line_start is not None or not pdf and page_start is not None:
                raise ValueError("PDF requires page selection; text requires line selection")
            if page_end is not None and page_end > source["total_units"]:
                raise ValueError("Physical page out of range")
            fence, blocked, stop = None, False, False
            for unit in source["units"]:
                deadline()
                if page_end is not None and unit["unit"] > page_end:
                    break
                report["units_inspected"] += 1
                text = unit["text"]
                if not text:
                    report["empty_units_inspected"].append(unit["unit"])
                # LF alone defines coordinates, including Unicode line separators as text.
                lines = text.split("\n")
                lines = [v + "\n" for v in lines[:-1]] + ([lines[-1]] if lines[-1] else [])
                offset = 0
                for index, raw in enumerate(lines):
                    number = index + 1
                    position = dict(unit=unit["unit"], line=number, start=offset)
                    if not pdf and line_end is not None and number > line_end:
                        break
                    deadline()
                    if report["lines_inspected"] >= policy["lines"]:
                        partial("lines", position); stop=True; break
                    if unit["truncated"] and index == len(lines)-1 and not raw.endswith("\n"):
                        partial("source_chars_or_units", position); stop=True; break
                    begin = offset; offset += len(raw)
                    report["lines_inspected"] += 1; report["characters_inspected"] += len(raw)
                    report["inspected"].append(dict(unit=unit["unit"], line_start=number, line_end=number, start=begin, end=offset))
                    # Compress inspected coordinates into contiguous ranges per unit.
                    if len(report["inspected"]) > 1 and report["inspected"][-2]["unit"] == unit["unit"]:
                        last=report["inspected"].pop(); report["inspected"][-1].update(end=last["end"], line_end=number)
                    selected = (page_start is None or unit["unit"] >= page_start) and (line_start is None or number >= line_start)
                    content = raw.rstrip("\n").rstrip(" \t")
                    marker = FENCE.fullmatch(content) if len(content) <= policy["line_chars"] else None
                    if fence:
                        if marker and marker[1][0] == fence[0] and len(marker[1]) >= fence[1] and not marker[2].strip():
                            fence = None
                        if selected: observe(position, "fenced code unsupported")
                        continue
                    if marker:
                        fence = (marker[1][0], len(marker[1])); blocked = True
                        if selected: observe(position, "fenced code unsupported")
                        continue
                    if content in ("# Formulas", "# Constraints"):
                        # A neutral heading never erases an earlier qualification.
                        continue
                    if not content.strip():
                        continue
                    before_blank = index == 0 or not lines[index-1].strip()
                    after_blank = index+1 == len(lines) and not unit["truncated"] or index+1 < len(lines) and not lines[index+1].strip()
                    recognized = recognize(raw) if len(raw) <= policy["line_chars"] else None
                    # Inspect the next nonblank line within a small context window.
                    # Unknown following prose may qualify the current statement.
                    following = next((v for v in lines[index+1:index+5] if v.strip()), None)
                    context_ambiguous = following is not None and following.strip() not in ("# Formulas", "# Constraints") and recognize(following) is None
                    if blocked or context_ambiguous or not before_blank or not after_blank or not recognized:
                        blocked = True
                        if selected: observe(position, "unsupported or ambiguous text/context; no absence-of-knowledge inference")
                        continue
                    if not selected:
                        continue
                    if len(report["proposals"]) >= policy["proposals"]:
                        partial("proposals", position); stop=True; break
                    kind, payload = recognized
                    loc = dict(document_id=document_id, extraction_id=extraction_id, start=begin, end=offset)
                    if pdf: loc["page"] = unit["unit"]
                    else: loc.update(line_start=number, line_end=number)
                    candidate = dict(schema_version="candidate-v1", kind=kind, title="Source " + kind + " proposal",
                        statement=content, domain_tags=[], basis="unknown",
                        applicability=dict(scope="unknown", conditions=[], unknown_conditions=[dict(text="Applicability and surrounding qualifications are not established")]),
                        assumptions=[], unresolved=[dict(text="Pattern recognition only; meanings, authority, complete context and mathematical validity unresolved", evidence_refs=[0])],
                        evidence=[dict(locator=loc, quote=raw)], producer=dict(PRODUCER), payload=payload)
                    validate_schema(candidate)
                    self.navigation.resolve_exact(loc, raw); deadline()
                    item=dict(candidate=candidate, matched_span=dict(loc, end=begin+len(content)), production_eligibility=False)
                    report["proposals"].append(item)
                    if len(json.dumps(report, ensure_ascii=True, indent=2).encode("ascii")) + 16384 > policy["output_bytes"]:
                        report["proposals"].pop(); partial("output_bytes", position); stop=True; break
                if stop: break
            if not pdf and line_end is not None and not source["partial"] and line_end > len(lines):
                raise ValueError("Line range out of range")
            if source["partial"] and report["status"] == "completed" and not (page_end is not None and page_end <= source["units"][-1]["unit"] and not source["units"][-1]["truncated"]) and not (line_end is not None and report["lines_inspected"] >= line_end):
                partial(source["limit_reason"], dict(unit=source["units"][-1]["unit"], start=len(source["units"][-1]["text"])))
            # Entire bounded batch is checked before the first insertion.
            for item in report["proposals"]:
                validate_schema(item["candidate"])
                for evidence in item["candidate"]["evidence"]:
                    self.navigation.resolve_exact(evidence["locator"], evidence["quote"])
                deadline()
            self.navigation.verify_original(document_id, extraction_id); deadline()
            report["proposed"] = len(report["proposals"])
            if store:
                service = Candidates(self.library_dir)
                for item in report["proposals"]:
                    deadline()
                    report["unconfirmed_storage"] = dict(
                        id=hashlib.sha256(canonical(item["candidate"]).encode("ascii")).hexdigest(),
                        outcome="unknown if add fails; may already be persisted; inspect/validate this identity")
                    result = service.add(item["candidate"])
                    report["unconfirmed_storage"] = None
                    report["stored"].append(dict(id=result["candidate"]["id"], created=result["created"]))
                    report["created" if result["created"] else "reused"] += 1
            self.navigation.verify_original(document_id, extraction_id); deadline()
        except (ValueError, OSError, sqlite3.Error) as error:
            report.update(status="operational_failure", error=str(error)[:500], continuation=None)
            if isinstance(error, TimeoutError):
                report.update(limit_stopped=True, limit_reason="seconds")
            report["proposed"] = len(report["proposals"])
        report["unsupported_ambiguous_observations"] = len(report["observations"]) + report["observations_omitted"]
        # Detail omission never removes proposals or acknowledged storage IDs.
        # The reserved envelope bounds ranges, IDs, errors and all fixed fields.
        while report["observations"] and len(json.dumps(report, ensure_ascii=True, indent=2).encode("ascii")) + 1 > policy["output_bytes"]:
            report["observations"].pop()
            report["observations_omitted"] += 1
        return report
