"""Frozen DesignContext field names.

Every fact's applicability predicate and every expression variable
must reference a field in this set. Unknown fields are a load-time
error, not a runtime UNKNOWN.
"""
from __future__ import annotations


DESIGN_CONTEXT_FIELDS: frozenset[str] = frozenset({
    # Topology
    "topology", "f_sw_hz", "is_isolated",
    "signal_line_width_mil",
    "signal_to_signal_spacing_mil",
    "power_dissipation_w",
    "return_path_inductance_h",
    "di_dt_a_per_s",
    "num_simultaneous_switching_signals",
    "decoupling_capacitance_f",
    # Rails
    "vin_v", "vout_v", "iout_a", "vout_ripple_v",

    # Net-level
    "net_kind", "net_voltage_v", "net_current_a",
    "edge_rate_s", "f_knee_hz",
    "is_differential", "pair_member",
    "has_layer_transition", "layer_transitions",
    "reference_net",

    # Geometry
    "layer", "copper_oz",
    "width_mil", "width_mm", "trace_length_mm",
    "via_count",

    # Stackup
    "epsilon_r", "dielectric_height_mm", "layer_count",

    # Grounding
    "has_ground_plane", "has_return_plane_gap",
    "return_via_distance_mm",

    # Purpose
    "purpose",

    # Thermal
    "ambient_c", "temp_rise_c",

    # Fab
    "fab",

    # Package
    "package_family", "pin_count", "pitch_mm",

    # Constraints
    "max_cost_per_unit", "max_size_mm",

    # Propagation / resonance
    "propagation_velocity_m_s", "f_res_hz", "wavelength_m",

    "switching_loop_area_mm2",
    "return_plane_gap_length_m",
})


class UnknownFieldError(KeyError):
    """Raised when a context field is not in DESIGN_CONTEXT_FIELDS."""


def validate_field(name: str) -> None:
    if name not in DESIGN_CONTEXT_FIELDS:
        raise UnknownFieldError(
            f"{name!r} is not a valid DesignContext field. "
            f"Valid fields: {sorted(DESIGN_CONTEXT_FIELDS)}"
        )
