# KiCad inspection fixtures

All fixtures are newly authored, synthetic and product-neutral. Parser fixtures are intentionally small and are not round-trip mutation evidence.

- `v10/empty-board.kicad_pcb`: original zero-population regression, unchanged. Although accepted by the local KiCad 10 toolchain, its serialized revision is **20240108 (generation 8 format)**. It has no footprints, tracks, vias, zones or outline, and five layer records.
- `v10/outline-only-board.kicad_pcb`: generation 10 format 20260206, one closed rectangular outline, three layers and zero population. It must never become fabrication-ready.
- `synthetic/pair.kicad_pcb` and `synthetic/pair.net`: one R1 footprint/symbol, two pins/pads, SIGNAL and RETURN nets, one segment, one via and one zone. Zone polygon semantics remain unsupported. The netlist represents an explicit exported snapshot and is provisional against any external schematic.
- `synthetic/symbol.kicad_sch`: generation 10 format 20260306 with one generic two-pin symbol and two labelled wires. Direct file reading leaves connectivity unknown. Local native snapshot export reports /SIGNAL and /RETURN. The leading slash is retained exactly.
- `../ir/design.mjs`: independently authored synthetic IR fixture for deterministic reconciliation tests.

Older PCB revisions are exercised with small inline synthetic format variants in the tests. Schematic revision selection is declared separately from installed KiCad compatibility. Unknown revisions are rejected. The sole Day 4 exception is `synthetic/pair.kicad_pcb` at revision `20260206`: it proves one byte-spliced generic footprint-position move and rollback only, never general KiCad writing.
