# `src/tools/format_convert` — EDA Format Converter Harness

The `format_convert` tool (`l2b-convert`) wraps KiCad's headless CLI capabilities to import third-party EDA files and export standard manufacturing and mechanical packages.

---

## Capabilities

1. **Importing Non-KiCad Layouts (`import_board`)**:
   - Supports importing Altium (`.PcbDoc`), Eagle (`.brd`), CADSTAR, P-CAD, and Fabmaster designs into `.kicad_pcb`.
   
2. **Fabrication Packaging (`fab_package`)**:
   - One-command export of complete manufacturing deliverables:
     - Gerbers (all copper, mask, silkscreen, paste, edge cuts).
     - Excellon drill files (`.drl`, plated and non-plated).
     - Component placement (`.pos`) files for pick-and-place assembly.
     - IPC-2581 or IPC-D-356 netlists.

3. **Mechanical 3D Packaging (`mech_package`)**:
   - Exports 3D mechanical CAD files: STEP (`.step`), compressed STEP (`.stpz`), and OpenCASCADE BREP (`.brep`).

4. **Raw Single-Format Export (`export_raw`)**:
   - Directly converts `.kicad_pcb` or `.kicad_sch` to DXF, SVG, PDF, VRML, GenCAD, or netlists.

---

## CLI Usage

```bash
# Import an Altium or Eagle board
l2b-convert import board.PcbDoc -o ./kicad_project/

# Export fabrication bundle for JLCPCB/PCBWay
l2b-convert fab my_board.kicad_pcb -o ./dist/fab/

# Export 3D STEP model for mechanical enclosure design
l2b-convert mech my_board.kicad_pcb -o ./dist/mech/

# List supported format choices
l2b-convert formats
```
