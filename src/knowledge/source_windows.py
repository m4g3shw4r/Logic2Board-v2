"""K6 replayable PDF views. No parser state or engineering interpretation."""
from contextlib import closing
import hashlib
import json

VERSION = "pdf-source-window-v1"
POLICY = dict(target_pages=16, combined_units=20, text_chars=65536,
              allocation="target-ascending-then-context-nearest-before-ties-v1")
CONTEXT = dict(parser_state="unknown", context_completeness="unknown",
               engineering_applicability="unknown", limitations=[
    "Conditions may originate outside the window",
    "Cross-page paragraphs may continue",
    "Figures, tables and reading order may be absent or damaged",
    "Neighboring pages are visible evidence, not verified parser state",
    "Text access completion is not semantic or knowledge completeness"])


def source_window(navigation, document_id, *, extraction_id, page_start, page_end,
                  context_before=1, context_after=1, max_chars=65536):
    """Select physical pages from an existing explicit successful PDF extraction.

    Targets consume the budget first in ascending order, then context nearest
    the target (before wins distance ties). Output always uses physical order.
    Even pages receiving zero characters retain their status and exact [0,0)
    representation, marked incomplete unless their stored text is empty.
    """
    if not extraction_id:
        raise ValueError("Explicit extraction_id required")
    if any(type(v) is not int for v in (page_start, page_end, context_before, context_after, max_chars)):
        raise ValueError("Window coordinates and budgets must be integers")
    if not 1 <= page_start <= page_end or page_end - page_start + 1 > POLICY["target_pages"]:
        raise ValueError("Target requires 1..16 physical pages in ascending order")
    if not 0 <= context_before <= 2 or not 0 <= context_after <= 2:
        raise ValueError("Context must be 0..2 pages on either side")
    if not 1 <= max_chars <= POLICY["text_chars"]:
        raise ValueError("max_chars must be 1..65536")
    extraction, _ = navigation._select(document_id, extraction_id)
    if extraction["status"] != "success":
        raise ValueError("Successful extraction required")
    if extraction["context"]["format"] != ".pdf":
        raise ValueError("Source windows support PDF physical pages only; text-line navigation unsupported")
    navigation.verify_original(document_id, extraction_id)
    total = extraction["coverage"]["total_units"]
    if page_end > total:
        raise ValueError("Physical page out of range")
    targets = list(range(page_start, page_end + 1))
    before = list(range(page_start - context_before, page_start))
    after = list(range(page_end + 1, page_end + context_after + 1))
    requested_context = before + after
    available_context = [p for p in requested_context if 1 <= p <= total]
    unavailable = [dict(page=p, reason="document-start" if p < 1 else "document-end")
                   for p in requested_context if p < 1 or p > total]
    selected = sorted(targets + available_context)
    if len(selected) > POLICY["combined_units"]:
        raise ValueError("Combined window exceeds 20 units")
    priority = targets + sorted(available_context,
        key=lambda p: (page_start - p if p < page_start else p - page_end, p))
    units, remaining = [], max_chars
    with closing(navigation.catalog._connect()) as conn:
        # Composite primary key supplies indexed range/point selection. No prefix
        # replay, all-unit loading, full-page transfer, or PDF parsing occurs.
        conn.execute("BEGIN")
        rows = conn.execute(
            "SELECT unit, length(text) AS chars, status, printed_label, instr(text,char(0)) AS nul "
            "FROM navigation_v1_units WHERE extraction_id=? AND unit BETWEEN ? AND ? ORDER BY unit",
            (extraction_id, selected[0], selected[-1])).fetchall()
        if [r["unit"] for r in rows] != selected:
            raise ValueError("Stored source unit missing")
        metadata = {r["unit"]: r for r in rows}
        for page in priority:
            row = metadata[page]
            if row["nul"]:
                raise ValueError("Stored source contains unsupported NUL text")
            size = min(remaining, row["chars"])
            text = conn.execute(
                "SELECT substr(text,1,?) FROM navigation_v1_units WHERE extraction_id=? AND unit=?",
                (size, extraction_id, page)).fetchone()[0]
            if len(text) != size:
                raise ValueError("Stored source slice length mismatch")
            remaining -= size
            locator = navigation._locator(extraction, dict(unit=page), 0, size)
            complete = size == row["chars"]
            units.append(dict(page=page, role="target" if page in targets else "context",
                context_side=None if page in targets else "before" if page < page_start else "after",
                text=text, locator=locator, page_status=row["status"], printed_label=row["printed_label"],
                total_chars=row["chars"], returned_chars=size, access_complete=complete,
                text_availability="stored-no-text" if row["status"] == "no-text" else "stored-text",
                structure=dict(physical_page_preserved=True, text_lines="stored LF boundaries preserved",
                    starts_at_page_start=True, ends_at_page_end=complete,
                    trailing_line_partial=not complete and (not text or not text.endswith("\n")),
                    cross_page_continuity="unknown"),
                continuation=None if complete else dict(locator=dict(locator, start=size, end=row["chars"]),
                    operation="read", max_chars=16000,
                    meaning="Exact remaining page range; read may require multiple bounded slices"),
                text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest()))
    units.sort(key=lambda u: u["page"])
    def access(role):
        subset = [u for u in units if u["role"] == role]
        return dict(complete=all(u["access_complete"] for u in subset),
                    returned_pages=[u["page"] for u in subset],
                    complete_pages=[u["page"] for u in subset if u["access_complete"]],
                    incomplete_pages=[u["page"] for u in subset if not u["access_complete"]])
    policy = dict(POLICY, text_chars=max_chars, context_before=context_before, context_after=context_after)
    selection = dict(page_start=page_start, page_end=page_end,
                     requested_target_pages=targets, requested_context_pages=requested_context)
    identity = dict(service_version=VERSION, extraction_id=extraction_id, selection=selection, policy=policy,
                    spans=[{k: u[k] for k in ("locator", "role", "page_status", "total_chars", "text_sha256")} for u in units])
    window_id = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()
    result = dict(service_version=VERSION, window_id=window_id, document_id=document_id,
                  extraction_id=extraction_id, format=".pdf", selection=selection, policy=policy,
                  total_physical_pages=total, units=units, target_access=access("target"),
                  context_access=dict(access("context"), scope="existing requested neighbors",
                      all_requested_neighbors_available=not unavailable),
                  unavailable_context=unavailable, context_contract=CONTEXT,
                  availability=dict(text="per-unit stored extraction status; empty pages are present",
                      structure="physical pages and existing LF lines only; fidelity unknown"),
                  resources=dict(units_accessed=len(units), characters_accessed=max_chars-remaining,
                      truncated=any(not u["access_complete"] for u in units),
                      reason="text_chars" if any(not u["access_complete"] for u in units) else None))
    navigation.verify_original(document_id, extraction_id)
    return result
