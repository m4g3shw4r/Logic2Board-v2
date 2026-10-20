# Exact MPN lookup and selection

`PartAggregator.find_part_by_mpn`, its module-level wrapper, and the public
`src.sourcing.find_part_by_mpn` export return `list[PartCandidate]`.

## Comparison and offers

The request must be a nonblank string. Invalid requests raise `ValueError` before
provider search. The module-level wrapper also validates before provider setup.
Comparison removes surrounding whitespace and ignores ASCII letter case only.
It preserves internal whitespace, punctuation, hyphens, slashes, digits, suffixes,
and non-ASCII characters. It uses no prefix, family, fuzzy, transliteration,
Unicode case folding, or Unicode compatibility normalization.

For example, ` LM358 ` can match `lm358`. `LM358` does not match `NE555`, `LM358A`,
`LM-358`, or `LM 358`. A suffix does not match a different suffix.

Every returned exact candidate row remains separate, including literal duplicates.
Manufacturer, package code, reported pin count, supplier and supplier ID, stock,
minimum order quantity, all price breaks, datasheet URL, lifecycle, parameters,
and other metadata remain as supplied. Missing metadata stays unknown. Results
sort by descending stock. Ties retain provider insertion order and each provider's
result order. There is no cross-supplier stock, price, or document merging.
No exact match returns an empty list, without a fuzzy fallback. Provider failures
retain the existing aggregator diagnostics while successful providers may return
exact offers. Lookup is limited to the provider results requested by the existing
search interface; an empty list does not prove global unavailability.

`search_all` and MCP `search_components` remain keyword searches and can return
broader results. CLI query classification is unchanged: a query containing a digit
and no space uses exact lookup when no provider is specified. Provider-specific
and ordinary keyword searches remain separate. Blank/invalid CLI input uses the
existing stderr/exit-2 error handling. MCP invalid exact input returns the existing
list containing an error dictionary. CLI JSON and MCP preserve complete offer
fields. CLI exact text includes manufacturer, supplier ID, package, and pin count.

## Callers selecting one identity

Fresh selection first requires a nonblank manufacturer and package code. These
reported strings must agree literally across exact offers. No manufacturer alias,
case equivalence, package equivalence, or package inference is introduced. Reported
pin counts must also agree: unknown does not agree with known. If all counts are
unknown, they remain unknown; agreement of manufacturer and package does not
establish a pinout. This deliberately conservative policy may reject offers that
would need separate manufacturer/package evidence to reconcile.

- A BOM line with an explicit MPN remains unresolved when no exact offer can be
  selected. The report retains the requested MPN, adds the references to `missing`,
  and explains the lookup or ambiguity in notes. It never replaces that MPN with
  a value/package result. Compatible exact offers retain the existing supplier
  ranking. `generate_bom(strict=True)` still reports missing MPNs without raising
  for an ordinary unresolved lookup; CLI strict mode still refuses a missing
  report. The existing strict distributor-error behavior remains unchanged.
- A line with no supplied MPN may retain the existing value/package suggestion and
  its verification note. Out-of-stock alternatives remain labeled suggestions;
  they do not replace the selected identity or satisfy an exact lookup.
- Fresh MPN library acquisition raises the existing `SourcingError` for missing or
  conflicting identity metadata before downloading or generating assets. Multiple
  compatible exact offers retain the existing LCSC preference. Secondary LCSC-code
  resolution must match both the requested MPN and selected identity.
- Fresh datasheet acquisition filters every catalog and supplier-code result by
  exact MPN, then checks identity agreement before HTTP. It returns `None` for
  ambiguity. The optional keyword-only `expected_candidate` constrains a fresh
  lookup to an acquisition caller's selected identity; conflict raises
  `SourcingError` so acquisition cannot continue to asset generation. Existing
  documents are returned unchanged, without a new verification claim.

## Qualification and remaining limits

An exact text match is a catalog result. Agreement between reported offers permits
selection within this flow; it is not component verification or approval. R2a does
not establish manufacturer/package equivalence, pinouts, geometry, dimensions,
ratings, datasheet revision/applicability, safe generic profiles, provider accuracy,
or fabrication qualification. Tests use synthetic metadata and mocked boundaries;
they are not manufacturer evidence or live distributor validation.

The library index still uses MPN as its primary key and case-insensitive lookup.
Library hits are returned before fresh sourcing unless forced. Datasheet/extraction
paths remain MPN-based, and existing files are reused without identity or revision
verification. Sourcing cache schemas are unchanged. These identity limitations
require separate work. A lookup that finds no candidate may still follow the
existing unqualified skeleton-generation path; it is not a sourced identity.
Downloader redirects, parser isolation, size limits, document revisions, and
applicability verification remain separate work.

R1 fabrication release remains unconditionally closed. The future target remains
“software-qualified hardware design flow, without physical validation.” Physical
validation is outside that claim and was not performed here.
