import re
from pathlib import Path
from .models import DesignProposal, RuleCheck
from src.knowledge.search import search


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
    "current", "voltage", "distance", "placement"
]


def extract_and_check_rules(proposal: DesignProposal, kb_db_path: str = "data/knowledge.db"):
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

    # Deduplicate by (book_title, page_number)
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
                checks.append(RuleCheck(
                    status="WARN",
                    description=sentence,
                    citation=f"{book_title} p.{page_number}"
                ))

    if not checks:
        checks.append(
            RuleCheck(status="DEFERRED", description="No extractable design rules found in KB for this topology", citation=None)
        )

    proposal.rule_checks = checks

