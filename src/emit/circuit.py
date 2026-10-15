"""Deterministic circuit topology synthesizer.

Expands a DesignProposal or specification parameters into a complete
SynthesizedCircuit model with all components, pin connections, and net assignments.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass
class PinConnection:
    pin_number: str
    pin_name: str
    net_name: str


@dataclass
class ComponentInstance:
    ref: str
    value: str
    footprint: str
    symbol_lib: str
    pins: list[PinConnection]
    package: str = ""
    mpn: str = ""
    description: str = ""


@dataclass
class NetInfo:
    name: str
    kind: str = "signal"  # "power" | "ground" | "signal"


@dataclass
class SynthesizedCircuit:
    name: str
    topology: str  # "ldo" | "buck" | "boost"
    components: list[ComponentInstance]
    nets: list[NetInfo]
    vin: float = 5.0
    vout: float = 3.3
    iout: float = 0.5
    proposal: Any = None


def synthesize_circuit(
    name: str = "regulator",
    topology: str = "buck",
    vin: float = 5.0,
    vout: float = 3.3,
    iout: float = 0.5,
    proposal: Any = None,
) -> SynthesizedCircuit:
    """Synthesize complete component inventory and pin connections for a topology."""
    top = (proposal.topology if proposal and getattr(proposal, "topology", "") else topology).lower()

    if top not in ("ldo", "buck", "boost"):
        top = "buck"

    components: list[ComponentInstance] = []

    # 1. Connectors (Input J1 and Output J2)
    conn_fp = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
    conn_sym = "Connector_Generic:Conn_01x02"

    components.append(ComponentInstance(
        ref="J1",
        value="Conn_01x02",
        footprint=conn_fp,
        symbol_lib=conn_sym,
        pins=[
            PinConnection(pin_number="1", pin_name="VIN", net_name="VIN"),
            PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
        ],
        description="Power Input Header",
    ))

    components.append(ComponentInstance(
        ref="J2",
        value="Conn_01x02",
        footprint=conn_fp,
        symbol_lib=conn_sym,
        pins=[
            PinConnection(pin_number="1", pin_name="VOUT", net_name="VOUT"),
            PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
        ],
        description="Power Output Header",
    ))

    # 2. Test points (TP1: VIN, TP2: VOUT, TP3: GND)
    tp_fp = "TestPoint:TestPoint_Pad_D1.5mm"
    tp_sym = "Connector:TestPoint"

    components.append(ComponentInstance(
        ref="TP1",
        value="TP_VIN",
        footprint=tp_fp,
        symbol_lib=tp_sym,
        pins=[PinConnection(pin_number="1", pin_name="1", net_name="VIN")],
        description="VIN Test Point",
    ))

    components.append(ComponentInstance(
        ref="TP2",
        value="TP_VOUT",
        footprint=tp_fp,
        symbol_lib=tp_sym,
        pins=[PinConnection(pin_number="1", pin_name="1", net_name="VOUT")],
        description="VOUT Test Point",
    ))

    components.append(ComponentInstance(
        ref="TP3",
        value="TP_GND",
        footprint=tp_fp,
        symbol_lib=tp_sym,
        pins=[PinConnection(pin_number="1", pin_name="1", net_name="GND")],
        description="GND Test Point",
    ))

    # 3. Decoupling capacitors (C1 input, C2 output)
    cap_fp = "Capacitor_SMD:C_0805_2012Metric"
    cap_sym = "Device:C"

    components.append(ComponentInstance(
        ref="C1",
        value="10uF",
        footprint=cap_fp,
        symbol_lib=cap_sym,
        pins=[
            PinConnection(pin_number="1", pin_name="~", net_name="VIN"),
            PinConnection(pin_number="2", pin_name="~", net_name="GND"),
        ],
        package="0805",
        description="Input Decoupling Capacitor",
    ))

    components.append(ComponentInstance(
        ref="C2",
        value="22uF",
        footprint=cap_fp,
        symbol_lib=cap_sym,
        pins=[
            PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
            PinConnection(pin_number="2", pin_name="~", net_name="GND"),
        ],
        package="0805",
        description="Output Decoupling Capacitor",
    ))

    # 4. Topology-specific components
    if top == "ldo":
        ic_mpn = getattr(proposal, "primary_ic_mpn", None) or "AMS1117-3.3"
        ic_pkg = getattr(proposal, "primary_ic_package", None) or "Package_TO_SOT_SMD:SOT-223-3_TabPin2"
        components.append(ComponentInstance(
            ref="U1",
            value=ic_mpn,
            footprint=ic_pkg if ":" in ic_pkg else f"Package_TO_SOT_SMD:{ic_pkg}",
            symbol_lib="Regulator_Linear:AMS1117-3.3",
            pins=[
                PinConnection(pin_number="1", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="2", pin_name="VOUT", net_name="VOUT"),
                PinConnection(pin_number="3", pin_name="VIN", net_name="VIN"),
            ],
            mpn=ic_mpn,
            package="SOT-223",
            description="Low-Dropout Linear Regulator",
        ))

    elif top == "buck":
        ic_mpn = getattr(proposal, "primary_ic_mpn", None) or "TPS54302DDCR"
        ic_pkg = getattr(proposal, "primary_ic_package", None) or "Package_TO_SOT_SMD:SOT-23-6"
        components.append(ComponentInstance(
            ref="U1",
            value=ic_mpn,
            footprint=ic_pkg if ":" in ic_pkg else f"Package_TO_SOT_SMD:{ic_pkg}",
            symbol_lib="Regulator_Switching:TPS54302",
            pins=[
                PinConnection(pin_number="1", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="2", pin_name="SW", net_name="SW"),
                PinConnection(pin_number="3", pin_name="VIN", net_name="VIN"),
                PinConnection(pin_number="4", pin_name="FB", net_name="FB"),
                PinConnection(pin_number="5", pin_name="EN", net_name="VIN"),
                PinConnection(pin_number="6", pin_name="BOOT", net_name="BOOT"),
            ],
            mpn=ic_mpn,
            package="SOT-23-6",
            description="Synchronous Step-Down Buck Converter",
        ))

        # Power Inductor L1
        components.append(ComponentInstance(
            ref="L1",
            value="10uH",
            footprint="Inductor_SMD:L_7.3x7.3_H4.5",
            symbol_lib="Device:L",
            pins=[
                PinConnection(pin_number="1", pin_name="1", net_name="SW"),
                PinConnection(pin_number="2", pin_name="2", net_name="VOUT"),
            ],
            description="Buck Power Inductor",
        ))

        # Bootstrap capacitor C3
        components.append(ComponentInstance(
            ref="C3",
            value="100nF",
            footprint="Capacitor_SMD:C_0603_1608Metric",
            symbol_lib="Device:C",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="BOOT"),
                PinConnection(pin_number="2", pin_name="~", net_name="SW"),
            ],
            description="Bootstrap Capacitor",
        ))

        # Feedback resistor divider R1 and R2
        components.append(ComponentInstance(
            ref="R1",
            value="100k",
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="~", net_name="FB"),
            ],
            description="Feedback Upper Resistor",
        ))

        components.append(ComponentInstance(
            ref="R2",
            value="33k",
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="FB"),
                PinConnection(pin_number="2", pin_name="~", net_name="GND"),
            ],
            description="Feedback Lower Resistor",
        ))

    elif top == "boost":
        ic_mpn = getattr(proposal, "primary_ic_mpn", None) or "MT3608"
        ic_pkg = getattr(proposal, "primary_ic_package", None) or "Package_TO_SOT_SMD:SOT-23-6"
        components.append(ComponentInstance(
            ref="U1",
            value=ic_mpn,
            footprint=ic_pkg if ":" in ic_pkg else f"Package_TO_SOT_SMD:{ic_pkg}",
            symbol_lib="Regulator_Switching:MT3608",
            pins=[
                PinConnection(pin_number="1", pin_name="SW", net_name="SW"),
                PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="3", pin_name="FB", net_name="FB"),
                PinConnection(pin_number="4", pin_name="EN", net_name="VIN"),
                PinConnection(pin_number="5", pin_name="IN", net_name="VIN"),
                PinConnection(pin_number="6", pin_name="NC", net_name="GND"),
            ],
            mpn=ic_mpn,
            package="SOT-23-6",
            description="Step-Up Boost Converter",
        ))

        components.append(ComponentInstance(
            ref="L1",
            value="10uH",
            footprint="Inductor_SMD:L_7.3x7.3_H4.5",
            symbol_lib="Device:L",
            pins=[
                PinConnection(pin_number="1", pin_name="1", net_name="VIN"),
                PinConnection(pin_number="2", pin_name="2", net_name="SW"),
            ],
            description="Boost Inductor",
        ))

        components.append(ComponentInstance(
            ref="D1",
            value="B5819W",
            footprint="Diode_SMD:D_SOD-123",
            symbol_lib="Device:D_Schottky",
            pins=[
                PinConnection(pin_number="1", pin_name="K", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="A", net_name="SW"),
            ],
            description="Schottky Catch Diode",
        ))

        components.append(ComponentInstance(
            ref="R1",
            value="100k",
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="~", net_name="FB"),
            ],
            description="Feedback Upper Resistor",
        ))

        components.append(ComponentInstance(
            ref="R2",
            value="6.2k",
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="FB"),
                PinConnection(pin_number="2", pin_name="~", net_name="GND"),
            ],
            description="Feedback Lower Resistor",
        ))

    # Collect unique nets
    net_names: set[str] = set()
    for comp in components:
        for pin in comp.pins:
            if pin.net_name:
                net_names.add(pin.net_name)

    nets: list[NetInfo] = []
    for net in sorted(net_names):
        if net.upper() in ("VIN", "VOUT", "+5V", "+3V3", "VCC"):
            kind = "power"
        elif net.upper() in ("GND", "0", "VSS"):
            kind = "ground"
        else:
            kind = "signal"
        nets.append(NetInfo(name=net, kind=kind))

    return SynthesizedCircuit(
        name=name,
        topology=top,
        components=components,
        nets=nets,
        vin=vin,
        vout=vout,
        iout=iout,
        proposal=proposal,
    )
