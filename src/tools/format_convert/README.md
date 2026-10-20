# `src/tools/format_convert` — EDA Format Converter Harness

The `format_convert` tool (`l2b-convert`) wraps KiCad's headless CLI capabilities to import third-party EDA files and perform raw format conversions and mechanical exports for unqualified engineering inspection.

---

## Capabilities

1. **Importing Non-KiCad Layouts (`import_board`)**:
   - Supports importing Altium (`.PcbDoc`), Eagle (`.brd`), CADSTAR, P-CAD, and Fabmaster designs into `.kicad_pcb`.
   
2. **Fabrication Packaging (`fab_package`)**:
   - Unavailable pending qualification of the final design and manufacturing artifacts.
   - The API returns `ok=False`, the shared refusal reason in `errors`, and no steps.
   - It does not resolve paths, inspect input, create directories, or write reports.
   - `l2b-convert fab` exits 1 and reports the reason on stderr, even with `--quiet`.

3. **Mechanical 3D Packaging (`mech_package`)**:
   - Exports 3D mechanical CAD files: STEP (`.step`), compressed STEP (`.stpz`), and OpenCASCADE BREP (`.brep`).

4. **Raw Single-Format Export (`export_raw`)**:
   - Directly converts `.kicad_pcb` or `.kicad_sch` to DXF, SVG, PDF, VRML, GenCAD, or netlists.

---

## CLI Usage

```bash
# Import an Altium or Eagle board
l2b-convert import board.PcbDoc -o ./kicad_project/

# Export raw Gerbers for inspection, without release approval
l2b-convert export my_board.kicad_pcb --to gerbers -o ./dist/raw-gerbers/

# Export 3D STEP model for mechanical enclosure design
l2b-convert mech my_board.kicad_pcb -o ./dist/mech/

# List supported format choices
l2b-convert formats
```

Raw conversion success means only that the conversion operation completed. It
does not mean the design or manufacturing output is fabrication-qualified. No raw
command grants release approval. Private legacy renderer tests preserve export
coverage without creating a supported release path.
