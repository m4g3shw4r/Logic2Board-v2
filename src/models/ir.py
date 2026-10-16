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

    x: float = Field(description="X coordinate in millimeters")
    y: float = Field(description="Y coordinate in millimeters")
    rotation: float | None = Field(
        default=None,
        description="Rotation angle in degrees",
    )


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

    text: str = Field(description="Text content")
    layer: str = Field(description="Silkscreen layer (e.g. F.SilkS, B.SilkS)")
    x: float = Field(description="World X coordinate in mm")
    y: float = Field(description="World Y coordinate in mm")
    width_mm: float = Field(default=1.0, description="Text width in mm")
    height_mm: float = Field(default=1.0, description="Text height in mm")
    stroke_width_mm: float = Field(default=0.15, description="Stroke width in mm")


class Pad(BaseModel):
    """Physical footprint copper pad."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Pad entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    number: Observation[str] = Field(description="Pad number matching symbol pin number")
    type: Observation[str] = Field(description="Pad type (e.g. smd, thru_hole, np_thru_hole)")
    shape: Observation[str] = Field(description="Pad shape (e.g. rect, circle, oval, roundrect)")
    net: Observation[str] = Field(description="Connected net name")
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
    position: Observation[Point] = Field(description="Pad coordinate position")
    size: Observation[Point] = Field(description="Pad dimensions (width=x, height=y)")
    layers: Observation[list[str]] = Field(description="Pad copper layers")
    rotation: float = Field(default=0.0, description="Pad rotation in degrees")
    rule_metadata: Observation[RawConstruct] = Field(
        alias="ruleMetadata",
        default_factory=lambda: Observation[RawConstruct](value=None, state=MaturityState.UNKNOWN),
        description="Rule check metadata",
    )


class Footprint(BaseModel):
    """Board physical footprint placement."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Footprint entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    reference: Observation[str] = Field(
        description="Reference designator matching schematic symbol",
    )
    value: Observation[str] = Field(description="Component value")
    library_id: Observation[str] = Field(
        alias="libraryId",
        description="Footprint library identifier",
    )
    layer: Observation[str] = Field(description="Board placement layer (e.g. F.Cu, B.Cu)")
    schematic_path: Observation[str] = Field(
        alias="schematicPath",
        default_factory=lambda: Observation[str](value=None, state=MaturityState.UNKNOWN),
        description="Hierarchical schematic UUID path",
    )
    position: Observation[Point] = Field(description="Board placement coordinate and rotation")
    placement: Observation[str] = Field(
        description="Placement status (position_recorded, unplaced, unknown)",
    )
    attributes: Observation[list[str]] = Field(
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


class BoardNet(BaseModel):
    """Board net definition."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Board net entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    code: Observation[str] = Field(description="Board net index/code")
    name: Observation[str] = Field(description="Board net name")


class Track(BaseModel):
    """Routed copper trace segment or arc."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Track entity ID")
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
    kind: str = Field(description="Segment kind (segment, arc)")


class Via(BaseModel):
    """Board drilled via."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(description="Via entity ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    net: Observation[str] = Field(description="Carried net name")
    size: Observation[float] = Field(description="Via pad diameter in mm")
    drill: Observation[float] = Field(description="Via hole drill diameter in mm")
    position: Observation[Point] = Field(description="Via coordinate")
    layers: Observation[list[str]] = Field(description="Connected copper layers")
    rule_metadata: Observation[RawConstruct] = Field(
        alias="ruleMetadata",
        default_factory=lambda: Observation[RawConstruct](value=None, state=MaturityState.UNKNOWN),
        description="Rule check metadata",
    )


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

    id: str = Field(description="Outline segment ID")
    provenance: list[Provenance] = Field(
        default_factory=list,
        description="Source provenance traces",
    )
    layer: Observation[str] = Field(description="Outline layer (normally Edge.Cuts)")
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
    kind: str = Field(description="Shape kind (rect, segment, arc, circle)")
    raw: RawConstruct = Field(description="Raw KiCad construct")
    geometry_supported: bool | None = Field(
        default=None,
        alias="geometrySupported",
        description="Whether geometry format is fully supported",
    )


class Board(BaseModel):
    """Complete PCB board model."""

    model_config = ConfigDict(populate_by_name=True)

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
    nets: list[BoardNet] = Field(default_factory=list, description="Board nets")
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


class Units(BaseModel):
    """Measurement units configuration."""

    model_config = ConfigDict(populate_by_name=True)

    length: Literal["mm"] = Field(default="mm", description="Length unit (always mm)")
    angle: Literal["deg"] = Field(default="deg", description="Angle unit (always deg)")


class Component(BaseModel):
    """High-level component representation bridging schematic symbol and footprint."""

    model_config = ConfigDict(populate_by_name=True)

    reference: str = Field(description="Reference designator (e.g. U1, C1, R1)")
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
    pins: list[Pin] = Field(default_factory=list, description="Component pins")


class Circuit(BaseModel):
    """Root Logic2Board Intermediate Representation (IR 1.0.0)."""

    model_config = ConfigDict(populate_by_name=True)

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

    @property
    def components(self) -> list[Component]:
        """Derive unified components from schematic symbols and board footprints."""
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
                p.number.value: p.net.value
                for sym in sym_list
                for p in sym.pins
                if p.number and p.net and p.number.value is not None and p.net.value is not None
            }
            fp_pad_nets = {
                p.number.value: p.net.value
                for p in fp.pads
                if p.number and p.net and p.number.value is not None and p.net.value is not None
            }
            for p_num in set(sym_pin_nets.keys()) & set(fp_pad_nets.keys()):
                if sym_pin_nets[p_num] != fp_pad_nets[p_num]:
                    raise ValueError(
                        f"Pin-to-pad net mismatch for component '{ref}' pin/pad '{p_num}': "
                        f"symbol net '{sym_pin_nets[p_num]}' vs pad net '{fp_pad_nets[p_num]}'"
                    )


# Alias for legacy compatibility
Design = Circuit
