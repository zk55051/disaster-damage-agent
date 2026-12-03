"""Pure P1–P8 rules and a single enforce/shadow interpreter (03 §5)."""

import copy
import math
from dataclasses import dataclass, field, replace
from typing import Any

from ddagent.contracts.loader import Contracts
from ddagent.gateway.parameters import parameter_schema, validate_args
from ddagent.guards.coordinates import georeferenced, raster_shape
from ddagent.guards.events import guard_event, rejection_error
from ddagent.guards.fields import valid_field, valid_template
from ddagent.guards.frames import bound_gsd, gsd_candidates, source_image, within_one_percent
from ddagent.guards.profiles import Profile
from ddagent.guards.scalars import EVIDENCE_ROLES, SOURCE_PATTERN, resolve_scalars
from ddagent.guards.scope import check_S0
from ddagent.ledger.handles import HandleRegistry
from ddagent.schemas.calls import Binding, ToolCallRecord
from ddagent.schemas.common import Scope
from ddagent.schemas.errors import ErrorObject, GuardEvent
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.session import InputRecord, Session
from ddagent.schemas.tool_contracts import INPUT_KINDS, ToolContract
from ddagent.timeutil import parse_iso


@dataclass(frozen=True)
class PreContext:
    tool: ToolContract | None
    args: dict[str, Any]
    records: dict[str, InputRecord | Artifact]
    registry: HandleRegistry
    contracts: Contracts
    session: Session
    succeeded_calls: frozenset[str] = frozenset()
    schema: dict | None = None
    scope_errors: dict[str, str] = field(default_factory=dict)
    allow_raw_paths: bool = False
    calls: list[ToolCallRecord] = field(default_factory=list)
    public_metadata: dict = field(default_factory=dict)
    vector_pixel_sizes: list[Any] = field(default_factory=list)
    product_submission: bool = False


@dataclass(frozen=True)
class Rewrite:
    event: GuardEvent
    arg: str
    value: Any
    remove: bool = False


@dataclass
class PreResult:
    resolved_args: dict[str, Any]
    bindings: list[Binding] = field(default_factory=list)
    guard_events: list[GuardEvent] = field(default_factory=list)
    shadow_events: list[GuardEvent] = field(default_factory=list)
    error: ErrorObject | None = None
    hint: dict[str, Any] | None = None


def schema_for(tool: ToolContract) -> dict:
    properties = {name: parameter_schema(param) for name, param in tool.params.items()}
    if tool.scalar_flow:
        for name, role in tool.scalar_flow.inputs.items():
            properties[name] = {"anyOf": [properties[name], {"type": "string", "pattern": SOURCE_PATTERN}],
                "description": (f"Explicit source: @sN.field from an earlier successful declared output; role={role}" if role in EVIDENCE_ROLES
                                else f"Explicit source: @public.name from metadata.scalar_constants with role={role}")}
    return {"type": "object", "properties": properties,
            "required": [name for name in tool.param_order if tool.params[name].required],
            "additionalProperties": False}


def resolve_records(args: dict, tool: ToolContract | None, registry: HandleRegistry, *,
                    allow_raw_paths: bool = False) -> dict[str, InputRecord | Artifact]:
    result = {}
    for name in tool.param_order if tool else []:
        if tool.params[name].kind not in INPUT_KINDS or name not in args:
            continue
        try:
            result[name] = registry.get(args[name])
        except ValueError:
            if allow_raw_paths:
                # Replay adapters normally map to handles. Registered raw paths
                # retain exactly the same provenance and identity checks.
                matches = [r for r in [*registry.inputs, *registry.artifacts.values()]
                           if args[name] == (r.abs_path if isinstance(r, InputRecord) else r.path)]
                if len(matches) == 1:
                    result[name] = matches[0]
    return result


def check_P1(ctx: PreContext) -> list[GuardEvent]:
    schema = ctx.schema or (schema_for(ctx.tool) if ctx.tool else None)
    field_errors = ctx.tool and any(
        (param.kind == "field_path" and not valid_field(ctx.args[name], optional=not param.required)) or
        (param.kind == "label_template" and not valid_template(ctx.args[name]))
        for name, param in ctx.tool.params.items() if name in ctx.args)
    if schema is None or not validate_args(ctx.args, schema) or field_errors:
        return [guard_event("P1", "E-01", "reject", "tool is not allowed or arguments do not match schema",
                            detail={"hint": {"available_tools": sorted(ctx.contracts.alias_to_dotted)}})]
    return []


def _modality_tools(ctx: PreContext) -> dict[str, str]:
    return {"+".join(tool.modality[p][0] for p in tool.param_order if p in tool.modality): tool.alias
            for _, tool in sorted(ctx.contracts.tools.items()) if tool.modality}


def check_P2(ctx: PreContext) -> list[GuardEvent]:
    result = []
    for name in ctx.tool.param_order:
        record = ctx.records.get(name)
        if name in ctx.tool.modality and isinstance(record, InputRecord):
            if record.declared.modality not in ctx.tool.modality[name]:
                result.append(guard_event("P2", "E-13", "reject", f"{name} modality does not match this tool",
                    source="model", detail={"arg": name, "hint": {"available_tools": _modality_tools(ctx)}}))
    for a, b in ctx.tool.same_shape:
        left, right = ctx.records.get(a), ctx.records.get(b)
        if isinstance(left, InputRecord) and isinstance(right, InputRecord):
            if (left.file.width, left.file.height) != (right.file.width, right.file.height):
                result.append(guard_event("P2", "E-13", "reject", "pre/post image dimensions differ",
                                         source="data", detail={"args": [a, b]}))
    return result


def check_P3(ctx: PreContext) -> list[GuardEvent]:
    result, roles = [], {}
    for name in ctx.tool.param_order:
        role, record = ctx.tool.params[name].role, ctx.records.get(name)
        if role and isinstance(record, InputRecord):
            roles[role] = record
            if record.role != role + "_image":
                result.append(guard_event("P3", "E-13", "reject", f"{name} requires the {role}_image role",
                                         source="model", detail={"arg": name}))
    if set(roles) == {"pre", "post"}:
        pre, post = (roles[role].declared.timestamp for role in ("pre", "post"))
        if pre is None or post is None:
            result.append(guard_event("P3", "E-13", "info", "timestamp not checked", source="data"))
        elif parse_iso(pre) >= parse_iso(post):
            result.append(guard_event("P3", "E-13", "reject", "pre timestamp must precede post timestamp",
                                     source="data"))
    return result


def check_P4(ctx: PreContext) -> list[GuardEvent]:
    result = []
    for name in ctx.tool.param_order:
        param, record = ctx.tool.params[name], ctx.records.get(name)
        if param.kind not in INPUT_KINDS:
            continue
        if not param.required and ctx.args.get(name) is None:
            continue
        valid = False
        if param.kind == "image_in":
            valid = isinstance(record, InputRecord) and record.file.width is not None
        elif param.kind == "raster_in":
            valid = isinstance(record, Artifact) and record.kind in param.accepts
        elif param.kind == "raster_source":
            valid = ((isinstance(record, InputRecord) and record.file.width is not None
                      and record.file.height is not None) or
                     (isinstance(record, Artifact) and record.kind == "raster_mask"))
        elif param.kind == "vector_in":
            valid = ((isinstance(record, Artifact) and record.kind == "vector") or
                     (isinstance(record, InputRecord) and record.role == "vector_layer"))
            if param.accepts:
                valid = valid and isinstance(record, Artifact) and record.kind in param.accepts
        if isinstance(record, Artifact):
            expected = f"{ctx.session.run_id}/{ctx.session.task_id}/{ctx.session.attempt_id}/{record.handle}"
            valid = valid and record.call_id in ctx.succeeded_calls and record.key == expected
        if not valid:
            result.append(guard_event("P4", "E-05", "reject", f"{name} requires a compatible committed input",
                detail={"arg": name, "hint": {"available_handles": sorted(
                    [r.handle for r in ctx.registry.inputs] + list(ctx.registry.artifacts))}}))
    return result


def check_P5(ctx: PreContext) -> list[GuardEvent | Rewrite]:
    result = []
    for name in ctx.tool.param_order:
        param = ctx.tool.params[name]
        if param.kind != "classes":
            continue
        values, source = ctx.args.get(name), ctx.records.get(param.schema_from)
        schema = source.class_schema if isinstance(source, Artifact) else None
        detail = {"arg": name, "hint": {"class_schema": schema or {}}}
        if not isinstance(values, list) or not values:
            result.append(guard_event("P5", "E-02", "reject", "empty classes counts every non-zero pixel", detail=detail))
        elif (not all(type(v) is int for v in values) or schema is None or
              not all(str(v) in schema for v in values)):
            result.append(guard_event("P5", "E-02", "reject",
                                     f"classes {values} not in class_schema of {ctx.args.get(param.schema_from)}",
                                     detail=detail))
        elif len(set(values)) != len(values):
            bound = list(dict.fromkeys(values))
            event = guard_event("P5", "E-02", "rewrite", f"{name} deduplicated {values} -> {bound}",
                detail={"arg": name, "llm_value": values, "bound_value": bound,
                        "source": "class_schema:" + source.handle})
            result.append(Rewrite(event, name, bound))
    return result


def check_P6(ctx: PreContext) -> list[GuardEvent | Rewrite]:
    result = []
    for name in ctx.tool.param_order:
        param = ctx.tool.params[name]
        if param.kind != "gsd":
            continue
        record = ctx.records.get(param.bind_from)
        if param.only_if_frame == "pixel" and record and record.frame.startswith("world:"):
            result.append(guard_event("P6", "E-03", "info",
                f"{name} retained for world frame; DORA measures in UTM", detail={"arg": name}))
            continue
        image = source_image(record, ctx.registry, ctx.contracts)
        bound, source = bound_gsd(image)
        original = ctx.args.get(name)
        if ctx.tool.vector_result == "filter_by_area" and record and record.frame.startswith("pixel:"):
            try:
                invalid = any(value is not None and (isinstance(value, bool) or bound is None
                    or not math.isfinite(float(value)) or not within_one_percent(bound, float(value)))
                    for value in ctx.vector_pixel_sizes)
            except (ValueError, TypeError, OverflowError):
                invalid = True
            if invalid:
                result.append(guard_event("P6", "E-04", "reject", "vector pixel_size_m attributes contradict bound GSD",
                                          source="data", detail={"arg": name}))
        if bound is None:
            if param.required or param.require_bound_gsd:
                result.append(guard_event("P6", "E-04", "reject", f"{name} has no GSD source", source="data",
                                         detail={"arg": name}))
            else:
                result.append(Rewrite(guard_event("P6", "E-04", "warn",
                    f"{name} omitted: no GSD source", source="data", detail={"arg": name}), name, None, remove=True))
            continue
        declared, measured = gsd_candidates(image)
        if declared is not None and measured is not None and not within_one_percent(declared, measured):
            result.append(guard_event("P6", "E-03", "warn", f"{name} declaration differs from file GSD by more than 1%",
                detail={"arg": name, "declared_value": declared, "file_value": measured, "source": source}))
        if original != bound:
            event = guard_event("P6", "E-03", "rewrite", f"{name} rewritten {original} -> {bound} ({source})",
                detail={"arg": name, "llm_value": original, "bound_value": bound, "source": source})
            result.append(Rewrite(event, name, bound))
    return result


def check_P7(ctx: PreContext) -> list[GuardEvent]:
    result = []
    if ctx.tool.vector_result == "centroid" and ctx.args.get("raster_path") is not None:
        vector, raster = ctx.records.get("vector_path"), ctx.records.get("raster_path")
        if isinstance(vector, Artifact) and vector.frame.startswith("pixel:") and raster is not None:
            grid = raster.grid_source if isinstance(raster, Artifact) else raster.handle
            if vector.grid_source != grid:
                result.append(guard_event("P7", "E-04", "reject", "centroid reference uses another pixel grid"))
    for name, param in ctx.tool.params.items():
        if param.require_georeferenced:
            if not param.required and ctx.args.get(name) is None:
                continue
            record = ctx.records.get(name)
            source = source_image(record, ctx.registry, ctx.contracts)
            valid = source is not None and georeferenced(source.file.crs, source.file.transform)
            if isinstance(record, Artifact):
                valid = valid and record.file_georeferenced and record.frame.startswith("world:")
            if not valid:
                result.append(guard_event("P7", "E-04", "reject", "world coordinates require a georeferenced raster receipt",
                                          source="data", detail={"arg": name}))
    for a, b in ctx.tool.frame_check:
        left, right = ctx.records.get(a), ctx.records.get(b)
        frames = [r.frame if r else "unknown" for r in (left, right)]
        f, g = frames
        if any(not value.startswith(("pixel:", "world:")) for value in frames):
            action, message = "warn", "coordinate frame unknown"
        elif (f.startswith("pixel:") or g.startswith("pixel:")) and f != g:
            action, message = "reject", "incompatible pixel/world frames or different pixel grids"
        elif f != g:
            action, message = "warn", "world CRS differ; DORA will reproject"
        else:
            continue
        result.append(guard_event("P7", "E-04", action, message, source="model",
                                 detail={"args": [a, b], "frames": frames}))
    return result


def check_P8(ctx: PreContext) -> list[GuardEvent]:
    result = []
    if ctx.tool.vector_result == "centroid":
        record = ctx.records.get("vector_path")
        index = ctx.args.get("feature_idx", 0)
        if isinstance(record, Artifact) and record.feature_count and not (index == -1 or 0 <= index < record.feature_count):
            result.append(guard_event("P8", "E-15", "reject", "feature_idx is outside the vector feature range"))
    for name in ctx.tool.param_order:
        param, value = ctx.tool.params[name], ctx.args.get(name)
        kind = param.kind
        if kind == "pixel_index":
            shape = raster_shape(ctx.records.get(param.bind_from))
            limit = shape[0 if param.pixel_axis == "row" else 1] if shape else None
            if type(value) is not int or limit is None or not 0 <= value < limit:
                result.append(guard_event("P8", "E-15", "reject", f"{name} is outside the raster grid",
                                         detail={"arg": name, "axis": param.pixel_axis, "limit": limit}))
        if ((kind == "denominator" and value == 0)
                or (kind in {"distance_m", "positive_number"} and value is not None and value <= 0)):
            result.append(guard_event("P8", "E-15", "reject", f"{name} violates the numeric precondition",
                                     detail={"arg": name}))
    return result


RULES = (check_P1, check_S0, check_P2, check_P3, check_P4, check_P5, check_P6, check_P7, check_P8)


def run_pre_guard(ctx: PreContext, profile: Profile) -> PreResult:
    """Evaluate the same pure rules; shadow never updates even its working copy."""
    working = copy.deepcopy(ctx.args)
    result = PreResult(copy.deepcopy(ctx.args))
    ctx = replace(ctx, args=working, allow_raw_paths=profile.allow_raw_paths)
    for rule in RULES:
        check = rule.__name__.removeprefix("check_")
        if ctx.tool is None and check not in {"P1", "S0"}:
            continue
        enforced = profile.enforces(check)
        for item in rule(ctx):
            event = (item.event if isinstance(item, Rewrite) else item).model_copy(update={"enforced": enforced}, deep=True)
            (result.guard_events if enforced else result.shadow_events).append(event)
            if not enforced:
                continue
            if event.action == "reject":
                result.error, result.hint = rejection_error(event), event.detail.get("hint")
                return result
            if isinstance(item, Rewrite):
                if item.remove:
                    working.pop(item.arg, None)
                    result.resolved_args.pop(item.arg, None)
                else:
                    working[item.arg] = copy.deepcopy(item.value)
                    result.resolved_args[item.arg] = copy.deepcopy(item.value)
                if event.action == "rewrite":
                    result.bindings.append(Binding.model_validate(event.detail))
        if check == "S0":
            if ctx.tool and ctx.tool.scalar_flow:
                try:
                    values, bindings = resolve_scalars(ctx.tool, working, ctx.contracts.tools, ctx.calls,
                        Scope(run_id=ctx.session.run_id, task_id=ctx.session.task_id,
                              attempt_id=ctx.session.attempt_id, session=ctx.session.session),
                        ctx.session.next_step - 1, ctx.public_metadata)
                except ValueError as exc:
                    event = guard_event("S0", "E-05", "reject", str(exc))
                    result.guard_events.append(event)
                    result.error = rejection_error(event)
                    return result
                working.update(values)
                result.resolved_args.update(values)
                result.bindings.extend(bindings)
                # References are numeric before downstream rules and execution.
                if not validate_args(working, {**schema_for(ctx.tool), "properties": {
                        name: parameter_schema(param) for name, param in ctx.tool.params.items()}}):
                    event = guard_event("P1", "E-01", "reject", "resolved scalar does not match native numeric type")
                    result.guard_events.append(event)
                    result.error = rejection_error(event)
                    return result
            for name, record in ctx.records.items():
                result.resolved_args[name] = record.abs_path if isinstance(record, InputRecord) else record.path
    return result
