"""Proposer rule extraction and evaluation grounded in textbook knowledge and FactStore.

Combines formal FactStore constraint evaluation with Hybrid RRF textbook rule extraction.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from src.knowledge.search import search
from .models import DesignProposal, RuleCheck

RULE_PATTERNS = [
    r"[^.]*\bmust\b[^.]*\.",
    r"[^.]*\bshould\b[^.]*\.",
    r"[^.]*\bavoid\b[^.]*\.",
    r"[^.]*\bnever\b[^.]*\.",
    r"[^.]*\balways\b[^.]*\.",
]

KEYWORDS = [
    "cap", "capacitor", "inductor", "resistor", "via",
    "trace", "ground", "plane", "mm", "%", "saturation",
    "current", "voltage", "distance", "placement", "loop",
    "inductance", "vrm", "noise", "ripple", "thermal",
]


def extract_rules_for_proposal(
    proposal: DesignProposal,
    spec: Any | None = None,
    kb_db_path: str = "data/knowledge.db",
    facts_path: str = "books/_facts_seed.yaml",
) -> None:
    """Extract and check grounded rules from FactStore and hybrid knowledge base retrieval.

    1. Evaluates FactStore facts matching the proposal's topology or domain.
    2. Queries data/knowledge.db with hybrid RRF retrieval using expanded topology keywords.
    """
    checks: list[RuleCheck] = []
    seen_descriptions: set[str] = set()

    topology = (proposal.topology or "converter").lower()

    # 1. FactStore Grounded Rules
    fpath = Path(facts_path)
    if fpath.exists():
        try:
            from src.knowledge.facts import FactKind
            from src.knowledge.query import FactStore

            store = FactStore.from_yaml(fpath)

            ctx: dict[str, Any] = {"topology": topology}
            if spec:
                if hasattr(spec, "vin") and spec.vin is not None:
                    ctx["vin_v"] = float(spec.vin)
                if hasattr(spec, "vout") and spec.vout is not None:
                    ctx["vout_v"] = float(spec.vout)
                if hasattr(spec, "iout") and spec.iout is not None:
                    ctx["iout_a"] = float(spec.iout)
                if hasattr(spec, "ambient_c") and spec.ambient_c is not None:
                    ctx["ambient_c"] = float(spec.ambient_c)
                else:
                    ctx["ambient_c"] = 25.0

            matched, _, _ = store.applicable(ctx)
            for f in matched:
                book = f.citation.book
                page = f.citation.page
                citation_str = f"{book} p.{page}"

                desc = None
                status = "PASS"
                if f.kind == FactKind.CONSTRAINT:
                    q = f.payload.get("quantity", "")
                    op = f.payload.get("op", "")
                    limit = f.payload.get("limit")
                    limit_expr = f.payload.get("limit_expr")
                    lim_str = str(limit) if limit is not None else str(limit_expr)
                    rat = f.payload.get("rationale", "")
                    rat_str = f" ({rat})" if rat else ""
                    desc = f"Rule [{q}]: require {op} {lim_str}{rat_str}"
                    status = "PASS"
                elif f.kind == FactKind.FORMULA:
                    expr = f.payload.get("expr", "")
                    fdesc = f.payload.get("description", "")
                    desc = f"Formula [{expr}]: {fdesc}" if fdesc else f"Formula: {expr}"
                    status = "PASS"
                elif f.kind == FactKind.FAILURE_MODE:
                    trig = f.payload.get("trigger", "")
                    mit = f.payload.get("mitigation", "")
                    desc = f"Failure Mode: {trig}. Mitigation: {mit}"
                    status = "WARN"
                elif f.kind == FactKind.PROCEDURE:
                    steps = f.payload.get("steps", [])
                    s_str = "; ".join(s.get("action", "") for s in steps[:2])
                    desc = f"Procedure: {s_str}"
                    status = "PASS"

                if desc and desc not in seen_descriptions:
                    seen_descriptions.add(desc)
                    checks.append(
                        RuleCheck(
                            status=status,
                            description=desc,
                            citation=citation_str,
                        )
                    )
        except Exception:
            pass

    # 2. Hybrid RRF Retrieval over Textbook Chunks
    db_file = Path(kb_db_path)
    if db_file.exists():
        if topology == "buck":
            keywords = ["buck", "switching regulator", "inductor", "VRM", "decoupling capacitor", "loop inductance", "switching noise"]
        elif topology == "boost":
            keywords = ["boost", "boost converter", "inductor", "switching diode", "output capacitor", "loop area"]
        elif topology == "ldo":
            keywords = ["LDO", "linear regulator", "dropout", "thermal dissipation", "output capacitor ESR", "stability"]
        else:
            keywords = [topology, "voltage regulator", "decoupling capacitor", "loop inductance"]

        queries = [
            f"{topology} {' '.join(keywords[:4])}",
            f"{topology} decoupling capacitor loop inductance",
            f"{topology} design rule",
        ]

        allowed_types = {"CALLOUT_RULE", "EQUATION_BLOCK", "HEURISTIC_PROSE"}
        raw_hits = []
        for q in queries:
            try:
                hits = search(
                    q,
                    db_file,
                    limit=5,
                    min_score=0.0,
                    hybrid=True,
                    allowed_block_types=allowed_types,
                )
                raw_hits.extend(hits)
            except Exception:
                try:
                    hits = search(q, db_file, limit=5, min_score=0.0)
                    raw_hits.extend(hits)
                except Exception:
                    pass

        # Deduplicate hits by (book_title, page_number)
        seen_pages = set()
        unique_hits = []
        for h in raw_hits:
            book = getattr(h, "book_title", "")
            page = getattr(h, "page_number", None)
            key = (book, page)
            if key not in seen_pages:
                seen_pages.add(key)
                unique_hits.append(h)

        # Extract normative sentences
        seen_sentences = set()
        for h in unique_hits:
            text = getattr(h, "text", "")
            book_title = getattr(h, "book_title", "Unknown")
            page_number = getattr(h, "page_number", "?")
            for pattern in RULE_PATTERNS:
                for match in re.finditer(pattern, text, re.IGNORECASE):
                    sentence = match.group(0).strip()
                    if len(sentence) < 15 or len(sentence) > 250:
                        continue
                    norm = " ".join(sentence.lower().split())
                    if norm in seen_sentences:
                        continue

                    def _matches_keywords(s: str) -> bool:
                        s_low = s.lower()
                        for kw in KEYWORDS:
                            if kw == "%":
                                if "%" in s_low:
                                    return True
                            else:
                                if re.search(rf"\b{re.escape(kw)}\b", s_low):
                                    return True
                        return False

                    if not _matches_keywords(sentence):
                        continue

                    seen_sentences.add(norm)
                    if sentence not in seen_descriptions:
                        seen_descriptions.add(sentence)
                        checks.append(
                            RuleCheck(
                                status="WARN",
                                description=sentence,
                                citation=f"{book_title} p.{page_number}",
                            )
                        )

    if not checks:
        checks.append(
            RuleCheck(
                status="DEFERRED",
                description="No extractable design rules found in KB for this topology",
                citation=None,
            )
        )

    proposal.rule_checks = checks


def extract_and_check_rules(
    proposal: DesignProposal,
    kb_db_path: str = "data/knowledge.db",
    spec: Any | None = None,
) -> None:
    """Legacy interface for rule extraction."""
    if spec is not None:
        extract_rules_for_proposal(proposal, spec=spec, kb_db_path=kb_db_path)
        return

    db_path = Path(kb_db_path)
    if not db_path.exists():
        proposal.rule_checks = [
            RuleCheck(status="N/A", description="No extractable design rules found in KB", citation=None)
        ]
        return

    topology = proposal.topology or "converter"
    queries = [
        f"{topology} design rule",
        f"{topology} must",
        f"{topology} should",
        f"{topology} avoid",
    ]

    hits = []
    try:
        for q in queries:
            hits.extend(search(q, db_path, limit=5, min_score=0.5))
    except Exception:
        hits = []

    seen_pages = set()
    unique_hits = []
    for h in hits:
        book = getattr(h, "book_title", "")
        page = getattr(h, "page_number", None)
        key = (book, page)
        if key not in seen_pages:
            seen_pages.add(key)
            unique_hits.append(h)

    checks = []
    seen_sentences = set()
    for h in unique_hits:
        text = getattr(h, "text", "")
        book_title = getattr(h, "book_title", "Unknown")
        page_number = getattr(h, "page_number", "?")
        for pattern in RULE_PATTERNS:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                sentence = match.group(0).strip()
                if len(sentence) < 15 or len(sentence) > 200:
                    continue
                norm = " ".join(sentence.lower().split())
                if norm in seen_sentences:
                    continue

                def _matches_keywords(s: str) -> bool:
                    s_low = s.lower()
                    for kw in KEYWORDS:
                        if kw == "%":
                            if "%" in s_low:
                                return True
                        else:
                            if re.search(rf"\b{re.escape(kw)}\b", s_low):
                                return True
                    return False

                if not _matches_keywords(sentence):
                    continue

                seen_sentences.add(norm)
                checks.append(
                    RuleCheck(
                        status="WARN",
                        description=sentence,
                        citation=f"{book_title} p.{page_number}",
                    )
                )

    if not checks:
        checks.append(
            RuleCheck(status="DEFERRED", description="No extractable design rules found in KB for this topology", citation=None)
        )

    proposal.rule_checks = checks
