# Seed growth tracker

Count: 100
Schema changes since 20: 2 (structural to Fact model)
  - 1st: added switching_loop_area_mm2, return_plane_gap_length_m
  - 2nd: added limit_expr validation for CONSTRAINT facts
Context field additions: many, expected
Level 2 proven: derive.py, 17 tests, works on 100 facts
Next: STOP. Schema review. Decide SCALING_LAW kind.

Design question (post-adapter): trivial passes on empty boards.
  Empty board produces 1 PASS for unconnected_via_count == 0.
  Statement is technically true but summary count is misleading.
  Options:
    (a) Leave as-is. Truth is truth.
    (b) Have measurers return None on empty/degenerate boards,
        producing UNDETERMINED instead.
    (c) Add a `trivial_when` field to facts: a predicate that,
        when TRUE against the same context, marks the verdict as
        "trivially satisfied" rather than PASS.
  Decide when first real board review surfaces a misleading count.
