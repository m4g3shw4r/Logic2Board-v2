# Component Library

The Autonomous Component Library Manager stores datasheets, parsed component JSON data, generated KiCad symbols, and generated KiCad footprints.

## Provenance Tiers
1. `easyeda` - Footprint/Symbol fetched from LCSC/EasyEDA.
2. `ipc7351` - Footprint generated from IPC-7351 formulas.
3. `datasheet_parsed` - Symbol/Footprint generated directly from parsed datasheet dimensions and pin tables.
4. `skeleton` - Fallback standard grid / placeholders generated when data could not be confidently extracted.

## IPC-7351 Formulas used

For Chip passives (0402, 0603, 0805):
- Width = W (nominal W from size, typically +0.1mm tolerance added)
- Height = L * 0.6
- Pad pitch = L * 0.9 (approximate depending on package geometry)

For SOT-23 / SOT-223:
- Pad width ~ 1.0mm - 1.2mm
- Pad height ~ 1.2mm - 2.0mm
- Pitch = standard 0.95mm or 1.9mm for SOT-23, and 2.3mm for SOT-223.
- Row pitch = nominal width + ~1.0mm heel/toe margins.

For SOIC (Gullwing):
- Pad width = 1.5mm
- Pad height = 0.6mm
- Pitch = 1.27mm
- Row pitch = 5.4mm
