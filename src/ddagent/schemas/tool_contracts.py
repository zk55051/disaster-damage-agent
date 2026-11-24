"""Typed static signatures and semantic contract documents (03 §4)."""

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ddagent.hashing import canonical_json, sha256_text
from ddagent.schemas.common import ArtifactKind, Category, UtcTimestamp


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, regex_engine="python-re",
                              allow_inf_nan=False, ser_json_inf_nan="constants", hide_input_in_errors=True)


class StaticParam(ContractModel):
    annotation: str | None
    default: Any
    required: bool
    default_source: Literal["missing", "literal", "source"]
    parameter_kind: Literal[
        "positional_only", "positional_or_keyword", "var_positional", "keyword_only", "var_keyword"
    ]


class StaticTool(ContractModel):
    alias: str = Field(min_length=1)
    server: str = Field(min_length=1)
    function: str = Field(min_length=1)
    params: dict[str, StaticParam]
    param_order: list[str]
    description: str
    source: str = Field(pattern=r"^.+#L[1-9]\d*-L[1-9]\d*$")
    signature_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    def signature_payload(self) -> dict[str, Any]:
        """Only static parameter fields and declaration order enter the signature hash."""
        return {"param_order": self.param_order, "params": {
            name: {key: getattr(param, key) for key in StaticParam.model_fields}
            for name, param in self.params.items()
        }}

    @model_validator(mode="after")
    def check_signature(self) -> Self:
        if len(self.param_order) != len(set(self.param_order)) or set(self.param_order) != set(self.params):
            raise ValueError("param_order must contain each parameter exactly once")
        if sha256_text(canonical_json(self.signature_payload())) != self.signature_sha256:
            raise ValueError("signature_sha256 mismatch")
        return self


def validate_tool_names(tools: dict[str, StaticTool]) -> None:
    """Check the DORA name-to-alias rule and one-to-one alias mapping."""
    aliases: dict[str, str] = {}
    for name, tool in tools.items():
        if not name or tool.alias != name.replace(".", "_"):
            raise ValueError(f"invalid alias for {name}")
        if tool.alias in aliases:
            raise ValueError(f"alias collision: {aliases[tool.alias]} and {name} -> {tool.alias}")
        aliases[tool.alias] = name


class DoraToolsSchema(ContractModel):
    dora_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    tools: dict[str, StaticTool]

    @model_validator(mode="after")
    def check_names(self) -> Self:
        validate_tool_names(self.tools)
        return self


ParamKind = Literal[
    "image_in", "raster_in", "vector_in", "classes", "gsd", "distance_m", "number",
    "denominator", "positive_number", "json_data", "string", "bool", "field_path", "label_template",
    "raster_source", "pixel_index",
]
INPUT_KINDS = {"image_in", "raster_in", "vector_in", "raster_source"}
GATEWAY_TOOLS = {"meta_inspect_scene", "ledger_list_artifacts", "task_submit_answer", "task_open"}
MAX_DORA_TOOLS = 62


def validate_tool_capacity(version: int, limit: int | None, count: int) -> None:
    """Keep v1's original quota; v2 requires an explicit, hashed local ceiling."""
    if version == 1:
        if limit is not None:
            raise ValueError("v1 does not accept dora_tool_limit")
        if count + 4 > 15:
            raise ValueError("whitelist plus four gateway tools exceeds 15")
    elif version == 2:
        if type(limit) is not int or not 1 <= limit <= MAX_DORA_TOOLS:
            raise ValueError("v2 requires dora_tool_limit between 1 and 62")
        if count > limit:
            raise ValueError("whitelist exceeds explicit dora_tool_limit")
    else:
        raise ValueError("unknown contract version")


class ParamSemantics(ContractModel):
    kind: ParamKind | None = None
    role: Literal["pre", "post"] | None = None
    accepts: list[ArtifactKind] = Field(default_factory=list)
    bind_from: str | None = None
    schema_from: str | None = None
    only_if_frame: Literal["pixel"] | None = None
    require_bound_gsd: bool = Field(default=False, exclude_if=lambda value: not value)
    pixel_axis: Literal["row", "col"] | None = Field(default=None, exclude_if=lambda value: value is None)
    require_georeferenced: bool = Field(default=False, exclude_if=lambda value: not value)


class ContractParam(StaticParam, ParamSemantics):
    pass


class OutputSpec(ContractModel):
    kind: ArtifactKind
    class_schema_key: str | None = None
    grid_from: str | None = None
    frame_from: str | None = None
    georef: Literal["if_source_crs", "never"] | None = None


class EmptyNote(ContractModel):
    pattern: str = Field(min_length=1)
    semantics: Literal["missing_input", "empty_input"]


class ScalarFlow(ContractModel):
    inputs: dict[str, Literal["evidence", "area_m2", "volume_m3", "depth_m", "capacity_m3", "threshold"]]
    outputs: list[str] = Field(min_length=1)


class ToolSemantics(ContractModel):
    category: Category
    gpu: bool = False
    cacheable: bool = False
    checkpoint: str | None = None
    modality: dict[str, list[Literal["optical", "sar", "multispectral", "unknown"]]] = Field(default_factory=dict)
    same_shape: list[list[str]] = Field(default_factory=list)
    frame_check: list[list[str]] = Field(default_factory=list)
    outputs: dict[str, OutputSpec] = Field(default_factory=dict)
    value_outputs: list[str] = Field(default_factory=list)
    output_exceptions: dict[str, Literal["vectorize_empty_area", "intersect_uncomputable_area",
                                          "buffer_empty_distance"]] = Field(default_factory=dict)
    warn_keys: list[str] = Field(default_factory=list)
    empty_notes: list[EmptyNote] = Field(default_factory=list)
    scalar_flow: ScalarFlow | None = Field(default=None, exclude_if=lambda value: value is None)
    scalar_quantities: dict[str, Literal["area_m2", "volume_m3"]] = Field(default_factory=dict,
                                                                       exclude_if=lambda value: not value)
    coordinate_result: Literal["sample_point", "pixel_to_world"] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    vector_result: Literal["centroid", "filter_by_area", "clip"] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    measurement: Literal["length", "perimeter"] | None = Field(default=None, exclude_if=lambda value: value is None)


class ToolOverride(ToolSemantics):
    params: dict[str, ParamSemantics] = Field(default_factory=dict)


class ToolContract(StaticTool, ToolSemantics):
    params: dict[str, ContractParam]


def _extended(tool: ToolOverride | ToolContract) -> bool:
    return bool(tool.scalar_flow is not None or tool.scalar_quantities or tool.coordinate_result or tool.vector_result or tool.measurement or any(
        p.kind in {"field_path", "label_template", "raster_source", "pixel_index"} or p.require_bound_gsd
        or p.pixel_axis or p.require_georeferenced for p in tool.params.values()))


def _unique(names: list[str], context: str) -> None:
    if len(names) != len(set(names)):
        raise ValueError(f"duplicate names in {context}")
    if any(not name.strip() for name in names):
        raise ValueError(f"empty name in {context}")


def validate_gateway_tools(names: list[str]) -> None:
    if len(names) != 4 or set(names) != GATEWAY_TOOLS:
        raise ValueError("gateway_tools must contain the four specified gateway tools exactly once")


class Overrides(ContractModel):
    version: Literal[1, 2]
    dora_tool_limit: int | None = Field(default=None, ge=1, le=MAX_DORA_TOOLS,
                                      exclude_if=lambda value: value is None)
    initial_whitelist: list[str]
    gateway_tools: list[str]
    global_empty_notes: list[EmptyNote] = Field(default_factory=list)
    tools: dict[str, ToolOverride]

    @model_validator(mode="after")
    def check_lists(self) -> Self:
        if self.version == 1 and "dora_tool_limit" in self.model_fields_set:
            raise ValueError("v1 does not accept dora_tool_limit")
        validate_tool_capacity(self.version, self.dora_tool_limit, len(self.initial_whitelist))
        if self.version == 1 and any(_extended(tool) for tool in self.tools.values()):
            raise ValueError("extended semantics requires v2")
        _unique(self.initial_whitelist, "initial_whitelist")
        validate_gateway_tools(self.gateway_tools)
        return self


class Whitelist(ContractModel):
    tools: list[str]
    source: str = Field(min_length=1)
    approved_by: str | None
    generated_at: UtcTimestamp

    @model_validator(mode="after")
    def check_names(self) -> Self:
        _unique(self.tools, "whitelist")
        return self


def is_path_param(name: str, param: StaticParam) -> bool:
    return name.endswith("_path") or "path" in (param.annotation or "").lower()


def validate_semantics(name: str, signature: StaticTool, semantics: ToolOverride | ToolContract) -> None:
    """Validate every parameter reference, not only keys under params."""
    if semantics.measurement or name in {"vec.length", "vec.perimeter"}:
        mode = semantics.measurement
        vector = semantics.params.get("vector_path")
        gsd = semantics.params.get("pixel_size_m")
        if (mode is None or name != f"vec.{mode}" or set(signature.params) != {"vector_path", "pixel_size_m"}
                or semantics.category != "stat" or semantics.cacheable or semantics.gpu
                or vector is None or vector.kind != "vector_in" or vector.accepts != ["vector"]
                or gsd is None or gsd.kind != "gsd" or gsd.bind_from != "vector_path"
                or gsd.only_if_frame != "pixel" or not gsd.require_bound_gsd
                or semantics.outputs != {"table_path": OutputSpec(kind="table")}
                or semantics.value_outputs != [f"total_{mode}_m"] or semantics.empty_notes
                or semantics.output_exceptions or semantics.scalar_flow or semantics.scalar_quantities
                or semantics.coordinate_result or semantics.vector_result):
            raise ValueError(f"{name}: incomplete measurement table semantics")
    allowed_exceptions = {"ras.vectorize": {"total_area_m2": "vectorize_empty_area"},
                          "vec.intersect": {"intersection_area_m2": "intersect_uncomputable_area"},
                          "vec.buffer": {"distance_input_m": "buffer_empty_distance"}}
    for key, rule in semantics.output_exceptions.items():
        if key not in semantics.value_outputs or allowed_exceptions.get(name, {}).get(key) != rule:
            raise ValueError(f"{name}: invalid conditional output exception {key}")
    if semantics.vector_result is not None:
        mode = semantics.vector_result
        expected_params = {"vector_path", "feature_idx", "raster_path"} if mode == "centroid" else (
            {"vector_path", "min_area_m2", "pixel_size_m"} if mode == "filter_by_area" else
            {"vector_path", "roi_vector_path"})
        expected_values = [] if mode == "centroid" else ["min_area_m2"] if mode == "filter_by_area" else ["input_count", "output_count"]
        output_key = "vector_path" if mode == "filter_by_area" else "clip_path"
        if (name != "vec." + mode or set(signature.params) != expected_params
                or semantics.category != ("calc" if mode == "centroid" else "vector_op")
                or semantics.value_outputs != expected_values or semantics.scalar_flow is not None
                or semantics.scalar_quantities or semantics.coordinate_result or semantics.empty_notes
                or semantics.output_exceptions
                or set(semantics.outputs) != (set() if mode == "centroid" else {output_key})):
            raise ValueError(f"{name}: incomplete conditional vector semantics")
        for path in ({"vector_path", "roi_vector_path"} if mode == "clip" else {"vector_path"}):
            param = semantics.params.get(path)
            if param is None or param.kind != "vector_in" or param.accepts != ["vector"]:
                raise ValueError(f"{name}: conditional vectors require committed artifacts")
        if mode == "centroid":
            raster = semantics.params.get("raster_path")
            if (raster is None or raster.kind != "raster_source" or not raster.require_georeferenced
                    or semantics.params.get("feature_idx") is None
                    or semantics.params["feature_idx"].kind != "number"):
                raise ValueError(f"{name}: centroid reference semantics incomplete")
        else:
            output = semantics.outputs[output_key]
            if output.kind != "vector" or output.frame_from != "vector_path" or output.grid_from is not None:
                raise ValueError(f"{name}: vector output must inherit its primary input frame")
        if mode == "clip" and semantics.frame_check != [["vector_path", "roi_vector_path"]]:
            raise ValueError(f"{name}: clip requires both input frames")
        if mode == "filter_by_area":
            gsd = semantics.params.get("pixel_size_m")
            if (gsd is None or gsd.kind != "gsd" or gsd.bind_from != "vector_path"
                    or gsd.only_if_frame != "pixel" or not gsd.require_bound_gsd):
                raise ValueError(f"{name}: filter requires a bound pixel GSD")
    flow = semantics.scalar_flow
    if not set(semantics.scalar_quantities) <= set(semantics.value_outputs):
        raise ValueError(f"{name}: scalar quantities must name declared value outputs")
    if flow is not None:
        if (semantics.category != "calc" or set(flow.inputs) != set(signature.params)
                or not set(flow.inputs.values()) & {"evidence", "area_m2", "volume_m3"}
                or any(p.annotation not in {"int", "float"} or not p.required for p in signature.params.values())
                or len(set(flow.outputs)) != len(flow.outputs)
                or not set(flow.outputs) <= set(semantics.value_outputs)):
            raise ValueError(f"{name}: invalid scalar_flow inputs or derived outputs")
    if semantics.checkpoint is not None:
        from ddagent.dora_bridge.paths import safe_leaf
        safe_leaf(semantics.checkpoint)
    def existing(param: str) -> None:
        if param not in signature.params:
            raise ValueError(f"{name}: unknown parameter {param}")

    for param in semantics.params:
        existing(param)
    for param, static in signature.params.items():
        semantic = semantics.params.get(param)
        if is_path_param(param, static) and (semantic is None or semantic.kind not in INPUT_KINDS):
            raise ValueError(f"{name}.{param}: path parameter must declare an input kind")
    for param, semantic in semantics.params.items():
        if semantic.kind == "raster_source" and semantic.accepts:
            raise ValueError(f"{name}.{param}: raster_source has fixed compatible raster types")
        if semantic.require_georeferenced and semantic.kind != "raster_source":
            raise ValueError(f"{name}.{param}: require_georeferenced requires raster_source")
        if semantic.kind == "pixel_index" or semantic.pixel_axis is not None:
            target = semantics.params.get(semantic.bind_from)
            if (semantic.kind != "pixel_index" or semantic.pixel_axis is None
                    or signature.params[param].annotation != "int" or target is None
                    or target.kind != "raster_source"):
                raise ValueError(f"{name}.{param}: pixel_index requires int, axis and raster_source binding")
        if semantic.require_bound_gsd and (semantic.kind != "gsd" or semantic.only_if_frame != "pixel"):
            raise ValueError(f"{name}.{param}: require_bound_gsd requires pixel-conditional gsd semantics")
        if semantic.kind == "vector_in" and semantic.accepts and semantic.accepts != ["vector"]:
            raise ValueError(f"{name}.{param}: vector_in accepts must be empty or [vector]")
        if semantic.kind in {"field_path", "label_template"} and signature.params[param].annotation not in {"str", "Optional[str]"}:
            raise ValueError(f"{name}.{param}: field syntax requires a string parameter")
        for field, needed in (("bind_from", {"gsd", "pixel_index"}), ("schema_from", {"classes"})):
            ref = getattr(semantic, field)
            if semantic.kind in needed or ref is not None:
                target = semantics.params.get(ref) if ref else None
                if (semantic.kind not in needed or ref not in signature.params or target is None
                        or target.kind not in INPUT_KINDS):
                    raise ValueError(f"{name}.{param}: {field} must reference an input path parameter")
    if semantics.coordinate_result is not None:
        sample = semantics.coordinate_result == "sample_point"
        expected_name = "ras.sample_point" if sample else "vec.pixel_to_world"
        path = "image_path" if sample else "raster_path"
        row, col = ("row", "col") if sample else ("pixel_row", "pixel_col")
        fields = {row, col, "pixel_values", "is_inside"} if sample else {row, col, "latitude", "longitude", "crs"}
        if (name != expected_name or semantics.category != "calc" or semantics.scalar_flow is not None
                or semantics.scalar_quantities or semantics.outputs or set(semantics.value_outputs) != fields
                or semantics.params.get(path) is None or semantics.params[path].kind != "raster_source"
                or semantics.params[path].require_georeferenced != (not sample)
                or any(semantics.params.get(p) is None or semantics.params[p].kind != "pixel_index"
                       or semantics.params[p].pixel_axis != axis or semantics.params[p].bind_from != path
                       for p, axis in ((row, "row"), (col, "col")))):
            raise ValueError(f"{name}: incomplete coordinate result semantics")
    for param in semantics.modality:
        existing(param)
    for field in ("same_shape", "frame_check"):
        for pair in getattr(semantics, field):
            if len(pair) != 2:
                raise ValueError(f"{name}: {field} requires parameter pairs")
            for param in pair:
                existing(param)
    for output in semantics.outputs.values():
        # class_schema_key refers to a returned field, not an input parameter.
        for ref in (output.grid_from, output.frame_from):
            if ref is not None:
                existing(ref)


class ContractsContent(ContractModel):
    version: Literal[1, 2]
    dora_tool_limit: int | None = Field(default=None, ge=1, le=MAX_DORA_TOOLS,
                                      exclude_if=lambda value: value is None)
    dora_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    whitelist_source: Literal["initial", "formal"]
    whitelist: Whitelist | None
    gateway_tools: list[str]
    global_empty_notes: list[EmptyNote]
    warnings: list[str]
    tools: dict[str, ToolContract]

    @model_validator(mode="after")
    def check_contracts(self) -> Self:
        validate_tool_names(self.tools)
        validate_gateway_tools(self.gateway_tools)
        if self.version == 1 and "dora_tool_limit" in self.model_fields_set:
            raise ValueError("v1 does not accept dora_tool_limit")
        validate_tool_capacity(self.version, self.dora_tool_limit, len(self.tools))
        if self.version == 1 and any(_extended(tool) for tool in self.tools.values()):
            raise ValueError("extended semantics requires v2")
        if (self.whitelist_source == "formal") != (self.whitelist is not None):
            raise ValueError("whitelist provenance is inconsistent")
        if self.whitelist is not None and set(self.whitelist.tools) != set(self.tools):
            raise ValueError("whitelist does not match contract tools")
        for name, tool in self.tools.items():
            validate_semantics(name, tool, tool)
            if tool.alias in GATEWAY_TOOLS:
                raise ValueError(f"alias collision with gateway tool: {tool.alias}")
        return self


class ContractsDocument(ContractsContent):
    contracts_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check_hash(self) -> Self:
        content = self.model_dump(mode="json", exclude={"contracts_sha256"})
        if sha256_text(canonical_json(content)) != self.contracts_sha256:
            raise ValueError("contracts_sha256 mismatch")
        return self
