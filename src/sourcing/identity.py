"""Conservative catalog identity checks, without qualification or alias inference."""

from src.sourcing.base import SourcingError
from src.sourcing.types import PartCandidate

_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def mpn_key(mpn: str) -> str:
    """Return a comparison key with outer whitespace removed and ASCII case ignored.

    Raise ValueError for non-string or blank input. Internal characters, punctuation,
    suffixes, and non-ASCII letters remain distinct. This does not verify identity.
    """
    if not isinstance(mpn, str) or not mpn.strip():
        raise ValueError("MPN must be a non-empty string")
    return mpn.strip().translate(_ASCII_LOWER)


def exact_mpn_candidates(mpn: str, candidates: list[PartCandidate]) -> list[PartCandidate]:
    """Keep original offers matching mpn_key(mpn); reject invalid requests with ValueError."""
    key = mpn_key(mpn)
    return [c for c in candidates if c.mpn.strip() and mpn_key(c.mpn) == key]


def unambiguous_mpn_candidates(mpn: str, candidates: list[PartCandidate]) -> list[PartCandidate]:
    """Return exact offers only when their reported identity permits selection.

    Manufacturer and package must be explicit and literally equal across offers.
    Reported pin counts must agree, including unknown versus known. All-unknown
    pin counts remain unknown. No aliases or package equivalences are inferred.
    Raise SourcingError for incomplete/conflicting identities and ValueError for
    invalid requests. An empty result remains empty. Agreement is not qualification.
    """
    exact = exact_mpn_candidates(mpn, candidates)
    identities = {(c.manufacturer, c.package_code, c.package_pin_count) for c in exact}
    incomplete = any(not c.manufacturer.strip() or not c.package_code.strip() for c in exact)
    if incomplete or len(identities) > 1:
        raise SourcingError(
            f"Ambiguous sourcing identity for {mpn}: manufacturer/package metadata is missing "
            "or manufacturer, package, or reported pin count conflicts. Inspect the supplier "
            "offers and resolve the identity before acquisition or selection."
        )
    return exact
