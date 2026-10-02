"""KiCad EDA integration modules for Logic2Board-v2.

Includes:
- sexpr: Dependency-free S-Expression parser preserving character offsets
- reader: Native KiCad PCB, schematic, and netlist reader mapping to Circuit IR models
- cli: kicad-cli wrapper with isolated staging and assertion noise filtering
"""

from src.kicad.cli import (
    DEFAULT_FOOTPRINT_DIR,
    DEFAULT_KICAD_CLI,
    DEFAULT_LOG_FILE,
    DEFAULT_SYMBOL_DIR,
    DrcResult,
    ErcResult,
    export_schematic_netlist,
    filter_kicad_stderr,
    get_kicad_env,
    run_pcb_drc,
    run_schematic_erc,
)
from src.kicad.reader import (
    SUPPORTED_FORMATS,
    read_file,
    read_native,
)
from src.kicad.sexpr import (
    SExprNode,
    atoms,
    child,
    children,
    format_sexpr,
    numeric,
    parse_sexpression,
    scalar,
    tag,
)

__all__ = [
    # sexpr
    "SExprNode",
    "parse_sexpression",
    "format_sexpr",
    "tag",
    "children",
    "child",
    "atoms",
    "scalar",
    "numeric",
    # reader
    "read_native",
    "read_file",
    "SUPPORTED_FORMATS",
    # cli
    "DrcResult",
    "run_pcb_drc",
    "ErcResult",
    "run_schematic_erc",
    "export_schematic_netlist",
    "filter_kicad_stderr",
    "get_kicad_env",
    "DEFAULT_KICAD_CLI",
    "DEFAULT_SYMBOL_DIR",
    "DEFAULT_FOOTPRINT_DIR",
    "DEFAULT_LOG_FILE",
]
