# `library` — Local Component Library Store

The `library/` directory houses the local, persistent component library managed by `src.library.manager` and populated via `l2b lib-acquire`.

---

## Directory Structure

```
library/
├── symbols/<Manufacturer>/<MPN>.kicad_sym          # KiCad v6+ symbol libraries
├── footprints/<PackageFamily>.pretty/<pkg>.kicad_mod # KiCad v6+ footprint land patterns
├── datasheets/<MPN>.pdf                            # Cached PDF manufacturer datasheets
├── extracted/<MPN>.json                            # Extracted pinout tables and specs
├── skeletons/<MPN>.kicad_sym                       # Placeholder symbols awaiting human review
├── index.db                                        # Fast SQLite lookup cache (gitignored)
└── manifest.json                                   # Tracked provenance manifest (in git)
```

---

## Provenance Model

Every component acquired and stored in this library records how it was generated:
- `easyeda`: 100% faithful CAD conversion from EasyEDA API.
- `ipc7351`: Mathematically calculated using IPC-7351 standard land pattern formulas.
- `datasheet_parsed`: Extracted from manufacturer PDF pin tables.
- `skeleton`: Placeholder symbol and footprint requiring designer completion.
- `manual`: Created or edited manually by the engineer.

Components with `skeleton` provenance are loudly labeled in verification reports and CLI listings (`l2b lib-verify`).
