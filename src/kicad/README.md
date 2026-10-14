# `src/kicad` — KiCad File I/O, S-Expression Parser & CLI Integration

The `src/kicad` module provides the native interface to KiCad's EDA ecosystem, including low-level S-expression tokenization, AST extraction for schematics and boards, EasyEDA format conversion, and headless invocation of `kicad-cli`.

---

## Architecture & Responsibilities

1. **S-Expression Engine (`sexpr.py`)**:
   - Tokenizes and parses nested S-expression grammar used across all modern KiCad v6/v7/v8/v9 files (`.kicad_sch`, `.kicad_pcb`, `.kicad_sym`, `.kicad_mod`).
   - Supports lossless AST reconstruction, formatting, and serialization.

2. **File Reader & Object Mapper (`reader.py`)**:
   - Parses physical and logical KiCad structures into intermediate representation objects or traversable node trees.
   - Extracts footprints, pad geometries, copper tracks, vias, nets, keepout zones, and edge cut outlines.
   - Provides helper predicates (`children()`, `atoms()`, `find_first()`) for ergonomic tree traversal.

3. **EasyEDA to KiCad Converter (`easyeda_converter.py`)**:
   - Converts EasyEDA JSON component definitions (symbols and land patterns) into valid KiCad native symbols (`.kicad_sym`) and footprints (`.kicad_mod`).
   - Translates pin types, pin directions, graphic primitives (lines, arcs, polygons), text fields, pad sizes, drill shapes, and courtyard clearances.

4. **KiCad CLI Automation (`cli.py`)**:
   - Wraps system `kicad-cli` binaries in headless mode.
   - Executes DRC (`run_pcb_drc`) and ERC (`run_schematic_erc`), parsing violation reports into structured findings.
   - Exports IPC-D-356 and Spice/KiCad netlists (`export_schematic_netlist`).

---

## Key Interfaces

- [`src.kicad.reader.read_file`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/kicad/reader.py): Parses any KiCad S-expression file into an AST node.
- [`src.kicad.sexpr.parse_sexpression`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/kicad/sexpr.py): Tokenizes raw S-expression string into nested `SExpNode` structures.
- [`src.kicad.easyeda_converter.convert_both`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/kicad/easyeda_converter.py): Converts EasyEDA symbol and footprint data into output KiCad files.
- [`src.kicad.cli.run_pcb_drc`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/kicad/cli.py): Executes design rule check on a `.kicad_pcb` layout and returns violations.
