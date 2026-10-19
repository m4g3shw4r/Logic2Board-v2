"""Document extensions shared by registration and extraction (not validation)."""
SUPPORTED_EXTENSIONS = {
    ".pdf", ".epub", ".md", ".markdown", ".txt", ".rst", ".org", ".html", ".htm"
}

# Navigation eligibility is deliberately narrower than registration eligibility.
NAVIGATION_EXTENSIONS = frozenset({".pdf", ".md", ".markdown", ".txt"})
