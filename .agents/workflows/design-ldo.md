---
name: design-ldo
description: Designs a low-dropout linear regulator circuit end-to-end (sourcing, symbol/footprint, decoupling, verification)
arguments:
  - name: input_voltage
    description: Input voltage rail (e.g. 5V, 12V)
    required: true
  - name: output_voltage
    description: Target regulated output voltage (e.g. 3.3V)
    required: true
  - name: current
    description: Maximum load current (e.g. 500mA, 1A)
    required: true
---

# Workflow: `/design-ldo`

## Purpose
Design an end-to-end Low-Dropout (LDO) linear voltage regulator subsystem. The workflow performs component selection from live distributor inventories, retrieves and converts KiCad symbols/footprints, queries the knowledge base for stability and decoupling rules, calculates thermal dissipation, and prepares the circuit for layout.

## Arguments
- `input_voltage`: Nominal input supply voltage (e.g. `5V`, `12V`).
- `output_voltage`: Desired regulated output voltage (e.g. `3.3V`, `1.8V`).
- `current`: Expected peak load current (e.g. `500mA`, `1A`).

## Step-by-Step Instructions

1. **Calculate Electrical & Thermal Envelopes**:
   - Compute dropout voltage: $V_{\text{drop}} = V_{\text{in}} - V_{\text{out}}$.
   - Compute power dissipation: $P_D = (V_{\text{in}} - V_{\text{out}}) \times I_{\text{load}}$.
   - Check thermal feasibility: If $P_D > 1.5\text{ W}$, evaluate heatsink or thermal via requirements; warn user if buck regulator is recommended.

2. **Research Stability & Decoupling Guidelines**:
   - Query the knowledge base for LDO ESR and capacitor placement guidelines:
     `search_knowledge_base("LDO regulator output capacitor ESR stability", limit=3)`
   - Note minimum output capacitance and required ESR boundaries.

3. **Source Regulator IC**:
   - Search distributors for suitable LDO regulators:
     `search_components("LDO regulator " + output_voltage, max_results=10, min_stock=100)`
   - Prioritize JLCPCB Basic parts (e.g. AMS1117-3.3, ME6211, LM1117).
   - Find candidate part by exact MPN:
     `find_part_by_mpn("<selected_mpn>")`

4. **Fetch & Convert CAD Assets**:
   - Convert symbol and footprint from EasyEDA/LCSC into project libraries:
     `fetch_and_convert_part(lcsc_code="<lcsc_code>", output_dir="libs")`

5. **Source Input/Output Decoupling Capacitors**:
   - Source input capacitor ($10\mu\text{F}$ X7R/X5R 0805 or 0603) and output capacitor ($10\mu\text{F}$ - $22\mu\text{F}$ ceramic):
     `search_components("capacitor 10uF 0805", max_results=5, min_stock=500)`

6. **Generate Schematic Netlist / Block**:
   - Structure circuit with regulator IC, input bypass capacitor, output stabilization capacitor, and power flags.
   - Use `src.core.transactions` to save schematic changes.

7. **Verify Design**:
   - If schematic is captured, execute:
     `run_erc(schematic_path="<project_dir>/schematic.kicad_sch")`

## Tool Calls
- `search_knowledge_base`
- `search_components`
- `find_part_by_mpn`
- `fetch_and_convert_part`
- `run_erc`

## Success Criteria
- Valid in-stock regulator selected with adequate voltage and current headroom.
- Thermal dissipation verified within package limits ($T_J < 125^\circ\text{C}$).
- Symbol and footprint files converted into project `libs/` directory.
- Input and output capacitors satisfy datasheet ESR and stability criteria.
- ERC reports 0 errors.

## Failure Handling
- **Excessive Power Dissipation**: If $P_D > 2.0\text{ W}$, alert the user and suggest switching to a synchronous buck converter workflow.
- **Stock Depletion**: If preferred IC is out of stock, query alternative footprint-compatible parts using `search_components`.
- **Conversion Error**: If EasyEDA asset is corrupt, fall back to native KiCad 10 standard symbol/footprint libraries (`Regulator_Linear:SOT-223`).
