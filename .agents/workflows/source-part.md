---
name: source-part
description: Finds and compares components across distributors with stock, pricing, and KiCad asset conversion
arguments:
  - name: mpn_or_keywords
    description: Manufacturer Part Number or search terms (e.g. STM32F401, 100nF 0402)
    required: true
  - name: min_stock
    description: Minimum distributor inventory count (optional, default 10)
    required: false
---

# Workflow: `/source-part`

## Purpose
Search, compare, and procure electronic components across configured distributors (LCSC, Digi-Key, Mouser, Octopart), inspect inventory depth, compare price breaks, and automatically retrieve and convert symbol/footprint CAD assets into the local KiCad project.

## Arguments
- `mpn_or_keywords`: Target part number, series, or parametric description.
- `min_stock`: Minimum acceptable stock level across distributors (defaults to 10).

## Step-by-Step Instructions

1. **Query Multi-Distributor Inventories**:
   - Run unified search across all active providers:
     `search_components(keywords="<mpn_or_keywords>", max_results=10, min_stock=<min_stock>)`
   - If exact MPN is known, also run exact MPN query:
     `find_part_by_mpn(mpn="<mpn_or_keywords>")`

2. **Evaluate & Rank Candidates**:
   - Compare candidates across key criteria:
     - Stock availability and distributor lead time.
     - Unit pricing at required prototype and production quantities.
     - JLCPCB Basic status (prefer Basic parts for Asian manufacturing).
     - Package type and pin count compatibility with design footprint.

3. **Present Comparison Table**:
   - Render a formatted markdown table comparing:
     - MPN & Manufacturer
     - Package / Case
     - Stock (LCSC, Digi-Key, Mouser)
     - Unit Price ($1 / $10 / $100)
     - JLCPCB Basic / Extended Flag
     - Datasheet Link

4. **Convert CAD Assets (Optional/On Request)**:
   - If an LCSC part is selected, retrieve and convert native KiCad symbol and footprint:
     `fetch_and_convert_part(lcsc_code="<selected_lcsc_code>", output_dir="libs")`
   - Verify that generated `.kicad_sym` and `.kicad_mod` files exist and are syntactically valid.

## Tool Calls
- `search_components`
- `find_part_by_mpn`
- `fetch_and_convert_part`

## Success Criteria
- Valid in-stock component identified matching electrical specifications.
- Clear comparative pricing and availability breakdown presented to the user.
- Symbol and footprint files converted into project `libs/` without syntax errors.

## Failure Handling
- **No Stock Across Providers**: Query broader parametric keywords or recommend nearest alternative package/rating.
- **Provider API Timeout/Error**: Inform user of unavailable provider while presenting results from active providers captured in `errors` dictionary.
- **Asset Fetch Failure**: Recommend using KiCad 10 standard library symbols/footprints for standard packages (SOIC, QFP, 0603).
