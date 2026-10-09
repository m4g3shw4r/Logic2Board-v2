# Seed growth tracker

Count: 40
Schema changes since 20: 1 (3 new context fields)
Next review: at 100

## Batch log
- 20: initial seed (schema created)
- 40: pdn, stackup, gnd, xtalk, emc (5 constraints reclassified)

Count: 60
Schema changes since 40: 2
  - added signal_line_width_mil, signal_to_signal_spacing_mil,
    power_dissipation_w, has_guard_trace (before run)
  - added decoupling_capacitance_f (fix for fact #51)
Next: facts 61-80
