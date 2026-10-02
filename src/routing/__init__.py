"""Logic2Board Routing & Trace Geometry Engine.

Exports:
- Freerouting Process Orchestration (freerouting.py)
- Specctra DSN Export & SES Import Bridge (specctra.py)
- Trace Length & Differential Pair Analysis Engine (trace_geometry.py)
"""

from src.routing.freerouting import (
    FreeroutingExecutionError,
    FreeroutingNotFoundError,
    FreeroutingOptions,
    FreeroutingResult,
    discover_freerouting_jar,
    parse_routing_summary,
    run_freerouting,
)
from src.routing.specctra import (
    RoutingOutcome,
    export_dsn,
    import_ses,
    refill_zones,
    roundtrip_routing,
)
from src.routing.trace_geometry import (
    DifferentialPairReport,
    NetLength,
    NetLengthReport,
    analyze_differential_pairs,
    analyze_net_lengths,
    calculate_arc_length,
    calculate_segment_length,
    find_impedance_controlled_nets,
)

__all__ = [
    # Freerouting
    "FreeroutingNotFoundError",
    "FreeroutingExecutionError",
    "FreeroutingOptions",
    "FreeroutingResult",
    "discover_freerouting_jar",
    "run_freerouting",
    "parse_routing_summary",
    # Specctra
    "export_dsn",
    "import_ses",
    "refill_zones",
    "roundtrip_routing",
    "RoutingOutcome",
    # Trace Geometry
    "NetLength",
    "NetLengthReport",
    "DifferentialPairReport",
    "analyze_net_lengths",
    "analyze_differential_pairs",
    "find_impedance_controlled_nets",
    "calculate_segment_length",
    "calculate_arc_length",
]
