"""Machine-readable schemas for every public SWCLI protocol operation."""

from __future__ import annotations

from copy import deepcopy
from itertools import combinations
from . import equation_edit, assembly_diagnostics, move_face, parametric_edits, segment_edit
from dataclasses import dataclass, replace
from math import isfinite
from re import fullmatch, search
from typing import Any, Dict, Optional

from . import guided_loft
from . import circle_position, simple_hole, fillet_edges, fillet_radius_contract, cut_end
from . import sweep_cut
from . import drawing_table_instances as instance
from .weldment_contract import PATH_LENGTH_MM, PROFILE_CONFIGURATION, WELDMENT_OPERATION
from . import linear_pattern, linear_pattern_edit, shell_edit
from . import feature_lifecycle as lifecycle
from . import full_circle, circle_count, radial_pattern
from . import sketch_constraints, point_distance
from .circular_pattern import CIRCULAR_PATTERN_DESCRIPTION, CIRCULAR_PATTERN_PAIRS
from .revolve_geometry import OFFSET_RECTANGLE_AXIS_MM, OFFSET_RECTANGLE_BOUNDS_MM, STANDARD_PLANE_REVOLVE_ANGLE
from .document_open_modes import ASSEMBLY_OPEN_OPTIONS, OPEN_MODES, open_mode_conditions, validate_open_mode
from .cut_termination import cut_termination_fields, cut_termination_conditions, resolve_cut_termination
from .hosts.windows_documents import RENDER_VIEWS
from .hosts.windows_document_summary import EDITABLE_SUMMARY_FIELDS
from .hosts.windows_document_units import LENGTH_UNITS, DECIMAL_PLACES_MIN, DECIMAL_PLACES_MAX
from .document_tolerances import TOLERANCE_FIELDS, value_schema, snapshot_schema, validate_value
from .document_font_scopes import (
    DRAWING_FONT_CAS, DRAWING_FONT_WRITE_VALUES, NATIVE_FONT_WRITE_PROFILES, FONT_WRITE_SCOPES,
    font_schema, font_scopes_schema, font_value_schema, validate_font_edit,
)
from .font_snapshot import FONT_WRITABLE_FIELDS
from .document_line_font import LINE_FONT_FIELDS, LINE_FONT_VALUES, LINE_FONT_SNAPSHOT, validate_edit as validate_line_font_edit
from .document_dimension_format import DIMENSION_FORMAT_FIELDS, format_schema, value_schema as dimension_value_schema, validate_value as validate_dimension_value, validate_format
from .document_image_quality import IMAGE_QUALITY_FIELDS, quality_schema, value_schema as quality_value_schema, validate_quality, validate_value as validate_quality_value
from .document_annotations import ANNOTATION_FIELDS, annotation_value_schema, validate_annotation_value
from .document_detailing import DETAILING_FIELDS, detailing_options_schema, validate_detailing_options
from .document_detailing_lines import DETAILING_LINE_FIELDS, detailing_line_options_schema, validate_detailing_line_edit
from .document_detailing_assembly import ASSEMBLY_CENTER_MARK_FIELDS, validate_assembly_center_mark_edit
from .document_detailing_part_slot import PART_SLOT_FIELD, part_slot_options_schema, validate_part_slot_edit
from .document_preferences_schemas import (
    document_preference_parameters, validate_document_preference_request,
)
from .document_tables import (
    HOLE_TABLE_FIELDS, HOLE_TABLE_OPTIONS_SCHEMA, TABLE_FIELDS, TABLE_OPTIONS_SCHEMA,
    TABLE_WRITE_OPERATIONS, table_value_schema, validate_table_value, validate_table_options,
)
from .document_unit_profile import FIELDS as UNIT_PROFILE_FIELDS, target as unit_profile_target, validate_snapshot as validate_unit_profile
from .document_unit_profile_schemas import UNIT_PROFILE_SCHEMA, target_schema as unit_profile_target_schema
from .hosts.windows_custom_properties import WRITABLE_PROPERTY_TYPES
from .hosts.windows_sketches import STANDARD_PLANES
from .result_schemas import DIAMETER_PRECISION_PROFILE, operation_result_schema
from .document_diameter_precision import READ_PROFILE, SET_PRECISION
from .polygon_geometry import validate_polygon
from .contour_geometry import validate_public_contour
from . import assembly_pose, drawing_dimension, drawing_view, drawing_sheet_edits, boolean_subtract, projected_view
from . import contour_schemas, two_hole_plate, three_hole_plate
from .stl_options import STL_OPTIONS_SCHEMA
from .topology_references import TOKEN_SCHEMA, decode_reference
from . import assembly_reference_contracts
from .multibody_reference_contracts import COMPARE, SNAPSHOT, READ_TOKEN as SNAPSHOT_TOKEN, decode_snapshot

JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
CONTEXT_FIELDS = ("document_id", "expected_update_stamp", "lease_id")


@dataclass(frozen=True)
class OperationSpec:
    """One declaration for request contract and execution policy."""

    parameters: Dict[str, Any]
    handler: Optional[str]
    selected_document: bool
    lease_guarded: bool
    temporary_activation: bool
    result: Dict[str, Any]


def _string(**keywords: Any) -> Dict[str, Any]:
    return {"type": "string", **keywords}


def _boolean() -> Dict[str, Any]:
    return {"type": "boolean"}


def _integer(**keywords: Any) -> Dict[str, Any]:
    return {"type": "integer", **keywords}


def _number(**keywords: Any) -> Dict[str, Any]:
    return {"type": "number", **keywords}


def _operation(
    name: str,
    properties: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    required: tuple[str, ...] = (),
    document_id: str = "forbidden",
    expected_update_stamp: str = "forbidden",
    lease_id: str = "forbidden",
    selected_document: Optional[bool] = None,
    temporary_activation: bool = False,
    parameter_conditions: Optional[list[Dict[str, Any]]] = None,
    description: Optional[str] = None,
) -> OperationSpec:
    schema = {
        "$schema": JSON_SCHEMA_DIALECT,
        "$id": f"https://swcli.dev/schema/v1/operations/{name}.schema.json",
        "title": f"SWCLI {name} parameters",
        "type": "object",
        "additionalProperties": False,
        "properties": properties or {},
        "required": list(required),
        "x-swcli-context": {
            "document_id": document_id,
            "expected_update_stamp": expected_update_stamp,
            "lease_id": lease_id,
        },
    }
    if description is not None:
        schema["description"] = description
    if parameter_conditions:
        schema["allOf"] = parameter_conditions
    return OperationSpec(
        parameters=schema,
        handler=(
            None
            if name.startswith(("daemon.", "workspace."))
            else name.replace(".", "_").replace("-", "_")
        ),
        selected_document=(
            (document_id != "forbidden")
            if selected_document is None
            else selected_document
        ),
        lease_guarded=lease_id in ("optional", "required"),
        temporary_activation=temporary_activation,
        result=operation_result_schema(name),
    )


_DOCUMENT_READ_CONTEXT = {
    "document_id": "optional",
    "expected_update_stamp": "optional",
}
_DOCUMENT_WRITE_CONTEXT = {
    **_DOCUMENT_READ_CONTEXT,
    "lease_id": "optional",
}


_DOCUMENT_PREFERENCE_OPERATIONS = (
    "document.annotation-font", "document.annotation-font-set",
    "document.display-options", "document.display-option-set",
    "document.drafting-standard", "document.drafting-standard-set", "document.drafting-standard-identity",
)


def _document_preference_operation(name):
    parameters = document_preference_parameters(name)
    # Keep top-level property discovery useful while retaining the complete
    # field-dependent oneOf contract from the pure schema helper.
    if "oneOf" in parameters:
        properties = {}
        for branch in parameters["oneOf"]:
            for key, value in branch["properties"].items():
                candidates = properties.setdefault(key, [])
                if value not in candidates:
                    candidates.append(value)
        properties = {key: values[0] if len(values) == 1 else {"anyOf": values}
                      for key, values in properties.items()}
        parameters = {"type": "object", "additionalProperties": False,
                      "properties": properties,
                      "required": parameters["oneOf"][0]["required"],
                      "allOf": [{"oneOf": parameters["oneOf"]}]}
    context = dict(_DOCUMENT_WRITE_CONTEXT if name.endswith("-set") else _DOCUMENT_READ_CONTEXT)
    if name.endswith("-set"):
        context["expected_update_stamp"] = "required"
        context["lease_id"] = "required"
    spec = _operation(name, **context)
    spec.parameters.update(parameters)
    # Required leases must retain actual worker ownership checks. The legacy
    # constructor only flags optional leases; leave all old operations unchanged.
    return replace(spec, lease_guarded=True) if name.endswith("-set") else spec


_PROPERTY_NAME = _string(minLength=1, pattern=r"\S")
_PROPERTY_TARGET = {"name": _PROPERTY_NAME, "configuration": _PROPERTY_NAME}


_DRAWING_DETAIL_TARGET = {
    "sheet": _string(minLength=1),
    "parent_view": _string(minLength=1),
    "source_path": _string(minLength=1),
    "configuration": _string(minLength=1),
    "label": _string(pattern="^[A-Z]$"),
}
_DRAWING_DETAIL_GEOMETRY = {
    "parent_sketch_circle_mm": {
        "type": "array", "minItems": 3, "maxItems": 3, "items": _number(),
    },
    "position_mm": {"type": "array", "minItems": 2, "maxItems": 2, "items": _number()},
}

_DRAWING_SECTION_TARGET = {**_DRAWING_DETAIL_TARGET, "label": _string(enum=["A"])}
_DRAWING_SECTION_GEOMETRY = {
    "parent_sketch_line_y_mm": {"type": "array", "minItems": 2, "maxItems": 2, "items": _number()},
    "position_mm": _DRAWING_DETAIL_GEOMETRY["position_mm"],
}


_REVISION_INSTANCE_TARGET = {"sheet": _string(minLength=1, maxLength=256)}
_HOLE_INSTANCE_TARGET = {
    **_REVISION_INSTANCE_TARGET,
    "parent_view": _string(minLength=1, maxLength=256),
    "configuration": _string(minLength=1, maxLength=256),
    "source_document_id": _string(pattern=r"^d-[a-z0-9]{6}$"),
}


def _drawing_instance(name, properties, description):
    writes = name in instance.WRITE_OPERATIONS
    spec = _operation(name, properties, required=tuple(properties), document_id="required",
                      expected_update_stamp="required", lease_id="required" if writes else "optional",
                      temporary_activation=writes, description=description)
    return replace(spec, lease_guarded=True)


OPERATION_CATALOG: Dict[str, OperationSpec] = {
    "daemon.health": _operation("daemon.health"),
    "daemon.runtime-status": _operation("daemon.runtime-status"),
    "daemon.capabilities": _operation(
        "daemon.capabilities",
        {"include_schemas": _boolean(), "operation": _string(minLength=1)},
    ),
    "daemon.shutdown": _operation("daemon.shutdown"),
    "document.create": _operation(
        "document.create",
        {"type": _string(enum=["part", "assembly", "drawing"]), "template": _string(minLength=1),
         "projection": _string(enum=["first-angle", "third-angle"])},
        parameter_conditions=[{"if": {"required": ["type"], "properties": {"type": {"const": "drawing"}}},
                               "then": {"required": ["template", "projection"]},
                               "else": {"not": {"required": ["projection"]}}}],
    ),
    "drawing.bom.list": _operation(
        "drawing.bom.list", document_id="required", expected_update_stamp="required",
        lease_id="optional",
        description="Read the single-sheet drawing's parts-only BOM, including columns and component bindings.",
    ),
    "drawing.bom.edit": _operation(
        "drawing.bom.edit",
        {"table_name": _string(minLength=1, maxLength=256), "row": _integer(minimum=0, maximum=63),
         "column": _integer(minimum=0, maximum=11), "expected_text": _string(maxLength=128),
         "replacement": _string(maxLength=128)},
        required=("table_name", "row", "column", "expected_text", "replacement"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        temporary_activation=True,
        description="Edit one visible, unmerged, unbound literal BOM data cell on native Windows 33.5.0.",
    ),
    "drawing.bom.insert": _operation(
        "drawing.bom.insert",
        {"source_document_id": _string(pattern="^d-[a-z0-9]{6}$"),
         "view_name": _string(minLength=1, maxLength=256), "configuration": _string(minLength=1, maxLength=256),
         "template": _string(minLength=1, maxLength=1024),
         "x_mm": _number(exclusiveMinimum=0), "y_mm": _number(exclusiveMinimum=0)},
        required=("source_document_id", "view_name", "configuration", "template", "x_mm", "y_mm"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        temporary_activation=True,
        description="Insert one unsplit parts-only BOM using a named assembly view and explicit host template.",
    ),
    instance.HOLE_INSPECT: _drawing_instance(
        instance.HOLE_INSPECT, _HOLE_INSTANCE_TARGET,
        "Inspect the Simplified Chinese IPS hole table on the verified drilled plate front view.",
    ),
    instance.HOLE_INSERT: _drawing_instance(
        instance.HOLE_INSERT, _HOLE_INSTANCE_TARGET,
        "Insert one Simplified Chinese IPS hole table on the verified drilled plate front view.",
    ),
    instance.REVISION_INSPECT: _drawing_instance(
        instance.REVISION_INSPECT, _REVISION_INSTANCE_TARGET,
        "Inspect revision A and the native rows on the named A4 drawing sheet.",
    ),
    instance.REVISION_INSERT: _drawing_instance(
        instance.REVISION_INSERT, {**_REVISION_INSTANCE_TARGET, "template": _string(minLength=1, maxLength=1024)},
        "Insert one revision table and initial revision A using an explicit template at the lower sheet margin.",
    ),
    instance.REVISION_EDIT: _drawing_instance(
        instance.REVISION_EDIT, {**_REVISION_INSTANCE_TARGET, "expected_text": _string(maxLength=128),
                                 "replacement": _string(minLength=1, maxLength=128)},
        "Replace the literal description of revision A after comparing its raw and displayed text.",
    ),
    instance.REVISION_PRINT: _drawing_instance(
        instance.REVISION_PRINT, {**_REVISION_INSTANCE_TARGET, "output": _string(minLength=1, maxLength=1024)},
        "Print a saved, resolved read-only revision drawing using the verified Microsoft Print to PDF queue.",
    ),
    "drawing.sheet.list": _operation(
        "drawing.sheet.list", document_id="required", expected_update_stamp="required",
        description="List native sheet names in tab order on the active, saved read-only drawing.",
    ),
    "drawing.sheet.current": _operation(
        "drawing.sheet.current", document_id="required", expected_update_stamp="required",
        description="Read the exact current sheet and its tab inventory without activating another sheet.",
    ),
    "drawing.sheet.activate": _operation(
        "drawing.sheet.activate", {key: _string(minLength=1, maxLength=256)
                                   for key in ("sheet", "expected_current_sheet")},
        required=("sheet", "expected_current_sheet"), document_id="required",
        expected_update_stamp="required", lease_id="required",
        description="Activate an exact tab on the active read-only drawing if the current tab still matches.",
    ),
    "drawing.detail": _operation(
        "drawing.detail", _DRAWING_DETAIL_TARGET, required=tuple(_DRAWING_DETAIL_TARGET),
        document_id="required", expected_update_stamp="required",
    ),
    "drawing.detail-label-set": _operation(
        "drawing.detail-label-set", {**_DRAWING_DETAIL_TARGET, "replacement": _DRAWING_DETAIL_TARGET["label"]},
        required=(*_DRAWING_DETAIL_TARGET, "replacement"), temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Set the label of an existing circular detail view identified by its current label.",
    ),
    "drawing.detail-create": _operation(
        "drawing.detail-create", {**_DRAWING_DETAIL_TARGET, **_DRAWING_DETAIL_GEOMETRY},
        required=(*_DRAWING_DETAIL_TARGET, *_DRAWING_DETAIL_GEOMETRY), temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "drawing.section": _operation(
        "drawing.section", _DRAWING_SECTION_TARGET, required=tuple(_DRAWING_SECTION_TARGET),
        document_id="required", expected_update_stamp="required",
    ),
    "drawing.section-create": _operation(
        "drawing.section-create", {**_DRAWING_SECTION_TARGET, **_DRAWING_SECTION_GEOMETRY},
        required=(*_DRAWING_SECTION_TARGET, *_DRAWING_SECTION_GEOMETRY), temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    projected_view.INSPECT: _operation(
        projected_view.INSPECT, {"source_document_id": projected_view.SOURCE}, required=("source_document_id",),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Candidate V21: inspect a saved single named front or aligned front/top pair. Clean writable front gets a single-use 120s ticket. Native acceptance pending.",
    ),
    projected_view.CREATE: _operation(
        projected_view.CREATE, {"source_document_id": projected_view.SOURCE, "snapshot_id": projected_view.TICKET,
                                "sheet": projected_view.LABEL, "parent_view": projected_view.LABEL},
        required=("source_document_id", "snapshot_id", "sheet", "parent_view"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Candidate V21: consume a ticket and create one aligned top 50mm from the existing front by sheet projection. No save, move, retry or alignment repair; native acceptance pending.",
    ),
    drawing_dimension.PREFLIGHT: _operation(
        drawing_dimension.PREFLIGHT, drawing_dimension.parameters(), required=tuple(drawing_dimension.parameters()),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="D9 candidate: read a saved front-view/model-edge context without selection or creation. Always ready=false; not association proof or a write ticket.",
    ),
    drawing_dimension.CREATE: _operation(
        drawing_dimension.CREATE, drawing_dimension.parameters(), required=tuple(drawing_dimension.parameters()),
        document_id="required", expected_update_stamp="required", lease_id="required", selected_document=False,
        description="Create one horizontal dimension on a uniquely visible model X edge in a clean A4 Front drawing (sheet insertion in mm, native annotation origin in m). Requires an exclusive hidden worker. Temporarily suppresses and restores the input prompt. Does not save.",
    ),
    drawing_view.INSERT: _operation(
        drawing_view.INSERT, {"source_document_id": drawing_view.SOURCE}, required=("source_document_id",),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Insert one independent right view of this session's generated drilled plate into a new blank A4 drawing.",
    ),
    drawing_view.POSITION: _operation(
        drawing_view.POSITION, {"source_document_id": drawing_view.SOURCE}, required=("source_document_id",),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Read one calibrated right view in sheet meters. Only the newly generated writable pair gets a ticket for either move or scale.",
    ),
    drawing_view.MOVE: _operation(
        drawing_view.MOVE, {"source_document_id": drawing_view.SOURCE, "snapshot_id": drawing_view.TICKET,
                            "sheet": _string(minLength=1, maxLength=256), "view": _string(minLength=1, maxLength=256)},
        required=("source_document_id", "snapshot_id", "sheet", "view"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Consume one fresh position ticket to shift the generated independent right view +1 mm in sheet X without saving.",
    ),
    drawing_view.SCALE: _operation(
        drawing_view.SCALE, {"source_document_id": drawing_view.SOURCE, "snapshot_id": drawing_view.TICKET,
                             "sheet": _string(minLength=1, maxLength=256), "view": _string(minLength=1, maxLength=256)},
        required=("source_document_id", "snapshot_id", "sheet", "view"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Use one position ticket to change the generated right view from sheet 2:1 to independent 1:1 without saving.",
    ),
    "drawing.standard-views": _operation(
        "drawing.standard-views",
        {"source_document_id": _string(pattern="^d-[a-z0-9]{6}$"), "configuration": _string(minLength=1)},
        required=("source_document_id", "configuration"), temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "assembly.add-component": _operation(
        "assembly.add-component",
        {
            "path": _string(minLength=1), "configuration": _string(),
            "x_mm": _number(), "y_mm": _number(), "z_mm": _number(),
        },
        required=("path",), temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.open": _operation(
        "document.open",
        {
            "path": _string(minLength=1),
            "read_only": _boolean(),
            "configuration": _string(),
            "mode": _string(enum=list(OPEN_MODES)),
            "explain_load": _boolean(),
            **{name: _boolean() for name in ASSEMBLY_OPEN_OPTIONS},
        },
        required=("path",),
        parameter_conditions=open_mode_conditions(),
        description="Open a document. Mode and path matching do not verify its dependencies. "
                    "Use explain_load for separate native error and warning flags including unknown bits.",
    ),
    "document.list": _operation("document.list"),
    "document.use": _operation(
        "document.use",
        document_id="required",
        selected_document=False,
    ),
    "document.lease.acquire": _operation(
        "document.lease.acquire",
        {"ttl_seconds": _number(minimum=1, maximum=3600)},
        document_id="optional",
    ),
    "document.lease.status": _operation(
        "document.lease.status",
        document_id="optional",
    ),
    "document.lease.renew": _operation(
        "document.lease.renew",
        {"ttl_seconds": _number(minimum=1, maximum=3600)},
        lease_id="required",
    ),
    "document.lease.release": _operation(
        "document.lease.release",
        lease_id="required",
    ),
    "document.inspect": _operation(
        "document.inspect",
        {
            "detail": _string(enum=["summary", "structure"]),
            "max_features": _integer(minimum=1),
        },
        **_DOCUMENT_READ_CONTEXT,
    ),
    "document.properties": _operation(
        "document.properties",
        {"name": _PROPERTY_NAME, "configuration": _PROPERTY_NAME},
        **_DOCUMENT_READ_CONTEXT,
    ),
    "document.property-summary": _operation(
        "document.property-summary", {"name": _PROPERTY_NAME}, **_DOCUMENT_READ_CONTEXT,
    ),
    "document.property-add": _operation(
        "document.property-add",
        {**_PROPERTY_TARGET, "type": _string(enum=list(WRITABLE_PROPERTY_TYPES)), "value": _string()},
        required=("name", "value"), **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.property-set": _operation(
        "document.property-set",
        {**_PROPERTY_TARGET, "value": _string(), "expected_value": _string(),
         "expected_type": _string(enum=["text"])},
        required=("name", "value"), **_DOCUMENT_WRITE_CONTEXT,
        parameter_conditions=[{"if": {"required": ["expected_type"]},
                               "then": {"required": ["expected_value"]}}],
        description="Set an existing property. Optional expected_type=text requires a matching raw expected_value "
                    "and resolved, unlinked native text (30) before Set2, including no-ops. No type conversion.",
    ),
    "document.property-delete": _operation(
        "document.property-delete",
        {**_PROPERTY_TARGET, "expected_value": _string()},
        required=("name",), **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.font-scopes": _operation(
        "document.font-scopes", {"include_linear": _boolean(), "include_general_table": _boolean()},
        description="Read four document font defaults. Optional include_linear and include_general_table observe "
                    "the separate Linear and General table defaults on native Windows 33.5.0 drawings. "
                    "General table observation excludes view-only and Detailing mode.",
        **_DOCUMENT_READ_CONTEXT,
    ),
    "document.font-scope-set": _operation(
        "document.font-scope-set",
        {"scope": _string(enum=list(FONT_WRITE_SCOPES)),
         "field": _string(enum=list(FONT_WRITABLE_FIELDS)),
         "value": {"anyOf": [_string(), _boolean(), _number()]},
         "expected_fonts": font_scopes_schema(), **{key: font_schema() for key in DRAWING_FONT_CAS.values()}},
        required=("scope", "field", "value", "expected_fonts"),
        parameter_conditions=[{
            "if": {"properties": {"field": {"const": field}}},
            "then": {"properties": {"value": font_value_schema(field)}},
        } for field in FONT_WRITABLE_FIELDS] + [{
            "if": {"properties": {"scope": {"const": scope}}},
            "then": {"required": [key], "oneOf": [
                {"properties": {"field": {"const": field}, "value": {"enum": list(values)}}}
                for field, values in DRAWING_FONT_WRITE_VALUES[scope].items()
            ]},
            "else": {"not": {"required": [key]}},
        } for scope, key in DRAWING_FONT_CAS.items()],
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "document.line-font": _operation("document.line-font", **_DOCUMENT_READ_CONTEXT),
    "document.line-font-set": _operation(
        "document.line-font-set",
        {"field": _string(enum=list(LINE_FONT_FIELDS)), "value": _integer(),
         "expected_options": LINE_FONT_SNAPSHOT},
        required=("field", "value", "expected_options"),
        parameter_conditions=[{"if": {"properties": {"field": {"const": field}}},
                               "then": {"properties": {"value": {"enum": values}}}}
                              for field, values in LINE_FONT_VALUES.items()],
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.image-quality": _operation("document.image-quality", description="Part-only document display quality observation; independent of GLB format options and not proof of GLB tessellation control.", **_DOCUMENT_READ_CONTEXT),
    "document.image-quality-set": _operation(
        "document.image-quality-set",
        {"field": _string(enum=list(IMAGE_QUALITY_FIELDS)),
         "value": {"anyOf": [_string(), _number(), _boolean()]},
         "expected_quality": quality_schema()},
        description="Part display quality writes on SOLIDWORKS 33.5.0 with native Windows CPython 3.12.10 x64. Changed custom deviations require a verified fine-to-custom value and native range profile. Requires lease, stamp and complete quality CAS.",
        required=("field", "value", "expected_quality"),
        document_id="optional", expected_update_stamp="required", lease_id="required",
        parameter_conditions=[{"oneOf": [
            {"type": "object", "additionalProperties": False,
             "properties": {"field": {"type": "string", "const": field},
                            "value": quality_value_schema(field), "expected_quality": quality_schema()},
             "required": ["field", "value", "expected_quality"]}
            for field in IMAGE_QUALITY_FIELDS]}],
    ),
    "document.table-options": _operation("document.table-options", **_DOCUMENT_READ_CONTEXT),
    "document.table-option-set": _operation(
        "document.table-option-set",
        {"field": _string(enum=list(TABLE_FIELDS)), "value": {"anyOf": [_string(), _boolean()]},
         "expected_options": deepcopy(TABLE_OPTIONS_SCHEMA)},
        required=("field", "value", "expected_options"),
        parameter_conditions=[{
            "if": {"properties": {"field": {"const": field}}},
            "then": {"properties": {"value": table_value_schema(field)}},
        } for field in TABLE_FIELDS],
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "document.hole-table-options": _operation(
        "document.hole-table-options", description="Read drawing hole-table defaults and the established table defaults used by CAS.",
        **_DOCUMENT_READ_CONTEXT,
    ),
    "document.hole-table-option-set": _operation(
        "document.hole-table-option-set",
        {"field": _string(enum=list(HOLE_TABLE_FIELDS)), "value": _string(enum=["thin", "normal", "thick"]),
         "expected_options": deepcopy(HOLE_TABLE_OPTIONS_SCHEMA)},
        description="Set one drawing hole-table border default. Requires native calibration, a lease, a stamp and the complete hole-table snapshot.",
        required=("field", "value", "expected_options"),
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "document.annotation-options": _operation("document.annotation-options", **_DOCUMENT_READ_CONTEXT),
    "document.annotation-option-set": _operation(
        "document.annotation-option-set",
        {"field": _string(enum=list(ANNOTATION_FIELDS)),
         "value": {"anyOf": [_string(), _boolean(), _number()]},
         "expected_value": {"anyOf": [_string(), _boolean(), _number()]}},
        required=("field", "value", "expected_value"),
        parameter_conditions=[{
            "if": {"properties": {"field": {"const": field}}},
            "then": {"properties": {"value": annotation_value_schema(field),
                                      "expected_value": annotation_value_schema(field, writable=False)}},
        } for field in ANNOTATION_FIELDS],
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.detailing-options": _operation("document.detailing-options", **_DOCUMENT_READ_CONTEXT),
    "document.detailing-option-set": _operation(
        "document.detailing-option-set",
        {"field": _string(enum=list(DETAILING_FIELDS)), "value": _boolean(),
         "expected_options": detailing_options_schema()},
        required=("field", "value", "expected_options"),
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "document.detailing-line-options": _operation(
        "document.detailing-line-options", **_DOCUMENT_READ_CONTEXT,
        description="Drawing line defaults plus two legacy center-mark guards.",
    ),
    "document.detailing-line-option-set": _operation(
        "document.detailing-line-option-set",
        {"field": _string(enum=list(DETAILING_LINE_FIELDS)), "value": _boolean(),
         "expected_options": detailing_line_options_schema()},
        required=("field", "value", "expected_options"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Writes require native SOLIDWORKS 33.5.0 with part hole marks on and part fillet marks off.",
    ),
    "document.detailing-part-slot-options": _operation(
        "document.detailing-part-slot-options", **_DOCUMENT_READ_CONTEXT,
        description="Read eight drawing defaults on native SOLIDWORKS 33.5.0, with part-slot write eligibility.",
    ),
    "document.detailing-part-slot-option-set": _operation(
        "document.detailing-part-slot-option-set",
        {"field": _string(enum=[PART_SLOT_FIELD]), "value": _boolean(),
         "expected_options": part_slot_options_schema()},
        required=("field", "value", "expected_options"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Set the part-slot default on an empty first-angle GB A4 background drawing, using all eight observed values.",
    ),
    "document.detailing-assembly-option-set": _operation(
        "document.detailing-assembly-option-set",
        {"field": _string(enum=list(ASSEMBLY_CENTER_MARK_FIELDS)), "value": _boolean(),
         "expected_options": part_slot_options_schema()},
        required=("field", "value", "expected_options"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Set one calibrated assembly center-mark default in an empty GB A4 first-angle drawing using the eight-value detailing snapshot.",
    ),
    "document.tolerances": _operation("document.tolerances", **_DOCUMENT_READ_CONTEXT),
    "document.tolerance-set": _operation(
        "document.tolerance-set",
        {"field": _string(enum=list(TOLERANCE_FIELDS)), "value": _string(),
         "expected_options": snapshot_schema()},
        required=("field", "value", "expected_options"),
        parameter_conditions=[{
            "if": {"properties": {"field": {"const": field}}},
            "then": {"properties": {"value": value_schema(field)}},
        } for field in TOLERANCE_FIELDS],
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "document.diameter-precision": _operation(
        "document.diameter-precision", document_id="required", expected_update_stamp="optional",
        description="Read the part document Diameter primary precision default on native Windows 33.5.0.",
    ),
    "document.dimension-format": _operation("document.dimension-format", **_DOCUMENT_READ_CONTEXT),
    "document.dimension-format-set": _operation(
        "document.dimension-format-set",
        {"field": _string(enum=list(DIMENSION_FORMAT_FIELDS)),
         "value": {"anyOf": [_string(), _boolean()]}, "expected_format": format_schema()},
        required=("field", "value", "expected_format"),
        parameter_conditions=[{
            "if": {"properties": {"field": {"const": field}}},
            "then": {"properties": {"value": dimension_value_schema(field)}},
        } for field in DIMENSION_FORMAT_FIELDS],
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "document.unit-profile": _operation("document.unit-profile", **_DOCUMENT_READ_CONTEXT),
    "document.unit-profile-set": _operation(
        "document.unit-profile-set",
        {"field": _string(enum=list(UNIT_PROFILE_FIELDS)),
         "value": {"anyOf": [_string(), _integer()]}, "expected_snapshot": UNIT_PROFILE_SCHEMA},
        required=("field", "value", "expected_snapshot"), document_id="optional",
        expected_update_stamp="required", lease_id="required",
        parameter_conditions=[{"if": {"properties": {"field": {"const": field}}},
                               "then": {"properties": {"value": unit_profile_target_schema(field)}}}
                              for field in UNIT_PROFILE_FIELDS],
    ),
    "document.units": _operation("document.units", **_DOCUMENT_READ_CONTEXT),
    "document.units-set": _operation(
        "document.units-set",
        {"length_unit": _string(enum=list(LENGTH_UNITS)),
         "decimal_places": _integer(minimum=DECIMAL_PLACES_MIN, maximum=DECIMAL_PLACES_MAX),
         "expected_length_unit": _string(enum=list(LENGTH_UNITS)),
         "expected_decimal_places": _integer(minimum=DECIMAL_PLACES_MIN, maximum=DECIMAL_PLACES_MAX)},
        parameter_conditions=[{"anyOf": [{"required": ["length_unit"]}, {"required": ["decimal_places"]}]}],
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.summary": _operation("document.summary", **_DOCUMENT_READ_CONTEXT),
    "document.summary-set": _operation(
        "document.summary-set",
        {"field": _string(enum=list(EDITABLE_SUMMARY_FIELDS)), "value": _string(),
         "expected_value": _string()},
        required=("field", "value"), **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.close": _operation(
        "document.close",
        {"discard": _boolean()},
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.dimxpert-flatness": _operation(
        "document.dimxpert-flatness", {}, **_DOCUMENT_READ_CONTEXT,
    ),
    "document.dimxpert-features": _operation(
        "document.dimxpert-features", {}, **_DOCUMENT_READ_CONTEXT,
    ),
    "document.measure": _operation(
        "document.measure",
        {"max_bodies": _integer(minimum=1)},
        **_DOCUMENT_READ_CONTEXT,
    ),
    "document.save": _operation(
        "document.save",
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.save-as": _operation(
        "document.save-as",
        {"output": _string(minLength=1)},
        required=("output",),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    equation_edit.READ: _operation(
        equation_edit.READ, document_id="required", expected_update_stamp="required", lease_id="required",
        description="List active part or assembly equations in native order with evaluated values. Requires a lease."),
    equation_edit.SET: _operation(
        equation_edit.SET, equation_edit.PARAMETERS, required=tuple(equation_edit.PARAMETERS),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Replace one active part or assembly global variable equation, rebuild and verify its value. No save."),
    "document.diagnose": _operation(
        "document.diagnose",
        {"max_features": _integer(minimum=1), "parametric": _boolean(), **assembly_diagnostics.PARAMETERS},
        parameter_conditions=assembly_diagnostics.CONDITIONS,
        description="Report rebuild state and feature issues. diagnostics.healthy means the scanned "
                    "features had no errors or warnings. Check diagnostics.truncated and needs_rebuild "
                    "separately. This operation does not check assembly interference. "
                    "Use assembly_references on the active assembly to inspect instance loading, "
                    "optionally with two exact reference_pair names and local sibling file checks.",
        **_DOCUMENT_READ_CONTEXT,
    ),
    **{op: _operation(op, fields, required=tuple(k for k in fields if k not in (
                          "restore_before_feature", "expected_range", "parameter_range", "expected_locked", "locked",
                          "target_reference", "target_body_index", "replacement", "all_configurations",
                          "expected_downstream_pattern", "expected_downstream_through_cut")),
                      parameter_conditions=[{"dependentRequired": {
                          "target_reference": ["target_body_index"], "target_body_index": ["target_reference"],
                          **({"expected_downstream_pattern": ["all_configurations"],
                              "expected_downstream_through_cut": ["all_configurations"]}
                             if op == parametric_edits.loft_edit.OP else {}),
                      }}] if op in (parametric_edits.LOFT_SCOPE, parametric_edits.loft_edit.OP) else (
                          [{"dependentRequired": {
                              "expected_locked": ["locked", "expected_range", "parameter_range"],
                              "locked": ["expected_locked", "expected_range", "parameter_range"],
                          }}] if op == parametric_edits.CURVE else None),
                      document_id="required",
                      expected_update_stamp="required", lease_id="required",
                      description={
                          parametric_edits.APPLY: "Consume a 5-minute preview_id with the exact plan in the same session after reopening the unchanged part writable. Rebuild and verify volume. May modify even on failure. No save.",
                          parametric_edits.VARIABLES: "Change literal globals or one leading equation multiplier (expected_coefficient and new value) across configurations and rebuild active part. For a rolled-back part supply restore_before_feature to edit at tree end and restore the original boundary. No save.",
                          parametric_edits.CURVE: "Supply expected_locked and locked boolean pairs plus both parameter ranges at tree end to replace XYZ expressions (quoted globals, sin/cos, integer powers, one verifiably monotone coordinate), change the domain or edit parameter locks separately. Otherwise edit numeric t coefficients, scale one fixed-end quadratic loft guide, replace the supported 20-instance quadratic X guide with its quartic form or that exact quartic with the supported degree-12 form at tree end (no rollback or range options), or trim a free 3D equation spline within [0,1] (expected_range, parameter_range, unchanged xyz) and force rebuild. For a rolled-back part specify restore_before_feature to edit at tree end and restore the original boundary. No save.",
                          parametric_edits.loft_edit.OP: "Check or edit one existing guided BlendCut by ordered sketch names. Supply expected_scope. Replace profiles or guides separately, or use repair-explicit. repair-auto is refused before selection access. By default require one configuration and an explicit snapshot for multiple solids. For same-count profile replacement or ordered guide insertion or removal only, set all_configurations=[active, peer] to edit both existing explicit targets in an isolated dual-solid part, without snapshot or index. Supply expected_downstream_pattern to verify one existing full-turn circular geometry pattern with the loft as its only seed and with wall and opening witnesses in both configurations. Supply expected_downstream_through_cut to verify a separate cylindrical through cut by its feature, diameter and two opening centers, with or without the pattern. Selection access changes stamp, writes rebuild, never saves.",
                          parametric_edits.LOFT_SCOPE: "Verify a loft cut on one explicit solid with 2–8 parallel circular sections and one or two independent 3D equation guides. For two guides, returns guides in native order with separate intersections for each profile. For multiple solids, supply target_reference from entity.reference-snapshot at the current stamp and zero-based target_body_index in that snapshot. Temporarily accesses selections and changes update stamp. An empty scope is refused even if rollback body order and sources are reported. No repair, rebuild or save.",
                          parametric_edits.ROLLBACK: "Temporarily roll to end, force rebuild, diagnose and restore the rollback bar. No save.",
                      }[op]) for op, fields in parametric_edits.FIELDS.items()},
    parametric_edits.PREVIEW: _operation(
        parametric_edits.PREVIEW, {**parametric_edits.PREVIEW_FIELDS, "prepare_apply": _boolean()},
        required=tuple(parametric_edits.PREVIEW_FIELDS), document_id="required",
        expected_update_stamp="required", lease_id="required",
        description="Preview globals on a disposable copy and measure solid volume changes in mm³. "
                    "Requires one clean read-only standalone part in a hidden instance. Set prepare_apply for a single-use preview_id. No save or apply.",
    ),
    "document.rebuild": _operation(
        "document.rebuild",
        {
            "force": _boolean(),
            "top_only": _boolean(),
            "max_features": _integer(minimum=1),
        },
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.render": _operation(
        "document.render",
        {
            "output": _string(minLength=1),
            "width": _integer(minimum=1),
            "height": _integer(minimum=1),
            "view": _string(enum=list(RENDER_VIEWS)),
            "fit": _boolean(),
            "overwrite": _boolean(),
            "include_content": _boolean(),
        },
        required=("output",),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "document.export": _operation(
        "document.export",
        {
            "output": _string(minLength=1),
            "overwrite": _boolean(),
            "strict": _boolean(),
            "allow_part_rebuild_1": _boolean(),
            "include_content": _boolean(),
            "step_protocol": _string(enum=["ap203", "ap214"]),
            "step_geometry": _string(enum=["solid-surface", "wireframe", "wireframe-sketches"]),
            "step_split_periodic_faces": _boolean(),
            "step_normalize_ids": _string(enum=["lossy-default-ids"]),
            "stl_options": deepcopy(STL_OPTIONS_SCHEMA),
            "glb_mode": _string(enum=["gltf-repack"]),
        },
        required=("output",),
        parameter_conditions=[{
            "if": {"required": ["allow_part_rebuild_1"], "properties": {"allow_part_rebuild_1": {"const": True}}},
            "then": {"required": ["strict"], "not": {"required": ["step_protocol"]},
                     "properties": {"strict": {"const": True}, "output": {"pattern": "\\.[sS][tT]([eE][pP]|[pP])$"}}},
        }, {
            "if": {"anyOf": [{"required": ["step_protocol"]}, {"required": ["step_geometry"]}, {"required": ["step_split_periodic_faces"]}]},
            "then": {"required": ["step_protocol", "step_geometry"],
                     "properties": {"output": {"pattern": "\\.[sS][tT]([eE][pP]|[pP])$"}}},
        }, {"if": {"required": ["step_split_periodic_faces"]}, "then": {
            "properties": {"step_geometry": {"const": "solid-surface"}}}},
        {"if": {"required": ["step_normalize_ids"]}, "then": {
            "required": ["step_protocol", "step_geometry", "step_split_periodic_faces"],
            "properties": {"overwrite": {"const": False}, "include_content": {"const": False}}}},
        {"if": {"required": ["stl_options"]}, "then": {
            "properties": {"output": {"pattern": "\\.[sS][tT][lL]$"}}}},
        {"if": {"required": ["glb_mode"]}, "then": {
            "properties": {"output": {"pattern": "\\.[gG][lL][bB]$"}}}}],
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "sketch.list": _operation(
        "sketch.list",
        {"max_sketches": _integer(minimum=1)},
        **_DOCUMENT_READ_CONTEXT,
    ),
    "feature.list": _operation(
        "feature.list",
        {"max_features": _integer(minimum=1), "revolves": _boolean(), "chamfers": _boolean(), "fillets": _boolean(),
         "circular_patterns": _boolean(), "reference_axes": _boolean(), "simple_holes": _boolean(), "loft_cuts": _boolean()},
        parameter_conditions=[{"not": {"required": [a, b],
                                      "properties": {a: {"const": True}, b: {"const": True}}}}
                              for a, b in combinations(("revolves", "chamfers", "fillets", "circular_patterns", "reference_axes", "simple_holes", "loft_cuts"), 2)],
        **_DOCUMENT_READ_CONTEXT,
    ),
    "entity.list": _operation(
        "entity.list",
        {
            "kind": _string(enum=["face", "edge"]),
            "max_faces": _integer(minimum=1, maximum=64),
            "max_edges": _integer(minimum=1, maximum=64),
        },
        parameter_conditions=[{
            "if": {"required": ["kind"], "properties": {"kind": {"const": "edge"}}},
            "then": {"not": {"required": ["max_faces"]}},
            "else": {"not": {"required": ["max_edges"]}},
        }],
        **_DOCUMENT_READ_CONTEXT,
    ),
    "entity.inspect": _operation(
        "entity.inspect",
        {
            "entity_id": _string(pattern="^e-[a-z0-9]{6}$"),
            "kind": _string(enum=["face", "edge"]),
        },
        required=("entity_id",),
        **_DOCUMENT_READ_CONTEXT,
    ),
    "entity.reference-create": _operation(
        "entity.reference-create",
        {"include_face_map": _boolean(), "include_edge_map": _boolean(), "entity_id": _string(pattern="^e-[a-z0-9]{6}$"),
         "kind": _string(enum=["face", "edge"])},
        required=("entity_id",), **_DOCUMENT_READ_CONTEXT,
    ),
    "entity.reference-resolve": _operation(
        "entity.reference-resolve", {"reference": TOKEN_SCHEMA, "include_face_map": _boolean(), "include_edge_map": _boolean()},
        required=("reference",), **_DOCUMENT_READ_CONTEXT,
    ),
    "feature.inspect": _operation(
        "feature.inspect",
        {"feature_id": _string(pattern="^f-[a-z0-9]{6}$")},
        required=("feature_id",),
        **_DOCUMENT_READ_CONTEXT,
    ),
    "feature.set-revolve-angle": _operation(
        "feature.set-revolve-angle",
        {"feature_id": _string(pattern="^f-[a-z0-9]{6}$"), "angle_deg": _number(const=90)},
        required=("feature_id", "angle_deg"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        temporary_activation=True,
    ),
    "feature.set-chamfer-width": _operation(
        "feature.set-chamfer-width",
        {"feature_id": _string(pattern="^f-[a-z0-9]{6}$"), "distance_mm": _number(enum=[3.0])},
        required=("feature_id", "distance_mm"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        temporary_activation=True,
        description="Resize the supported single-edge 2 mm chamfer to 3 mm on native Windows SOLIDWORKS 33.5.0.",
    ),
    fillet_edges.OP: _operation(
        fillet_edges.OP, fillet_edges.FIELDS, required=("mode",), parameter_conditions=fillet_edges.CONDITIONS,
        document_id="required", expected_update_stamp="required", lease_id="required",
        description=fillet_edges.DESCRIPTION,
    ),
    fillet_radius_contract.OPERATION: _operation(
        fillet_radius_contract.OPERATION,
        {"feature_id": _string(pattern="^f-[a-z0-9]{6}$"), "radius_mm": fillet_radius_contract.radius_schema(),
         "expected_radius_mm": fillet_radius_contract.radius_schema(source=True),
         "references": fillet_radius_contract.EDIT_REFERENCES,
         "reopen_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$", "maxLength": 64}},
        parameter_conditions=[{"if": {"anyOf": [{"required": ["references"]}, {"required": ["reopen_sha256"]}]},
                               "then": {"required": ["references", "reopen_sha256", "expected_radius_mm"]}}],
        required=("feature_id", "radius_mm"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description=fillet_radius_contract.DESCRIPTION,
    ),
    **{action: _operation(action, **move_face.spec(action)) for action in move_face.OPERATIONS},
    guided_loft.OP: _operation(
        guided_loft.OP, guided_loft.FIELDS, required=guided_loft.REQUIRED,
        parameter_conditions=guided_loft.CONDITIONS, description=guided_loft.DESCRIPTION,
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    cut_end.EDIT: _operation(
        cut_end.EDIT, dict(feature_id=cut_end.FEATURE, face_id=cut_end.FACE, offset_mm=cut_end.OFFSET,
                           end_condition=cut_end.END_SCHEMA, expected_offset_mm=cut_end.OFFSET, references=cut_end.REFERENCES),
        parameter_conditions=cut_end.conditions(cut_end.EDIT),
        required=("feature_id", "face_id", "offset_mm"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Change one through-all circular cut in a saved, clean rectangular plate to offset from its +Z "
                    "back face (default), or up-to-face with zero offset. To re-edit an offset provide expected_offset_mm "
                    "and original references. Changes stamp, no save. Windows 33.5.0.",
    ),
    cut_end.VERIFY: _operation(
        cut_end.VERIFY, dict(feature_id=cut_end.FEATURE, face_id=cut_end.FACE,
                             expected_offset_mm=cut_end.OFFSET, references=cut_end.REFERENCES, end_condition=cut_end.END_SCHEMA),
        parameter_conditions=cut_end.conditions(cut_end.VERIFY),
        required=("feature_id", "face_id", "expected_offset_mm", "references"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Check a saved up-to-face (zero offset) or offset-from-face (default) cut against the original cut and +Z face references on a clean part. "
                    "Selection access advances the stamp and retires entity IDs. No setter or save. Windows 33.5.0.",
    ),
    "feature.set-depth": _operation(
        "feature.set-depth",
        {
            "feature_id": _string(pattern="^f-[a-z0-9]{6}$"),
            "depth_mm": _number(exclusiveMinimum=2e-6),
        },
        required=("feature_id", "depth_mm"),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "sketch.line-constraints": _operation(
        "sketch.line-constraints", {"plane": _string(enum=["front"])}, required=("plane",),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Create two fixed-input lines (2,3)-(12,4) and (22,13)-(23,24) mm in a blank part, "
                    "then apply horizontal and vertical relations respectively. Native Windows 33.5.0 only.",
    ),
    sketch_constraints.OP: _operation(
        sketch_constraints.OP, sketch_constraints.PARAMS, required=sketch_constraints.REQUIRED,
        document_id="required", expected_update_stamp="required", lease_id="required",
        description=sketch_constraints.DESCRIPTION, parameter_conditions=sketch_constraints.CONDITIONS,
    ),
    "sketch.dimension-pitch": _operation(
        "sketch.dimension-pitch",
        {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$"),
         "anchor_id": _string(pattern="^se-[0-9a-f]{32}$", maxLength=35),
         "pitch_x_mm": _number(minimum=0.01, maximum=10000),
         "pitch_y_mm": _number(minimum=0.01, maximum=10000)},
        required=("sketch_id", "anchor_id", "pitch_x_mm", "pitch_y_mm"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Add origin offsets, point alignment and pitch drivers to four linked circles at their "
                    "existing pitch. Requires the lower-left driver center and a hidden owned worker. "
                    "Temporarily suppresses dimension prompts. Partial changes possible. No save.",
    ),
    "sketch.set-grid": _operation(
        "sketch.set-grid",
        {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$"),
         "anchor_id": _string(pattern="^se-[0-9a-f]{32}$", maxLength=35),
         **{key: _number(minimum=0.01, maximum=10000)
            for key in ("from_x_mm", "from_y_mm", "pitch_x_mm", "pitch_y_mm", "from_diameter_mm", "diameter_mm")}},
        required=("sketch_id", "anchor_id", "from_x_mm", "from_y_mm", "pitch_x_mm", "pitch_y_mm",
                  "from_diameter_mm", "diameter_mm"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Edit existing four-hole pitch and diameter. Restore group center after each changed axis "
                    "by editing origin offsets. Temporary displacement and partial writes possible. No save.",
    ),
    "sketch.set-pitch": _operation(
        "sketch.set-pitch",
        {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$"),
         "anchor_id": _string(pattern="^se-[0-9a-f]{32}$", maxLength=35),
         **{key: _number(minimum=0.01, maximum=10000)
            for key in ("from_x_mm", "from_y_mm", "pitch_x_mm", "pitch_y_mm")}},
        required=("sketch_id", "anchor_id", "from_x_mm", "from_y_mm", "pitch_x_mm", "pitch_y_mm"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Set existing four-hole pitch X then Y in the active configuration. Requires the "
                    "lower-left center ID and an origin-anchored grid. Partial changes possible. No save.",
    ),
    segment_edit.OP: _operation(
        segment_edit.OP, segment_edit.PARAMETERS, required=segment_edit.REQUIRED,
        parameter_conditions=segment_edit.CONDITIONS,
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="One add-line, add-arc, add-circle, set-construction or delete in a free standalone "
                    "2D sketch. Sketch-local XY in mm, arc rotation +1 CCW or -1 CW. Get segment_id from "
                    "sketch.inspect(segment_references=true). Existing dimensions/relations refused. No save.",
    ),
    "sketch.link-diameter": _operation(
        "sketch.link-diameter",
        {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$"),
         "profile_id": _string(pattern="^sp-[0-9a-f]{32}$", maxLength=35),
         "mode": _string(enum=["create", "set"]),
         "segment_ids": dict(type="array", minItems=2, maxItems=16, uniqueItems=True,
                             items=_string(pattern="^se-[0-9a-f]{32}$", maxLength=35)),
         "from_mm": _number(minimum=0.01, maximum=10000),
         "diameter_mm": _number(minimum=0.01, maximum=10000)},
        required=("sketch_id", "mode", "segment_ids", "from_mm", "diameter_mm"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Link 2-16 full circles, driver first, or set their single driving diameter. Supply all "
                    "circles in the sketch or all holes of one freshly inspected profile_id. Create temporarily "
                    "suppresses and restores the input prompt. No save.",
    ),
    "sketch.line-length": _operation(
        "sketch.line-length", {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$")},
        required=("sketch_id",), document_id="required", expected_update_stamp="required", lease_id="required",
        description="Add a horizontal driving dimension and set it to 11 mm once on the unsaved "
                    "sketch.line-constraints result with its original session, lease and creation stamp. "
                    "Requires dimension input prompts already disabled.",
    ),
    "sketch.line-length-inspect": _operation(
        "sketch.line-length-inspect", {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$")},
        required=("sketch_id",), document_id="required", expected_update_stamp="optional",
        description="Check the dimensioned two-line sketch, its 11 mm driving length and solved endpoints.",
    ),
    "sketch.line-constraints-inspect": _operation(
        "sketch.line-constraints-inspect", {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$")},
        required=("sketch_id",), document_id="required", expected_update_stamp="optional",
        description="Verify the fixed front two-line sketch and report its solved horizontal and vertical endpoints.",
    ),
    "sketch.perpendicular-lines": _operation(
        "sketch.perpendicular-lines", {"plane": _string(enum=["front"])}, required=("plane",),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="G19 candidate: create two fixed free lines and one binary PERPENDICULAR relation "
                    "in a blank unsaved part. Native AMD64 Windows 33.5.0 only; unknown native behavior is refused. "
                    "Not native-certified; no arbitrary line IDs, H/V substitute or continuation edits.",
    ),
    "sketch.perpendicular-lines-inspect": _operation(
        "sketch.perpendicular-lines-inspect", {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$")},
        required=("sketch_id",), document_id="required", expected_update_stamp="optional",
        description="Read-only G19 candidate graph/geometry inspection; rejects H/V and coordinate-only "
                    "substitutes. Rediscovery never grants write authority or native certification.",
    ),
    "sketch.inspect": _operation(
        "sketch.inspect",
        {
            "sketch_id": _string(pattern="^s-[a-z0-9]{6}$"),
            "max_segments": _integer(minimum=1),
            "references": _boolean(),
            "circle_relations": _boolean(),
            "material_profiles": _boolean(),
            "segment_references": _boolean(),
            "element_id": _string(pattern="^se-[0-9a-f]{32}$", maxLength=35),
        },
        required=("sketch_id",),
        parameter_conditions=[{"if": {"required": ["segment_references"],
                                      "properties": {"segment_references": {"const": True}}},
                               "then": {"properties": {k: {"const": False} for k in
                                                        ("references", "material_profiles", "circle_relations")}}}],
        description="Read a registered 2D sketch. segment_references includes open and construction geometry "
                    "without contours. material_profiles includes element IDs, "
                    "separate closed line/arc outlines, their round holes and local net areas.",
        **_DOCUMENT_READ_CONTEXT,
    ),
    "sketch.rectangle": _operation(
        "sketch.rectangle",
        {
            "plane": _string(enum=list(STANDARD_PLANES)),
            "width_mm": _number(exclusiveMinimum=0),
            "height_mm": _number(exclusiveMinimum=0),
            "center_x_mm": _number(),
            "center_y_mm": _number(),
        },
        required=("plane", "width_mm", "height_mm"),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "sketch.polygon": _operation(
        "sketch.polygon",
        {
            "plane": _string(enum=list(STANDARD_PLANES)),
            "vertices_mm": {"type": "array", "minItems": 3, "maxItems": 64,
                "items": {"type": "object", "properties": {"x": _number(), "y": _number()},
                          "required": ["x", "y"], "additionalProperties": False}},
        },
        required=("plane", "vertices_mm"),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "sketch.contour": _operation(
        "sketch.contour",
        {"plane": _string(enum=list(STANDARD_PLANES)), "start_mm": contour_schemas.POINT,
         "segments": contour_schemas.SEGMENTS, "profile": contour_schemas.PROFILE,
         "holes": contour_schemas.HOLES},
        required=("plane", "start_mm", "segments"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        temporary_activation=True,
        description="Sketch-local mm. Default: front horizontal capsule from lower left tangent, "
                    "line, ccw semicircle, line, ccw semicircle. With profile=mixed supply 2-64 ordered "
                    "segments on front/top/right including lines and arcs (arc with center_mm and direction, "
                    "or arc3 with through_mm). End exactly at start_mm. Optional mixed holes: 1-16 "
                    "disjoint interior circles with center_mm and radius_mm.",
    ),
    "sketch.loops": _operation(
        "sketch.loops",
        {"plane": _string(enum=[*STANDARD_PLANES, "face", "reference"]), "loops": contour_schemas.LOOPS,
         "support_id": _string(pattern="^[ef]-[a-z0-9]{6}$", maxLength=8)},
        required=("plane", "loops"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        temporary_activation=True,
        description="Create one sketch with 1-16 disjoint, non-nested outer loops in sketch-local mm. "
                    "Use a standard plane, face with a planar e- support_id, or reference with a datum f- support_id. "
                    "Each loop has start_mm, 3-64 lines or 2-64 mixed line/arc/arc3 segments ending "
                    "at start_mm, and optionally 1-16 interior circular holes. At most 256 segments "
                    "including holes. Use sketch.inspect with references for element IDs.",
    ),
    "sketch.circle": _operation(
        "sketch.circle",
        {
            "plane": _string(enum=list(STANDARD_PLANES)),
            "radius_mm": _number(exclusiveMinimum=0),
            "center_x_mm": _number(),
            "center_y_mm": _number(),
        },
        required=("plane", "radius_mm"),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "sketch.fix-center": _operation(
        "sketch.fix-center",
        {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$")},
        required=("sketch_id",),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "sketch.dimension-diameter": _operation(
        "sketch.dimension-diameter",
        {
            "sketch_id": _string(pattern="^s-[a-z0-9]{6}$"),
            "diameter_mm": _number(exclusiveMinimum=0),
        },
        required=("sketch_id", "diameter_mm"),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    circle_position.CREATE: _operation(
        circle_position.CREATE,
        {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$"), "diameter_id": _string(pattern="^m-[a-z0-9]{6}$")},
        required=("sketch_id", "diameter_id"), document_id="required", expected_update_stamp="required",
        lease_id="optional", description="Dimension a front-plane Ø6 circle at (4,5) on a fresh 40×30×10 plate.",
    ),
    circle_position.MOVE: _operation(
        circle_position.MOVE,
        {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$"), "axis": _string(enum=["x", "y"]),
         "value_mm": _number(exclusiveMinimum=0)},
        required=("sketch_id", "axis", "value_mm"), document_id="required", expected_update_stamp="required",
        lease_id="optional", description="Drive one positive offset of the bound Ø6 through-hole and rebuild.",
    ),
    circle_position.DISCOVER: _operation(
        circle_position.DISCOVER, {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$")},
        required=("sketch_id",), document_id="required", expected_update_stamp="required",
        description="Read the diameter and both offsets on a read-only reopened plate without edit authority.",
    ),
    "sketch.dimension-rectangle": _operation(
        "sketch.dimension-rectangle",
        {
            "sketch_id": _string(pattern="^s-[a-z0-9]{6}$"),
            "width_mm": _number(exclusiveMinimum=0),
            "height_mm": _number(exclusiveMinimum=0),
        },
        required=("sketch_id", "width_mm", "height_mm"),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "dimension.discover-diameter": _operation(
        "dimension.discover-diameter",
        {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$")},
        required=("sketch_id",),
        **_DOCUMENT_READ_CONTEXT,
    ),
    "dimension.discover-rectangle": _operation(
        "dimension.discover-rectangle",
        {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$"), "width_only": _boolean(),
         "target_width_mm": _number(exclusiveMinimum=0),
         "target_height_mm": _number(exclusiveMinimum=0)},
        parameter_conditions=[{
            "if": {"anyOf": [{"required": [key]} for key in ("target_width_mm", "target_height_mm")]},
            "then": {"required": ["target_width_mm", "target_height_mm"],
                     "properties": {"width_only": {"const": False}}},
        }],
        required=("sketch_id",),
        **_DOCUMENT_READ_CONTEXT,
    ),
    "dimension.inspect": _operation(
        "dimension.inspect",
        {"dimension_id": _string(pattern="^m-[a-z0-9]{6}$")},
        required=("dimension_id",),
        **_DOCUMENT_READ_CONTEXT,
    ),
    "dimension.set": _operation(
        "dimension.set",
        {
            "from_distance_mm": dict(point_distance.LENGTH,
                description="Required old center distance for a sketch.constrain bound driver only."),
            "height_anchor": _string(enum=["bottom", "top", "center"],
                                     description="Verify local Y after solving without adding constraints."),
            "width_anchor": _string(enum=["left", "right", "center"],
                                    description="Verify the expected local X anchor after solving. Does not add constraints."),
            "dimension_id": _string(pattern="^m-[a-z0-9]{6}$"),
            "value_mm": _number(exclusiveMinimum=0),
        },
        required=("dimension_id", "value_mm"),
        parameter_conditions=[{"not": {"required": ["width_anchor", "height_anchor"]}},
                              {"if": {"required": ["from_distance_mm"]},
                               "then": {"properties": {"width_anchor": False, "height_anchor": False,
                                                       "value_mm": point_distance.LENGTH}}}],
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "feature.sweep": _operation(
        "feature.sweep",
        {
            "sketch_id": _string(pattern="^s-[a-z0-9]{6}$",
                                 description="Origin-centered 10 mm circle on the top frame."),
            "path_sketch_id": _string(
                pattern="^s-[a-z0-9]{6}$",
                description=(
                    "Exact unabsorbed 2D sketch on the front origin frame, containing one non-construction "
                    "segment: a 30 or 40 mm +Y line from (0,0,0) to (0,30,0) or (0,40,0) mm; "
                    "or the 90 degree minor quarter arc with radius 30 mm, center (30,0,0) mm, "
                    "start (0,0,0) mm and end (30,30,0) mm, tangent to +Y at the origin "
                    "(length 15*pi mm). No other path geometry is supported."
                ),
            ),
        },
        required=("sketch_id", "path_sketch_id"),
        temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="optional",
    ),
    sweep_cut.OPERATION: _operation(
        sweep_cut.OPERATION,
        {key: _string(pattern="^s-[a-z0-9]{6}$") for key in ("sketch_id", "path_sketch_id")},
        required=("sketch_id", "path_sketch_id"), description=sweep_cut.DESCRIPTION,
        document_id="required", expected_update_stamp="required", lease_id="required",
        temporary_activation=False,
    ),
    WELDMENT_OPERATION: _operation(
        WELDMENT_OPERATION,
        {
            "configuration": _string(enum=[PROFILE_CONFIGURATION]),
            "length_mm": {"type": "integer", "minimum": PATH_LENGTH_MM, "maximum": PATH_LENGTH_MM},
        },
        required=("configuration", "length_mm"),
        temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Create a native single-member weldment in a new empty part using the verified installed profile.",
    ),
    "feature.loft": _operation(
        "feature.loft",
        {
            "sketch_id": _string(pattern="^s-[a-z0-9]{6}$",
                                 description="Origin-centered 10 mm circle on the Top origin frame."),
            "end_sketch_id": _string(pattern="^s-[a-z0-9]{6}$",
                                     description="Coaxial 10 mm circle on the Top frame offset to model Y = +30 mm."),
        },
        required=("sketch_id", "end_sketch_id"),
        temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "feature.sheet-metal-base-flange": _operation(
        "feature.sheet-metal-base-flange",
        {"sketch_id": _string(pattern="^s-[a-z0-9]{6}$")},
        required=("sketch_id",), temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Native Windows SOLIDWORKS 2025 SP5.0 Base Flange/Tab. Requires the calibrated GB "
                    "part template and centered 80 x 40 mm rectangle on Front; creates 1.5 mm sheet metal "
                    "with 1 mm bend radius and K factor 0.4.",
    ),
    "feature.revolve": _operation(
        "feature.revolve",
        {
            "sketch_id": _string(pattern="^s-[a-z0-9]{6}$"),
            "expected_profile_mm": {"type": "array", "minItems": 4, "maxItems": 4,
                                    "items": _number(minimum=-1e6, maximum=1e6)},
            "axis_mm": {"type": "array", "minItems": 4, "maxItems": 4,
                        "items": _number(minimum=-1e6, maximum=1e6)},
            "angle_deg": {**_number(exclusiveMinimum=0, maximum=360),
                          "description": "360; 45, 90, 180 or 270 for fixed on-axis bounds; 120 on the three standard planes for on-axis bounds or on the standard front plane for the fixed offset bounds and construction axis."},
        },
        required=("sketch_id", "expected_profile_mm", "axis_mm", "angle_deg"),
        temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="optional",
    ),
    "feature.fillet": _operation(
        "feature.fillet",
        {
            "entity_id": _string(pattern="^e-[a-z0-9]{6}$"),
            "radius_mm": _number(exclusiveMinimum=0),
            "include_references": _boolean(),
            "second_entity_id": _string(pattern="^e-[a-z0-9]{6}$"),
        },
        description="Fillet one edge, or select two distinct vertical edges of the supported box using entity_id and second_entity_id with radius 2 mm and include_references=true.",
        parameter_conditions=[{"if": {"required": ["second_entity_id"]},
                               "then": {"required": ["include_references"],
                                        "properties": {"include_references": {"const": True}}}},
                              {"if": {"required": ["include_references"], "properties": {"include_references": {"const": True}}},
                               "then": {"properties": {"radius_mm": {"const": 2}}}}],
        required=("entity_id", "radius_mm"),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    linear_pattern_edit.EDIT: _operation(
        linear_pattern_edit.EDIT, linear_pattern_edit.parameters(linear_pattern_edit.EDIT),
        required=("feature_id", "pitch_mm"), description=linear_pattern_edit.DESCRIPTION,
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    linear_pattern_edit.VERIFY: _operation(
        linear_pattern_edit.VERIFY, linear_pattern_edit.parameters(linear_pattern_edit.VERIFY),
        required=("references",), document_id="required", expected_update_stamp="required", lease_id="required",
        description="Verify the original exact axis on a clean read-only saved LPattern using selection access. "
                    "Advances the update stamp and invalidates entity IDs. On a clean writable saved part, "
                    "prepare_edit_sha256 explicitly binds one edit to the exact file and original references.",
    ),
    linear_pattern_edit.INSPECT: _operation(
        linear_pattern_edit.INSPECT, linear_pattern_edit.parameters(linear_pattern_edit.INSPECT),
        required=(), document_id="required",
        parameter_conditions=[{"anyOf": [{"required": ["feature_id"]}, {"required": ["references"]}]}],
        description="Candidate read-only observation of the fixed 6/8/10/12 mm LPattern, optionally resolving original native references. No edit authority is granted.",
    ),
    "feature.linear-pattern": _operation(
        "feature.linear-pattern",
        {
            "feature_id": _string(pattern="^f-[a-z0-9]{6}$"),
            "entity_id": _string(pattern="^e-[a-z0-9]{6}$"),
            "pitch_mm": {**_number(), "enum": list(linear_pattern.PITCHES_MM)},
            "total_instances": _integer(minimum=3, maximum=3),
            "include_references": _boolean(),
        },
        required=("feature_id", "entity_id", "pitch_mm", "total_instances"),
        description=linear_pattern.DESCRIPTION,
        temporary_activation=True, document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    radial_pattern.CREATE: _operation(
        radial_pattern.CREATE, {**radial_pattern.PARAMETERS, **radial_pattern.OPTIONS, "simple_hole_id": radial_pattern.FEATURE},
        required=tuple(radial_pattern.PARAMETERS),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description=radial_pattern.DESCRIPTIONS[radial_pattern.CREATE],
    ),
    radial_pattern.VERIFY: _operation(
        radial_pattern.VERIFY, {**radial_pattern.PARAMETERS, **radial_pattern.OPTIONS, "feature_id": radial_pattern.FEATURE},
        required=(*radial_pattern.PARAMETERS, "feature_id"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description=radial_pattern.DESCRIPTIONS[radial_pattern.VERIFY],
    ),
    full_circle.OP: _operation(
        full_circle.OP,
        {"feature_id": _string(pattern="^f-[a-z0-9]{6}$"),
         "entity_id": _string(pattern="^e-[a-z0-9]{6}$"), "total_instances": full_circle.COUNT,
         "principal_axis": full_circle.AXIS},
        required=("feature_id", "entity_id", "total_instances"), temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="required",
        description=full_circle.DESCRIPTION,
    ),
    lifecycle.OP: _operation(
        lifecycle.OP, dict(lifecycle.PARAMS, confirm_delete=lifecycle.CONFIRM), required=tuple(lifecycle.PARAMS),
        document_id="required", expected_update_stamp="required", lease_id="required",
        parameter_conditions=[{
            "if": {"properties": {"change": {"const": "delete"}}},
            "then": {"properties": {"confirm_delete": {"const": True}}, "required": ["confirm_delete"]},
            "else": {"properties": {"confirm_delete": {"const": False}}},
        }],
        description=lifecycle.DESCRIPTION,
    ),
    circle_count.OP: _operation(
        circle_count.OP,
        {"feature_id": _string(pattern="^f-[a-z0-9]{6}$"), "expected_instances": full_circle.COUNT,
         "total_instances": full_circle.COUNT, "reopen_sha256": circle_count.DIGEST,
         "principal_axis": full_circle.AXIS},
        required=("feature_id", "expected_instances", "total_instances"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description=circle_count.DESCRIPTION,
    ),
    "feature.circular-pattern": _operation(
        "feature.circular-pattern",
        {
            "feature_id": _string(pattern="^f-[a-z0-9]{6}$"),
            "entity_id": _string(pattern="^e-[a-z0-9]{6}$"),
            "pitch_deg": _number(),
            "total_instances": _integer(),
        },
        required=("feature_id", "entity_id", "pitch_deg", "total_instances"),
        temporary_activation=True, document_id="required", expected_update_stamp="required", lease_id="required",
        description=CIRCULAR_PATTERN_DESCRIPTION,
        parameter_conditions=[{"oneOf": [
            {"properties": {"pitch_deg": {"const": pitch}, "total_instances": {"const": count}}}
            for pitch, count in CIRCULAR_PATTERN_PAIRS
        ]}],
    ),
    "feature.set-mirror-seed-depth": _operation(
        "feature.set-mirror-seed-depth",
        {"feature_id": _string(pattern="^f-[a-z0-9]{6}$"),
         "mirror_id": _string(pattern="^f-[a-z0-9]{6}$"),
         "depth_mm": {**_number(), "enum": [4, 6]}},
        required=("feature_id", "mirror_id", "depth_mm"),
        description="Candidate: change only the exact Cut seed of a full-feature Right mirror "
                    "4 to 6 or 6 to 4 mm on the fixed 60 x 30 x 10 mm part; "
                    "unknown native definitions refuse. Windows propagation acceptance pending.",
        temporary_activation=True, document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "feature.mirror": _operation(
        "feature.mirror",
        {"feature_id": _string(pattern="^f-[a-z0-9]{6}$"), "plane": _string(enum=["right"])},
        required=("feature_id", "plane"),
        description="Mirror one verified offset blind Cut across the standard right datum of a single-solid part.",
        temporary_activation=True, document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    shell_edit.EDIT: _operation(
        shell_edit.EDIT,
        {"feature_id": _string(pattern="^f-[a-z0-9]{6}$"), "thickness_mm": _number(minimum=3, maximum=3)},
        required=("feature_id", "thickness_mm"), description=shell_edit.DESCRIPTION,
        temporary_activation=True, document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    shell_edit.INSPECT: _operation(
        shell_edit.INSPECT,
        {"readback_reference": _string(pattern="^shell-read-v1\\.", maxLength=240000)},
        required=("readback_reference",),
        description="Passive inspection refuses before selection access because the removed opening cannot be verified without rollback. Use feature.verify-shell-opening explicitly.",
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    shell_edit.VERIFY: _operation(
        shell_edit.VERIFY,
        {"readback_reference": _string(pattern="^shell-read-v1\\.", maxLength=240000)},
        required=("readback_reference",),
        description="Verify the original Shell opening in an active clean read-only saved part. Temporarily rolls back and releases under a lease. Advances the stamp twice and invalidates entity IDs. No edit or save.",
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "feature.shell": _operation(
        "feature.shell",
        {
            "entity_id": _string(pattern="^e-[a-z0-9]{6}$"),
            "thickness_mm": _number(minimum=2, maximum=2),
        },
        required=("entity_id", "thickness_mm"),
        temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    "feature.chamfer": _operation(
        "feature.chamfer",
        {
            "entity_id": _string(pattern="^e-[a-z0-9]{6}$"),
            "distance_mm": {**_number(), "enum": [2, 2.54]},
        },
        required=("entity_id", "distance_mm"),
        temporary_activation=True,
        document_id="required", expected_update_stamp="required", lease_id="required",
    ),
    three_hole_plate.OPERATION: _operation(
        three_hole_plate.OPERATION, three_hole_plate.properties(),
        required=tuple(three_hole_plate.properties()),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description=three_hole_plate.DESCRIPTION,
    ),
    three_hole_plate.INSPECT: _operation(
        three_hole_plate.INSPECT, {"feature_id": _string(pattern="^f-[a-z0-9]{6}$")},
        required=("feature_id",), document_id="required", expected_update_stamp="optional",
        description="Read-only K20 fixed three-hole boss verification; unknown topology is refused. "
                    "Allows resolved read-only reopen. No depth edit or native qualification is granted.",
    ),
    two_hole_plate.OPERATION: _operation(
        two_hole_plate.OPERATION, two_hole_plate.properties(),
        required=("plane", "lower_left_mm", "upper_right_mm", "holes", "depth_mm"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Create one front-plane rectangular sketch with two circular holes and a 1 to 50 mm "
                    "blind boss in an active, blank unsaved part on native SOLIDWORKS 2025 SP5. "
                    "Center the rectangle at the origin, each side 10 to 200 mm. Order holes by descending "
                    "X, then descending Y. Use radii 1 to 25 mm and leave at least 1 mm of material "
                    "between holes and at every edge.",
    ),
    "feature.extrude": _operation(
        "feature.extrude",
        {
            "sketch_id": _string(pattern="^s-[a-z0-9]{6}$"),
            "depth_mm": _number(exclusiveMinimum=0),
            "reverse": _boolean(),
            "merge": _boolean(),
        },
        required=("sketch_id", "depth_mm"),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "feature.extrude-profile": _operation(
        "feature.extrude-profile",
        {
            "sketch_id": _string(pattern="^s-[a-z0-9]{6}$", maxLength=8),
            "profile_id": _string(pattern="^sp-[0-9a-f]{32}$", maxLength=35),
            "depth_mm": _number(exclusiveMinimum=2e-6, maximum=1e6),
            "reverse": _boolean(),
            "material": _string(enum=["add", "cut"]),
            "support_distance_mm": _number(minimum=0, maximum=1e6),
        },
        required=("sketch_id", "profile_id", "depth_mm"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Create the first blind boss on a standard plane by default. Explicit material add/cut "
                    "requires one solid and a planar support. For an offset sketch, support_distance_mm "
                    "is measured along the extrusion from the sketch to that face, included in depth_mm. "
                    "Use sketch_id and profile_id from sketch.inspect(material_profiles=true) "
                    "in this session at this update stamp. Includes that outer contour and all its round holes. "
                    "No other outline is selected. Does not save. Inspect before any retry after a failure.",
    ),
    "feature.cut-extrude": _operation(
        "feature.cut-extrude",
        {
            "sketch_id": _string(pattern="^s-[a-z0-9]{6}$"),
            **cut_termination_fields(),
            "reverse": _boolean(),
        },
        required=("sketch_id",),
        parameter_conditions=cut_termination_conditions(),
        temporary_activation=True,
        **_DOCUMENT_WRITE_CONTEXT,
    ),
    "part.create-box": _operation(
        "part.create-box",
        {
            "output": _string(minLength=1),
            "width_mm": _number(exclusiveMinimum=0),
            "height_mm": _number(exclusiveMinimum=0),
            "depth_mm": _number(exclusiveMinimum=0),
            "template": _string(minLength=1),
            "overwrite": _boolean(),
        },
        required=("output", "width_mm", "height_mm", "depth_mm"),
    ),
    READ_PROFILE: _operation(
        READ_PROFILE, document_id="required", expected_update_stamp="optional",
        description="Read the complete Diameter primary precision compare-and-set profile.",
    ),
    SET_PRECISION: _operation(
        SET_PRECISION, {"value": {"type": "integer", "minimum": 0, "maximum": 8},
                        "expected_profile": DIAMETER_PRECISION_PROFILE},
        required=("value", "expected_profile"), document_id="required", expected_update_stamp="required",
        lease_id="required", description="Native Windows SOLIDWORKS 33.5.0 background parts: 3 to 7, or no change at 0, 3, 7 or 8.",
    ),
}


# These schemas describe public dispatch contracts. Native acceptance and the
# finite transition whitelist remain independent evidence/gates.
OPERATION_CATALOG.update({name: _document_preference_operation(name)
                          for name in _DOCUMENT_PREFERENCE_OPERATIONS})

OPERATION_CATALOG[simple_hole.CREATE] = _operation(
    simple_hole.CREATE, simple_hole.properties(), required=tuple(simple_hole.properties()),
    document_id="required", expected_update_stamp="required", lease_id="required",
    description=simple_hole.DESCRIPTION,
)
OPERATION_CATALOG[simple_hole.VERIFY] = _operation(
    simple_hole.VERIFY, document_id="required", expected_update_stamp="required", lease_id="required",
    description="Verify explicit H8 scope via selection rollback on a clean saved part opened read-only. "
                "Advances the document stamp. Use the returned stamp and reacquire entity IDs.",
)
OPERATION_CATALOG[simple_hole.INSPECT] = _operation(
    simple_hole.INSPECT, {"feature_id": _string(pattern="^f-[a-z0-9]{6}$")},
    document_id="required", expected_update_stamp="required",
    description="Read/discover the unique H8 SketchHole on a 10 or 25 mm fixture without selection access; candidate, native acceptance pending.",
)

from .workspace import definitions as workspace_definitions
for _name, (_properties, _required) in workspace_definitions().items():
    OPERATION_CATALOG[_name] = _operation(_name, _properties, required=_required)

OPERATION_CATALOG["feature.revolve"].parameters["title"] = (
    "SWCLI feature.revolve parameters (native Windows SW 33.5.0; rectangle left-edge axis "
    "or fixed standard-front 120-degree offset rectangle with a construction axis)"
)
OPERATION_CATALOG["feature.revolve"].parameters["allOf"] = [{
    "if": {"properties": {"expected_profile_mm": {"prefixItems": [{"not": {"const": 0}}]}}},
    "then": {"properties": {
        "expected_profile_mm": {"const": list(OFFSET_RECTANGLE_BOUNDS_MM)},
        "axis_mm": {"const": list(OFFSET_RECTANGLE_AXIS_MM)},
        "angle_deg": {"const": STANDARD_PLANE_REVOLVE_ANGLE},
    }},
}]
OPERATION_CATALOG["document.font-scope-set"].parameters["x-swcli-font-write-profiles"] = deepcopy(NATIVE_FONT_WRITE_PROFILES)

# Append new operations so generated existing SDK model names stay stable.
from . import concentric_reference
from .assembly_mate_contracts import (
    ANGLE_DEG, CONFIGURATIONS, CREATE, CREATE_SNAPSHOT, DELETE, DISTANCE_MM, EDIT, EDIT_MATE_ID,
    OPERATIONS as ASSEMBLY_MATE_OPERATIONS, SUPPRESS, SUPPRESSION_TARGETS, TARGETS,
)

from . import assembly_distance_edit_contracts as distance_edit

OPERATION_CATALOG.update({
    "assembly.targets.list": _operation(
        "assembly.targets.list",
        {"components": {"type": "array", "items": _string(minLength=1, pattern=r"\S"),
                        "minItems": 2, "maxItems": 2, "uniqueItems": True}},
        required=("components",), document_id="required", expected_update_stamp="required", lease_id="optional",
        description="SOLIDWORKS 2025 33.5.0 only: target ASM already active, saved clean READONLY ASM/sources, two fixed/floating resolved parts, all plane/cylinder faces. No activation or writes.",
    ),
    "assembly.targets.validate": _operation(
        "assembly.targets.validate",
        {"snapshot_id": {"type": "string", "pattern": "^as-[0-9a-f]{32}$"},
         "target_ids": {"type": "array", "items": {"type": "string", "pattern": "^at-[0-9a-f]{32}$"},
                        "minItems": 1, "maxItems": 128, "uniqueItems": True}},
        required=("snapshot_id", "target_ids"), document_id="required", expected_update_stamp="required", lease_id="required",
        description="Readonly complete-census compare of old session/document/worker typed handles. Requires already-active clean READONLY ASM/sources and a live lease. No replacement tokens; excludes mate tree and grants no write authority.",
    ),
    assembly_pose.PREVIEW: _operation(
        assembly_pose.PREVIEW, {"target": _string(minLength=1, maxLength=255),
                                "profile": assembly_pose.profiles.PROFILE_SCHEMA}, required=("target",),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Preview a fixed motion of this worker's newly generated cylinder pair. Default axial-z-v1; eccentric-x-v1 rotates +90 degrees around root X at (0,10,30) mm then translates (1,2,3) mm. Eccentric candidate awaits native acceptance; no custom motion or pre-rotated input.",
    ),
    assembly_pose.MOVE: _operation(
        assembly_pose.MOVE, {"target": _string(minLength=1, maxLength=255), "snapshot_id": assembly_pose.TICKET,
                             "profile": assembly_pose.profiles.PROFILE_SCHEMA},
        required=("target", "snapshot_id"), document_id="required", expected_update_stamp="required", lease_id="required",
        description="Consume one preview ticket with the SAME profile (default axial-z-v1). eccentric-x-v1 is a bounded candidate awaiting native acceptance. No custom motion. Leaves the assembly modified without saving.",
    ),
    "assembly.mates.list": _operation(
        "assembly.mates.list", {"concentric_reference": concentric_reference.REFERENCE}, document_id="required", expected_update_stamp="required", lease_id="optional",
        description="Native Windows SOLIDWORKS 2025 SP5 only. List the complete MateGroup of an already-active "
                    "clean readonly ASM with one or two resolved top-level parts in a single configuration. "
                    "Supports aligned plane parallel mates, aligned plane coincidences, aligned unlocked "
                    "cylindrical concentrics, aligned fixed plane distances, directed fixed plane angles and "
                    "empty inventories. A sole anti-aligned plane coincidence or unlocked concentric requires "
                    "a signed geometry check. Reversed cylinders require the same unique face on two instances "
                    "of one part. Pass the creation concentric_reference to verify original endpoints and poses.",
    ),
    TARGETS: _operation(
        TARGETS, {}, document_id="required", expected_update_stamp="required", lease_id="required",
        description="Read fixed/floating face targets for mate creation in an active saved clean writable assembly with readonly sources.",
    ),
    CREATE: _operation(
        CREATE, {"snapshot_id": CREATE_SNAPSHOT, "kind": _string(enum=["coincident", "concentric", "distance", "angle", "parallel"]),
                 "alignment": _string(enum=["aligned", "anti-aligned"]),
                 "distance_mm": DISTANCE_MM, "angle_deg": ANGLE_DEG,
                 "reference_face_index": _integer(minimum=0, maximum=63),
                 "fixed_face_index": _integer(minimum=0, maximum=63),
                 "floating_face_index": _integer(minimum=0, maximum=63)},
        required=("snapshot_id", "kind", "fixed_face_index", "floating_face_index"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        parameter_conditions=[{
            "if": {"properties": {"kind": {"const": kind}}},
            "then": {"required": fields},
            "else": {"not": {"anyOf": [{"required": [field]} for field in fields]}},
        } for kind, fields in (("distance", ["distance_mm"]), ("angle", ["angle_deg", "reference_face_index"]))] + [
            {"if": {"required": ["alignment"]}, "then": {"properties": {"kind": {"const": "concentric"}}}}
        ],
        description="Create one aligned plane coincident, unlocked cylinder concentric, fixed plane distance, directed planar angle or plane parallel mate. Concentric accepts alignment=anti-aligned for two instances of the same unique cylinder without prior mates. A distance mate can only be paired with an aligned concentric guide. Uses a live lease and writable target snapshot. Leaves the verified assembly dirty for explicit save.",
    ),
    EDIT: _operation(
        EDIT, {"snapshot_id": CREATE_SNAPSHOT, "mate_id": EDIT_MATE_ID,
               "fixed_face_index": _integer(minimum=0, maximum=63),
               "floating_face_index": _integer(minimum=0, maximum=63),
               "distance_mm": distance_edit.DISTANCE, "expected_distance_mm": distance_edit.DISTANCE,
               "guide_mate_id": EDIT_MATE_ID},
        required=("snapshot_id", "mate_id"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        parameter_conditions=distance_edit.PARAMETER_CONDITIONS,
        description="Replace analytic endpoints of an aligned standard mate, or solve a distance step with expected_distance_mm and distance_mm (0.1–100 mm). Supply guide_mate_id for an additional coaxial unlocked concentric mate. Without expected_distance_mm only 7.5 to 10 mm: same-source two instances, same plane, aligned unflipped ordinary distance. No endpoint replacement in distance mode. Native acceptance/DOF/persistence pending; no save or retry.",
    ),
    DELETE: _operation(
        DELETE, {"snapshot_id": CREATE_SNAPSHOT, "mate_id": EDIT_MATE_ID}, required=("snapshot_id", "mate_id"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Delete only the exact mate feature selected from an active writable assembly snapshot.",
    ),
})

OPERATION_CATALOG[CONFIGURATIONS] = _operation(
    CONFIGURATIONS, {}, document_id="required", expected_update_stamp="required", lease_id="optional",
    description="Read named suppression states for one aligned planar parallel mate in an active clean readonly "
                "assembly with two independent configurations, an unsuppressed active mate and two readonly sources.",
)

OPERATION_CATALOG.update({
    SUPPRESSION_TARGETS: _operation(
        SUPPRESSION_TARGETS, {}, document_id="required", expected_update_stamp="required", lease_id="required",
        description="Observe a writable two-configuration assembly and issue a snapshot for one existing parallel mate.",
    ),
    SUPPRESS: _operation(
        SUPPRESS, {"snapshot_id": CREATE_SNAPSHOT, "mate_id": EDIT_MATE_ID,
                   "configuration_name": _string(minLength=1, pattern=r"\S"), "configuration_id": _integer(minimum=0)},
        required=("snapshot_id", "mate_id", "configuration_name", "configuration_id"),
        document_id="required", expected_update_stamp="required", lease_id="required",
        description="Suppress one existing aligned planar parallel mate in one explicitly named non-active "
                    "configuration with a matching native configuration ID. Leaves saving to the caller.",
    ),
})

# Append shared schema shapes so existing generated SDK type names are preserved.
OPERATION_CATALOG.update({
    SNAPSHOT: _operation(SNAPSHOT, {"large_topology": _boolean()}, **_DOCUMENT_READ_CONTEXT,
                         description="Capture all body, face and edge references of a saved single-configuration solid part."),
    COMPARE: _operation(COMPARE, {"reference": SNAPSHOT_TOKEN, "large_topology": _boolean(),
                                  "allow_added_members": _boolean()},
                        required=("reference",), **_DOCUMENT_READ_CONTEXT,
                        description="Compare a saved part against native references. With large_topology, allow_added_members reports extra faces and edges only if all original members still resolve uniquely on the same bodies."),
})

OPERATION_CATALOG.update({
    assembly_reference_contracts.SNAPSHOT: _operation(
        assembly_reference_contracts.SNAPSHOT, {"nested": {"type": "boolean"}}, **_DOCUMENT_READ_CONTEXT,
        description=("Capture component and face/edge references in an active, read-only assembly with two "
                     "same-source instances. Set nested to use one external subassembly."),
    ),
    assembly_reference_contracts.COMPARE: _operation(
        assembly_reference_contracts.COMPARE, {"reference": assembly_reference_contracts.TOKEN_SCHEMA},
        required=("reference",), **_DOCUMENT_READ_CONTEXT,
        description="Compare same-source assembly instance references using exact SOLIDWORKS component ownership.",
    ),
})

for _sheet_edit in drawing_sheet_edits.OPERATIONS:
    _sheet_parameters = drawing_sheet_edits.parameters(_sheet_edit)
    OPERATION_CATALOG[_sheet_edit] = _operation(
        _sheet_edit, _sheet_parameters,
        required=tuple(k for k in _sheet_parameters
                       if k not in ("allow_modified_read_only", "source_sha256", "rebuild_sheets")),
        document_id="required", expected_update_stamp="required",
        lease_id="required" if _sheet_edit in drawing_sheet_edits.WRITES else "forbidden",
        description=("Metadata (modified read-only requires allow_modified_read_only), exact no-op, "
                     "one active rename on a verified blank template copy, or reorder 2-16 blank sheets "
                     "with source_sha256 on <base>.reorder.copy.SLDDRW beside <base>.reorder.SLDDRW. "
                     "Optional rebuild_sheets activates and rebuilds each blank page, ending on the original page. Other changes blocked. "
                     "Never activates another document, saves, retries or claims persistence."))

OPERATION_CATALOG.update({
    name: _operation(name, dict(main_feature_id=boolean_subtract.FEATURE_ID,
                               tool_feature_id=boolean_subtract.FEATURE_ID,
                               **({"ticket_id": boolean_subtract.TICKET_SCHEMA} if name == boolean_subtract.CREATE else {})),
                     required=("main_feature_id", "tool_feature_id") +
                              (("ticket_id",) if name == boolean_subtract.CREATE else ()),
                     document_id="required", expected_update_stamp="required", lease_id="required",
                     description=boolean_subtract.DESCRIPTION)
    for name in boolean_subtract.OPERATIONS
})

from . import face_circle
OPERATION_CATALOG[face_circle.OP] = _operation(
    face_circle.OP, face_circle.PARAMS, required=tuple(face_circle.PARAMS),
    document_id="required", expected_update_stamp="required", lease_id="required",
    description="Create one concentric circle on a registered planar disk or annulus in an isolated unsaved "
                "part (native Windows SOLIDWORKS 2025 SP5). Model center XYZ and radius in mm. No cut or save.",
)

from . import edge_page, face_trace, reference_planes, surface_page
OPERATION_CATALOG[face_trace.OP] = _operation(
    face_trace.OP, face_trace.PARAMETERS, required=face_trace.REQUIRED,
    document_id="required", expected_update_stamp="required",
    description="Trace planar split/merge at two model-space points on a 0.001 mm grid. Supply bridge_mm on the removed/restored patch for sampled curved-face evidence only. With bridge_mm, require_double_curvature checks both native principal curvatures and the SOLIDWORKS surface type at each retained witness. Omit reference to capture. With a single-face double-curvature reference, allow_deformation requests local rebind with unique native identity, distances <= 1e-5 mm, normal deltas <= 1e-4 and relative principal curvature deltas <= 1e-3. Only in this mode projection_limit_mm (>1e-5, <=0.001) permits and reports bounded reprojection of all three points.",
)

OPERATION_CATALOG[edge_page.OP] = _operation(
    edge_page.OP, edge_page.PARAMETERS, document_id="required", expected_update_stamp="required",
    description=edge_page.DESCRIPTION,
)
OPERATION_CATALOG.update(reference_planes.catalog(_operation))
OPERATION_CATALOG[surface_page.OP] = _operation(
    surface_page.OP, surface_page.PARAMETERS, document_id="required", expected_update_stamp="required",
    parameter_conditions=[
        {"if": {"required": ["samples_only"]}, "then": {"required": ["points_mm"]}},
        {"not": {"required": ["samples_only", "small_face_mm2"]}},
        {"not": {"required": ["points_mm", "tessellation"]}},
    ],
    description="Visit 1-64 faces per page (default 32) on 1-4 solids, no sheet bodies, at most 16384 faces. "
                "Optionally return only a given surface kind. An empty page can have a next_cursor. "
                "Repeat region_mm (center_mm XYZ, positive radius_mm) to select whole faces by native "
                "distance to the center after the kind filter. Samples and triangles are not clipped. "
                "Repeat tessellation=true for part-model mm display triangles and omissions per matching face "
                "(8192 triangles/page, no accuracy guarantee, incompatible with points_mm). "
                "Repeat optional points_mm (1-32 part-model XYZ triples) on every page for unsigned nearest "
                "points on matching faces of this page only. Empty matches give page_samples=[]. "
                "Repeat samples_only=true with points_mm to return zero-based matched_offsets within "
                "each page instead of face descriptors. With descriptors, repeat small_face_mm2 on each page "
                "to flag matched faces at or below that approximate area using page-relative small_face_offsets. "
                "Resume in the same session, document and stamp. No selection or edit handles.",
)
OPERATION_CATALOG.update({
    "entity.counts": _operation(
        "entity.counts", **_DOCUMENT_READ_CONTEXT,
        description="Read native face and edge counts per solid and in total without enumerating faces "
                    "or edges (current part configuration, 1-4 solids, no sheet bodies). Count checks "
                    "only cover default limits for entity.list and entity.surfaces. No edit handles.",
    ),
    "entity.surfaces": _operation(
        "entity.surfaces", **_DOCUMENT_READ_CONTEXT,
        description="Read faces grouped by solid in the current part configuration (1-4 solids, "
                    "no sheet bodies, up to 64 faces total). Plane and cylinder parameters describe "
                    "untrimmed surfaces. Array positions are local to this result. No edit handles.",
    ),
    "entity.closest-points": _operation(
        "entity.closest-points",
        {"points_mm": {"type": "array", "minItems": 1, "maxItems": 32,
                       "items": {"type": "array", "minItems": 3, "maxItems": 3,
                                 "items": _number(minimum=-1e6, maximum=1e6)}},
         "face_ids": {"type": "array", "minItems": 1, "maxItems": 64, "uniqueItems": True,
                      "items": _string(pattern="^e-[a-z0-9]{6}$", maxLength=8)},
         "normals": _boolean(), "tie_details": _boolean()},
        required=("points_mm",), **_DOCUMENT_READ_CONTEXT,
        description="Query 1-32 part-model XYZ points in mm (1-4 solids, 64 faces). Optional face_ids "
                    "from entity.list require one solid, document ID and stamp. normals adds the selected "
                    "face outward normal and signed projection. tie_details lists XYZ, UV and distance for "
                    "every face within 1e-7 mm of the minimum. Indices are local to this response.",
    ),
})

from . import assembly_motion_contract as motion_contract
from . import scan_preflight
OPERATION_CATALOG[scan_preflight.OP] = _operation(
    scan_preflight.OP, document_id="required", expected_update_stamp="required",
    description="Observe active assembly selection count, rebuild and document flags, and up to 64 "
                "top-level components. Check loaded source and component face counts against the scan-solids "
                f"input limit of {scan_preflight.MAX_FACES} faces each without loading unresolved parts, "
                "clearing selection, solving or scanning. "
                "Instance counts are independent of active source configuration. A single solid reports raw "
                "component_body_info. Codes 0 (user) and 1 (normal) provide face counts. Counts do not establish scan eligibility.",
)
OPERATION_CATALOG[motion_contract.OP] = _operation(
    motion_contract.OP, {**motion_contract.PARAMETERS, **motion_contract.OPTIONS},
    required=("part_document_id", "part_update_stamp", "angles_deg"),
    document_id="required", expected_update_stamp="required",
    description="Two X24 cylinders, all documents clean and read-only. part_document_id binds the fixed source and by default both instances. Pair moving_part_document_id with moving_part_update_stamp for a separate moving source. Specify fixed_component and moving_component together to use their actual poses. Rotate the floating copy "
                "about an assembly unit axis and pivot in mm (default +X through [0,2,17]). Add phase_deg "
                "to each angle. Optionally measure sampled solid gaps. With named roles the fixed copy can follow by signed ratio about its own assembly axis. No mate motion or continuous guarantee.",
)

OPERATION_CATALOG[motion_contract.SOLIDS] = _operation(
    motion_contract.SOLIDS, {**motion_contract.PARAMETERS, **motion_contract.SOLID_OPTIONS},
    required=motion_contract.SOLID_REQUIRED, parameter_conditions=motion_contract.SOLID_MODES,
    document_id="required", expected_update_stamp="required",
    description="Sample overlap volumes of temporary copies of two named solids "
                f"(one solid, up to {scan_preflight.MAX_FACES} faces per source and per component instance). "
                "Open both distinct sources and the active assembly clean and resolved. Unless snapshot_pose "
                "is set, all three must be read-only and the assembly unmated. part_document_id "
                "binds fixed. Default requires two instances. For three components, peer_component also "
                "verifies the unmeasured second floating instance of the moving source. Alternatively, "
                "selected_pair_only=true checks and scans just the named pair among 2 to 64 top-level "
                "instances. Other instances are not analyzed. Only with selected_pair_only=true, "
                "snapshot_pose=true permits mates and clean writable documents. It starts temporary "
                "copies at the current poses without activating documents, rebuilding or solving mates. "
                "Only snapshots accept up to 32 unmarked component or face selections, checked in order. "
                "Snapshots allow up to 256 configurations per part and one assembly configuration. "
                "By default each instance must reference its source's active configuration. "
                "Only snapshots with explicit instance_body_info can include a user body. Pin both "
                "component_body_info values in fixed, moving order (0 user, 1 normal). "
                "For snapshots only, instance_configurations pins the exact fixed and moving references "
                "in order. Scan the loaded instance bodies even if a source has another active configuration. "
                "source_volumes_mm3 reports the scanned bodies. No switching. "
                "Rotate moving copy about assembly axis and pivot in mm, optionally couple fixed by "
                "signed ratio or follower_schedule_deg (one absolute rotation per input angle, requires follower_axis "
                "and follower_pivot_mm, excludes ratio, follower phase and refinement). moving_translation_mm shifts the moving copy after rotation by a constant XYZ "
                "vector in assembly mm. Instead use moving_translation_schedule_mm for one XYZ shift per input angle "
                "(no refinement). With either schedule angles_deg may hold or reverse, rows carry zero-based sample_index. "
                "Otherwise angles must be strictly monotonic. Alternatively, without translation, supply driver_gear (moving) and follower_gear (fixed) together, "
                "each with local unit axis, pivot_mm, teeth and phase_deg. Axes must intersect. Follower angle "
                "is input times -driver teeth/follower teeth plus its own phase. In either coupled mode follower_offset_mm "
                "translates the fixed copy along its axis. Without a schedule adaptive_depth probes empty endpoint pairs once then "
                "bisects transitions (transition_divisions=1, at most 128 extra angles). Discrete overlap only, "
                "no clearance or mate solving. observe_distance requests checked SOLIDWORKS distance point pairs "
                "in assembly mm per sample. Unknown and overlapping poses have no distance. interference_details "
                "includes native face counts and each intersection volume (mm3) and assembly centroid (mm) per sample. "
                "Add interference_faces for temporary face areas (mm2) and a point in assembly and part mm "
                "per returned face (up to 128 per side per sample, "
                f"{motion_contract.MAX_FACE_OBSERVATIONS} total). These are not source IDs or contact points. "
                "trace_interference_faces requires both options and adds a source witness with the first native "
                "owning feature or an explicit unknown/untraceable outcome (65536 face projections per scan).",
)
from . import experiments
for _experiment in experiments.OPERATIONS:
    _trial = _experiment == experiments.PREVIEW
    OPERATION_CATALOG[_experiment] = _operation(
        _experiment, {**experiments.BASE, **experiments.OPTIONS,
                      **({"prepare_apply": _boolean()} if _trial else {"preview_id": experiments.TOKEN})},
        required=tuple(experiments.BASE) + (() if _trial else ("preview_id",)),
        parameter_conditions=experiments.CONDITIONS, document_id="required", expected_update_stamp="required",
        lease_id="required", description=(
            "Save a temporary copy of a writable standalone in-memory part, including unsaved changes. "
            "Try active configuration feature suppression, an existing driving linear dimension or all-configuration variables, measure active solids "
            "and discard. Hidden isolated instance only. On 33.5.0 an unwritten ActivateDoc3 status requires "
            "independent hidden-pair postconditions. See activation. prepare_apply issues a private single-use ID."
            if _trial else "Consume preview_id within five minutes on the same live part, session, lease, "
            "stamp and plan. Replay explicitly. May modify even on failure. No save or automatic rollback."),
    )

from . import volume_diff
OPERATION_CATALOG[volume_diff.OP] = _operation(
    volume_diff.OP, {**volume_diff.PARAMETERS, **volume_diff.ROTATION, **volume_diff.ORDER}, required=tuple(volume_diff.PARAMETERS),
    document_id="required", expected_update_stamp="required",
    description="Compare solid volumes in two open parts. Optionally rotate copies of B about a unit axis and pivot, then translate by "
                "XYZ mm. Each part requires 1-4 solids including hidden bodies, no sheets and at most 2048 faces total. "
                "Zero intersection does not prove clearance.",
)

from . import sample_comparison
OPERATION_CATALOG[sample_comparison.OP] = _operation(
    sample_comparison.OP, {**sample_comparison.PARAMETERS, **sample_comparison.PAIRING, **sample_comparison.COVERAGE_OPTION},
    required=tuple(sample_comparison.PARAMETERS),
    document_id="required", expected_update_stamp="required",
    description="Compare two aligned live single-solid parts in model mm, with separate on-face points and "
                "face IDs per side. Set pair_by_index to match each source face only to its counterpart "
                "in the other ID list. Add report_pairs for per-pair bidirectional sample metrics. "
                "Alternatively analyze_coverage reports sampled face links "
                "without asserting persistent identity. Check status. No alignment or volume.",
)

from . import revcut
OPERATION_CATALOG[revcut.OPERATION] = _operation(
    revcut.OPERATION, revcut.parameters(), required=tuple(revcut.parameters()),
    document_id="required", expected_update_stamp="required", lease_id="required",
    description=revcut.DESCRIPTION,
    parameter_conditions=[{"properties": {
        "expected_profile_mm": {"const": list(revcut.BOUNDS)},
        "axis_mm": {"const": list(revcut.AXIS)},
    }}],
)

OPERATION_SCHEMAS = {name: spec.parameters for name, spec in OPERATION_CATALOG.items()}
OPERATIONS = tuple(OPERATION_CATALOG)


def operation_schemas() -> Dict[str, Dict[str, Any]]:
    """Return an isolated protocol-safe operation schema catalog."""

    return deepcopy(OPERATION_SCHEMAS)


def operation_result_schemas() -> Dict[str, Dict[str, Any]]:
    return {name: deepcopy(spec.result) for name, spec in OPERATION_CATALOG.items()}


def _validate_parameter(name: str, value: Any, schema: Dict[str, Any]) -> None:
    if "anyOf" in schema:
        for candidate in schema["anyOf"]:
            try:
                _validate_parameter(name, value, candidate)
                return
            except ValueError:
                continue
        raise ValueError(f"{name} does not match an allowed parameter type")
    expected = schema["type"]
    if expected == "string":
        valid = isinstance(value, str)
    elif expected == "boolean":
        valid = isinstance(value, bool)
    elif expected == "integer":
        valid = isinstance(value, int) and not isinstance(value, bool)
    elif expected == "number":
        valid = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif expected == "array":
        valid = isinstance(value, list)
    elif expected == "object":
        valid = isinstance(value, dict)
    else:  # pragma: no cover - declarations use only supported JSON types
        raise RuntimeError(f"unsupported operation schema type: {expected}")
    if not valid:
        article = "an" if expected == "integer" else "a"
        raise ValueError(f"{name} must be {article} {expected}")
    if expected == "number":
        try:
            finite = isfinite(float(value))
        except OverflowError:
            finite = False
        if not finite:
            raise ValueError(f"{name} must be finite")
    if expected == "array":
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", len(value)):
            raise ValueError(f"{name} has an unsupported item count")
        for index, item in enumerate(value):
            _validate_parameter(f"{name}[{index}]", item, schema["items"])
    if expected == "object":
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False and set(value) - set(properties):
            raise ValueError(f"{name} contains unsupported properties")
        if any(key not in value for key in schema.get("required", ())):
            raise ValueError(f"{name} is missing required properties")
        for key, item in value.items():
            if key in properties:
                _validate_parameter(f"{name}.{key}", item, properties[key])
    if "minLength" in schema and len(value) < schema["minLength"]:
        raise ValueError(f"{name} must not be empty")
    if "pattern" in schema and search(schema["pattern"], value) is None:
        raise ValueError(f"{name} must match {schema['pattern']}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{name} must be one of {', '.join(map(str, schema['enum']))}")
    if "minimum" in schema and value < schema["minimum"]:
        raise ValueError(f"{name} must be at least {schema['minimum']}")
    if "maximum" in schema and value > schema["maximum"]:
        raise ValueError(f"{name} must be at most {schema['maximum']}")
    if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
        raise ValueError(f"{name} must be greater than {schema['exclusiveMinimum']}")


def validate_operation_request(
    operation: str,
    parameters: Dict[str, Any],
    *,
    document_id: Optional[str] = None,
    expected_update_stamp: Optional[int] = None,
    lease_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate one request against the same schemas published by swclid."""

    schema = OPERATION_SCHEMAS.get(operation)
    if schema is None:
        raise ValueError(f"unsupported operation: {operation}")
    if operation in simple_hole.OPERATIONS:
        simple_hole.validate_request(operation, parameters, document_id, expected_update_stamp, lease_id)
    if operation in circle_position.OPERATIONS:
        if type(document_id) is not str or fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError("circle position requires explicit document_id")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("circle position requires nonnegative integer expected_update_stamp")
    if operation in _DOCUMENT_PREFERENCE_OPERATIONS:
        validate_document_preference_request(operation, parameters)
        if expected_update_stamp is not None and type(expected_update_stamp) is not int:
            raise ValueError("expected_update_stamp must be an integer")
    properties = schema["properties"]
    unexpected = sorted(set(parameters) - set(properties))
    if unexpected:
        raise ValueError(f"unsupported {operation} parameters: {', '.join(unexpected)}")
    missing = sorted(
        name for name in schema["required"] if parameters.get(name) is None
    )
    if missing:
        raise ValueError(f"{operation} requires {', '.join(missing)}")
    if operation == "feature.extrude-profile":
        if "support_distance_mm" in parameters:
            gap = parameters["support_distance_mm"]
            depth = parameters["depth_mm"]
            if ("material" not in parameters or type(gap) not in (int, float)
                    or type(depth) not in (int, float) or not 0 <= gap < depth - 2e-6):
                raise ValueError("support distance requires material and remaining blind depth")
        for field in ("sketch_id", "profile_id"):
            if not isinstance(parameters[field], str) or not fullmatch(properties[field]["pattern"], parameters[field]):
                raise ValueError(f"invalid profile extrusion {field}")
    if operation == fillet_edges.OP:
        fillet_edges.validate(parameters)
    if operation == "feature.fillet" and "second_entity_id" in parameters:
        if (parameters.get("include_references") is not True
                or parameters["second_entity_id"] == parameters["entity_id"]):
            raise ValueError("paired fillet requires two distinct edge IDs and reference capture")
    if operation == "feature.fillet" and parameters.get("include_references") and parameters["radius_mm"] != 2:
        raise ValueError("fillet reference capture requires a 2 mm source")
    if operation in move_face.OPERATIONS:
        move_face.validate_parameters(operation, parameters)
    if operation == guided_loft.OP:
        guided_loft.validate(parameters, expected_update_stamp)
    if operation in cut_end.OPERATIONS:
        cut_end.validate_parameters(operation, parameters)
    if operation == fillet_radius_contract.OPERATION and ("references" in parameters or "reopen_sha256" in parameters):
        if "expected_radius_mm" not in parameters or type(parameters.get("reopen_sha256")) is not str or len(parameters["reopen_sha256"]) != 64:
            raise ValueError("reopening requires the saved SHA-256 and expected radius")
        fillet_radius_contract.decode_references(parameters.get("references"))
    if operation in linear_pattern_edit.OPERATIONS:
        if type(document_id) is not str or fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError("A12 requires an explicit document ID")
        if operation in (linear_pattern_edit.INSPECT, linear_pattern_edit.VERIFY):
            if not parameters.get("feature_id") and "references" not in parameters:
                raise ValueError("pattern inspection requires feature_id or original references")
            if "references" in parameters:
                linear_pattern_edit.decode_references(parameters["references"])
    if (operation == "feature.fillet" and parameters.get("include_references")) or operation in (
        guided_loft.OP, *move_face.OPERATIONS,
        *cut_end.OPERATIONS, *experiments.OPERATIONS, *parametric_edits.OPERATIONS, parametric_edits.PREVIEW, linear_pattern_edit.EDIT, linear_pattern_edit.VERIFY,
        "feature.chamfer", "feature.set-chamfer-width", fillet_edges.OP, fillet_radius_contract.OPERATION,
        "feature.linear-pattern", "feature.circular-pattern", lifecycle.OP, full_circle.OP, circle_count.OP,
        *radial_pattern.OPERATIONS,
        "feature.mirror", "feature.shell", shell_edit.EDIT, shell_edit.INSPECT, shell_edit.VERIFY, "feature.sheet-metal-base-flange",
        "sketch.line-constraints", "sketch.line-length", segment_edit.OP, "sketch.link-diameter", "sketch.set-pitch",
        sketch_constraints.OP, "sketch.dimension-pitch", "sketch.set-grid", "sketch.perpendicular-lines",
        WELDMENT_OPERATION, "sketch.contour", "sketch.loops", "feature.extrude-profile",
        two_hole_plate.OPERATION, three_hole_plate.OPERATION,
        *drawing_view.OPERATIONS, *projected_view.OPERATIONS,
        *boolean_subtract.OPERATIONS,
        *drawing_dimension.OPERATIONS,
        revcut.OPERATION,
    ):
        if type(document_id) is not str or fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError(f"{operation} requires an explicit d-... document ID")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError(f"{operation} requires a nonnegative integer update stamp")
        if type(lease_id) is not str or fullmatch(r"l-[a-z0-9]{12}", lease_id) is None:
            raise ValueError(f"{operation} requires an exact l-... lease token")
    if operation in boolean_subtract.OPERATIONS:
        roles = (parameters["main_feature_id"], parameters["tool_feature_id"])
        if roles[0] == roles[1] or any(type(role) is not str or fullmatch(r"f-[0-9a-z]{6}", role) is None for role in roles):
            raise ValueError("subtract requires distinct explicit main/tool feature IDs")
        if operation == boolean_subtract.CREATE and (type(parameters["ticket_id"]) is not str or
                fullmatch(r"bs-[0-9a-f]{64}", parameters["ticket_id"]) is None):
            raise ValueError("subtract requires the live preparation ticket, not a read-only reference")


    if operation in drawing_dimension.OPERATIONS:
        drawing_dimension.validate_request(parameters, document_id)
    if operation in ("sketch.line-length", "sketch.line-length-inspect"):
        if type(parameters["sketch_id"]) is not str or fullmatch(r"s-[a-z0-9]{6}", parameters["sketch_id"]) is None:
            raise ValueError("line length requires an exact sketch ID")
    if operation in ("sketch.line-constraints-inspect", "sketch.line-length-inspect", "sketch.perpendicular-lines-inspect"):
        if type(document_id) is not str or fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError("constraint inspection requires explicit document_id")
        if expected_update_stamp is not None and (type(expected_update_stamp) is not int or expected_update_stamp < 0):
            raise ValueError("constraint inspection requires a nonnegative integer update stamp")
    if operation == "document.property-set" and "expected_type" in parameters:
        from .property_write_guard import validate_text_write_parameters
        validate_text_write_parameters(parameters)
    if operation in (shell_edit.INSPECT, shell_edit.VERIFY):
        shell_edit.decode_readback(parameters["readback_reference"])

    if operation == revcut.OPERATION:
        revcut.validate_intent(parameters["expected_profile_mm"], parameters["axis_mm"], parameters["angle_deg"])
    if operation == "feature.cut-extrude":
        resolve_cut_termination(parameters)
    if operation == SET_PRECISION and type(parameters["value"]) is not int:
        raise ValueError("Diameter precision value must be an integer")
    if operation not in _DOCUMENT_PREFERENCE_OPERATIONS:
        for name, value in parameters.items():
            _validate_parameter(name, value, properties[name])
    if operation in equation_edit.OPERATIONS:
        equation_edit.validate_request(operation, parameters, document_id, expected_update_stamp, lease_id)
    if operation == fillet_radius_contract.OPERATION:
        source = parameters.get("expected_radius_mm", fillet_radius_contract.SOURCE_RADIUS_MM)
        if not fillet_radius_contract.distinct_radii(source, parameters["radius_mm"]):
            raise ValueError("fillet radius change must exceed 0.00002 mm")
    if operation in experiments.OPERATIONS:
        experiments.check_plan(parameters)
        if type(lease_id) is not str or not fullmatch(r"l-[a-z0-9]{12}", lease_id):
            raise ValueError("experiment requires a lease token")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("experiment requires an integer update stamp")
        if operation == experiments.APPLY and not fullmatch(experiments.TOKEN["pattern"], parameters["preview_id"]):
            raise ValueError("invalid experiment credential")
    if operation == parametric_edits.PREVIEW:
        parametric_edits.validate(parametric_edits.VARIABLES, parameters)
    if operation in parametric_edits.OPERATIONS:
        parametric_edits.validate(operation, parameters, expected_update_stamp=expected_update_stamp)
    if operation == lifecycle.OP:
        lifecycle.validate(parameters)
    if operation == sketch_constraints.OP:
        sketch_constraints.validate_input(parameters)
    if operation == circle_count.OP:
        circle_count.counts(parameters)
    if operation in radial_pattern.OPERATIONS:
        radial_pattern.check_request(parameters)
    if operation == full_circle.OP and type(parameters["total_instances"]) is not int:
        raise ValueError("total_instances must be an integer")
    if (operation == "feature.circular-pattern"
            and (parameters["pitch_deg"], parameters["total_instances"]) not in CIRCULAR_PATTERN_PAIRS):
        raise ValueError(CIRCULAR_PATTERN_DESCRIPTION)
    if operation == face_circle.OP:
        face_circle.validate_request(parameters, document_id, expected_update_stamp, lease_id)
    if operation in reference_planes.OPERATIONS:
        reference_planes.validate_request(operation, parameters, document_id, expected_update_stamp, lease_id)
    if operation == "document.diagnose":
        assembly_diagnostics.check_request(parameters)
    if operation == "document.open":
        validate_open_mode(
            parameters["path"], parameters.get("mode"),
            {name: parameters[name] for name in ASSEMBLY_OPEN_OPTIONS if name in parameters},
            configuration=parameters.get("configuration", ""),
        )
    if operation == "document.tolerance-set":
        validate_value(parameters["field"], parameters["value"])
    if operation == "document.font-scope-set":
        validate_font_edit(parameters["scope"], parameters["field"], parameters["value"],
                           parameters["expected_fonts"], parameters.get("expected_general_table"),
                           expected_linear=parameters.get("expected_linear"))
        if parameters["scope"] in DRAWING_FONT_CAS:
            import re
            label = "General table" if parameters["scope"] == "general_table" else "Linear"
            if type(document_id) is not str or re.fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
                raise ValueError(f"{label} requires an explicit d-... document_id")
            if type(expected_update_stamp) is not int or expected_update_stamp < 0:
                raise ValueError(f"{label} requires a nonnegative integer expected_update_stamp")
            if type(lease_id) is not str or re.fullmatch(r"l-[a-z0-9]{12}", lease_id) is None:
                raise ValueError(f"{label} requires an exact l-... lease token")
    if operation == "document.export" and parameters.get("allow_part_rebuild_1"):
        if (parameters.get("strict") is not True or not parameters["output"].lower().endswith((".step", ".stp"))
                or "step_protocol" in parameters):
            raise ValueError("allow_part_rebuild_1 requires strict plain STEP")
    if operation == "document.export" and "glb_mode" in parameters:
        if not parameters["output"].lower().endswith(".glb"):
            raise ValueError("glb_mode requires .glb output")
    if operation == "document.export" and "stl_options" in parameters:
        if not isinstance(parameters.get("output"), str) or not parameters["output"].lower().endswith(".stl"):
            raise ValueError("stl_options require .stl output")
    if operation == "document.line-font-set":
        validate_line_font_edit(parameters["field"], parameters["value"], parameters["expected_options"])
    if operation == SET_PRECISION:
        if type(document_id) is not str or fullmatch(r"d-[0-9a-hjkmnp-tv-z]{6}", document_id) is None:
            raise ValueError("Diameter precision writes require an exact document ID")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("Diameter precision writes require a nonnegative update stamp")
        if type(lease_id) is not str or fullmatch(r"l-[0-9a-hjkmnp-tv-z]{12}", lease_id) is None:
            raise ValueError("Diameter precision writes require an exact writer lease")
    if operation == "document.dimension-format-set":
        validate_dimension_value(parameters["field"], parameters["value"])
        validate_format(parameters["expected_format"])
    if operation == "document.image-quality-set":
        validate_quality_value(parameters["field"], parameters["value"])
        validate_quality(parameters["expected_quality"])
    if operation in TABLE_WRITE_OPERATIONS:
        hole = operation == "document.hole-table-option-set"
        validate_table_value(parameters["field"], parameters["value"], fields=HOLE_TABLE_FIELDS if hole else TABLE_FIELDS)
        validate_table_options(parameters["expected_options"], hole=hole)
        if hole:
            if type(document_id) is not str or fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
                raise ValueError("hole table writes require an explicit d-... document ID")
            if type(expected_update_stamp) is not int or expected_update_stamp < 0:
                raise ValueError("hole table writes require a nonnegative update stamp")
            if type(lease_id) is not str or fullmatch(r"l-[a-z0-9]{12}", lease_id) is None:
                raise ValueError("hole table writes require an exact l-... lease token")

    if operation == "document.unit-profile-set":
        unit_profile_target(parameters["field"], parameters["value"])
        validate_unit_profile(parameters["expected_snapshot"])
    if operation == "document.export" and {"step_protocol", "step_geometry", "step_split_periodic_faces",
                                            "step_normalize_ids"}.intersection(parameters):
        from .hosts.windows_step_export import validate_step_normalization, validate_step_options
        protocol, geometry = parameters.get("step_protocol"), parameters.get("step_geometry")
        split = parameters.get("step_split_periodic_faces")
        validate_step_options(parameters["output"], protocol, geometry, split)
        if "step_normalize_ids" in parameters:
            validate_step_normalization(parameters["step_normalize_ids"], protocol, geometry, split,
                                        overwrite=parameters.get("overwrite", False),
                                        include_content=parameters.get("include_content", False))
        if expected_update_stamp is None or lease_id is None:
            raise ValueError("STEP options require expected_update_stamp and lease_id")
    if operation == "document.annotation-option-set":
        validate_annotation_value(parameters["field"], parameters["value"])
        validate_annotation_value(parameters["field"], parameters["expected_value"], writable=False)
    if operation == "document.detailing-part-slot-option-set":
        if not isinstance(document_id, str) or not document_id.startswith("d-"):
            raise ValueError("part-slot writes require an explicit d- document ID")
        validate_part_slot_edit(parameters["field"], parameters["value"], parameters["expected_options"])
    if operation == "document.detailing-assembly-option-set":
        if not isinstance(document_id, str) or not document_id.startswith("d-"):
            raise ValueError("assembly center-mark writes require an explicit d- document ID")
        validate_assembly_center_mark_edit(parameters["field"], parameters["value"], parameters["expected_options"])
    if operation == "document.detailing-line-option-set":
        validate_detailing_line_edit(parameters["field"], parameters["value"], parameters["expected_options"])
    if operation == "document.detailing-option-set":
        validate_detailing_options(parameters["expected_options"])
    if operation == "document.units-set" and not {"length_unit", "decimal_places"}.intersection(parameters):
        raise ValueError("document.units-set requires length_unit or decimal_places")
    if operation == sweep_cut.OPERATION:
        if type(document_id) is not str or fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError("sweep cut requires an explicit d-... document_id")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("sweep cut requires a nonnegative expected_update_stamp")
        if type(lease_id) is not str or fullmatch(r"l-[a-z0-9]{12}", lease_id) is None:
            raise ValueError("sweep cut requires an exact lease_id")
        if parameters["sketch_id"] == parameters["path_sketch_id"]:
            raise ValueError("sweep cut requires distinct profile and path sketches")
    if operation == "feature.list" and sum(bool(parameters.get(k)) for k in ("revolves", "chamfers", "fillets", "circular_patterns", "reference_axes", "simple_holes", "loft_cuts")) > 1:
        raise ValueError("feature.list requires one feature family")
    if operation == "feature.set-revolve-angle":
        from .revolve_geometry import OFFSET_REVOLVE_EDIT_ANGLE

        angle = parameters["angle_deg"]
        if type(angle) not in (int, float) or angle != OFFSET_REVOLVE_EDIT_ANGLE:
            raise ValueError("offset revolve editing requires a 90 degree target")
    if operation == "feature.revolve":
        from .revolve_geometry import validate_revolve_intent
        validate_revolve_intent(parameters["expected_profile_mm"], parameters["axis_mm"], parameters["angle_deg"])
    if operation == three_hole_plate.OPERATION:
        three_hole_plate.validate(**parameters)
    if operation == three_hole_plate.INSPECT:
        if type(document_id) is not str or fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError("K20 inspection requires explicit document_id")
        if expected_update_stamp is not None and (type(expected_update_stamp) is not int or expected_update_stamp < 0):
            raise ValueError("K20 inspection requires a nonnegative integer update stamp")
    if operation == two_hole_plate.OPERATION:
        two_hole_plate.validate(**parameters)
    if operation in ("sketch.set-pitch", "sketch.dimension-pitch", "sketch.set-grid"):
        from .hole_pitch import axes, grid_steps, validate_initial_pitch
        if not isinstance(parameters["anchor_id"], str) or not fullmatch(r"se-[0-9a-f]{32}", parameters["anchor_id"]):
            raise ValueError("expected center reference")
        if operation == "sketch.set-pitch":
            axes(parameters)
        elif operation == "sketch.set-grid":
            grid_steps(parameters)
        else:
            validate_initial_pitch(parameters)
    if operation == segment_edit.OP:
        segment_edit.validate(parameters)
    if operation == "sketch.inspect" and parameters.get("segment_references") and any(
            parameters.get(k) for k in ("references", "material_profiles", "circle_relations")):
        raise ValueError("segment_references cannot be combined with contour-based options")
    if operation == "sketch.link-diameter":
        from .linked_diameter import validate_input
        validate_input(parameters)
    if operation == "sketch.contour":
        validate_public_contour(**parameters)
    if operation == "sketch.loops":
        from .sketch_loops import validate_sketch_loops
        validate_sketch_loops(parameters["loops"])
        prefix = {"face": "e-", "reference": "f-"}.get(parameters["plane"])
        if ((prefix is None and "support_id" in parameters)
                or (prefix is not None and not str(parameters.get("support_id", "")).startswith(prefix))):
            raise ValueError("face requires an entity ID, reference requires a plane feature ID")
    if operation == "sketch.polygon":
        validate_polygon(parameters["vertices_mm"])
    if operation == "document.create":
        if parameters.get("type", "part") == "drawing":
            if not parameters.get("template") or not parameters.get("projection"):
                raise ValueError("drawing creation requires explicit template and projection")
        elif "projection" in parameters:
            raise ValueError("projection is only supported for drawing creation")
    if operation in drawing_sheet_edits.OPERATIONS:
        drawing_sheet_edits.validate_request(operation, parameters)
        if operation in drawing_sheet_edits.WRITES and (
                type(lease_id) is not str or not fullmatch(r"l-[0-9a-hjkmnp-tv-z]{12}", lease_id)):
            raise ValueError("sheet edits require an exact writer lease")
    if operation.startswith("drawing.sheet."):
        if type(document_id) is not str or not fullmatch(r"d-[0-9a-hjkmnp-tv-z]{6}", document_id):
            raise ValueError("sheet operations require an explicit document ID")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("sheet operations require a nonnegative integer update stamp")
        if operation == "drawing.sheet.activate":
            if type(lease_id) is not str or not fullmatch(r"l-[0-9a-hjkmnp-tv-z]{12}", lease_id):
                raise ValueError("sheet activation requires a writer lease")
            if any(not name.strip() or len(name) > 256 or "\0" in name for name in parameters.values()):
                raise ValueError("invalid sheet name")
    if operation in ("drawing.detail", "drawing.detail-create", "drawing.detail-label-set",
                     "drawing.section", "drawing.section-create"):
        import ntpath
        import re

        if type(document_id) is not str or re.fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError("drawing detail requires an explicit d-... document ID")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("drawing detail requires a nonnegative expected update stamp")
        path = parameters["source_path"]
        if not ntpath.splitdrive(path)[0] or not ntpath.isabs(path):
            raise ValueError("drawing detail requires an absolute Windows source path")
        if re.fullmatch(r"[A-Z]", parameters["label"]) is None:
            raise ValueError("detail label must be one uppercase ASCII letter")
        if operation == "drawing.detail-label-set":
            if re.fullmatch(r"[A-Z]", parameters["replacement"]) is None:
                raise ValueError("replacement label must be one uppercase ASCII letter")
            if type(lease_id) is not str or re.fullmatch(r"l-[a-z0-9]{12}", lease_id) is None:
                raise ValueError("detail label edit requires an exact l-... lease token")
        if operation.endswith("-create"):
            if type(lease_id) is not str or re.fullmatch(r"l-[a-z0-9]{12}", lease_id) is None:
                raise ValueError("derived view creation requires an exact l-... lease token")
            px, py = parameters["position_mm"]
            if operation == "drawing.section-create":
                start, end = parameters["parent_sketch_line_y_mm"]
                valid_profile = -100 <= start < 0 < end <= 100
            else:
                x, y, radius = parameters["parent_sketch_circle_mm"]
                valid_profile = -300 <= x <= 300 and -300 <= y <= 300 and 0.1 <= radius <= 25
            if not (valid_profile and 0 < px <= 300 and 0 < py <= 300):
                raise ValueError("derived view profile or sheet placement exceeds supported bounds")
    if operation == face_trace.OP:
        if type(document_id) is not str or fullmatch(r"d-[0-9a-hjkmnp-tv-z]{6}", document_id) is None:
            raise ValueError("face trace requires an explicit document ID")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("face trace requires a nonnegative integer update stamp")
        face_trace.validate_request(parameters)
    if operation == edge_page.OP:
        edge_page.validate_request(parameters, document_id, expected_update_stamp)
    if operation == surface_page.OP:
        if type(document_id) is not str or fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError("surface page requires an explicit document ID")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("surface page requires an update stamp")
        if "samples_only" in parameters and "small_face_mm2" in parameters:
            raise ValueError("small_face_mm2 requires full face descriptors")
        if "tessellation" in parameters and (parameters["tessellation"] is not True or "points_mm" in parameters):
            raise ValueError("tessellation requires true and excludes points_mm")
        if "samples_only" in parameters and (parameters["samples_only"] is not True or "points_mm" not in parameters):
            raise ValueError("samples_only requires true and points_mm")
        if "cursor" in parameters and not fullmatch(surface_page.CURSOR["pattern"], parameters["cursor"]):
            raise ValueError("malformed surface cursor")
    if operation == scan_preflight.OP:
        import re
        if type(document_id) is not str or re.fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError("scan preflight requires an explicit document ID")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("scan preflight requires an update stamp")
    if operation in ("assembly.targets.list", "assembly.targets.validate"):
        import re
        if type(document_id) is not str or re.fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError("assembly targets require an explicit d-... document_id")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("assembly targets require a nonnegative integer expected_update_stamp")
        if lease_id is not None and (type(lease_id) is not str or re.fullmatch(r"l-[a-z0-9]{12}", lease_id) is None):
            raise ValueError("assembly targets require an exact l-... lease token")
        array = parameters.get("components", parameters.get("target_ids", []))
        if len(set(array)) != len(array):
            raise ValueError("assembly target names/handles must be unique")
    if operation in instance.OPERATIONS:
        if type(document_id) is not str or fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError("drawing table instances require an explicit d-... document_id")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError("drawing table instances require a nonnegative integer expected_update_stamp")
        if lease_id is not None and (type(lease_id) is not str or fullmatch(r"l-[a-z0-9]{12}", lease_id) is None):
            raise ValueError("drawing table instances require an exact l-... lease token")
    if operation in ("drawing.bom.list", "drawing.bom.insert", "drawing.bom.edit"):
        if type(document_id) is not str or search(r"^d-[a-z0-9]{6}\Z", document_id) is None:
            raise ValueError("drawing BOM requires an explicit d-... document_id")
        if type(expected_update_stamp) is not int:
            raise ValueError("drawing BOM requires an integer expected_update_stamp")
    if operation == EDIT:
        distance_edit.validate_parameters(parameters)
    if operation == concentric_reference.LIST and "concentric_reference" in parameters:
        concentric_reference.decode(parameters["concentric_reference"])
    if operation == CREATE:
        kind = parameters["kind"]
        if "alignment" in parameters and kind != "concentric":
            raise ValueError("alignment is supported only for concentric mates")
        if (parameters.get("alignment") == "anti-aligned"
                and parameters["fixed_face_index"] != parameters["floating_face_index"]):
            raise ValueError("reversed concentric requires the same source cylinder index")
        for field, owner in (("distance_mm", "distance"), ("angle_deg", "angle"), ("reference_face_index", "angle")):
            if (kind == owner) != (field in parameters):
                raise ValueError(f"{field} is required exactly for {owner} mates")
        if kind == "angle" and parameters["reference_face_index"] == parameters["fixed_face_index"]:
            raise ValueError("reference_face_index must identify a distinct fixed-instance plane")
    if operation in (*ASSEMBLY_MATE_OPERATIONS, *assembly_pose.OPERATIONS):
        import re
        scope = "assembly pose" if operation in assembly_pose.OPERATIONS else "assembly mates"
        if type(document_id) is not str or re.fullmatch(r"d-[a-z0-9]{6}", document_id) is None:
            raise ValueError(scope + " require an explicit d-... document_id")
        if type(expected_update_stamp) is not int or expected_update_stamp < 0:
            raise ValueError(scope + " require a nonnegative integer expected_update_stamp")
        if lease_id is not None and (type(lease_id) is not str or re.fullmatch(r"l-[a-z0-9]{12}", lease_id) is None):
            raise ValueError(scope + " require an exact l-... lease token")
    if operation == assembly_reference_contracts.COMPARE:
        assembly_reference_contracts.decode_snapshot(parameters["reference"])
    if operation in (COMPARE, SNAPSHOT) and parameters.get("large_topology"):
        if (type(document_id) is not str or not fullmatch(r"d-[a-z0-9]{6}", document_id)
                or type(expected_update_stamp) is not int or expected_update_stamp < 0):
            raise ValueError("large topology requires explicit document and current stamp")
    if operation == COMPARE:
        if parameters.get("allow_added_members") and not parameters.get("large_topology"):
            raise ValueError("allow_added_members requires large_topology")
        decode_snapshot(parameters["reference"], large=parameters.get("large_topology", False))
    if operation == "dimension.discover-rectangle" and (
        "target_width_mm" in parameters or "target_height_mm" in parameters
    ):
        if (type(document_id) is not str or not fullmatch(r"d-[a-z0-9]{6}", document_id)
                or type(expected_update_stamp) is not int or expected_update_stamp < 0
                or parameters.get("width_only") or not {"target_width_mm", "target_height_mm"} <= parameters.keys()):
            raise ValueError("rectangle preflight requires both targets, explicit document and update stamp")
    if operation == "dimension.set" and "from_distance_mm" in parameters:
        point_distance.validate_request(parameters, document_id, expected_update_stamp, lease_id)
    if operation == "dimension.set" and ("width_anchor" in parameters or "height_anchor" in parameters):
        if "width_anchor" in parameters and "height_anchor" in parameters:
            raise ValueError("specify only one rectangle anchor")
        if (type(document_id) is not str or not fullmatch(r"d-[a-z0-9]{6}", document_id)
                or type(expected_update_stamp) is not int or expected_update_stamp < 0
                or type(lease_id) is not str or not fullmatch(r"l-[a-z0-9]{12}", lease_id)):
            raise ValueError("rectangle anchor requires explicit document, update stamp and lease")
    if operation in (motion_contract.OP, motion_contract.SOLIDS):
        if operation == motion_contract.SOLIDS:
            motion_contract.validate_solid_mode(parameters)
        motion_contract.validate_request(parameters, document_id, expected_update_stamp)
    if operation == volume_diff.OP:
        volume_diff.validate_rotation(parameters)
    if operation == volume_diff.OP and (document_id == parameters["other_document_id"]
            or type(document_id) is not str or not fullmatch(r"d-[a-z0-9]{6}", document_id)
            or type(expected_update_stamp) is not int or expected_update_stamp < 0):
        raise ValueError("volume comparison requires two distinct documents and current stamps")
    if operation == sample_comparison.OP:
        sample_comparison.validate_request(parameters, document_id, expected_update_stamp)
    if operation == "entity.closest-points" and "face_ids" in parameters:
        ids = parameters["face_ids"]
        if (len(set(ids)) != len(ids) or type(document_id) is not str
                or not fullmatch(r"d-[a-z0-9]{6}", document_id)
                or type(expected_update_stamp) is not int or expected_update_stamp < 0):
            raise ValueError("face filtering requires distinct IDs, an explicit document and update stamp")
    if operation in ("entity.reference-create", "entity.reference-resolve"):
        kind = (decode_reference(parameters["reference"])["kind"] if operation == "entity.reference-resolve"
                else parameters.get("kind", "face"))
        if parameters.get("include_face_map") and (
                kind != "face" or type(document_id) is not str or not fullmatch(r"d-[a-z0-9]{6}", document_id)
                or type(expected_update_stamp) is not int or expected_update_stamp < 0):
            raise ValueError("face mapping requires a face, explicit document and current stamp")
        if parameters.get("include_edge_map") and (
                kind != "edge" or type(document_id) is not str or not fullmatch(r"d-[a-z0-9]{6}", document_id)
                or type(expected_update_stamp) is not int or expected_update_stamp < 0):
            raise ValueError("edge mapping requires an edge, explicit document and current stamp")
    if operation == "entity.list":
        kind = parameters.get("kind", "face")
        wrong_limit = "max_faces" if kind == "edge" else "max_edges"
        if wrong_limit in parameters:
            raise ValueError(f"{wrong_limit} is not supported for entity kind {kind}")

    context_values = {
        "document_id": document_id,
        "expected_update_stamp": expected_update_stamp,
        "lease_id": lease_id,
    }
    for name in CONTEXT_FIELDS:
        mode = schema["x-swcli-context"][name]
        value = context_values[name]
        if mode == "required" and value is None:
            raise ValueError(f"{operation} requires {name}")
        if mode == "forbidden" and value is not None:
            raise ValueError(f"{name} is not supported for {operation}")
    return parameters
