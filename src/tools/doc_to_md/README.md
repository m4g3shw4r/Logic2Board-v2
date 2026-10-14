# `src/tools/doc_to_md` — Document to Markdown with Vision Figure Annotation

The `doc_to_md` tool (`l2b-doc-to-md`) converts engineering documents into structured Markdown text while extracting figures and annotating them using local vision LLMs.

---

## Architecture

- **Extraction (`extract.py`)**: Reads PDF, EPUB, MD, TXT, RST, ORG, and HTML files using `PyMuPDF` / `fitz`. Extracts raster images and bounding box figures.
- **Vision Inference (`vision.py`)**: Interrogates a local Ollama instance (defaulting to `qwen2.5vl:7b`) to categorize figures (`schematic`, `plot`, `layout`, `table`, `pinout`, `photo`) and generate descriptions.
- **Pipeline Orchestrator (`pipeline.py`)**: Emits converted Markdown, saves figure images to a `figures/` directory, and generates `figures.yaml` with provenance and confidence scores.
- **CLI (`cli.py`)**: Provides command-line arguments:
  ```bash
  l2b-doc-to-md input.pdf -o output_dir/
  l2b-doc-to-md input.pdf -o output_dir/ --skip-vision
  ```
