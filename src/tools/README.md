# `src/tools` — Standalone Utilities & Converters

The `src/tools` package contains auxiliary command-line tools and conversion pipelines that extend the Logic2Board environment.

---

## Subtools

### 1. `doc_to_md` (`l2b-doc-to-md`)
- Converts documents (PDF, TXT, MD, etc.) into structured Markdown while preserving page boundaries and formatting.
- Extracts figures and diagrams, optionally captioning and categorizing them via local vision models (Ollama `qwen2.5vl:7b`).
- Outputs an auditable `figures.yaml` manifest.

### 2. `format_convert` (`l2b-convert`)
- Wraps KiCad CLI native importers and exporters.
- Imports third-party CAD boards (Altium, Eagle, CADSTAR, EasyEDA) into `.kicad_pcb`.
- Exports fabrication packages (Gerber, Excellon drill, IPC-D-356, IPC-2581, POS pick-and-place) and mechanical 3D models (STEP, STPA, BREP).
