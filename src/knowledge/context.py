"""Frozen DesignContext field names.

Every fact's applicability predicate and every expression variable
must reference a field in this set. Unknown fields are a load-time
error, not a runtime UNKNOWN.

Grouped by what part of the design the field describes. Names are
stable — renaming breaks every fact that references them.
"""
from __future__ import annotations


DESIGN_CONTEXT_FIELDS: frozenset[str] = frozenset({
    # ---------------------------------------------------------------- topology
    "topology",                       # LDO | buck | boost | buck_boost | flyback | ...
    "f_sw_hz",                        # switching frequency
    "is_isolated",                    # galvanic isolation required

    # ------------------------------------------------------------------- rails
    "vin_v",                          # input voltage
    "vout_v",                         # output voltage
    "iout_a",                         # output current
    "vout_ripple_v",                  # output ripple budget

    # --------------------------------------------------------------- net class
    "net_kind",                       # power | ground | signal | clock | diff_pair |
                                      # high_speed | analog | digital | feedback |
                                      # control | clock | other
    "net_voltage_v",                  # max voltage on the net
    "net_current_a",                  # max current on the net
    "edge_rate_s",                    # 10-90% rise time
    "f_knee_hz",                      # 0.35 / edge_rate_s
    "is_differential",                # true for diff pairs
    "pair_member",                    # name of the paired net
    "has_layer_transition",           # true if the net changes layers
    "layer_transitions",              # count of layer changes
    "reference_net",                  # return plane net name

    # ------------------------------------------------------------------ geometry
    "layer",                          # outer | inner
    "copper_oz",                      # copper weight (oz/ft^2)
    "width_mil",                      # trace width
    "width_mm",                       # trace width (SI)
    "trace_length_mm",                # routed length
    "trace_thickness_mil",            # finished copper thickness
    "via_count",                      # number of vias on the net
    "via_drill_mil",                  # via drill diameter
    "via_annular_ring_mil",           # copper annulus around drill

    # ------------------------------------------------------------------ spacing
    "signal_line_width_mil",
    "signal_to_signal_spacing_mil",
    "return_via_distance_mm",         # signal via to nearest return via
    "guard_trace_spacing_mm",         # guard trace to signal
    "guard_trace_stitching_via_distance_mm",
    "has_guard_trace",

    # ------------------------------------------------------------------ stackup
    "epsilon_r",                      # dielectric constant
    "dielectric_height_mm",           # dielectric thickness
    "layer_count",                    # total copper layers
    "power_ground_plane_spacing_mm",  # adjacent P/G plane separation

    # ---------------------------------------------------------------- grounding
    "has_ground_plane",
    "has_return_plane_gap",
    "return_plane_gap_length_m",

    # ------------------------------------------------------------------- power
    "power_dissipation_w",            # average power dissipation
    "decoupling_capacitance_f",       # available decoupling cap
    "switching_loop_area_mm2",        # power switching loop area
    "return_path_inductance_h",       # inductance of shared return
    "di_dt_a_per_s",                  # rate of current change
    "num_simultaneous_switching_signals",

    # ------------------------------------------------------------------- thermal
    "ambient_c",                      # ambient temperature
    "temp_rise_c",                    # allowed temperature rise
    "thermal_relief_tab_width_mil",   # thermal relief drawbridge width

    # ------------------------------------------------------------------- package
    "package_family",                 # sot223 | qfn | bga | through_hole | ...
    "pin_count",
    "pitch_mm",                       # lead pitch
    "capacitor_package_class",        # mlcc_smt | leaded
    "decoupling_cap_distance_to_ic_mm",

    # ------------------------------------------------------------------- purpose
    "purpose",                        # decoupling | bypassing | thermal_relief |
                                      # filtering | power | signal | ...

    # -------------------------------------------------------------------- design
    "has_layer_transition_required",  # (kept for clarity if reused)
    "signal_line_length_mm",          # coupled region length for crosstalk

    # -------------------------------------------------------------------- fab
    "fab",                            # jlcpcb | pcbway | oshpark | aisler | ...

    # -------------------------------------------------------------------- limits
    "max_cost_per_unit",
    "max_size_mm",

    # -------------------------------------------- derived / physical constants
    "propagation_velocity_m_s",       # signal velocity in the dielectric
    "f_res_hz",                       # plane cavity resonant frequency
    "wavelength_m",                   # at f_knee
    "f_knee_hz_derived",              # (if precomputed)
    "crystal_to_ic_distance_mm",
    "load_cap_to_crystal_distance_mm",
    "has_oscillator_guard_ring",
    "has_routing_under_oscillator",
    "soldermask_clearance_mil",
    "soldermask_thickness_mil",
    "trace_clearance_mil",
    "mains_voltage_present",
    "via_inductance_nh",
    "has_grounded_heatsink",

    # ---------------------------------------------------- Phase 12.4 extensions
    "delta_v_v",
    "delta_i_a",
    "delta_i_l_a",
    "assembly_method",
    "trace_width_mil",
    "trace_space_mil",
    "via_pad_mil",
    "silkscreen_stroke_mil",
    "silkscreen_height_mil",
    "tp_pitch_mil",
    "tp_edge_distance_mil",
    "pin_pitch_mil",
    "ripple_current_ratio",
    "timing_margin_s",
    "clock_period_s",
    "t_clk_q_s",
    "t_logic_s",
    "t_setup_s",
    "t_skew_s",
    "has_unconnected_via_stubs",
    "has_bypass_return_via",

    # ---------------------------------------------------- Phase 13 extensions
    "silkscreen_over_pad_count",
    "non_orthogonal_component_count",
    "polarized_orientation_variance",
    "connector_edge_distance_mm",
    "decoupling_loop_area_mm2",
    "unconnected_via_count",

    # ---------------------------------------------------- Phase 20 extensions
    "stackup_missing_image_plane_count",

    # ---------------------------------------------------- Phase 24 extensions (D4)
    "has_inductor",
    "has_regulator",
    "emitted_ripple_current_ratio",
    "emitted_inductor_isat_margin_ratio",
    "emitted_cout_margin_ratio",
    "emitted_cin_margin_ratio",
    "emitted_tj_headroom_k",
    "emitted_vout_error_pct",
})


class UnknownFieldError(KeyError):
    """Raised when a context field is not in DESIGN_CONTEXT_FIELDS."""


def validate_field(name: str) -> None:
    if name not in DESIGN_CONTEXT_FIELDS:
        raise UnknownFieldError(
            f"{name!r} is not a valid DesignContext field. "
            f"Valid fields: {sorted(DESIGN_CONTEXT_FIELDS)}"
        )
