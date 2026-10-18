"""Logic2Board IR 1.0.0 Pydantic v2 models.

Matches src/models/ir-v1.schema.json and provides validation for:
- Unique component references
- Net membership consistency
- Pin-to-pad parity
"""

from __future__ import annotations

from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.models.maturity import MaturityState

T = TypeVar("T")


class Provenance(BaseModel):
    """Provenance tracking for source file token offsets."""

    model_config = ConfigDict(populate_by_name=True)

    source_id: str = Field(
        alias="sourceId",
        description="Source identifier matching sources array entry",
    )
    start: int = Field(
        ge=0,
        description="Non-negative start character/byte offset in source file",
    )
    end: int = Field(
        ge=0,
        description="Non-negative end character/byte offset in source file",
    )


class Point(BaseModel):
    """2D coordinate point with optional rotation."""

    model_config = ConfigDict(populate_by_name=True)

    x: float = Field(default=0.0, description="X coordinate in millimeters")
    y: float = Field(default=0.0, description="Y coordinate in millimeters")
    rotation: float | None = Field(
        default=None,
        description="Rotation angle in degrees",
    )

    def __init__(self, x: float = 0.0, y: float = 0.0, rotation: float | None = None, **kwargs):
        if "x" not in kwargs:
            kwargs["x"] = x
        if "y" not in kwargs:
            kwargs["y"] = y
        if rotation is not None and "rotation" not in kwargs:
            kwargs["rotation"] = rotation
        super().__init__(**kwargs)


# Alias
Point2D = Point


class PinConnection(BaseModel):
    """Pin connection record for synthesized components."""

    model_config = ConfigDict(populate_by_name=True)

    pin_number: str
    pin_name: str
    net_name: str

    def __init__(
        self,
        pin_number: str = "",
        pin_name: str = "",
        net_name: str = "",
        **data: Any,
    ) -> None:
        if pin_number is not None and "pin_number" not in data:
            data["pin_number"] = pin_number
        if pin_name is not None and "pin_name" not in data:
            data["pin_name"] = pin_name
        if net_name is not None and "net_name" not in data:
            data["net_name"] = net_name
        super().__init__(**data)


class NetInfo(BaseModel):
    """Electrical net information."""

    model_config = ConfigDict(populate_by_name=True)

    name: str
    kind: str = "signal"
    voltage: float | None = None



class RawConstruct(BaseModel):
    """Preserved raw syntax construct from native EDA file."""

    model_config = ConfigDict(populate_by_name=True)

    token: str = Field(description="EDA syntax token name")
    text: str = Field(description="Raw source text excerpt")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source file provenance traces",
    )


class Unsupported(BaseModel):
    """Syntactically parsed EDA construct that is unhandled or skipped."""

    model_config = ConfigDict(populate_by_name=True)

    token: str = Field(description="EDA syntax token name")
    text: str = Field(description="Raw source text excerpt")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source file provenance traces",
    )
    state: Literal["unknown"] = Field(
        default="unknown",
        description="State of unsupported construct is always unknown",
    )
    reason: str = Field(description="Reason construct could not be mapped to IR")


class Observation(BaseModel, Generic[T]):
    """Value wrapper with confidence state and provenance tracking."""

    model_config = ConfigDict(populate_by_name=True)

    value: T | None = Field(
        default=None,
        description="Observed value or null if absent/unknown",
    )
    state: MaturityState = Field(
        default=MaturityState.VERIFIED,
        description="Maturity state of observation",
    )
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source file provenance traces",
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_plain_value(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {
                "value": data,
                "state": MaturityState.UNKNOWN if data is None else MaturityState.VERIFIED,
                "provenance": [],
            }
        return data

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, Observation):
            return self.value == other.value and self.state == other.state
        return self.value == other

    def __hash__(self) -> int:
        return hash((self.value, self.state))

    def __str__(self) -> str:
        return str(self.value) if self.value is not None else ""

    def __getattr__(self, item: str) -> Any:
        if item in ("value", "state", "provenance", "__pydantic_extra__", "__pydantic_fields_set__"):
            raise AttributeError(item)
        val = object.__getattribute__(self, "value")
        if val is not None and hasattr(val, item):
            return getattr(val, item)
        raise AttributeError(f"'{type(self).__name__}' object has no attribute '{item}'")

    def lower(self) -> str:
        return str(self.value or "").lower()

    def upper(self) -> str:
        return str(self.value or "").upper()

    def startswith(self, prefix: Any) -> bool:
        return str(self.value or "").startswith(prefix)

    def endswith(self, suffix: Any) -> bool:
        return str(self.value or "").endswith(suffix)


def observation(
    value: T | None = None,
    state: MaturityState | str | None = None,
    provenance: list[Provenance] | None = None,
) -> Observation[T]:
    """Helper factory for creating Observation instances."""
    if state is None:
        obs_state = MaturityState.UNKNOWN if value is None else MaturityState.VERIFIED
    elif isinstance(state, str):
        obs_state = MaturityState(state)
    else:
        obs_state = state
    return Observation[T](value=value, state=obs_state, provenance=provenance or [])


class Finding(BaseModel):
    """Validation finding, warning, or rule violation."""

    model_config = ConfigDict(populate_by_name=True)

    code: str = Field(description="Machine-readable rule violation or audit code")
    state: MaturityState = Field(description="Confidence state of the finding")
    severity: Literal["error", "warning"] = Field(
        description="Severity: error blocks progression, warning alerts",
    )
    message: str = Field(description="Human-readable issue description")
    action: str = Field(
        default="",
        description="Recommended remediation action",
    )
    entities: list[str] = Field(
        default_factory=list,
        description="Identifiers of entities involved in this finding",
    )
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )


class DrcFinding(Finding):
    """Design Rule Check or Electrical Rule Check finding."""



class Source(BaseModel):
    """Input design file source record."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Unique source identifier")
    sha256: str = Field(
        pattern=r"^[a-f0-9]{64}$",
        description="SHA-256 hex digest of source file contents",
    )
    format: str = Field(description="Source file format name")
    format_version: str | None = Field(
        default=None,
        alias="formatVersion",
        description="Format version string or null",
    )
    adapter: dict[str, Any] | None = Field(
        default=None,
        description="Adapter configuration and capabilities",
    )
    generator: str | None = Field(default=None, description="Generating tool name")
    generator_version: str | None = Field(
        default=None,
        alias="generatorVersion",
        description="Generating tool version",
    )
    native_tool_version: str | None = Field(
        default=None,
        alias="nativeToolVersion",
        description="Native EDA tool version",
    )
    validation_path: str | None = Field(
        default=None,
        alias="validationPath",
        description="Validation execution path",
    )
    derived_from: list[dict[str, Any]] | None = Field(
        default=None,
        alias="derivedFrom",
        description="Parent sources this source was derived from",
    )
    invocation: dict[str, Any] | None = Field(
        default=None,
        description="CLI invocation details used to generate this source",
    )


class Pin(BaseModel):
    """Schematic symbol connection pin."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Pin entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    number: Observation[str] = Field(description="Pin number or designator")
    name: Observation[str] = Field(description="Symbol pin functional name")
    electrical_type: Observation[str] = Field(
        alias="electricalType",
        description="Electrical pin type (e.g. passive, input, output, power_in)",
    )
    net: Observation[str] = Field(description="Connected net name")


class Instance(BaseModel):
    """Hierarchical schematic symbol instance location."""

    model_config = ConfigDict(populate_by_name=True)

    project: str | None = Field(default=None, description="Project identifier")
    path: str | None = Field(default=None, description="Hierarchical sheet path")
    reference: Observation[str] = Field(description="Instance reference designator")
    unit: Observation[float] = Field(description="Sub-unit index number")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )


class Symbol(BaseModel):
    """Schematic symbol entity."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Symbol entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    reference: Observation[str] = Field(description="Component reference designator (e.g. R1, U1)")
    value: Observation[str] = Field(description="Component nominal value or part number")
    footprint: Observation[str] = Field(description="Assigned footprint identifier")
    library_id: Observation[str] = Field(
        alias="libraryId",
        description="Library symbol identifier",
    )
    unit: Observation[float] = Field(description="Unit number for multi-unit components")
    on_board: Observation[bool] = Field(
        alias="onBoard",
        description="Whether symbol represents a physical component on board",
    )
    pins: list[Pin] = Field(default_factory=list, description="Symbol connection pins")
    pin_inventory: Observation[bool] = Field(
        alias="pinInventory",
        description="Whether all pins for this component are accounted for",
    )
    position: Observation[Point] | None = Field(
        default=None,
        description="Symbol schematic position coordinates",
    )
    instances: list[Instance] = Field(
        default_factory=list,
        description="Hierarchical instances",
    )
    rule_metadata: Observation[RawConstruct] = Field(
        alias="ruleMetadata",
        default_factory=lambda: Observation[RawConstruct](value=None, state=MaturityState.UNKNOWN),
        description="Rule metadata and raw attributes",
    )


class NetMember(BaseModel):
    """Reference to a symbol pin connected to a net."""

    model_config = ConfigDict(populate_by_name=True)

    reference: Observation[str] = Field(description="Connected component reference designator")
    pin: Observation[str] = Field(description="Connected pin number")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )


class SchematicNet(BaseModel):
    """Schematic net connecting multiple symbol pins."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Net entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    name: Observation[str] = Field(description="Net identifier/name")
    members: list[NetMember] = Field(
        default_factory=list,
        description="List of component pins connected to this net",
    )


# Net alias
Net = SchematicNet


class Sheet(BaseModel):
    """Hierarchical schematic sheet record."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Sheet entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    name: Observation[str] = Field(description="Sheet human-readable name")
    file: Observation[str] = Field(description="Sheet schematic filename")
    raw: RawConstruct = Field(description="Raw EDA construct")


class Schematic(BaseModel):
    """Complete schematic model."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(default="schematic", description="Schematic entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    symbols: list[Symbol] = Field(
        default_factory=list,
        description="Schematic symbol components",
    )
    nets: list[SchematicNet] = Field(
        default_factory=list,
        description="Schematic electrical nets",
    )
    connectivity: Observation[bool] = Field(
        default_factory=lambda: Observation[bool](value=True, state=MaturityState.VERIFIED),
        description="Observation of whether connectivity is closed",
    )
    hierarchy: list[Sheet] = Field(
        default_factory=list,
        description="Hierarchical schematic sheets",
    )
    unknown: list[Unsupported] = Field(
        default_factory=list,
        description="Unsupported schematic constructs",
    )


class SilkscreenText(BaseModel):
    """Physical silkscreen text label on PCB."""

    model_config = ConfigDict(populate_by_name=True)

    text: str = Field(default="", description="Text content")
    layer: str = Field(default="F.SilkS", description="Silkscreen layer (e.g. F.SilkS, B.SilkS)")
    x: float = Field(default=0.0, description="World X coordinate in mm")
    y: float = Field(default=0.0, description="World Y coordinate in mm")
    width_mm: float = Field(default=1.0, description="Text width in mm")
    height_mm: float = Field(default=1.0, description="Text height in mm")
    stroke_width_mm: float = Field(default=0.15, description="Stroke width in mm")

    def __init__(
        self,
        text: str = "",
        layer: str = "F.SilkS",
        height_mm: float = 1.0,
        width_mm: float = 1.0,
        stroke_width_mm: float = 0.15,
        position_mm: tuple[float, float] | None = None,
        x: float | None = None,
        y: float | None = None,
        **kwargs,
    ):
        if position_mm is not None:
            x = position_mm[0]
            y = position_mm[1]
        super().__init__(
            text=text,
            layer=layer,
            height_mm=height_mm,
            width_mm=width_mm,
            stroke_width_mm=stroke_width_mm,
            x=x if x is not None else 0.0,
            y=y if y is not None else 0.0,
            **kwargs,
        )

    @property
    def position_mm(self) -> tuple[float, float]:
        return (self.x, self.y)

    @position_mm.setter
    def position_mm(self, val: tuple[float, float]) -> None:
        self.x = val[0]
        self.y = val[1]


# Alias
Text = SilkscreenText


class Pad(BaseModel):
    """Physical footprint copper pad."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(default="pad", description="Pad entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    number: Observation[str] = Field(description="Pad number matching symbol pin number")
    type: Observation[str] = Field(
        default_factory=lambda: Observation[str](value="smd", state=MaturityState.VERIFIED),
        description="Pad type (e.g. smd, thru_hole, np_thru_hole)",
    )
    shape: Observation[str] = Field(
        default_factory=lambda: Observation[str](value="rect", state=MaturityState.VERIFIED),
        description="Pad shape (e.g. rect, circle, oval, roundrect)",
    )
    net: Observation[str] = Field(
        default_factory=lambda: Observation[str](value=None, state=MaturityState.UNKNOWN),
        description="Connected net name",
    )
    pin_function: Observation[str] = Field(
        alias="pinFunction",
        default_factory=lambda: Observation[str](value=None, state=MaturityState.UNKNOWN),
        description="KiCad pin function",
    )
    pin_type: Observation[str] = Field(
        alias="pinType",
        default_factory=lambda: Observation[str](value=None, state=MaturityState.UNKNOWN),
        description="KiCad pin electrical type",
    )
    position: Observation[Point] = Field(
        default_factory=lambda: Observation[Point](value=Point(x=0.0, y=0.0), state=MaturityState.VERIFIED),
        description="Pad coordinate position",
    )
    size: Observation[Point] = Field(
        default_factory=lambda: Observation[Point](value=Point(x=1.0, y=1.0), state=MaturityState.VERIFIED),
        description="Pad dimensions (width=x, height=y)",
    )
    layers: Observation[list[str]] = Field(
        default_factory=lambda: Observation[list[str]](value=["F.Cu"], state=MaturityState.VERIFIED),
        description="Pad copper layers",
    )
    rotation: float = Field(default=0.0, description="Pad rotation in degrees")
    rule_metadata: Observation[RawConstruct] = Field(
        alias="ruleMetadata",
        default_factory=lambda: Observation[RawConstruct](value=None, state=MaturityState.UNKNOWN),
        description="Rule check metadata",
    )

    def __init__(
        self,
        number: Any = None,
        position_mm: Any = None,
        size_mm: Any = None,
        net_name: Any = None,
        layers: Any = None,
        rotation: float = 0.0,
        **kwargs,
    ):
        if number is not None and "number" not in kwargs:
            kwargs["number"] = number
        if position_mm is not None and "position" not in kwargs:
            kwargs["position"] = Point(x=position_mm[0], y=position_mm[1]) if isinstance(position_mm, (tuple, list)) else position_mm
        if size_mm is not None and "size" not in kwargs:
            kwargs["size"] = Point(x=size_mm[0], y=size_mm[1]) if isinstance(size_mm, (tuple, list)) else size_mm
        if net_name is not None and "net" not in kwargs:
            kwargs["net"] = net_name
        if layers is not None and "layers" not in kwargs:
            kwargs["layers"] = list(layers) if isinstance(layers, (tuple, list)) else layers
        if "rotation" not in kwargs:
            kwargs["rotation"] = rotation
        super().__init__(**kwargs)

    @property
    def position_mm(self) -> tuple[float, float]:
        pt = self.position.value if isinstance(self.position, Observation) else self.position
        if pt is None:
            return (0.0, 0.0)
        return (float(pt.x), float(pt.y))

    @position_mm.setter
    def position_mm(self, val: tuple[float, float]) -> None:
        self.position = observation(Point(x=val[0], y=val[1]))

    @property
    def size_mm(self) -> tuple[float, float]:
        sz = self.size.value if isinstance(self.size, Observation) else self.size
        if sz is None:
            return (0.0, 0.0)
        return (float(sz.x), float(sz.y))

    @size_mm.setter
    def size_mm(self, val: tuple[float, float]) -> None:
        self.size = observation(Point(x=val[0], y=val[1]))

    @property
    def net_name(self) -> str | None:
        if isinstance(self.net, Observation):
            return self.net.value
        return self.net

    @net_name.setter
    def net_name(self, val: str | None) -> None:
        self.net = observation(val)


class Footprint(BaseModel):
    """Board physical footprint placement."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(default="fp", description="Footprint entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    reference: Observation[str] = Field(
        description="Reference designator matching schematic symbol",
    )
    value: Observation[str] = Field(
        default_factory=lambda: Observation[str](value=None, state=MaturityState.UNKNOWN),
        description="Component value",
    )
    library_id: Observation[str] = Field(
        alias="libraryId",
        default_factory=lambda: Observation[str](value=None, state=MaturityState.UNKNOWN),
        description="Footprint library identifier",
    )
    layer: Observation[str] = Field(
        default_factory=lambda: Observation[str](value="F.Cu", state=MaturityState.VERIFIED),
        description="Board placement layer (e.g. F.Cu, B.Cu)",
    )
    schematic_path: Observation[str] = Field(
        alias="schematicPath",
        default_factory=lambda: Observation[str](value=None, state=MaturityState.UNKNOWN),
        description="Hierarchical schematic UUID path",
    )
    position: Observation[Point] = Field(
        default_factory=lambda: Observation[Point](value=Point(x=0.0, y=0.0), state=MaturityState.VERIFIED),
        description="Board placement coordinate and rotation",
    )
    placement: Observation[str] = Field(
        default_factory=lambda: Observation[str](value="placed", state=MaturityState.VERIFIED),
        description="Placement status (position_recorded, unplaced, unknown)",
    )
    attributes: Observation[list[str]] = Field(
        default_factory=lambda: Observation[list[str]](value=["smd"], state=MaturityState.VERIFIED),
        description="Footprint attributes (e.g. smd, through_hole)",
    )
    pads: list[Pad] = Field(default_factory=list, description="Footprint physical pads")
    silkscreen_texts: list[SilkscreenText] = Field(
        default_factory=list,
        description="Footprint-local silkscreen text labels",
    )
    rule_metadata: Observation[RawConstruct] = Field(
        alias="ruleMetadata",
        default_factory=lambda: Observation[RawConstruct](value=None, state=MaturityState.UNKNOWN),
        description="Rule check metadata",
    )
    package_class: str | None = None
    family: str | None = None
    graphic_texts: list[SilkscreenText] = Field(default_factory=list)
    pins: dict[str, tuple[float, float]] = Field(default_factory=dict)

    def __init__(
        self,
        ref: Any = None,
        value: Any = None,
        package_class: str | None = None,
        family: str | None = None,
        position_mm: Any = None,
        rotation: float = 0.0,
        pins: dict[str, tuple[float, float]] | None = None,
        pads: list[Any] | None = None,
        graphic_texts: list[SilkscreenText] | None = None,
        **kwargs,
    ):
        if ref is not None and "reference" not in kwargs:
            kwargs["reference"] = ref
        if value is not None and "value" not in kwargs:
            kwargs["value"] = value
        if package_class is not None and "package_class" not in kwargs:
            kwargs["package_class"] = package_class
        if family is not None and "family" not in kwargs:
            kwargs["family"] = family
        if position_mm is not None and "position" not in kwargs:
            kwargs["position"] = Point(x=position_mm[0], y=position_mm[1], rotation=rotation) if isinstance(position_mm, (tuple, list)) else position_mm
        if pins is not None and "pins" not in kwargs:
            kwargs["pins"] = pins
        if pads is not None and "pads" not in kwargs:
            kwargs["pads"] = pads
        if graphic_texts is not None and "graphic_texts" not in kwargs:
            kwargs["graphic_texts"] = graphic_texts
        super().__init__(**kwargs)

    @property
    def ref(self) -> str:
        if isinstance(self.reference, Observation):
            return str(self.reference.value or "")
        return str(self.reference or "")

    @ref.setter
    def ref(self, val: str) -> None:
        self.reference = observation(val)

    @property
    def position_mm(self) -> tuple[float, float]:
        pos = self.position.value if isinstance(self.position, Observation) else self.position
        if pos is None:
            return (0.0, 0.0)
        return (float(pos.x), float(pos.y))

    @position_mm.setter
    def position_mm(self, val: tuple[float, float]) -> None:
        self.position = observation(Point(x=val[0], y=val[1]))

    @property
    def rotation(self) -> float:
        pos = self.position.value if isinstance(self.position, Observation) else self.position
        if pos is not None and getattr(pos, "rotation", None) is not None:
            return float(pos.rotation)
        return 0.0

    @rotation.setter
    def rotation(self, val: float) -> None:
        pos = self.position.value if isinstance(self.position, Observation) else self.position
        if pos is not None:
            pos.rotation = float(val)
        else:
            self.position = observation(Point(x=0.0, y=0.0, rotation=float(val)))

    @property
    def x(self) -> float:
        return self.position_mm[0]

    @property
    def y(self) -> float:
        return self.position_mm[1]


class BoardNet(BaseModel):
    """Board net definition."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(default="net", description="Board net entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    code: Observation[str] = Field(
        default_factory=lambda: Observation[str](value="0", state=MaturityState.VERIFIED),
        description="Board net index/code",
    )
    name: Observation[str] = Field(description="Board net name")
    kind: str = "unknown"
    voltage_v: float | None = None
    current_a: float | None = None
    edge_rate_s: float | None = None
    pair_member: str | None = None
    reference_net: str | None = None

    def __init__(
        self,
        name: Any = None,
        kind: str = "unknown",
        voltage_v: float | None = None,
        current_a: float | None = None,
        edge_rate_s: float | None = None,
        pair_member: str | None = None,
        reference_net: str | None = None,
        **kwargs,
    ):
        if name is not None and "name" not in kwargs:
            kwargs["name"] = name
        if kind != "unknown" and "kind" not in kwargs:
            kwargs["kind"] = kind
        if voltage_v is not None and "voltage_v" not in kwargs:
            kwargs["voltage_v"] = voltage_v
        if current_a is not None and "current_a" not in kwargs:
            kwargs["current_a"] = current_a
        if edge_rate_s is not None and "edge_rate_s" not in kwargs:
            kwargs["edge_rate_s"] = edge_rate_s
        if pair_member is not None and "pair_member" not in kwargs:
            kwargs["pair_member"] = pair_member
        if reference_net is not None and "reference_net" not in kwargs:
            kwargs["reference_net"] = reference_net
        super().__init__(**kwargs)

    @property
    def net_name(self) -> str:
        if isinstance(self.name, Observation):
            return str(self.name.value or "")
        return str(self.name or "")


class NetDictList(list):
    """List of nets with transparent dict-like lookup and assignment by net name."""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, str):
            for item in self:
                name = item.name.value if hasattr(item.name, "value") else getattr(item, "name", None)
                if name == key:
                    return item
            raise KeyError(key)
        return super().__getitem__(key)

    def __setitem__(self, key: Any, value: Any) -> None:
        if isinstance(key, str):
            for i, item in enumerate(self):
                name = item.name.value if hasattr(item.name, "value") else getattr(item, "name", None)
                if name == key:
                    super().__setitem__(i, value)
                    return
            self.append(value)
            return
        super().__setitem__(key, value)

    def __contains__(self, key: Any) -> bool:
        if isinstance(key, str):
            for item in self:
                name = item.name.value if hasattr(item.name, "value") else getattr(item, "name", None)
                if name == key:
                    return True
            return False
        return super().__contains__(key)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def items(self) -> Any:
        for item in self:
            name = item.name.value if hasattr(item.name, "value") else getattr(item, "name", None)
            yield (str(name), item)

    def values(self) -> Any:
        return iter(self)

    def keys(self) -> Any:
        for item in self:
            name = item.name.value if hasattr(item.name, "value") else getattr(item, "name", None)
            yield str(name)

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: Any, handler: Any) -> Any:
        from pydantic_core import core_schema
        return core_schema.no_info_after_validator_function(
            cls,
            core_schema.list_schema(core_schema.any_schema()),
        )


class Track(BaseModel):
    """Routed copper trace segment or arc."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(default="track", description="Track entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    layer: Observation[str] = Field(description="Routing copper layer")
    net: Observation[str] = Field(description="Carried net name")
    width: Observation[float] = Field(description="Trace width in mm")
    start: Observation[Point] = Field(description="Start coordinate")
    end: Observation[Point] = Field(description="End coordinate")
    mid: Observation[Point] = Field(
        default_factory=lambda: Observation[Point](value=None, state=MaturityState.UNKNOWN),
        description="Arc midpoint coordinate (for curved traces)",
    )
    kind: str = Field(default="segment", description="Segment kind (segment, arc)")

    def __init__(
        self,
        net_name: Any = None,
        start_mm: Any = None,
        end_mm: Any = None,
        width_mil: float | None = None,
        layer: Any = None,
        **kwargs,
    ):
        if net_name is not None and "net" not in kwargs:
            kwargs["net"] = net_name
        if start_mm is not None and "start" not in kwargs:
            kwargs["start"] = Point(x=start_mm[0], y=start_mm[1]) if isinstance(start_mm, (tuple, list)) else start_mm
        if end_mm is not None and "end" not in kwargs:
            kwargs["end"] = Point(x=end_mm[0], y=end_mm[1]) if isinstance(end_mm, (tuple, list)) else end_mm
        if width_mil is not None and "width" not in kwargs:
            kwargs["width"] = width_mil / 39.3701
        if layer is not None and "layer" not in kwargs:
            kwargs["layer"] = layer
        super().__init__(**kwargs)

    @property
    def net_name(self) -> str:
        if isinstance(self.net, Observation):
            return str(self.net.value or "")
        return str(self.net or "")

    @net_name.setter
    def net_name(self, val: str) -> None:
        self.net = observation(val)

    @property
    def width_mil(self) -> float:
        val = self.width.value if isinstance(self.width, Observation) else self.width
        return float(val or 0.0) * 39.3701

    @width_mil.setter
    def width_mil(self, val: float) -> None:
        self.width = observation(val / 39.3701)

    @property
    def start_mm(self) -> tuple[float, float]:
        pt = self.start.value if isinstance(self.start, Observation) else self.start
        if pt is None:
            return (0.0, 0.0)
        return (float(pt.x), float(pt.y))

    @start_mm.setter
    def start_mm(self, val: tuple[float, float]) -> None:
        self.start = observation(Point(x=val[0], y=val[1]))

    @property
    def end_mm(self) -> tuple[float, float]:
        pt = self.end.value if isinstance(self.end, Observation) else self.end
        if pt is None:
            return (0.0, 0.0)
        return (float(pt.x), float(pt.y))

    @end_mm.setter
    def end_mm(self, val: tuple[float, float]) -> None:
        self.end = observation(Point(x=val[0], y=val[1]))


class Via(BaseModel):
    """Board drilled via."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(default="via", description="Via entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    net: Observation[str] = Field(
        default_factory=lambda: Observation[str](value=None, state=MaturityState.UNKNOWN),
        description="Carried net name",
    )
    size: Observation[float] = Field(
        default_factory=lambda: Observation[float](value=0.6, state=MaturityState.VERIFIED),
        description="Via pad diameter in mm",
    )
    drill: Observation[float] = Field(
        default_factory=lambda: Observation[float](value=0.3, state=MaturityState.VERIFIED),
        description="Via hole drill diameter in mm",
    )
    position: Observation[Point] = Field(
        default_factory=lambda: Observation[Point](value=Point(x=0.0, y=0.0), state=MaturityState.VERIFIED),
        description="Via coordinate",
    )
    layers: Observation[list[str]] = Field(
        default_factory=lambda: Observation[list[str]](value=["F.Cu", "B.Cu"], state=MaturityState.VERIFIED),
        description="Connected copper layers",
    )
    rule_metadata: Observation[RawConstruct] = Field(
        alias="ruleMetadata",
        default_factory=lambda: Observation[RawConstruct](value=None, state=MaturityState.UNKNOWN),
        description="Rule check metadata",
    )

    def __init__(
        self,
        net_name: Any = None,
        position_mm: Any = None,
        drill_mil: float | None = None,
        outer_diameter_mil: float | None = None,
        layers: Any = None,
        **kwargs,
    ):
        if net_name is not None and "net" not in kwargs:
            kwargs["net"] = net_name
        if position_mm is not None and "position" not in kwargs:
            kwargs["position"] = Point(x=position_mm[0], y=position_mm[1]) if isinstance(position_mm, (tuple, list)) else position_mm
        if drill_mil is not None and "drill" not in kwargs:
            kwargs["drill"] = drill_mil / 39.3701
        if outer_diameter_mil is not None and "size" not in kwargs:
            kwargs["size"] = outer_diameter_mil / 39.3701
        if layers is not None and "layers" not in kwargs:
            kwargs["layers"] = list(layers) if isinstance(layers, (tuple, list)) else layers
        super().__init__(**kwargs)

    @property
    def net_name(self) -> str | None:
        if isinstance(self.net, Observation):
            return self.net.value
        return self.net

    @net_name.setter
    def net_name(self, val: str | None) -> None:
        self.net = observation(val)

    @property
    def drill_mil(self) -> float:
        val = self.drill.value if isinstance(self.drill, Observation) else self.drill
        return float(val or 0.0) * 39.3701

    @drill_mil.setter
    def drill_mil(self, val: float) -> None:
        self.drill = observation(val / 39.3701)

    @property
    def outer_diameter_mil(self) -> float:
        val = self.size.value if isinstance(self.size, Observation) else self.size
        return float(val or 0.0) * 39.3701

    @outer_diameter_mil.setter
    def outer_diameter_mil(self, val: float) -> None:
        self.size = observation(val / 39.3701)

    @property
    def annular_ring_mil(self) -> float:
        return (self.outer_diameter_mil - self.drill_mil) / 2.0

    @property
    def position_mm(self) -> tuple[float, float]:
        pt = self.position.value if isinstance(self.position, Observation) else self.position
        if pt is None:
            return (0.0, 0.0)
        return (float(pt.x), float(pt.y))

    @position_mm.setter
    def position_mm(self, val: tuple[float, float]) -> None:
        self.position = observation(Point(x=val[0], y=val[1]))


class Zone(BaseModel):
    """Copper pour zone or keepout."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Zone/pour entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    net: Observation[str] = Field(description="Zone net name")
    layers: Observation[list[str]] = Field(description="Zone copper layers")
    keepout: Observation[bool] = Field(
        default_factory=lambda: Observation[bool](value=False, state=MaturityState.VERIFIED),
        description="Whether zone is a keepout area",
    )
    rule_metadata: Observation[RawConstruct] = Field(
        alias="ruleMetadata",
        default_factory=lambda: Observation[RawConstruct](value=None, state=MaturityState.UNKNOWN),
        description="Rule check metadata",
    )


class Layer(BaseModel):
    """Board physical layer stackup entry."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Layer entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    name: Observation[str] = Field(description="Layer canonical name (e.g. F.Cu, Edge.Cuts)")
    type: Observation[str] = Field(description="Layer type (signal, user, mixed, power)")
    ordinal: Observation[float] = Field(description="Layer sequence ordinal number")


class Outline(BaseModel):
    """Board Edge.Cuts outline geometry segment."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(default="outline", description="Outline segment ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    layer: Observation[str] = Field(
        default_factory=lambda: Observation[str](value="Edge.Cuts", state=MaturityState.VERIFIED),
        description="Outline layer (normally Edge.Cuts)",
    )
    start: Observation[Point] | None = Field(
        default=None,
        description="Start coordinate",
    )
    end: Observation[Point] | None = Field(
        default=None,
        description="End coordinate",
    )
    mid: Observation[Point] = Field(
        default_factory=lambda: Observation[Point](value=None, state=MaturityState.UNKNOWN),
        description="Arc midpoint coordinate",
    )
    center: Observation[Point] = Field(
        default_factory=lambda: Observation[Point](value=None, state=MaturityState.UNKNOWN),
        description="Circle/arc center coordinate",
    )
    kind: str = Field(default="segment", description="Shape kind (rect, segment, arc, circle)")
    raw: RawConstruct = Field(
        default_factory=lambda: RawConstruct(token="line", text="", provenance=[]),
        description="Raw KiCad construct",
    )
    geometry_supported: bool | None = Field(
        default=True,
        alias="geometrySupported",
        description="Whether geometry format is fully supported",
    )

    def __init__(
        self,
        start: Any = None,
        end: Any = None,
        layer: Any = "Edge.Cuts",
        **kwargs,
    ):
        if start is not None and "start" not in kwargs:
            kwargs["start"] = Point(x=start.x, y=start.y) if hasattr(start, "x") else (Point(x=start[0], y=start[1]) if isinstance(start, (tuple, list)) else start)
        if end is not None and "end" not in kwargs:
            kwargs["end"] = Point(x=end.x, y=end.y) if hasattr(end, "x") else (Point(x=end[0], y=end[1]) if isinstance(end, (tuple, list)) else end)
        if layer is not None and "layer" not in kwargs:
            kwargs["layer"] = layer
        super().__init__(**kwargs)

    @property
    def start_mm(self) -> tuple[float, float]:
        pt = self.start.value if isinstance(self.start, Observation) else self.start
        if pt is None:
            return (0.0, 0.0)
        return (float(pt.x), float(pt.y))

    @property
    def end_mm(self) -> tuple[float, float]:
        pt = self.end.value if isinstance(self.end, Observation) else self.end
        if pt is None:
            return (0.0, 0.0)
        return (float(pt.x), float(pt.y))


# Alias
Line = Outline


class Board(BaseModel):
    """Complete PCB board model."""

    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)

    id: str = Field(default="board", description="Board entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    thickness: Observation[float] = Field(
        default_factory=lambda: Observation[float](value=1.6, state=MaturityState.VERIFIED),
        description="Board thickness in mm",
    )
    footprints: list[Footprint] = Field(default_factory=list, description="Placed footprints")
    nets: NetDictList = Field(default_factory=NetDictList, description="Board nets")
    tracks: list[Track] = Field(default_factory=list, description="Routed tracks")
    vias: list[Via] = Field(default_factory=list, description="Drilled vias")
    zones: list[Zone] = Field(default_factory=list, description="Copper zones / fills")
    layers: list[Layer] = Field(default_factory=list, description="Layer stackup")
    copper_layers: list[str] = Field(
        default_factory=list,
        description="Copper layer names from layer stackup",
    )
    silkscreen_texts: list[SilkscreenText] = Field(
        default_factory=list,
        description="Board-level and footprint silkscreen text elements",
    )
    outline: list[Outline] = Field(
        default_factory=list,
        description="Board outline boundary segments",
    )
    target_vout_v: float | None = Field(
        default=None,
        description="Target output voltage in Volts",
    )
    target_vin_v: float | None = Field(
        default=None,
        description="Target input voltage in Volts",
    )
    target_iout_a: float | None = Field(
        default=None,
        description="Target output current in Amperes",
    )
    outline_complete: bool = Field(
        default=True,
        alias="outlineComplete",
        description="Whether board outline is closed and validated",
    )
    rule_metadata: Observation[RawConstruct] = Field(
        alias="ruleMetadata",
        default_factory=lambda: Observation[RawConstruct](value=None, state=MaturityState.UNKNOWN),
        description="DRC rule metadata",
    )
    unknown: list[Unsupported] = Field(
        default_factory=list,
        description="Unsupported board constructs",
    )
    copper_oz: float = 1.0
    layer_count: int = 2
    epsilon_r: float = 4.4
    has_ground_plane: bool = False
    fab: str | None = None
    defaults_used: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _wrap_nets(cls, data: Any) -> Any:
        if isinstance(data, dict) and "nets" in data:
            if isinstance(data["nets"], dict):
                net_list = NetDictList()
                for k, v in data["nets"].items():
                    net_list[k] = v
                data["nets"] = net_list
            elif isinstance(data["nets"], list) and not isinstance(data["nets"], NetDictList):
                data["nets"] = NetDictList(data["nets"])
        return data

    @property
    def components(self) -> list[Footprint]:
        return self.footprints

    @components.setter
    def components(self, val: list[Any]) -> None:
        self.footprints = val

    @property
    def edge_cuts(self) -> list[Outline]:
        return self.outline

    @edge_cuts.setter
    def edge_cuts(self, val: list[Outline]) -> None:
        self.outline = val

    @property
    def texts(self) -> list[SilkscreenText]:
        return self.silkscreen_texts

    @texts.setter
    def texts(self, val: list[SilkscreenText]) -> None:
        self.silkscreen_texts = val

    def tracks_of_net(self, net_name: str) -> list[Track]:
        return [
            t for t in self.tracks
            if (getattr(t, "net_name", None) == net_name
                or (hasattr(t.net, "value") and t.net.value == net_name))
        ]

    def vias_of_net(self, net_name: str) -> list[Via]:
        return [
            v for v in self.vias
            if (getattr(v, "net_name", None) == net_name
                or (hasattr(v.net, "value") and v.net.value == net_name))
        ]


class Units(BaseModel):
    """Measurement units configuration."""

    model_config = ConfigDict(populate_by_name=True)

    length: Literal["mm"] = Field(default="mm", description="Length unit (always mm)")
    angle: Literal["deg"] = Field(default="deg", description="Angle unit (always deg)")


class Component(BaseModel):
    """High-level component representation bridging schematic symbol and footprint."""

    model_config = ConfigDict(populate_by_name=True)

    reference: str = Field(default="", description="Reference designator (e.g. U1, C1, R1)")
    value: str | None = Field(default=None, description="Component value/rating")
    footprint: str | None = Field(default=None, description="Assigned footprint identifier")
    library_id: str | None = Field(
        default=None,
        alias="libraryId",
        description="Symbol library identifier",
    )
    manufacturer: str | None = Field(default=None, description="Manufacturer name")
    mpn: str | None = Field(default=None, description="Manufacturer part number")
    package_code: str | None = Field(
        default=None,
        alias="packageCode",
        description="Package code (e.g. 1206, SOT-23-5)",
    )
    pins: list[Any] = Field(default_factory=list, description="Component pins")
    symbol_lib: str = ""
    package: str = ""
    description: str = ""
    geometry_provenance: str = ""
    provenance: str = "component_profile"
    placement_x: float | None = None
    placement_y: float | None = None
    placement_rot: float = 0.0
    schematic_x: float | None = None
    schematic_y: float | None = None
    ref_offset_x: float = 0.0
    ref_offset_y: float | None = None
    package_class: str | None = None
    family: str | None = None
    position_mm: tuple[float, float] = (0.0, 0.0)
    rotation: float = 0.0
    pads: list[Any] = Field(default_factory=list)
    graphic_texts: list[SilkscreenText] = Field(default_factory=list)
    decoupling_pad_xy: tuple[float, float] | None = None

    def __init__(
        self,
        ref: str | None = None,
        reference: str | None = None,
        value: str | None = None,
        footprint: str | None = None,
        symbol_lib: str | None = None,
        pins: Any = None,
        package_class: str | None = None,
        family: str | None = None,
        position_mm: tuple[float, float] | None = None,
        rotation: float = 0.0,
        pads: list[Any] | None = None,
        graphic_texts: list[SilkscreenText] | None = None,
        decoupling_pad_xy: tuple[float, float] | None = None,
        **kwargs,
    ):
        r = ref or reference or kwargs.get("reference", "")
        kwargs["reference"] = r
        if decoupling_pad_xy is not None:
            kwargs["decoupling_pad_xy"] = decoupling_pad_xy
        if value is not None:
            kwargs["value"] = value
        if footprint is not None:
            kwargs["footprint"] = footprint
        if symbol_lib is not None:
            kwargs["symbol_lib"] = symbol_lib
            if "library_id" not in kwargs:
                kwargs["library_id"] = symbol_lib
        if pins is not None:
            kwargs["pins"] = pins
        if package_class is not None:
            kwargs["package_class"] = package_class
        if family is not None:
            kwargs["family"] = family
        if position_mm is not None:
            kwargs["position_mm"] = position_mm
            kwargs["placement_x"] = position_mm[0]
            kwargs["placement_y"] = position_mm[1]
        if rotation != 0.0 or "rotation" not in kwargs:
            kwargs["rotation"] = rotation
            kwargs["placement_rot"] = rotation
        if pads is not None:
            kwargs["pads"] = pads
        if graphic_texts is not None:
            kwargs["graphic_texts"] = graphic_texts
        super().__init__(**kwargs)
        if not self.provenance and self.geometry_provenance:
            self.provenance = self.geometry_provenance
        elif not self.geometry_provenance and self.provenance:
            self.geometry_provenance = self.provenance

    @property
    def ref(self) -> str:
        return self.reference

    @ref.setter
    def ref(self, val: str) -> None:
        self.reference = val

    @property
    def x(self) -> float:
        return self.position_mm[0]

    @property
    def y(self) -> float:
        return self.position_mm[1]


# Alias
ComponentInstance = Component


class Circuit(BaseModel):
    """Root Logic2Board Intermediate Representation (IR 1.0.0)."""

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(default="circuit", description="Circuit name")
    topology: str = Field(default="buck", description="Circuit topology")
    vin: float = Field(default=5.0, description="Nominal input voltage")
    vout: float = Field(default=3.3, description="Nominal output voltage")
    iout: float = Field(default=0.5, description="Nominal output current")
    proposal: Any = Field(default=None, description="Originating proposal if any")

    ir_version: Literal["1.0.0"] = Field(
        default="1.0.0",
        alias="irVersion",
        description="IR specification version (must be 1.0.0)",
    )
    units: Units = Field(default_factory=Units, description="Units configuration")
    sources: list[Source] = Field(
        default_factory=list,
        description="Source input files and adapter metadata",
    )
    schematic: Schematic | None = Field(
        default=None,
        description="Schematic design data or null",
    )
    board: Board | None = Field(
        default=None,
        description="Board layout data or null",
    )
    findings: list[Finding] = Field(
        default_factory=list,
        description="Validation and DRC findings",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Emission and lint warnings",
    )
    raw_components: list[Component] = Field(
        default_factory=list,
        description="Emitted or un-reconciled components",
    )
    raw_nets: list[Any] = Field(
        default_factory=list,
        description="Emitted or un-reconciled nets",
    )

    def __init__(
        self,
        name: Any = "regulator",
        topology: str = "buck",
        components: list[Any] | None = None,
        nets: list[Any] | None = None,
        vin: float = 5.0,
        vout: float = 3.3,
        iout: float = 0.5,
        proposal: Any = None,
        **kwargs,
    ):
        if not isinstance(name, str):
            spec_name = getattr(name, "name", "regulator")
            name = str(spec_name) if isinstance(spec_name, str) else "regulator"
        kwargs["name"] = name
        kwargs["topology"] = topology
        kwargs["vin"] = vin
        kwargs["vout"] = vout
        kwargs["iout"] = iout
        kwargs["proposal"] = proposal
        if components is not None:
            kwargs["raw_components"] = components
        if nets is not None:
            kwargs["raw_nets"] = nets
        super().__init__(**kwargs)

    @property
    def components(self) -> list[Component]:
        """Derive unified components from schematic symbols and board footprints, or raw_components."""
        if not self.schematic and not self.board:
            return self.raw_components
        result: list[Component] = []
        sym_by_ref: dict[str, Symbol] = {}
        if self.schematic and self.schematic.symbols:
            for s in self.schematic.symbols:
                if s.reference and s.reference.value:
                    sym_by_ref[s.reference.value] = s

        fp_by_ref: dict[str, Footprint] = {}
        if self.board and self.board.footprints:
            for fp in self.board.footprints:
                if fp.reference and fp.reference.value:
                    fp_by_ref[fp.reference.value] = fp

        all_refs = sorted(set(sym_by_ref.keys()) | set(fp_by_ref.keys()))
        if not all_refs and self.raw_components:
            return self.raw_components

        for ref in all_refs:
            sym = sym_by_ref.get(ref)
            fp = fp_by_ref.get(ref)
            val = (
                (sym.value.value if sym and sym.value else None)
                or (fp.value.value if fp and fp.value else None)
            )
            footprint_id = (
                (fp.library_id.value if fp and fp.library_id else None)
                or (sym.footprint.value if sym and sym.footprint else None)
            )
            lib_id = sym.library_id.value if sym and sym.library_id else None
            pins = sym.pins if sym else []
            result.append(
                Component(
                    reference=ref,
                    value=val,
                    footprint=footprint_id,
                    library_id=lib_id,
                    pins=pins,
                )
            )
        return result

    @components.setter
    def components(self, val: list[Component]) -> None:
        self.raw_components = val

    @property
    def nets(self) -> list[Any]:
        if self.schematic and self.schematic.nets:
            return self.schematic.nets
        if self.board and self.board.nets:
            return self.board.nets
        return self.raw_nets

    @nets.setter
    def nets(self, val: list[Any]) -> None:
        self.raw_nets = val


    @model_validator(mode="after")
    def validate_circuit_consistency(self) -> Circuit:
        """Run structural consistency validators across schematic and board."""
        self._validate_unique_references()
        self._validate_net_membership()
        self._validate_pin_to_pad_parity()
        return self

    def _validate_unique_references(self) -> None:
        """Validator 1: Ensure unique component references in schematic and board."""
        if self.schematic and self.schematic.symbols:
            refs_to_units: dict[str, list[float | None]] = {}
            for s in self.schematic.symbols:
                ref = s.reference.value if s.reference else None
                unit = s.unit.value if s.unit else None
                if ref is not None:
                    refs_to_units.setdefault(ref, []).append(unit)

            for ref, units in refs_to_units.items():
                if len(units) > 1:
                    # Multi-unit symbols must have non-null, distinct unit indices
                    if any(u is None for u in units) or len(set(units)) != len(units):
                        raise ValueError(f"Duplicate schematic component reference: '{ref}'")

        if self.board and self.board.footprints:
            seen_fp_refs: set[str] = set()
            for fp in self.board.footprints:
                ref = fp.reference.value if fp.reference else None
                if ref is not None:
                    if ref in seen_fp_refs:
                        raise ValueError(f"Duplicate board footprint reference: '{ref}'")
                    seen_fp_refs.add(ref)

    def _validate_net_membership(self) -> None:
        """Validator 2: Ensure net member references and pins exist and match."""
        if not self.schematic or not self.schematic.nets:
            return

        symbols_by_ref: dict[str, list[Symbol]] = {}
        if self.schematic.symbols:
            for s in self.schematic.symbols:
                if s.reference and s.reference.value:
                    symbols_by_ref.setdefault(s.reference.value, []).append(s)

        for net in self.schematic.nets:
            net_name = net.name.value if net.name else "unnamed"
            for member in net.members:
                m_ref = member.reference.value if member.reference else None
                m_pin = member.pin.value if member.pin else None

                if m_ref is not None:
                    if m_ref not in symbols_by_ref:
                        raise ValueError(
                            f"Net '{net_name}' references unknown component '{m_ref}'"
                        )
                    sym_list = symbols_by_ref[m_ref]
                    pin_numbers = {
                        p.number.value
                        for sym in sym_list
                        for p in sym.pins
                        if p.number and p.number.value is not None
                    }
                    if m_pin is not None and m_pin not in pin_numbers:
                        raise ValueError(
                            f"Net '{net_name}' references non-existent pin '{m_pin}' "
                            f"on component '{m_ref}'"
                        )

                    # Check net name consistency if declared on pin
                    for sym in sym_list:
                        for p in sym.pins:
                            if (
                                p.number
                                and p.number.value == m_pin
                                and p.net
                                and p.net.value is not None
                            ):
                                if net_name and p.net.value != net_name:
                                    raise ValueError(
                                        f"Pin '{m_pin}' on '{m_ref}' declared net '{p.net.value}' "
                                        f"does not match schematic net '{net_name}'"
                                    )

    def _validate_pin_to_pad_parity(self) -> None:
        """Validator 3: Ensure pin-to-pad parity between schematic symbols and board footprints."""
        if not self.schematic or not self.board:
            return

        symbols_by_ref: dict[str, list[Symbol]] = {}
        if self.schematic.symbols:
            for s in self.schematic.symbols:
                if s.reference and s.reference.value:
                    symbols_by_ref.setdefault(s.reference.value, []).append(s)

        footprints_by_ref: dict[str, Footprint] = {}
        if self.board.footprints:
            for f in self.board.footprints:
                if f.reference and f.reference.value:
                    footprints_by_ref[f.reference.value] = f

        common_refs = set(symbols_by_ref.keys()) & set(footprints_by_ref.keys())
        for ref in common_refs:
            sym_list = symbols_by_ref[ref]
            fp = footprints_by_ref[ref]

            sym_pins = {
                p.number.value
                for sym in sym_list
                for p in sym.pins
                if p.number and p.number.value is not None
            }
            fp_pads = {
                p.number.value
                for p in fp.pads
                if p.number and p.number.value is not None
            }

            if sym_pins and fp_pads and sym_pins != fp_pads:
                raise ValueError(
                    f"Pin-to-pad parity mismatch for component '{ref}': "
                    f"symbol pins {sorted(sym_pins)} vs footprint pads {sorted(fp_pads)}"
                )

            # Net parity between pin and pad
            sym_pin_nets = {
                p.number.value: (p.net.value or "")
                for sym in sym_list
                for p in sym.pins
                if p.number and p.number.value is not None
            }
            fp_pad_nets = {
                p.number.value: (p.net.value or "")
                for p in fp.pads
                if p.number and p.number.value is not None
            }
            for p_num in set(sym_pin_nets.keys()) & set(fp_pad_nets.keys()):
                s_net = sym_pin_nets[p_num]
                f_net = fp_pad_nets[p_num]
                if not s_net and not f_net:
                    continue
                if s_net != f_net:
                    raise ValueError(
                        f"Pin-to-pad net mismatch for component '{ref}' pin/pad '{p_num}': "
                        f"symbol net '{s_net}' vs pad net '{f_net}'"
                    )


# Canonical aliases
Design = Circuit
SynthesizedCircuit = Circuit
ComponentInstance = Component
Point2D = Point
Line = Outline
Text = SilkscreenText
Net = BoardNet
