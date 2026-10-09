# Seed growth tracker

Count: 100
Schema changes since 20: 2 (structural to Fact model)
  - 1st: added switching_loop_area_mm2, return_plane_gap_length_m
  - 2nd: added limit_expr validation for CONSTRAINT facts
Context field additions: many, expected
Level 2 proven: derive.py, 17 tests, works on 100 facts
Next: STOP. Schema review. Decide SCALING_LAW kind.
