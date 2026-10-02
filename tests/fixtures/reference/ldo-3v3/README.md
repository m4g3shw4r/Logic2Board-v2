# 5 V to 3.3 V reference evidence

This directory contains a source-backed benchmark manifest, not an accepted
BOM or manufacturing design. The manifest is deliberately incomplete until a
native schematic, actual footprint bytes, and independent electrical review are
bound to the same requirements hash.

The proposed identities and source observations come from the retained local
research performed on 2026-09-09:

- U1: Texas Instruments TLV75533PDBVR
- C1/C2: TDK C3216X7R1H106K160AC
- J1/J2/J3: Würth Elektronik 61300211121

The TDK bias and thermal assumptions remain provisional. Nominal capacitance,
library footprint identity, or a successful structural validator result does
not establish effective capacitance, board thermal performance, or
manufacturing readiness.

Source files supplied by a user or retrieved during research must remain
outside source control. URLs and provenance in `parts.json` are references,
not permission to download or redistribute source documents.
