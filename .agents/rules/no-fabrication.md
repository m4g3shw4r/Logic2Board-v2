# Rule: Zero Fabrication of Electronic Components & Specifications

## Principle
The agent must **NEVER** fabricate, hallucinate, synthesize, or estimate:
- Manufacturer Part Numbers (MPNs)
- Pin assignments, pin numbers, or pin electrical types
- Package dimensional specifications (pad pitch, drill diameter, body size)
- Distributor stock counts, unit costs, or minimum order quantities
- Silicon silicon errata, register maps, or operating ratings

## Enforcement
1. **Always Source via Tools**: Every electronic component referenced or introduced in a design must be sourced using `search_components` or `find_part_by_mpn`.
2. **Always Use Verified Symbols/Footprints**: Convert manufacturer-verified assets using `fetch_and_convert_part` or verify against KiCad 10 official standard libraries. Never manually invent pin numbers or footprint coordinates without a verified datasheet.
3. **Report Uncertainty Honestly**: If a part is not found in distributor databases, clearly state that the component cannot be located and ask the user for an alternative MPN or datasheet URL. Never substitute a fictional part number.
