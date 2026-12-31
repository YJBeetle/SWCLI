"""Contracts for operation results, distinct from transport error envelopes."""

from . import move_face
from . import cylinder_chamfer, flange_chamfer, hub_chamfer
from . import line_constraints, line_length, perpendicular_lines
from . import guided_loft
from . import circle_position, simple_hole, fillet_edges, fillet_radius_contract, cut_end
from . import sweep_cut, parametric_edits
from .feature_errors import FEATURE_ERROR_NAMES
from copy import deepcopy
from functools import lru_cache
import json
import math
from math import isclose, dist, radians
from .weldment_contract import PATH_LENGTH_MM, PROFILE_CONFIGURATION, PROFILE_FILE, PROFILE_SHA256, WELDMENT_OPERATION
from . import segment_edit
from . import feature_lifecycle as lifecycle
from . import radial_pattern, circle_count, full_circle, circular_pattern, linear_pattern, linear_pattern_edit, shell_edit
from . import sketch_constraints, point_distance
from .circular_pattern import CIRCULAR_PATTERN_DESCRIPTION, CIRCULAR_PATTERN_PAIRS
from .polygon_geometry import TOLERANCE_MM, validate_polygon
from .contour_geometry import match_contour_segments, match_holes, validate_public_contour
from . import contour_schemas, two_hole_plate, three_hole_plate
from .revolve_geometry import (
    STANDARD_PLANE_REVOLVE_ANGLE, STANDARD_REVOLVE_FRAMES, PARTIAL_REVOLVE_ANGLES,
    PARTIAL_REVOLVE_BOUNDS_MM, REVOLVE_FRAME_TOLERANCE, OFFSET_RECTANGLE_BOUNDS_MM, OFFSET_RECTANGLE_AXIS_MM,
)
from typing import Any, Dict

from .artifact_content import MAX_ARTIFACT_BYTES, MAX_BASE64_CHARS
from .protocol import load_schema
from . import assembly_diagnostics, document_load
from .document_open_modes import ASSEMBLY_OPEN_OPTIONS, OPEN_MODES
from .document_tolerances import TOLERANCE_FIELDS
from .document_font_scopes import (
    DRAWING_FONT_CAS, DRAWING_FONT_WRITE_VALUES, FONT_SCOPES, GENERAL_TABLE_HEIGHT_MM_TRANSITION,
    GENERAL_TABLE_SCOPE, GENERAL_TABLE_TYPEFACES, FONT_WRITE_SCOPES, LINEAR_SCOPE, LINEAR_HEIGHT_MM_TRANSITION,
    drawing_typeface_snapshot_supported, linear_height_mm_snapshot_supported,
    LINEAR_DECORATION_FIELDS, linear_decoration_snapshot_supported,
    LINEAR_BOLD_TRANSITION, LINEAR_ITALIC_TRANSITION, linear_bold_snapshot_supported,
    linear_italic_snapshot_supported, linear_points_source_supported, linear_points_target_supported,
    font_schema, font_scopes_schema, general_table_height_mm_snapshot_supported,
    GENERAL_TABLE_DECORATION_FIELDS, general_table_decoration_snapshot_supported,
    GENERAL_TABLE_BOLD_TRANSITION, GENERAL_TABLE_ITALIC_TRANSITION,
    general_table_bold_snapshot_supported, general_table_italic_snapshot_supported,
    general_table_points_source_supported, general_table_points_target_supported, validate_font_scopes,
)
from .font_snapshot import FONT_WRITABLE_FIELDS, font_unrequested_fields_match, validate_font_snapshot
from .document_line_font import LINE_FONT_FIELDS, LINE_FONT_SNAPSHOT
from .document_diameter_precision import BINDINGS as DIAMETER_BINDINGS, READ_PROFILE, SET_PRECISION, permits_transition
from .document_dimension_format import DIMENSION_FORMAT_FIELDS, format_schema
from .document_image_quality import IMAGE_QUALITY_FIELDS, exact_snapshot, linked_changes, quality_schema, validate_quality
from .document_annotations import ANNOTATION_FIELDS
from .document_detailing import DETAILING_FIELDS, detailing_options_schema
from .document_detailing_lines import DETAILING_LINE_FIELDS, DETAILING_LINE_SNAPSHOT_FIELDS, detailing_line_options_schema
from .document_detailing_assembly import ASSEMBLY_CENTER_MARK_FIELDS, assembly_center_mark_guards
from .document_detailing_part_slot import PART_SLOT_FIELD, PART_SLOT_GUARDS, part_slot_options_schema
from .document_preferences_schemas import (
    document_preference_result_fields, validate_document_preference_result_values,
)
from .document_tables import (
    HOLE_TABLE_FIELDS, HOLE_TABLE_OPTIONS_SCHEMA, HOLE_TABLE_SNAPSHOT_FIELDS,
    TABLE_FIELDS, TABLE_OPTIONS_SCHEMA, TABLE_READ_OPERATIONS, TABLE_WRITE_OPERATIONS, validate_table_options,
)
from .document_unit_profile import FIELDS as UNIT_PROFILE_FIELDS, validate_snapshot as validate_unit_profile, typed_key as unit_profile_key, verify_scalar_after, verify_calibrated_system_after
from .document_unit_profile_schemas import UNIT_PROFILE_SCHEMA
from .hosts.windows_document_summary import SUMMARY_FIELDS, EDITABLE_SUMMARY_FIELDS
from . import loft_sections
from .entity_contracts import (
    entity_result_fields, entity_success_conditions, without_entity_ids, validate_entity_semantics,
)


def _object(properties, required=(), *, extensible=False):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": extensible,
    }


STRING = {"type": "string"}
BOOL = {"type": "boolean"}
INTEGER = {"type": "integer"}
NUMBER = {"type": "number"}
NULLABLE_STRING = {"type": ["string", "null"]}
STRING_LIST = {"type": "array", "items": STRING}
CUSTOM_PROPERTY = _object(
    {"name": STRING, "type": STRING, "type_code": INTEGER, "raw_value": STRING,
     "evaluated_value": STRING, "resolution": {"enum": ["cached", "resolved"]},
     "was_resolved": BOOL, "linked": BOOL},
    ("name", "type", "type_code", "raw_value", "evaluated_value", "resolution", "was_resolved", "linked"),
)
PROPERTY_SCOPE = {"scope": {"enum": ["document", "configuration"]}, "configuration": STRING}
METADATA_MUTATION = _object({"attempted": BOOL, "may_have_changed": BOOL},
                            ("attempted", "may_have_changed"))
NULLABLE_CUSTOM_PROPERTY = {"anyOf": [CUSTOM_PROPERTY, {"type": "null"}]}
PROPERTY_EDIT_RESULT = (
    {**PROPERTY_SCOPE, "name": STRING, "before": NULLABLE_CUSTOM_PROPERTY,
     "property": NULLABLE_CUSTOM_PROPERTY, "changed": BOOL, "mutation": METADATA_MUTATION},
    ("session_id", "document", "scope", "name", "before", "property", "changed", "mutation"),
)

def _annotation_option_schema(spec):
    if spec["kind"] == "Integer":
        variants = [_object({"value": {"const": name}, "native_value": {"const": code}},
                            ("value", "native_value")) for name, code in spec["values"].items()]
        variants.append(_object({"value": {"const": "other"},
                                 "native_value": {"type": "integer", "not": {"enum": list(spec["values"].values())}}},
                                ("value", "native_value")))
        return {"oneOf": variants}
    value_type = BOOL if spec["kind"] == "Toggle" else {"type": "number", "exclusiveMinimum": 0}
    return _object({"value": value_type, "native_value": value_type}, ("value", "native_value"))


DOCUMENT_ANNOTATION_OPTIONS = _object(
    {field: _annotation_option_schema(spec) for field, spec in ANNOTATION_FIELDS.items()},
    tuple(ANNOTATION_FIELDS),
)


DOCUMENT_TOLERANCE_OPTIONS = _object(
    {field: _annotation_option_schema({"kind": "Integer", **spec}) for field, spec in TOLERANCE_FIELDS.items()},
    tuple(TOLERANCE_FIELDS),
)


DOCUMENT_LENGTH_UNITS = _object(
    {
        "length_unit": {"enum": ["mm", "inch", "other"]},
        "decimal_places": INTEGER,
        "native_units": _object(
            {"length_unit": INTEGER, "fraction_base": INTEGER, "fraction_value": INTEGER,
             "significant_digits": INTEGER, "round_to_fraction": INTEGER},
            ("length_unit", "fraction_base", "fraction_value", "significant_digits", "round_to_fraction"),
        ),
    },
    ("length_unit", "decimal_places", "native_units"),
)

DIAMETER_PRECISION_PROFILE = _object(
    {
        "values": _object({name: ({"type": "integer", "minimum": 0, "maximum": 8} if name == "diameter" else INTEGER)
                           for name in DIAMETER_BINDINGS}, tuple(DIAMETER_BINDINGS)),
        "units": {**DOCUMENT_LENGTH_UNITS, "properties": {
            **DOCUMENT_LENGTH_UNITS["properties"],
            "length_unit": {"type": "string", **DOCUMENT_LENGTH_UNITS["properties"]["length_unit"]},
        }},
        "annotations": _object({
            field: ({"type": "number", "exclusiveMinimum": 0} if spec["kind"] == "Double"
                    else BOOL if spec["kind"] == "Toggle" else INTEGER)
            for field, spec in ANNOTATION_FIELDS.items()
        }, tuple(ANNOTATION_FIELDS)),
        "general_format": format_schema(),
    },
    ("values", "units", "annotations", "general_format"),
)

DOCUMENT = _object(
    {
        "title": STRING,
        "path": STRING,
        "type": INTEGER,
        "modified": BOOL,
        "update_stamp": {"type": ["integer", "null"]},
        "document_id": {"type": "string", "pattern": "^d-[a-z0-9]{6}$"},
        "current": BOOL,
        "active": BOOL,
    },
    ("title", "path", "type", "modified", "update_stamp"),
)
LEASE = _object(
    {
        "lease_id": {"type": "string", "pattern": "^l-[a-z0-9]{12}$"},
        "document_id": DOCUMENT["properties"]["document_id"],
        "session_id": STRING,
        "expires_in_seconds": {"type": "number", "minimum": 0},
    },
    ("document_id", "session_id", "expires_in_seconds"),
)
DIAGNOSTICS = _object(
    {
        "healthy": BOOL,
        "issues": {
            "type": "array",
            "items": _object(
                {
                    "index": INTEGER,
                    "name": STRING,
                    "type": STRING,
                    "code": INTEGER,
                    "code_name": {"type": "string", "enum": list(FEATURE_ERROR_NAMES.values())},
                    "severity": {"enum": ["error", "warning"]},
                },
                ("index", "name", "type", "code", "severity"),
            ),
        },
        "issue_count": INTEGER,
        "scanned_feature_count": INTEGER,
        "truncated": BOOL,
        "limit": INTEGER,
    },
    ("healthy", "issues", "issue_count", "scanned_feature_count", "truncated", "limit"),
)
# Historical replies omit the optional name. If present it must agree with the raw code.
DIAGNOSTICS["properties"]["issues"]["items"]["allOf"] = [
    {"if": {"required": ["code_name"], "properties": {"code_name": {"const": name}}},
     "then": {"properties": {"code": {"const": code}}}}
    for code, name in FEATURE_ERROR_NAMES.items()
]
def _vector(item, length):
    return {"type": "array", "items": item, "minItems": length, "maxItems": length}


_EQUATION_ROW = _object(
    {"index": INTEGER, "expression": STRING, "value": NUMBER, "global_variable": BOOL,
     "configuration_option": INTEGER},
    ("index", "expression", "value", "global_variable", "configuration_option"),
)
_EQUATION_ROWS = {"type": "array", "items": _EQUATION_ROW, "maxItems": 10000}
_CURVE_FIELDS = {
    "segment_id": _vector(INTEGER, 2), "xyz": _vector(STRING, 3),
    "parameter_range": _vector(NUMBER, 2), "angle_range": BOOL,
    "rotation_and_offsets": _vector(NUMBER, 3), "locked": _vector(BOOL, 2),
    "endpoints_m": _vector(_vector(NUMBER, 3), 2), "length_m": NUMBER,
}
_PARAMETRIC_FEATURE = _object(
    {"index": INTEGER, "name": STRING, "kind": STRING, "rolled_back": BOOL, "suppressed": BOOL,
     "equation_curves": {"type": "array", "items": _object(
         {**_CURVE_FIELDS, "domain_quartiles_m": _vector(_vector(NUMBER, 3), 3)}, tuple(_CURVE_FIELDS))}},
    ("index", "name", "kind", "rolled_back", "suppressed"),
)
_PARAMETRIC = _object(
    {"configuration": STRING, "update_stamp": INTEGER,
     "equations": {"type": "array", "items": _EQUATION_ROW},
     "features": {"type": "array", "items": _PARAMETRIC_FEATURE},
     "first_rolled_back_index": {"type": ["integer", "null"]},
     "scope": {"enum": ["truncated", "rolled_back", "tree_end"]}},
    ("configuration", "update_stamp", "equations", "features", "first_rolled_back_index", "scope"),
)
PIXEL_SIZE = _object(
    {"width": INTEGER, "height": INTEGER, "unit": {"const": "pixel"}},
    ("width", "height", "unit"),
)
ARTIFACT_CONTENT = _object(
    {"status": {"enum": ["ready", "attached", "too_large", "unavailable", "unsupported"]},
     "limit_bytes": {"const": MAX_ARTIFACT_BYTES},
     "data_base64": {"type": "string", "maxLength": MAX_BASE64_CHARS},
     "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
     "media_type": STRING, "preview_media_type": STRING, "uri": STRING,
     "preview_size_bytes": {"type": "integer", "minimum": 1, "maximum": MAX_ARTIFACT_BYTES},
     "preview_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
     "error": _object({"code": STRING, "message": STRING}, ("code", "message"))},
    ("status", "limit_bytes"),
)
ARTIFACT_CONTENT["allOf"] = [
    {"if": {"properties": {"status": {"const": "ready"}}},
     "then": {"required": ["data_base64", "sha256"]}},
    {"if": {"properties": {"status": {"const": "attached"}}},
     "then": {"required": ["sha256"]}},
]
ARTIFACT = _object(
    {
        "kind": STRING,
        "path": STRING,
        "size_bytes": {"type": "integer", "minimum": 1},
        "format": {"enum": ["STEP", "STP", "GLB", "STL", "3MF", "AMF", "PDF", "DWG"]},
        "media_type": STRING,
        "content": ARTIFACT_CONTENT,
    },
    ("kind", "path", "size_bytes"),
)

VECTOR = _object({"x": NUMBER, "y": NUMBER, "z": NUMBER}, ("x", "y", "z"))
BOUNDING_BOX = _object(
    {
        "coordinate_system": {"const": "model"},
        "unit": {"const": "meter"},
        "minimum": VECTOR,
        "maximum": VECTOR,
        "size_mm": VECTOR,
        "accuracy": {"const": "approximate"},
    },
    ("coordinate_system", "unit", "minimum", "maximum", "size_mm", "accuracy"),
)
CODE_NAME = _object({"code": INTEGER, "name": STRING}, ("code", "name"))
BODIES = _object(
    {
        "applicable": BOOL,
        "count": INTEGER,
        "items": {
            "type": "array",
            "items": _object(
                {
                    "name": STRING,
                    "type": CODE_NAME,
                    "visible": BOOL,
                    "face_count": INTEGER,
                    "edge_count": INTEGER,
                    "approximate_bounding_box": {
                        "anyOf": [BOUNDING_BOX, {"type": "null"}]
                    },
                },
                (
                    "name",
                    "type",
                    "visible",
                    "face_count",
                    "edge_count",
                    "approximate_bounding_box",
                ),
            ),
        },
    },
    ("applicable", "count", "items"),
)
STRUCTURE = _object(
    {
        "configurations": _object(
            {"active": NULLABLE_STRING, "names": STRING_LIST, "count": INTEGER},
            ("active", "names", "count"),
        ),
        "units": {
            "oneOf": [
                _object({"raw": {"type": "array", "items": NUMBER}}, ("raw",)),
                _object(
                    {
                        "length": CODE_NAME,
                        "fraction_base": INTEGER,
                        "fraction_value": INTEGER,
                        "significant_digits": INTEGER,
                        "round_to_fraction": BOOL,
                    },
                    (
                        "length",
                        "fraction_base",
                        "fraction_value",
                        "significant_digits",
                        "round_to_fraction",
                    ),
                ),
            ]
        },
        "features": _object(
            {
                "order": {"const": "model-definition"},
                "count": INTEGER,
                "truncated": BOOL,
                "limit": INTEGER,
                "items": {
                    "type": "array",
                    "items": _object(
                        {
                            "index": INTEGER,
                            "name": STRING,
                            "type": STRING,
                            "visibility": INTEGER,
                        },
                        ("index", "name", "type", "visibility"),
                    ),
                },
            },
            ("order", "count", "truncated", "limit", "items"),
        ),
        "bodies": BODIES,
    },
    ("configurations", "units", "features", "bodies"),
)
WARNINGS = {
    "type": "array",
    "items": _object(
        {
            "code": STRING,
            "message": STRING,
        },
        ("code", "message"),
        extensible=True,
    ),
}
ERROR = _object(
    {"type": STRING, "message": STRING}, ("type", "message"), extensible=True
)
PART_TEMPLATE = _object(
    {
        "ok": BOOL,
        "path": NULLABLE_STRING,
        "source": STRING,
        "configured_path": NULLABLE_STRING,
        "searched_roots": STRING_LIST,
    },
    ("ok", "path", "source"),
)


DRAWING_SHEET = _object({
    "unit": {"const": "meter"},
    "name": STRING, "properties": {"type": "array", "minItems": 8, "maxItems": 8,
                                   "items": {"type": ["number", "boolean"]}},
    "format_path": STRING, "format_available": BOOL,
    "projection": {"enum": ["first-angle", "third-angle"]},
}, ("name", "properties", "format_path", "format_available", "projection"))

def _drawing_vector(length):
    return {"type": "array", "minItems": length, "maxItems": length, "items": NUMBER}

DRAWING_VIEW = _object({
    "unit": {"const": "meter"},
    "coordinate_system": {"const": "sheet"},
    "name": STRING, "path": STRING, "configuration": STRING,
    "position": _drawing_vector(2), "outline": _drawing_vector(4),
    "scale": _drawing_vector(2), "transform": _drawing_vector(16),
    "role": {"enum": ["front", "top", "left", "right"]},
}, ("name", "path", "configuration", "position", "outline", "scale", "transform"))

DRAWING_DETAIL_FIELDS = {
    "parent_native_type": INTEGER,
    "sheet": DRAWING_SHEET,
    "views": {"type": "array", "maxItems": 32, "items": DRAWING_VIEW},
    "detail": _object({
        "view": DRAWING_VIEW, "label": STRING, "parent_view": STRING,
        "parent_sketch_circle_m": _drawing_vector(3),
    }, ("view", "label", "parent_view", "parent_sketch_circle_m")),
    "mutation": _object({"attempted": BOOL, "may_have_changed": BOOL},
                        ("attempted", "may_have_changed")),
    "verified": BOOL,
    "cleanup_errors": {"type": "array", "items": _object({"stage": STRING, "error": STRING},
                                                      ("stage", "error"))},
}
DRAWING_SECTION_FIELDS = {key: value for key, value in DRAWING_DETAIL_FIELDS.items() if key != "detail"}
DRAWING_SECTION_FIELDS["section"] = _object({
    "view": DRAWING_VIEW, "label": {"const": "A"}, "parent_view": STRING,
    "native_line_vertices": _drawing_vector(6),
}, ("view", "label", "parent_view", "native_line_vertices"))
DRAWING_SECTION_REQUIRED = ("document", *DRAWING_SECTION_FIELDS)
DRAWING_SECTION_FIELDS["native_section_line_observation"] = _object({
    "section_line_data": {"type": "array", "minItems": 1, "maxItems": 64, "items": NUMBER},
    "parent_view_line_data": {"type": "array", "minItems": 1, "maxItems": 64, "items": NUMBER},
})

DRAWING_DETAIL_REQUIRED = ("document", *DRAWING_DETAIL_FIELDS)

_SHEET_NAME = {"type": "string", "minLength": 1, "maxLength": 256}
_SHEET_FIELDS = {
    "sheet_names": {"type": "array", "items": _SHEET_NAME, "uniqueItems": True,
                    "minItems": 1, "maxItems": 256},
    "current_sheet": _SHEET_NAME, "read_only": {"const": True},
    "update_stamp": {"type": "integer", "minimum": 0},
}
_SHEET_REQUIRED = ("document", "session_id", *_SHEET_FIELDS)

_BOM_TABLE = _object({
    "name": STRING, "model": STRING, "configuration": STRING,
    "matching_views": {"type": "array", "items": STRING, "maxItems": 32},
    "columns": {"type": "array", "minItems": 1, "maxItems": 12, "items": _object(
        {"index": INTEGER, "title": STRING, "native_type": INTEGER, "custom_property": STRING},
        ("index", "title", "native_type", "custom_property"))},
    "rows": {"type": "array", "minItems": 1, "maxItems": 64, "items": _object({
        "index": INTEGER, "header": BOOL,
        "cells": {"type": "array", "maxItems": 12, "items": {"type": "string", "maxLength": 512}},
        "components": {"type": "array", "maxItems": 256, "items": _object(
            {"name": STRING, "path": STRING, "configuration": STRING},
            ("name", "path", "configuration"))},
    }, ("index", "header", "cells", "components"))},
}, ("name", "model", "configuration", "matching_views", "columns", "rows"))
_BOM_OBSERVATION = {"sheet_name": STRING, "tables": {"type": "array", "items": _BOM_TABLE, "maxItems": 1}}

_DRAWING_INSTANCE_MUTATION = _object(
    {"attempted": BOOL, "may_have_changed": BOOL}, ("attempted", "may_have_changed"))
_DRAWING_INSTANCE_ROWS = {"type": "array", "items": STRING_LIST, "maxItems": 16}
_REVISION_INSTANCE_TABLE = _object({
    "columns": {"type": "array", "items": INTEGER, "maxItems": 12},
    "rows": _DRAWING_INSTANCE_ROWS,
    "revisions": {"type": "array", "items": _object(
        {"id": INTEGER, "row": INTEGER, "revision": STRING}, ("id", "row", "revision"))},
}, ("columns", "rows", "revisions"))
_HOLE_INSTANCE_TABLE = _object({
    "feature": STRING, "rows": _DRAWING_INSTANCE_ROWS, "raw_rows": _DRAWING_INSTANCE_ROWS,
    "location_use_document_precision": BOOL, "location_precision": INTEGER,
    "holes": {"type": "array", "minItems": 2, "maxItems": 2, "items": _object(
        {"tag": STRING, "x_mm": NUMBER, "y_mm": NUMBER, "diameter_mm": NUMBER},
        ("tag", "x_mm", "y_mm", "diameter_mm"))},
}, ("feature", "rows", "raw_rows", "location_use_document_precision", "location_precision", "holes"))
_HOLE_INSTANCE = {"sheet": STRING, "view_name": STRING, "table": _HOLE_INSTANCE_TABLE}
_REVISION_INSTANCE = {"sheet": STRING, "table": _REVISION_INSTANCE_TABLE}

_LOFT_INTERSECTION = _object({
    "profile": parametric_edits.TEXT, "parameter": NUMBER,
    "point_mm": _vector(NUMBER, 3), "center_mm": _vector(NUMBER, 3),
    "radius_mm": {"type": "number", "exclusiveMinimum": 0},
}, ("profile", "parameter", "point_mm", "center_mm", "radius_mm"))


_RESULT_FIELDS = {
    "drawing.hole-table.inspect": (_HOLE_INSTANCE, ("document", *_HOLE_INSTANCE)),
    "drawing.hole-table.insert": ({
        **_HOLE_INSTANCE, "mutation": _DRAWING_INSTANCE_MUTATION,
        "cleanup_errors": {"type": "array", "items": ERROR},
    }, ("document", *_HOLE_INSTANCE, "mutation")),
    "drawing.revision-table.inspect": (_REVISION_INSTANCE, ("document", *_REVISION_INSTANCE)),
    "drawing.revision-table.insert": ({
        **_REVISION_INSTANCE, "mutation": _DRAWING_INSTANCE_MUTATION, "row_attempted": BOOL,
    }, ("document", *_REVISION_INSTANCE, "mutation", "row_attempted")),
    "drawing.revision-table.edit": ({
        **_REVISION_INSTANCE, "mutation": _DRAWING_INSTANCE_MUTATION,
        "changed": BOOL, "save_flag_attempted": BOOL,
    }, ("document", *_REVISION_INSTANCE, "mutation", "changed")),
    "drawing.revision-table.print-pdf": ({
        "sheet": STRING, "output": STRING, "printer": {"const": "Microsoft Print to PDF"},
        "print_attempted": BOOL, "size_bytes": {"type": "integer", "minimum": 1},
        "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "queue_evidence": {"enum": ["matched_exact_job", "no_job_seen"]}, "queue_error": ERROR,
        "source_unchanged": BOOL,
    }, ("document", "sheet", "output", "printer", "print_attempted", "size_bytes", "sha256",
        "queue_evidence", "source_unchanged")),

    "drawing.sheet.list": (_SHEET_FIELDS, _SHEET_REQUIRED),
    "drawing.sheet.current": (_SHEET_FIELDS, _SHEET_REQUIRED),
    "drawing.sheet.activate": ({
        **_SHEET_FIELDS, "previous_sheet": _SHEET_NAME, "requested_sheet": _SHEET_NAME,
        "changed": BOOL, "mutation": METADATA_MUTATION,
    }, (*_SHEET_REQUIRED, "previous_sheet", "requested_sheet", "changed", "mutation")),
    "drawing.bom.list": ({**_BOM_OBSERVATION, "read_only": BOOL}, ("document", "sheet_name", "tables", "read_only")),
    "drawing.bom.edit": ({
        **_BOM_OBSERVATION,
        "table_name": STRING, "row": INTEGER, "column": INTEGER, "changed": BOOL,
        "mutation": _object({"attempted": BOOL, "may_have_changed": BOOL},
                            ("attempted", "may_have_changed")),
        "cleanup_errors": {"type": "array", "items": _object({"stage": STRING, "error": ERROR},
                                                            ("stage", "error"))},
    }, ("document", "sheet_name", "table_name", "row", "column", "changed", "tables",
        "mutation", "cleanup_errors")),
    "drawing.bom.insert": ({
        **_BOM_OBSERVATION,
        "view_name": STRING,
        "template_path": STRING,
        "source_unchanged": BOOL,
        "mutation": _object({"attempted": BOOL, "may_have_changed": BOOL, "annotation_returned": BOOL},
                            ("attempted", "may_have_changed", "annotation_returned")),
        "cleanup_errors": {"type": "array", "items": _object({"stage": STRING, "error": ERROR},
                                                            ("stage", "error"))},
    }, ("document", "sheet_name", "tables", "view_name", "template_path", "source_unchanged",
        "mutation", "cleanup_errors")),
    "drawing.section": (DRAWING_SECTION_FIELDS, DRAWING_SECTION_REQUIRED),
    "drawing.section-create": (DRAWING_SECTION_FIELDS, DRAWING_SECTION_REQUIRED),
    "drawing.detail": (DRAWING_DETAIL_FIELDS, DRAWING_DETAIL_REQUIRED),
    "drawing.detail-label-set": (
        {**DRAWING_DETAIL_FIELDS, "previous_label": {"type": "string", "pattern": "^[A-Z]$"}},
        (*DRAWING_DETAIL_REQUIRED, "previous_label"),
    ),
    "drawing.detail-create": (DRAWING_DETAIL_FIELDS, DRAWING_DETAIL_REQUIRED),
    "drawing.standard-views": ({
        "coordinate_system": {"const": "sheet"},
        "source_document_id": DOCUMENT["properties"]["document_id"],
        "source": _object({"path": STRING, "configuration": STRING, "type": INTEGER,
                           "modified": BOOL, "update_stamp": {"type": ["integer", "null"]},
                           "needs_rebuild": INTEGER}),
        "sheet": DRAWING_SHEET,
        "views": {"type": "array", "maxItems": 32, "items": DRAWING_VIEW},
        "mutation": _object({"attempted": BOOL, "may_have_changed": BOOL},
                            ("attempted", "may_have_changed")),
        "rebuilt": BOOL,
        "verification": _object({"passed": BOOL, "source_unchanged": BOOL, "layout_verified": BOOL}),
        "diagnostics": DIAGNOSTICS,
        "cleanup_errors": {"type": "array", "items": _object({"stage": STRING, "error": STRING}, ("stage", "error"))},
    }, ("document", "source_document_id", "source", "sheet", "views", "mutation", "rebuilt",
        "verification", "diagnostics", "cleanup_errors")),
    "assembly.add-component": (
        {
            "inserted": {"const": True},
            "mutation": METADATA_MUTATION,
            "component": _object(
                {"name": STRING, "path": STRING, "configuration": STRING},
                ("name", "path", "configuration"),
            ),
            "component_count_before": INTEGER,
            "component_count_after": INTEGER,
            "placement": _object(
                {
                    "unit": {"const": "millimeter"},
                    "method": {"const": "native-approximate-component-center"},
                    "requested_center": VECTOR,
                },
                ("unit", "method", "requested_center"),
            ),
        },
        ("document", "inserted", "component", "component_count_before", "component_count_after", "placement"),
    ),
    "feature.extrude": (
        {
            "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
            "depth_mm": NUMBER,
            "reverse": BOOL,
            "merge": BOOL,
            "feature": _object(
                {
                    "name": STRING,
                    "type": STRING,
                    "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"},
                },
                ("name", "type"),
            ),
            "rebuilt": BOOL,
            "diagnostics": DIAGNOSTICS,
            "bodies": BODIES,
            "geometry_verification": _object(
                {
                    "passed": BOOL,
                    "method": {"const": "native-extrusion-definition"},
                    "actual_depth_mm": NUMBER,
                    "actual_reverse": BOOL,
                    "actual_merge": BOOL,
                    "end_condition": INTEGER,
                    "both_directions": BOOL,
                    "solid_body_count": INTEGER,
                    "absolute_tolerance_mm": NUMBER,
                },
                (
                    "passed",
                    "method",
                    "actual_depth_mm",
                    "actual_reverse",
                    "actual_merge",
                    "end_condition",
                    "both_directions",
                    "solid_body_count",
                    "absolute_tolerance_mm",
                ),
            ),
        },
        (
            "sketch_id",
            "depth_mm",
            "reverse",
            "merge",
            "feature",
            "rebuilt",
            "diagnostics",
            "bodies",
            "geometry_verification",
            "document",
        ),
    ),
    "sketch.rectangle": (
        {
            "plane": {"enum": ["front", "top", "right"]},
            "coordinate_system": {"const": "sketch-local"},
            "model_to_sketch_transform": {
                "type": "array",
                "items": NUMBER,
                "minItems": 16,
                "maxItems": 16,
            },
            "dimensions": _object(
                {
                    "unit": {"const": "millimeter"},
                    "width": NUMBER,
                    "height": NUMBER,
                    "center_x": NUMBER,
                    "center_y": NUMBER,
                },
                ("unit", "width", "height", "center_x", "center_y"),
            ),
            "sketch": _object(
                {
                    "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
                    "name": STRING,
                    "type": {"const": "ProfileFeature"},
                    "constraint_status": INTEGER,
                    "dimensions_created": {"const": False},
                },
                ("name", "type", "constraint_status", "dimensions_created"),
            ),
            "geometry_verification": _object(
                {
                    "passed": BOOL,
                    "method": {"const": "sketch-local-line-bounds"},
                    "segment_count": INTEGER,
                    "profile_segment_count": INTEGER,
                    "actual_bounds_mm": {
                        "anyOf": [
                            _object(
                                {
                                    k: NUMBER
                                    for k in ("min_x", "max_x", "min_y", "max_y")
                                },
                                ("min_x", "max_x", "min_y", "max_y"),
                            ),
                            {"type": "null"},
                        ]
                    },
                    "absolute_tolerance_mm": NUMBER,
                },
                (
                    "passed",
                    "method",
                    "segment_count",
                    "profile_segment_count",
                    "actual_bounds_mm",
                    "absolute_tolerance_mm",
                ),
            ),
            "editing": BOOL,
        },
        (
            "plane",
            "coordinate_system",
            "model_to_sketch_transform",
            "dimensions",
            "sketch",
            "geometry_verification",
            "editing",
            "document",
        ),
    ),
    "document.dimxpert-flatness": (
        {
            "configuration": {"type": "string", "minLength": 1},
            "flatness": _object(
                {
                    "annotation_name": {"type": "string", "minLength": 1},
                    "annotation_type": {"const": 215},
                    "feature_name": {"type": "string", "minLength": 1},
                    "feature_type": {"const": 1},
                    "tolerance_mm": {"type": "number", "exclusiveMinimum": 0},
                },
                ("annotation_name", "annotation_type", "feature_name", "feature_type", "tolerance_mm"),
            ),
            "document": DOCUMENT,
        },
        ("configuration", "flatness", "document"),
    ),
    "document.dimxpert-features": (
        {
            "configuration": {"type": "string", "minLength": 1},
            "dimxpert_part_present": BOOL,
            "feature_types": {"type": "array", "items": INTEGER},
            "document": DOCUMENT,
        },
        ("configuration", "dimxpert_part_present", "feature_types", "document"),
    ),
    "document.measure": (
        {
            "scope": {"const": "sum-of-solid-bodies"},
            "coordinate_system": {"const": "part-model"},
            "method": {"const": "native-body-mass-properties"},
            "metrics": _object(
                {
                    "solid_body_count": {"type": "integer", "minimum": 1},
                    "volume_mm3": {"type": "number", "exclusiveMinimum": 0},
                    "surface_area_mm2": {"type": "number", "exclusiveMinimum": 0},
                    "centroid_mm": VECTOR,
                },
                ("solid_body_count", "volume_mm3", "surface_area_mm2", "centroid_mm"),
            ),
            "bodies": {
                "type": "array",
                "minItems": 1,
                "items": _object(
                    {
                        "index": {"type": "integer", "minimum": 0},
                        "volume_mm3": {"type": "number", "exclusiveMinimum": 0},
                        "surface_area_mm2": {"type": "number", "exclusiveMinimum": 0},
                        "centroid_mm": VECTOR,
                    },
                    ("index", "volume_mm3", "surface_area_mm2", "centroid_mm"),
                ),
            },
        },
        ("document", "scope", "coordinate_system", "method", "metrics", "bodies"),
    ),
    "document.create": (
        {"created": {"const": True}, "template": PART_TEMPLATE, "sheet": DRAWING_SHEET,
         "views": {"type": "array", "maxItems": 32, "items": DRAWING_VIEW},
         "diagnostics": DIAGNOSTICS,
         "cleanup_errors": {"type": "array", "items": _object({"stage": STRING, "error": STRING}, ("stage", "error"))}},
        ("created", "template", "document"),
    ),
    "document.open": (
        {
            "path": STRING,
            "read_only": BOOL,
            "configuration": NULLABLE_STRING,
            "api_errors": INTEGER,
            "api_warnings": INTEGER,
            "load_diagnostics": document_load.LOAD_DIAGNOSTICS,
            "preference_restore_errors": {"type": "array", "items": ERROR},
            "open_mode": _object({
                "requested": {"type": "string", "enum": list(OPEN_MODES)},
                "actual": {"type": "string", "enum": [*OPEN_MODES, "mixed", "unknown"]},
                "matches_request": {"type": ["boolean", "null"]},
                "view_only": BOOL,
                "actual_read_only": BOOL,
                "large_design_review_state": INTEGER,
                "detailing_mode": BOOL,
                "lightweight_count": INTEGER,
                "resolved_count": INTEGER,
                "suppressed_count": INTEGER,
                "unloaded_count": INTEGER,
                "speedpak_count": INTEGER,
                "has_unloaded_components": BOOL,
                "observation_error": ERROR,
                "options": _object({name: BOOL for name in ASSEMBLY_OPEN_OPTIONS}),
                "large_assembly_settings": _object({
                    "before": BOOL, "during_open": BOOL, "after_open": BOOL,
                    "restored": BOOL,
                }, ("before", "restored")),
            }, ("requested", "actual", "matches_request", "options")),
        },
        (
            "document",
            "path",
            "read_only",
            "configuration",
            "api_errors",
            "api_warnings",
        ),
    ),
    "document.list": (
        {
            "current_document_id": NULLABLE_STRING,
            "documents": {"type": "array", "items": DOCUMENT},
            "count": INTEGER,
        },
        ("session_id", "current_document_id", "documents", "count"),
    ),
    "document.use": ({}, ("session_id", "document")),
    "document.lease.acquire": ({"lease": LEASE}, ("session_id", "document", "lease")),
    "document.lease.status": (
        {
            "lease": {"anyOf": [LEASE, {"type": "null"}]},
            "leased": BOOL,
            "owned_by_session": BOOL,
        },
        ("session_id", "document", "lease", "leased", "owned_by_session"),
    ),
    "document.lease.renew": ({"lease": LEASE}, ("session_id", "lease")),
    "document.lease.release": (
        {"lease": LEASE, "released": BOOL},
        ("session_id", "lease", "released"),
    ),
    "document.inspect": (
        {"needs_rebuild": INTEGER, "structure": STRUCTURE},
        ("document", "needs_rebuild"),
    ),
    "document.properties": (
        {**PROPERTY_SCOPE, "requested_name": NULLABLE_STRING,
         "properties": {"type": "array", "maxItems": 1000, "items": CUSTOM_PROPERTY}},
        ("session_id", "document", "scope", "requested_name", "properties"),
    ),
    "document.property-add": PROPERTY_EDIT_RESULT,
    "document.property-summary": (
        {"requested_name": NULLABLE_STRING, "configurations": {"type": "array", "maxItems": 1000,
          "items": _object({"configuration": STRING, "properties": {"type": "array", "items": CUSTOM_PROPERTY}},
                           ("configuration", "properties"))}},
        ("session_id", "document", "requested_name", "configurations"),
    ),
    "document.property-set": PROPERTY_EDIT_RESULT,
    "document.property-delete": PROPERTY_EDIT_RESULT,
    "document.font-scopes": (
        {"fonts": font_scopes_schema(), "linear": font_schema(), "general_table": font_schema()},
        ("session_id", "document", "fonts"),
    ),
    "document.font-scope-set": (
        {"scope": {"enum": list(FONT_WRITE_SCOPES)}, "field": {"enum": list(FONT_WRITABLE_FIELDS)},
         "before": font_scopes_schema(), "fonts": font_scopes_schema(), "observed_fonts": font_scopes_schema(),
         **{prefix + scope: font_schema() for scope in DRAWING_FONT_CAS for prefix in ("before_", "", "observed_")},
         "changed": BOOL, "mutation": METADATA_MUTATION},
        ("session_id", "document", "scope", "field", "before", "fonts", "changed", "mutation"),
    ),
    "document.line-font": ({"options": LINE_FONT_SNAPSHOT}, ("session_id", "document", "options")),
    "document.line-font-set": (
        {"field": {"enum": list(LINE_FONT_FIELDS)}, "before": LINE_FONT_SNAPSHOT,
         "options": LINE_FONT_SNAPSHOT, "changed": BOOL, "mutation": METADATA_MUTATION, "finalization_error": ERROR},
        ("session_id", "document", "field", "before", "options", "changed", "mutation"),
    ),
    "document.image-quality": (
        {"quality": quality_schema(), "finalization_error": ERROR}, ("session_id", "document", "quality"),
    ),
    "document.image-quality-set": (
        {"field": {"type": "string", "enum": list(IMAGE_QUALITY_FIELDS)}, "before": quality_schema(),
         "quality": quality_schema(), "observed_quality": quality_schema(), "changed": BOOL,
         "mutation": METADATA_MUTATION, "native_return": {}, "finalization_error": ERROR,
         "linked_changes": {"type": "array", "maxItems": 1, "items": {"oneOf": [
             _object({"field": {"const": "shaded_deviation_mm"}, "before": NUMBER, "after": NUMBER,
                      "reason": {"const": "shaded-mode-coupling"}}, ("field", "before", "after", "reason")),
             _object({"field": {"const": "shaded_mode"},
                      "before": {"enum": ["coarse", "fine", "custom"]}, "after": {"const": "custom"},
                      "reason": {"const": "shaded-deviation-coupling"}}, ("field", "before", "after", "reason")),
         ]}}},
        ("session_id", "document", "field", "before", "quality", "changed", "mutation", "linked_changes"),
    ),
    "document.table-options": (
        {"options": TABLE_OPTIONS_SCHEMA}, ("session_id", "document", "options"),
    ),
    "document.table-option-set": (
        {"field": {"enum": list(TABLE_FIELDS)}, "before": TABLE_OPTIONS_SCHEMA,
         "options": TABLE_OPTIONS_SCHEMA, "changed": BOOL, "mutation": METADATA_MUTATION, "native_returned": BOOL},
        ("session_id", "document", "field", "before", "options", "changed", "mutation"),
    ),
    "document.hole-table-options": (
        {"options": HOLE_TABLE_OPTIONS_SCHEMA}, ("session_id", "document", "options"),
    ),
    "document.hole-table-option-set": (
        {"field": {"enum": list(HOLE_TABLE_FIELDS)}, "before": HOLE_TABLE_OPTIONS_SCHEMA,
         "options": HOLE_TABLE_OPTIONS_SCHEMA, "changed": BOOL, "mutation": METADATA_MUTATION, "native_returned": BOOL},
        ("session_id", "document", "field", "before", "options", "changed", "mutation"),
    ),
    "document.annotation-options": (
        {"options": DOCUMENT_ANNOTATION_OPTIONS},
        ("session_id", "document", "options"),
    ),
    "document.annotation-option-set": (
        {"field": {"enum": list(ANNOTATION_FIELDS)}, "before": DOCUMENT_ANNOTATION_OPTIONS,
         "options": DOCUMENT_ANNOTATION_OPTIONS, "changed": BOOL, "mutation": METADATA_MUTATION},
        ("session_id", "document", "field", "before", "options", "changed", "mutation"),
    ),
    "document.detailing-options": (
        {"options": detailing_options_schema()}, ("session_id", "document", "options"),
    ),
    "document.detailing-option-set": (
        {"field": {"enum": list(DETAILING_FIELDS)}, "before": detailing_options_schema(),
         "options": detailing_options_schema(), "changed": BOOL, "mutation": METADATA_MUTATION,
         "native_return": {"type": ["boolean", "null"]}},
        ("session_id", "document", "field", "before", "options", "changed", "mutation"),
    ),
    "document.detailing-line-options": (
        {"options": detailing_line_options_schema(), "write_enabled": BOOL},
        ("session_id", "document", "options", "write_enabled"),
    ),
    "document.detailing-line-option-set": (
        {"field": {"enum": list(DETAILING_LINE_FIELDS)}, "before": detailing_line_options_schema(),
         "options": detailing_line_options_schema(), "changed": BOOL, "mutation": METADATA_MUTATION,
         "write_enabled": BOOL, "native_return": {"type": ["boolean", "null"]}},
        ("session_id", "document", "field", "before", "options", "changed", "mutation", "write_enabled"),
    ),
    "document.detailing-part-slot-options": (
        {"options": part_slot_options_schema(), "write_enabled": BOOL},
        ("session_id", "document", "options", "write_enabled"),
    ),
    "document.detailing-part-slot-option-set": (
        {"field": {"enum": [PART_SLOT_FIELD]}, "before": part_slot_options_schema(),
         "options": part_slot_options_schema(), "after_set": part_slot_options_schema(),
         "after_dirty": part_slot_options_schema(), "changed": BOOL, "mutation": METADATA_MUTATION,
         "write_enabled": BOOL, "native_return": {"type": ["boolean", "null"]}},
        ("session_id", "document", "field", "before", "options", "changed", "mutation", "write_enabled"),
    ),
    "document.detailing-assembly-option-set": (
        {"field": {"enum": list(ASSEMBLY_CENTER_MARK_FIELDS)}, "before": part_slot_options_schema(),
         "options": part_slot_options_schema(), "after_set": part_slot_options_schema(),
         "after_dirty": part_slot_options_schema(), "changed": BOOL, "mutation": METADATA_MUTATION,
         "write_enabled": BOOL, "native_return": {"type": ["boolean", "null"]}},
        ("session_id", "document", "field", "before", "options", "changed", "mutation", "write_enabled"),
    ),
    "document.tolerances": (
        {"scope": {"const": "document_defaults_linear"}, "options": DOCUMENT_TOLERANCE_OPTIONS, "write_enabled": BOOL},
        ("session_id", "document", "scope", "options", "write_enabled"),
    ),
    "document.tolerance-set": (
        {"scope": {"const": "document_defaults_linear"}, "field": {"enum": list(TOLERANCE_FIELDS)},
         "before": DOCUMENT_TOLERANCE_OPTIONS, "options": DOCUMENT_TOLERANCE_OPTIONS,
         "changed": BOOL, "mutation": METADATA_MUTATION},
        ("session_id", "document", "scope", "field", "before", "options", "changed", "mutation"),
    ),
    "document.diameter-precision": (
        {"primary_precision": {"type": "integer", "minimum": 0, "maximum": 8}},
        ("session_id", "document", "primary_precision"),
    ),
    READ_PROFILE: (
        {"profile": DIAMETER_PRECISION_PROFILE}, ("session_id", "document", "profile"),
    ),
    SET_PRECISION: (
        {"before": DIAMETER_PRECISION_PROFILE, "profile": DIAMETER_PRECISION_PROFILE, "changed": BOOL,
         "mutation": METADATA_MUTATION, "native_return": BOOL},
        ("session_id", "document", "before", "profile", "changed", "mutation"),
    ),
    "document.dimension-format": (
        {"format": format_schema()}, ("session_id", "document", "format"),
    ),
    "document.dimension-format-set": (
        {"field": {"enum": list(DIMENSION_FORMAT_FIELDS)}, "before": format_schema(),
         "format": format_schema(), "changed": BOOL, "mutation": METADATA_MUTATION,
         "native_return": BOOL},
        ("session_id", "document", "field", "before", "format", "changed", "mutation"),
    ),
    "document.unit-profile": (
        {"unit_profile": UNIT_PROFILE_SCHEMA}, ("session_id", "document", "unit_profile"),
    ),
    "document.unit-profile-set": (
        {"field": {"enum": list(UNIT_PROFILE_FIELDS)}, "before": UNIT_PROFILE_SCHEMA,
         "unit_profile": UNIT_PROFILE_SCHEMA, "observed": UNIT_PROFILE_SCHEMA,
         "native_return_value": {"type": ["boolean", "integer", "null"]},
         "changed": BOOL, "mutation": METADATA_MUTATION},
        ("session_id", "document", "field", "before", "unit_profile", "changed", "mutation"),
    ),
    "document.units": (
        {"units": DOCUMENT_LENGTH_UNITS},
        ("session_id", "document", "units"),
    ),
    "document.units-set": (
        {"before": DOCUMENT_LENGTH_UNITS, "units": DOCUMENT_LENGTH_UNITS,
         "changed": BOOL, "mutation": METADATA_MUTATION},
        ("session_id", "document", "before", "units", "changed", "mutation"),
    ),
    "document.summary": (
        {"fields": _object(dict.fromkeys(SUMMARY_FIELDS, STRING), tuple(SUMMARY_FIELDS)),
         "saved_version_history": STRING_LIST},
        ("session_id", "document", "fields", "saved_version_history"),
    ),
    "document.summary-set": (
        {"field": {"enum": list(EDITABLE_SUMMARY_FIELDS)}, "value": STRING,
         "before_value": STRING, "changed": BOOL, "mutation": METADATA_MUTATION},
        ("session_id", "document", "field", "value", "before_value", "changed", "mutation"),
    ),
    "document.close": (
        {"discard": BOOL, "closed": BOOL},
        ("document", "discard", "closed"),
    ),
    "document.save": (
        {
            "api_saved": BOOL,
            "save_errors": INTEGER,
            "save_error_names": STRING_LIST,
            "save_warnings": INTEGER,
            "save_warning_names": STRING_LIST,
            "document_after": DOCUMENT,
        },
        (
            "document",
            "document_after",
            "api_saved",
            "save_errors",
            "save_error_names",
            "save_warnings",
            "save_warning_names",
        ),
    ),
    "document.save-as": (
        {
            "output": STRING,
            "document_before": DOCUMENT,
            "api_saved": BOOL,
            "save_attempted": BOOL, "finalization_error": ERROR,
            "save_errors": INTEGER,
            "save_error_names": STRING_LIST,
            "save_warnings": INTEGER,
            "file_verification": _object(
                {"non_empty": BOOL, "minimum_size_valid": BOOL},
                ("non_empty", "minimum_size_valid"),
            ),
            "artifact": _object(
                {
                    "kind": {"const": "native-document"},
                    "format": {"enum": ["SLDPRT", "SLDASM", "SLDDRW"]},
                    "path": STRING,
                    "size_bytes": {"type": "integer", "minimum": 512},
                },
                ("kind", "format", "path", "size_bytes"),
            ),
        },
        (
            "output",
            "document_before",
            "document",
            "api_saved",
            "save_errors",
            "save_error_names",
            "save_warnings",
            "file_verification",
            "artifact",
        ),
    ),
    "document.equations": (
        {"configuration": STRING, "equations": _EQUATION_ROWS},
        ("document", "session_id", "configuration", "equations"),
    ),
    "document.set-equation": (
        {"configuration": STRING, "equations": _EQUATION_ROWS, "before_equations": _EQUATION_ROWS,
         "attempted": BOOL, "may_have_changed": BOOL, "rebuilt": BOOL, "needs_rebuild": INTEGER},
        ("document", "session_id", "configuration", "equations", "before_equations", "rebuilt", "needs_rebuild"),
    ),
    "document.diagnose": (
        {"needs_rebuild": INTEGER, "diagnostics": DIAGNOSTICS, "parametric": _PARAMETRIC,
         "assembly_references": assembly_diagnostics.SCHEMA},
        ("document", "needs_rebuild", "diagnostics"),
    ),
    **{op: (
        {"attempted": BOOL, "may_have_changed": BOOL, "completed": STRING_LIST,
         "cleanup_errors": STRING_LIST, "parametric": _PARAMETRIC, "diagnostics": DIAGNOSTICS,
         "restored": BOOL, "needs_rebuild": INTEGER,
         **({"loft_edit": parametric_edits.loft_edit.evidence_schema(_object, BOOL, INTEGER, NUMBER),
             "diagnostics_before": DIAGNOSTICS} if op == parametric_edits.loft_edit.OP else {}),
         **({"loft_scope": _object({
             "feature_name": STRING, "feature_index": INTEGER, "stamp_before": INTEGER, "stamp_after": INTEGER,
             "stamp_during": INTEGER, "diagnostics_before": DIAGNOSTICS, "needs_rebuild_before": INTEGER,
             "solid_count": {"type": "integer", "minimum": 1, "maximum": parametric_edits.MAX_BODIES},
             "target_body_index": parametric_edits.FIELDS[parametric_edits.LOFT_SCOPE]["target_body_index"],
             "target_reference_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$", "maxLength": 64},
             "passive_explicit": BOOL, "passive_auto_select": BOOL, "passive_body_count": INTEGER,
             "explicit": BOOL, "auto_select": BOOL, "body_count": INTEGER, "identity_verified": BOOL,
             "released": BOOL, "profiles": STRING_LIST, "guide": STRING,
             "guide_intersections": {"type": "array", "minItems": 3, "maxItems": loft_sections.MAX_SECTIONS,
                                     "items": _LOFT_INTERSECTION},
             "guides": {"type": "array", "minItems": 2, "maxItems": 2, "uniqueItems": True,
                        "items": _object({
                            "name": parametric_edits.TEXT,
                            "intersections": {"type": "array", "minItems": 2,
                                              "maxItems": loft_sections.MAX_SECTIONS, "items": _LOFT_INTERSECTION},
                        }, ("name", "intersections"))},
             "empty_scope_rollback_order": {"type": "array", "minItems": 1,
                                            "maxItems": parametric_edits.MAX_BODIES, "uniqueItems": True,
                                            "items": {"type": "integer", "minimum": 0,
                                                      "maximum": parametric_edits.MAX_BODIES - 1}},
             "matches_rollback_body": BOOL, "matches_tree_end_body": BOOL,
             "scope_reference_status": {"type": "string", "enum": [
                 "capture_failed", "resolution_failed", "matches_tree_end", "different_tree_end"]},
         }, ("feature_name", "feature_index", "stamp_before", "identity_verified", "released"))}
            if op == parametric_edits.LOFT_SCOPE else {})},
        ("document", "parametric", "diagnostics", "needs_rebuild"),
    ) for op in parametric_edits.OPERATIONS},
    "document.rebuild": (
        {
            "force": BOOL,
            "top_only": BOOL,
            "rebuilt": BOOL,
            "needs_rebuild_before": INTEGER,
            "needs_rebuild_after": INTEGER,
            "diagnostics": DIAGNOSTICS,
        },
        (
            "document",
            "force",
            "top_only",
            "rebuilt",
            "needs_rebuild_before",
            "needs_rebuild_after",
            "diagnostics",
        ),
    ),
    "document.render": (
        {
            "output": STRING,
            "requested_size": _object(
                {
                    **PIXEL_SIZE["properties"],
                    "unit": {"const": "pixel"},
                },
                ("width", "height", "unit"),
            ),
            "view": _object(
                {"name": STRING, "standard_id": {"type": ["integer", "null"]}},
                ("name", "standard_id"),
            ),
            "fit": BOOL,
            "api_saved": BOOL,
            "actual_size": {"anyOf": [PIXEL_SIZE, {"type": "null"}]},
            "artifact": ARTIFACT,
        },
        (
            "document",
            "output",
            "requested_size",
            "view",
            "fit",
            "api_saved",
            "actual_size",
            "artifact",
        ),
    ),
    "document.export": (
        {"needs_rebuild": INTEGER, "output": STRING, "artifact": ARTIFACT, "api_saved": BOOL,
         "save_attempted": BOOL, "finalization_error": ERROR, "save_errors": INTEGER, "save_warnings": INTEGER,
         "stl_source_state": _object({"before": {"type": "object"}, "after": {"type": "object"},
                                      "unchanged": BOOL, "observation_error": ERROR}, ("before", "unchanged")),
         "stl_preferences": _object({
             "execution_mode": {"enum": ["internal-calibration", "public-isolated"]},
             "calibrated_profile": STRING,
             "before": {"type": "object"}, "requested": {"type": "object"},
             "readback": {"type": "object"}, "after": {"type": "object"},
             "constants": {"type": "object"}, "mutation_attempted": BOOL, "restored": BOOL,
             "cleanup_errors": {"type": "array", "items": {"type": "object"}},
             "setter_snapshots": {"type": "array", "items": _object({
                 "after_preference": STRING, "values": {"type": "object"},
             }, ("after_preference", "values"))},
             "setter_returns": {"type": "array", "items": _object({
                 "phase": {"enum": ["set", "restore"]}, "preference": STRING,
                 "return_type": {"enum": ["bool", "NoneType"]}, "value": {"type": ["boolean", "null"]},
             }, ("phase", "preference", "return_type", "value"))},
         }),
         "mutation": METADATA_MUTATION,
         "step_preferences": _object({
             "setter_returns": {"type": "array", "items": _object({
                 "phase": STRING, "preference": STRING, "return_type": STRING,
                 "value": {"type": ["boolean", "null"]},
             }, ("phase", "preference", "return_type"))},
             "stages": {"type": "array", "items": _object({"phase": STRING, "values": _object({
                 "swStepAP": INTEGER, "swStepExportPreference": INTEGER, "swStepExportSplitPeriodic": BOOL,
             }, ("swStepAP", "swStepExportPreference", "swStepExportSplitPeriodic"))}, ("phase", "values"))},
             "before": _object({"swStepAP": INTEGER, "swStepExportPreference": INTEGER, "swStepExportSplitPeriodic": BOOL}, ("swStepAP", "swStepExportPreference")),
             "requested": _object({"swStepAP": INTEGER, "swStepExportPreference": INTEGER, "swStepExportSplitPeriodic": BOOL}, ("swStepAP", "swStepExportPreference")),
             "after": _object({"swStepAP": INTEGER, "swStepExportPreference": INTEGER, "swStepExportSplitPeriodic": BOOL}, ("swStepAP", "swStepExportPreference")),
             "restored": BOOL,
         }, ("before", "requested", "restored")),
         "preference_restore_errors": {"type": "array", "minItems": 1, "items": _object(
             {"preference": STRING, "type": STRING, "message": STRING}, ("type", "message"))},
         "step_normalization": _object({
             "mode": {"const": "lossy-default-ids"}, "evidence_directory": STRING, "original_path": STRING,
             "manifest_path": STRING, "lossy": {"const": True}, "original_ids_recovered": {"const": False},
             "original_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
             "normalized_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
             "face_count": {"enum": [3, 4]},
             "edits": {"type": "array", "minItems": 2, "maxItems": 2, "items": _object({
                 "entity": {"enum": ["PRODUCT_DEFINITION", "PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE"]},
                 "entity_id": {"type": "integer", "minimum": 1}, "argument": {"const": 1},
                 "original_range": {"type": "array", "items": INTEGER, "minItems": 2, "maxItems": 2},
                 "original_hex": {"enum": ["e4bb", "e69c"]},
                 "normalized_range": {"type": "array", "items": INTEGER, "minItems": 2, "maxItems": 2},
                 "replacement": {"enum": ["ANY", "UNKNOWN"]},
             }, ("entity", "entity_id", "argument", "original_range", "original_hex", "normalized_range", "replacement"))},
         }, ("mode", "evidence_directory", "original_path")),
         "step_output": _object({"protocol": {"enum": ["ap203", "ap214"]},
                                 "geometry": {"enum": ["solid-surface", "wireframe", "wireframe-sketches"]},
                                 "file_schema": STRING, "entity_types": STRING_LIST},
                                ("protocol", "geometry", "file_schema", "entity_types"))},
        ("output", "artifact", "api_saved", "save_errors", "save_warnings"),
    ),
    "part.create-box": (
        {
            "output": STRING,
            "dimensions": _object(
                {
                    "unit": {"const": "millimeter"},
                    "width": NUMBER,
                    "height": NUMBER,
                    "depth": NUMBER,
                },
                ("unit", "width", "height", "depth"),
            ),
            "template": PART_TEMPLATE,
            "rebuilt": BOOL,
            "diagnostics": DIAGNOSTICS,
            "bodies": BODIES,
            "geometry_verification": _object(
                {
                    "passed": BOOL,
                    "method": STRING,
                    "expected_size_mm": VECTOR,
                    "actual_size_mm": {"anyOf": [VECTOR, {"type": "null"}]},
                    "absolute_tolerance_mm": NUMBER,
                    "note": STRING,
                },
                (
                    "passed",
                    "method",
                    "expected_size_mm",
                    "actual_size_mm",
                    "absolute_tolerance_mm",
                    "note",
                ),
            ),
            "save_errors": INTEGER,
            "save_warnings": INTEGER,
            "saved": BOOL,
            "api_saved": BOOL, "save_attempted": BOOL, "finalization_error": ERROR,
            "feature": _object({"name": STRING, "type": STRING}, ("name", "type")),
        },
        (
            "output",
            "dimensions",
            "template",
            "rebuilt",
            "diagnostics",
            "bodies",
            "geometry_verification",
            "save_errors",
            "save_warnings",
            "saved",
            "api_saved",
            "document",
            "feature",
        ),
    ),
}


_SKETCH_SEGMENT_GEOMETRY = {
    "oneOf": [
        {"type": "null"},
        _object(
            {"kind": {"const": "line"}, "start_mm": VECTOR, "end_mm": VECTOR},
            ("kind", "start_mm", "end_mm"),
        ),
        {
            **_object(
                {
                    "kind": {"const": "arc"},
                    "complete_circle": BOOL,
                    "radius_mm": {"type": "number", "exclusiveMinimum": 0},
                    "center_mm": VECTOR,
                    "start_mm": VECTOR,
                    "end_mm": VECTOR,
                },
                ("kind", "complete_circle", "radius_mm", "center_mm"),
            ),
            "if": {"properties": {"complete_circle": {"const": False}}},
            "then": {"required": ["start_mm", "end_mm"]},
        },
    ]
}
_SKETCH_ELEMENT_ID = {"type": "string", "pattern": "^se-[0-9a-f]{32}$", "maxLength": 35}
_MATERIAL_PROFILE = _object(
    {
        "profile_id": {"type": "string", "pattern": "^sp-[0-9a-f]{32}$", "maxLength": 35},
        "outer_contour_id": _SKETCH_ELEMENT_ID,
        "hole_contour_ids": {"type": "array", "items": _SKETCH_ELEMENT_ID, "maxItems": 16},
        "net_area_mm2": {"type": "number", "exclusiveMinimum": 0},
        "perimeter_mm": {"type": "number", "exclusiveMinimum": 0},
    },
    ("profile_id", "outer_contour_id", "hole_contour_ids", "net_area_mm2", "perimeter_mm"),
)
_RESULT_FIELDS["sketch.inspect"] = (
    {
        "sketch": _object(
            {
                "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
                "name": STRING,
                "type": {"const": "ProfileFeature"},
                "constraint_status": INTEGER,
                "absorbed": BOOL,
                "owner": {
                    "oneOf": [
                        {"type": "null"},
                        _object({"name": STRING, "type": STRING}, ("name", "type")),
                    ]
                },
            },
            ("sketch_id", "name", "type", "constraint_status", "absorbed", "owner"),
        ),
        "editing": BOOL,
        "coordinate_system": {"const": "sketch-local"},
        "unit": {"const": "millimeter"},
        "model_to_sketch_transform": {
            "type": "array",
            "items": NUMBER,
            "minItems": 16,
            "maxItems": 16,
        },
        "segments": {
            "type": "array",
            "items": _object(
                {
                    "index": {"type": "integer", "minimum": 0},
                    "type_code": INTEGER,
                    "construction": BOOL,
                    "geometry": _SKETCH_SEGMENT_GEOMETRY,
                    "length_mm": {"type": "number", "exclusiveMinimum": 0},
                    "rotation": {"type": "integer", "enum": [-1, 1]},
                    "references": _object(
                        {key: _SKETCH_ELEMENT_ID for key in ("segment", "start", "end", "center", "contour")},
                        ("segment",),
                    ),
                },
                ("index", "type_code", "construction", "geometry"),
            ),
        },
        "segment_count": {"type": "integer", "minimum": 0},
        "profile_segment_count": {"type": "integer", "minimum": 0},
        "geometry_complete": BOOL,
        "segment_references": {"const": True},
        "matched_element_id": _SKETCH_ELEMENT_ID,
        "material_profiles": {"type": "array", "items": _MATERIAL_PROFILE, "minItems": 1, "maxItems": 16},
        "circle_relations": {
            "type": "array", "maxItems": 256,
            "items": {"anyOf": [
                _object({"kind": {"const": "equal_radius"}, "first": _SKETCH_ELEMENT_ID,
                         "second": _SKETCH_ELEMENT_ID}, ("kind", "first", "second")),
                _object({"kind": {"const": "diameter"}, "segment": _SKETCH_ELEMENT_ID,
                         "diameter_mm": {"type": "number", "exclusiveMinimum": 0},
                         "driven_state": {"type": "integer", "enum": [1, 2]},
                         "read_only": BOOL, "configuration": STRING, "native_name": STRING},
                        ("kind", "segment", "diameter_mm", "driven_state", "read_only",
                         "configuration", "native_name")),
            ]},
        },
    },
    (
        "document",
        "sketch",
        "editing",
        "coordinate_system",
        "unit",
        "model_to_sketch_transform",
        "segments",
        "segment_count",
        "profile_segment_count",
        "geometry_complete",
    ),
)
_RESULT_FIELDS["sketch.list"] = (
    {
        "sketches": {
            "type": "array",
            "items": deepcopy(_RESULT_FIELDS["sketch.inspect"][0]["sketch"]),
        },
        "count": {"type": "integer", "minimum": 0},
    },
    ("document", "sketches", "count"),
)

_FEATURE_DESCRIPTOR = _object(
    {
        "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"},
        "name": {"type": "string", "minLength": 1},
        "type": {"type": "string", "minLength": 1},
        "native_type": {"enum": ["Boss", "Extrusion", "BaseBody", "Cut"]},
        "kind": {"enum": ["boss-extrude", "cut-extrude"]},
    },
    ("feature_id", "name", "type", "native_type", "kind"),
)
_FEATURE_STATE = _object(
    {
        "configuration": {"type": "string", "minLength": 1},
        "update_stamp": INTEGER,
        "modified": BOOL,
        "editing": BOOL,
        "foreground_present": BOOL,
    },
    ("configuration", "update_stamp", "modified", "editing", "foreground_present"),
)
_FEATURE_OBSERVATION = _object(
    {"before": _FEATURE_STATE, "after": _FEATURE_STATE, "unchanged": BOOL},
    ("before", "unchanged"),
)
_FEATURE_DEFINITION_FIELDS = {
    "depth_mm": {"type": "number", "minimum": 0},
    "end_condition": INTEGER,
    "reverse_direction": BOOL,
    "both_directions": BOOL,
    "thin": BOOL,
    "from_type": INTEGER,
    "forward_draft": BOOL,
    "reverse_draft": BOOL,
}
_FEATURE_LIST_DESCRIPTOR = deepcopy(_FEATURE_DESCRIPTOR)
_FEATURE_LIST_DESCRIPTOR["properties"]["native_type"]["enum"].extend(("Revolution", "Chamfer", "Fillet", "CirPattern", "RefAxis", "SketchHole", "BlendCut"))
_FEATURE_LIST_DESCRIPTOR["properties"]["kind"]["enum"].extend(("revolve", "chamfer", "fillet", "circular-pattern", "reference-axis", "simple-hole", "loft-cut"))
_RESULT_FIELDS["feature.list"] = (
    {
        "scope": {"enum": ["part-extrusions", "part-revolves", "part-chamfers", "part-fillets", "part-circular-patterns", "part-reference-axes", "part-simple-holes", "part-loft-cuts"]},
        "features": {"type": "array", "items": _FEATURE_LIST_DESCRIPTOR},
        "count": {"type": "integer", "minimum": 0},
        "observation": _FEATURE_OBSERVATION,
    },
    ("document", "scope", "features", "count", "observation"),
)
_RESULT_FIELDS["feature.inspect"] = (
    {
        "feature": _FEATURE_DESCRIPTOR,
        "definition": {
            "oneOf": [
                _object(
                    {**_FEATURE_DEFINITION_FIELDS, branch: BOOL},
                    (*_FEATURE_DEFINITION_FIELDS, branch),
                )
                for branch in ("merge", "feature_scope")
            ]
        },
        "observation": _FEATURE_OBSERVATION,
    },
    ("document", "feature", "definition", "observation"),
)

_FEATURE_SELECTION_ACCESS = _object(
    {
        key: BOOL
        for key in (
            "attempted",
            "acquired",
            "release_attempted",
            "released",
            "state_restored",
        )
    },
    ("attempted", "acquired", "release_attempted", "released", "state_restored"),
)
_FEATURE_SELECTION_CHECK = {
    **_object(
        {
            "ok": BOOL,
            "selection_access": _FEATURE_SELECTION_ACCESS,
            "observation": _object(
                {
                    "before": _FEATURE_STATE,
                    "after": _FEATURE_STATE,
                    "update_stamp_changed": BOOL,
                },
                ("before",),
            ),
            "error": ERROR,
            "warnings": WARNINGS,
        },
        ("ok", "selection_access"),
    ),
    "if": {"properties": {"ok": {"const": True}}},
    "then": {
        "required": ["observation"],
        "properties": {
            "selection_access": {
                "properties": {
                    key: {"const": True}
                    for key in (
                        "attempted",
                        "acquired",
                        "release_attempted",
                        "released",
                        "state_restored",
                    )
                }
            },
            "observation": {"required": ["after", "update_stamp_changed"]},
        },
        "not": {"required": ["error"]},
    },
    "else": {"required": ["error"]},
}
_FEATURE_DEPTH_MUTATION = _object(
    {
        key: BOOL
        for key in (
            "staging_attempted",
            "configuration_scope_applied",
            "commit_attempted",
            "committed",
        )
    },
    (
        "staging_attempted",
        "configuration_scope_applied",
        "commit_attempted",
        "committed",
    ),
)
_FEATURE_DEPTH_METRICS = _object(
    {
        "solid_body_count": {"const": 1},
        "volume_mm3": {"type": "number", "exclusiveMinimum": 0},
        "surface_area_mm2": {"type": "number", "exclusiveMinimum": 0},
        "centroid_mm": VECTOR,
    },
    ("solid_body_count", "volume_mm3", "surface_area_mm2", "centroid_mm"),
)
_SOLVED_LINE = _object({"start_mm": VECTOR, "end_mm": VECTOR}, ("start_mm", "end_mm"))
_PERPENDICULAR_FIELDS = {
    "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
    "plane": {"const": "front"}, "constraint_status": {"type": "integer", "const": 2},
    "relation_count": {"type": "integer", "const": 1},
    "relation_type": {"type": "integer", "const": 8},
    "relation_entity_count": {"type": "integer", "const": 2},
    "dimension_count": {"type": "integer", "const": 0},
    "point_count": {"type": "integer", "const": 4},
    "line_a": _SOLVED_LINE, "line_b": _SOLVED_LINE,
    "perpendicular_residual": {"type": "number", "minimum": 0, "maximum": 1e-8},
    "update_stamp": {"type": "integer", "minimum": 0},
    "modification_may_have_happened": BOOL,
    "native_verified": {"const": False}, "full_acceptance_eligible": {"const": False},
    "cleanup_errors": {"type": "array", "items": _object({"stage": STRING, "error": STRING}, ("stage", "error"))},
}
for _perpendicular_operation in perpendicular_lines.OPERATIONS:
    _perpendicular_fields = dict(_PERPENDICULAR_FIELDS)
    if _perpendicular_operation == perpendicular_lines.CREATE:
        _perpendicular_fields["rebuilt"] = {"const": True}
    _RESULT_FIELDS[_perpendicular_operation] = (
        _perpendicular_fields, ("document", "session_id", *_perpendicular_fields))
_LINE_FIELDS = {
    "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
    "plane": {"const": "front"}, "constraint_status": {"type": "integer", "const": 2},
    "relation_count": {"type": "integer", "const": 2},
    "horizontal": _SOLVED_LINE, "vertical": _SOLVED_LINE,
    "update_stamp": {"type": "integer", "minimum": 0},
    "modification_may_have_happened": BOOL,
}
for _line_operation in (line_constraints.CREATE, line_constraints.INSPECT):
    _RESULT_FIELDS[_line_operation] = (_LINE_FIELDS, ("document", "session_id", *_LINE_FIELDS))
_LENGTH_FIELDS = {
    **_LINE_FIELDS,
    "relation_count": {"type": "integer", "const": 3},
    "length_mm": NUMBER,
    "driving": {"const": True},
}
_LENGTH_WRITE_FIELDS = {
    **_LENGTH_FIELDS,
    "initial_length_mm": NUMBER,
    "setter_status": {"type": "integer", "const": 0},
    "rebuilt": {"const": True},
}
_RESULT_FIELDS[line_length.CREATE] = (_LENGTH_WRITE_FIELDS, ("document", "session_id", *_LENGTH_WRITE_FIELDS))
_RESULT_FIELDS[line_length.INSPECT] = (_LENGTH_FIELDS, ("document", "session_id", *_LENGTH_FIELDS))
_PLATE_FIELDS = {
    "sketch_id": _RESULT_FIELDS["feature.extrude"][0]["sketch_id"],
    "feature_id": _FEATURE_DESCRIPTOR["properties"]["feature_id"],
    "dimensions": _object(two_hole_plate.properties(), tuple(two_hole_plate.properties())),
    "metrics": _FEATURE_DEPTH_METRICS,
    "closed_contours": {"const": 3},
    "rebuilt": {"const": True},
    "topology_verified": {"const": True},
    "update_stamp": {"type": "integer", "minimum": 0},
    "modification_may_have_happened": BOOL,
}
_RESULT_FIELDS[two_hole_plate.OPERATION] = (_PLATE_FIELDS, ("document", *_PLATE_FIELDS))
_K20_FIELDS = {
    **_PLATE_FIELDS,
    "dimensions": _object(three_hole_plate.properties(), tuple(three_hole_plate.properties())),
    "qualification": {"const": three_hole_plate.QUALIFICATION},
    "closed_contours": {"const": 4}, "segment_count": {"const": 7},
    "material_region_count": {"const": 1},
    "observed_region_count": {"type": "integer", "minimum": 1, "maximum": 4},
    "face_count": {"const": 9}, "through_hole_count": {"const": 3}, "end_face_inner_loops": {"const": 3},
}
_RESULT_FIELDS[three_hole_plate.OPERATION] = (_K20_FIELDS, ("document", "session_id", *_K20_FIELDS))
_K20_READ_FIELDS = {k: v for k, v in _K20_FIELDS.items() if k not in ("rebuilt", "modification_may_have_happened")}
_K20_READ_FIELDS["observation"] = _FEATURE_OBSERVATION
_RESULT_FIELDS[three_hole_plate.INSPECT] = (_K20_READ_FIELDS, ("document", "session_id", *_K20_READ_FIELDS))
_FEATURE_EDIT_MUTATION = ("setter_attempted", "commit_attempted", "committed")
_ANGLE_EDIT_OBSERVATION = _object(
    {
        "definition": _object({
            "cleanup_errors": {"type": "array", "maxItems": 0},
            "angle_rad": NUMBER,
            "reverse": {"const": False},
            "kind": {"const": 0},
            "boss": {"const": True},
            "thin": {"const": False},
            "merge": {"const": True},
            "axis_type": {"const": 10},
            "contour_count": {"const": 0},
            "axis_matches": {"const": True},
            "axis_points_mm": {"type": "array", "minItems": 2, "maxItems": 2,
                               "items": {"type": "array", "minItems": 3, "maxItems": 3, "items": NUMBER}},
        }, ("cleanup_errors", "angle_rad", "reverse", "kind", "boss", "thin", "merge",
            "axis_type", "contour_count", "axis_matches", "axis_points_mm")),
        "metrics": _FEATURE_DEPTH_METRICS,
        "diagnostics": DIAGNOSTICS,
    },
    ("definition", "metrics", "diagnostics"),
)
_RESULT_FIELDS["feature.set-revolve-angle"] = (
    {
        "feature_id": _FEATURE_DESCRIPTOR["properties"]["feature_id"],
        "mutation": _object({key: BOOL for key in _FEATURE_EDIT_MUTATION}, _FEATURE_EDIT_MUTATION),
        "before": _ANGLE_EDIT_OBSERVATION,
        "after": _ANGLE_EDIT_OBSERVATION,
        "cleanup_error": STRING,
    },
    ("document", "feature_id", "mutation", "before", "after"),
)
_CHAMFER_EDIT_OBSERVATION = _object(
    {
        "definition": _object({
            "native_type": {"const": 2},
            "equal_distance": {"const": False},
            "edge_count": {"const": 1},
            "tangent_propagation": {"const": False},
            "distance_mm": NUMBER,
            "second_distance_mm": NUMBER,
        }, ("native_type", "equal_distance", "edge_count", "tangent_propagation", "distance_mm", "second_distance_mm")),
        "volume_mm3": NUMBER,
    },
    ("definition", "volume_mm3"),
)
_RESULT_FIELDS["feature.set-chamfer-width"] = (
    {
        "feature_id": _FEATURE_DESCRIPTOR["properties"]["feature_id"],
        "mutation": _object({key: BOOL for key in _FEATURE_EDIT_MUTATION}, _FEATURE_EDIT_MUTATION),
        "before": _CHAMFER_EDIT_OBSERVATION,
        "after": _CHAMFER_EDIT_OBSERVATION,
        "cleanup_error": STRING,
    },
    ("document", "feature_id", "mutation", "before", "after"),
)
for _move_action in move_face.OPERATIONS:
    _RESULT_FIELDS[_move_action] = move_face.result_fields(_move_action)
_RESULT_FIELDS[guided_loft.OP] = guided_loft.result_fields()
for _cut_end_action in cut_end.OPERATIONS:
    _RESULT_FIELDS[_cut_end_action] = cut_end.result_fields(_cut_end_action)
_RESULT_FIELDS[fillet_edges.OP] = (fillet_edges.RESULT, fillet_edges.REQUIRED)
_RESULT_FIELDS[fillet_radius_contract.OPERATION] = (
    fillet_radius_contract.RESULT_FIELDS, fillet_radius_contract.SUCCESS_REQUIRED,
)
_RESULT_FIELDS["feature.set-depth"] = (
    {
        "feature_id": _FEATURE_DESCRIPTOR["properties"]["feature_id"],
        "feature": _FEATURE_DESCRIPTOR,
        "mutation": _FEATURE_DEPTH_MUTATION,
        "requested_depth_mm": {"type": "number", "exclusiveMinimum": 0},
        "before_depth_mm": {"type": "number", "exclusiveMinimum": 0},
        "depth_changed": {"type": ["boolean", "null"]},
        "modification_may_have_happened": BOOL,
        "definition_after": _RESULT_FIELDS["feature.inspect"][0]["definition"],
        "measurement_before": _FEATURE_DEPTH_METRICS,
        "measurement_after": _FEATURE_DEPTH_METRICS,
        "final_state": _FEATURE_STATE,
        "rebuilt": BOOL,
        "verification": _object(
            {
                "passed": BOOL,
                "method": {
                    "enum": [
                        "guarded-equal-depth",
                        "native-blind-depth-preserved-profile-and-scope",
                    ]
                },
                "absolute_tolerance_mm": {"const": 1e-6},
            },
            ("passed", "method", "absolute_tolerance_mm"),
        ),
        "selection_checks": _object(
            {
                "preflight": _FEATURE_SELECTION_CHECK,
                "postflight": _FEATURE_SELECTION_CHECK,
            },
        ),
    },
    (
        "document",
        "feature_id",
        "feature",
        "mutation",
        "requested_depth_mm",
        "before_depth_mm",
        "depth_changed",
        "definition_after",
        "measurement_before",
        "measurement_after",
        "final_state",
        "verification",
        "selection_checks",
    ),
)


# M15 extends, rather than relaxes, the existing depth result contract.
from . import mirror_seed_depth as _mirror_depth
_MIRROR_DEPTH_FIELDS, _MIRROR_DEPTH_REQUIRED = deepcopy(_RESULT_FIELDS["feature.set-depth"])
_MIRROR_DEPTH_FIELDS.update(_mirror_depth.result_fields(_object, BOOL, _FEATURE_STATE, _FEATURE_DEPTH_METRICS))
_RESULT_FIELDS[_mirror_depth.OPERATION] = (
    _MIRROR_DEPTH_FIELDS, (*_MIRROR_DEPTH_REQUIRED, "mirror_id", "mirror_checks", "observation_may_have_changed"),
)


_CUT_FIELDS, _CUT_REQUIRED = deepcopy(_RESULT_FIELDS["feature.extrude"])
del _CUT_FIELDS["merge"]
_CUT_FIELDS["depth_mm"] = {"type": ["number", "null"]}
_CUT_FIELDS["end_condition"] = {"enum": ["blind", "through-all"]}
_CUT_FIELDS["through_all_settings"] = _object({
    "thin": BOOL, "feature_scope": BOOL, "from_type": INTEGER,
    "forward_draft": BOOL, "needs_rebuild": INTEGER,
})
_CUT_FIELDS["affected_scope"] = {"const": "all-solid-bodies"}
for _measurement_phase in ("measurement_before", "measurement_after"):
    _CUT_FIELDS[_measurement_phase] = deepcopy(
        _RESULT_FIELDS["document.measure"][0]["metrics"]
    )
_CUT_FIELDS["geometry_verification"] = _object(
    {
        "passed": BOOL,
        "method": {"const": "native-cut-definition-and-volume"},
        "actual_depth_mm": {"type": ["number", "null"]},
        "actual_reverse": BOOL,
        "native_reverse_direction": BOOL,
        "end_condition": INTEGER,
        "both_directions": BOOL,
        "volume_removed_mm3": NUMBER,
        "minimum_volume_change_mm3": NUMBER,
        "absolute_depth_tolerance_mm": {"type": ["number", "null"]},
    },
    (
        "passed",
        "method",
        "actual_depth_mm",
        "actual_reverse",
        "native_reverse_direction",
        "end_condition",
        "both_directions",
        "volume_removed_mm3",
        "minimum_volume_change_mm3",
        "absolute_depth_tolerance_mm",
    ),
)
_RESULT_FIELDS["feature.cut-extrude"] = (
    _CUT_FIELDS,
    tuple(key for key in _CUT_REQUIRED if key != "merge")
    + ("affected_scope", "measurement_before", "measurement_after"),
)


_CIRCLE_FIELDS, _CIRCLE_REQUIRED = deepcopy(_RESULT_FIELDS["sketch.rectangle"])
_CIRCLE_FIELDS["dimensions"] = _object(
    {
        "unit": {"const": "millimeter"},
        "radius": NUMBER,
        "center_x": NUMBER,
        "center_y": NUMBER,
    },
    ("unit", "radius", "center_x", "center_y"),
)
_CIRCLE_FIELDS["geometry_verification"] = _object(
    {
        "passed": BOOL,
        "method": {"const": "sketch-local-circle"},
        "segment_count": INTEGER,
        "profile_segment_count": INTEGER,
        "complete_circle": BOOL,
        "actual_radius_mm": {"type": ["number", "null"]},
        "actual_center_mm": {"anyOf": [VECTOR, {"type": "null"}]},
        "absolute_tolerance_mm": NUMBER,
    },
    (
        "passed",
        "method",
        "segment_count",
        "profile_segment_count",
        "complete_circle",
        "actual_radius_mm",
        "actual_center_mm",
        "absolute_tolerance_mm",
    ),
)
_RESULT_FIELDS["sketch.circle"] = (_CIRCLE_FIELDS, _CIRCLE_REQUIRED)


_POLYGON_VERTEX = _object({"x": NUMBER, "y": NUMBER}, ("x", "y"))
_POLYGON_VERTICES = {"type": "array", "items": _POLYGON_VERTEX, "minItems": 3, "maxItems": 64}
_POLYGON_FIELDS, _POLYGON_REQUIRED = deepcopy(_RESULT_FIELDS["sketch.rectangle"])
_POLYGON_FIELDS["dimensions"] = _object(
    {"unit": {"const": "millimeter"}, "vertices_mm": _POLYGON_VERTICES}, ("unit", "vertices_mm"))
# Native creation can fail before metadata is readable. The exact surviving
# handle remains useful on failure; successful results require all metadata.
_POLYGON_FIELDS["sketch"]["required"] = ["sketch_id"]
_POLYGON_FIELDS["geometry_verification"] = _object({
    "passed": BOOL, "method": {"const": "sketch-local-polygon-edge-cycle"},
    "segment_count": {"type": "integer", "minimum": 3, "maximum": 64},
    "vertex_count": {"type": "integer", "minimum": 3, "maximum": 64},
    "contour_count": {"const": 1}, "native_closed": {"const": True},
    "actual_vertices_mm": _POLYGON_VERTICES, "signed_area_mm2": NUMBER,
    "perimeter_mm": {"type": "number", "exclusiveMinimum": 0},
    "centroid_mm": _POLYGON_VERTEX, "absolute_tolerance_mm": {"const": TOLERANCE_MM},
}, ("passed", "method", "segment_count", "vertex_count", "contour_count", "native_closed",
    "actual_vertices_mm", "signed_area_mm2", "perimeter_mm", "centroid_mm", "absolute_tolerance_mm"))
_RESULT_FIELDS["sketch.polygon"] = (_POLYGON_FIELDS, _POLYGON_REQUIRED)

_CONTOUR_FIELDS = deepcopy(_POLYGON_FIELDS)
_CONTOUR_FIELDS.update(dimensions=contour_schemas.DIMENSIONS,
                       geometry_verification=contour_schemas.PROOF)
_RESULT_FIELDS["sketch.contour"] = (_CONTOUR_FIELDS, _POLYGON_REQUIRED)
_LOOP_FIELDS = deepcopy(_POLYGON_FIELDS)
_LOOP_FIELDS["plane"]["enum"].extend(["face", "reference"])
_LOOP_FIELDS.update(support_id={"type": "string", "pattern": "^[ef]-[a-z0-9]{6}$", "maxLength": 8},
                    support_verified=BOOL, dimensions=contour_schemas.LOOP_DIMENSIONS,
                    geometry_verification=contour_schemas.LOOP_PROOF)
_RESULT_FIELDS["sketch.loops"] = (_LOOP_FIELDS, _POLYGON_REQUIRED)

_RECTANGLE_GEOMETRY = _object(
    {
        "width_mm": {"type": "number", "exclusiveMinimum": 0},
        "height_mm": {"type": "number", "exclusiveMinimum": 0},
        "center_mm": VECTOR,
        "bounds_mm": {"type": "array", "items": NUMBER, "minItems": 4, "maxItems": 4},
        "profile_segment_count": {"const": 4},
        "construction_segment_count": {"const": 2},
        "max_abs_z_mm": {"type": "number", "minimum": 0},
    },
    (
        "width_mm",
        "height_mm",
        "center_mm",
        "bounds_mm",
        "profile_segment_count",
        "construction_segment_count",
        "max_abs_z_mm",
    ),
)
_SKETCH_ENTITY_SNAPSHOT_KEY = {
    "type": "array",
    "items": {"type": "integer", "minimum": -(2**31), "maximum": 2**31 - 1},
    "minItems": 2,
    "maxItems": 2,
}
_RECTANGLE_CENTER = _object(
    {
        "method": {"const": "sketch-local-center-relations"},
        "attached_to_both_diagonals": {"const": True},
        "fixed": BOOL,
        "native_point_id": _SKETCH_ENTITY_SNAPSHOT_KEY,
        "native_diagonal_ids": {
            "type": "array",
            "items": _SKETCH_ENTITY_SNAPSHOT_KEY,
            "minItems": 2,
            "maxItems": 2,
            "uniqueItems": True,
        },
        "identity_scope": {"const": "exact-sketch-and-entity-kind-snapshot"},
        "geometry": _RECTANGLE_GEOMETRY,
    },
    (
        "method",
        "attached_to_both_diagonals",
        "fixed",
        "native_point_id",
        "native_diagonal_ids",
        "identity_scope",
        "geometry",
    ),
)
_RESULT_FIELDS["sketch.fix-center"] = (
    {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "created": BOOL,
        "center_before": _RECTANGLE_CENTER,
        "center_in_edit": _RECTANGLE_CENTER,
        "center": _RECTANGLE_CENTER,
        "constraint_status_before": {"type": "integer", "enum": [2, 3]},
        "constraint_status": {"type": "integer", "enum": [2, 3]},
        "editing": BOOL,
        "modification_may_have_happened": {"const": True},
        "geometry_verification": _object(
            {
                "method": {"const": "sketch-local-rectangle"},
                "passed": BOOL,
                "size_matched": BOOL,
                "center_preserved": BOOL,
                "expected_width_mm": {"type": "number", "exclusiveMinimum": 0},
                "expected_height_mm": {"type": "number", "exclusiveMinimum": 0},
                "expected_center_mm": VECTOR,
                "actual": _RECTANGLE_GEOMETRY,
                "absolute_tolerance_mm": {"const": 1e-6},
            },
            (
                "method",
                "passed",
                "size_matched",
                "center_preserved",
                "expected_width_mm",
                "expected_height_mm",
                "expected_center_mm",
                "actual",
                "absolute_tolerance_mm",
            ),
        ),
    },
    (
        "document",
        "sketch_id",
        "created",
        "center_before",
        "center",
        "constraint_status_before",
        "constraint_status",
        "editing",
        "geometry_verification",
    ),
)


_DIMENSION = _object(
    {
        "dimension_id": {"type": "string", "pattern": "^m-[a-z0-9]{6}$"},
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "kind": {"const": "diameter"},
        "unit": {"const": "millimeter"},
        "value": {"type": ["number", "null"]},
        "driven_state": INTEGER,
        "read_only": BOOL,
        "configuration": STRING,
        "native_name": STRING,
    },
)
_DIMENSION_CONTROL_FIELDS = {
    "equation_control": _object(
        {
            "controlled": BOOL,
            "equation_indices": {
                "type": "array",
                "items": {"type": "integer", "minimum": 0},
            },
        },
        ("controlled", "equation_indices"),
    ),
    "design_table_controlled": BOOL,
}


def _linear_dimension(kind):
    schema = deepcopy(_DIMENSION)
    schema["properties"]["kind"] = {"const": kind}
    return schema


# Size operations also accept rectangles without the two center diagonals.
# Requiring those belongs to explicit center fixing, not size control.
_RECTANGLE_SIZE_GEOMETRY = deepcopy(_RECTANGLE_GEOMETRY)
_RECTANGLE_SIZE_GEOMETRY["properties"]["construction_segment_count"] = {
    "type": "integer",
    "minimum": 0,
}
_RECTANGLE_SIZE_VERIFICATION = deepcopy(
    _RESULT_FIELDS["sketch.fix-center"][0]["geometry_verification"]
)
_RECTANGLE_SIZE_VERIFICATION["properties"]["actual"] = _RECTANGLE_SIZE_GEOMETRY
_LINEAR_PAIR = _object({kind: _linear_dimension(kind) for kind in ("width", "height")})
def _circle_position_fields(action):
    roles = circle_position.ROLES
    geometry = _object({role: NUMBER for role in roles}, roles)
    dimensions = {}
    for role in roles:
        descriptor = {
            "kind": {"const": role}, "value": NUMBER, "unit": {"const": "millimeter"},
            "native_name": {"type": "string", "minLength": 1}, "read_only": BOOL,
            "driven_state": {"const": 2}, "configuration": {"type": "string", "minLength": 1},
        }
        dimensions[role] = _object(descriptor, tuple(descriptor))
    fields = {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "dimensions": _object(dimensions, roles), "geometry_mm": geometry,
        "configuration": STRING, "update_stamp": INTEGER, "metrics": _FEATURE_DEPTH_METRICS,
    }
    if action != circle_position.DISCOVER:
        fields.update(before_mm=geometry, modification_may_have_happened={"const": True})
    if action == circle_position.MOVE:
        fields.update(axis={"enum": ["x", "y"]}, value_mm=NUMBER,
                      native_status={"type": ["integer", "boolean", "null"]},
                      rebuilt=BOOL, needs_rebuild=INTEGER, diagnostics=DIAGNOSTICS)
    required = ("document", "session_id", *fields)
    if action == circle_position.CREATE:
        fields["created"] = _object({role: dimensions[role] for role in roles[1:]})
        fields["cleanup_errors"] = {"type": "array", "items": _object(
            {"stage": STRING, "message": STRING}, ("stage", "message"))}
        required += ("created",)
    return fields, required


for _position_action in circle_position.OPERATIONS:
    _RESULT_FIELDS[_position_action] = _circle_position_fields(_position_action)


_RESULT_FIELDS["sketch.dimension-rectangle"] = (
    {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "dimensions": _LINEAR_PAIR,
        "native_status": _object({"width": INTEGER, "height": INTEGER}),
        "geometry_before": _RECTANGLE_SIZE_GEOMETRY,
        "steps": _object(
            {kind: _RECTANGLE_SIZE_VERIFICATION for kind in ("width", "height")}
        ),
        "geometry_verification": _RECTANGLE_SIZE_VERIFICATION,
        "constraint_status": INTEGER,
        "editing": BOOL,
        "modification_may_have_happened": {"const": True},
    },
    (
        "document",
        "sketch_id",
        "dimensions",
        "native_status",
        "geometry_before",
        "steps",
        "geometry_verification",
        "constraint_status",
        "editing",
    ),
)
_CONSTRAINT_BASE = (*sketch_constraints.REQUIRED, "attempted", "may_have_changed", "cleanup_errors",
                    "before_update_stamp")
_RESULT_FIELDS[sketch_constraints.OP] = (
    dict(sketch_constraints.PARAMS, dimension_id=point_distance.ID, attempted=BOOL, may_have_changed=BOOL, cleanup_errors=STRING_LIST,
         before_update_stamp={"type": "integer", "minimum": 0}, geometry_unchanged=BOOL, rebuilt=BOOL,
         native_type={"type": "integer"}, constraint_status={"type": "integer"},
         relations_before={"type": "integer", "minimum": 0, "maximum": 256},
         relations_after={"type": "integer", "minimum": 0, "maximum": 256},
         selection_counts={"type": "array", "items": INTEGER, "minItems": 2, "maxItems": 2},
         **{field: {"type": "array", "items": INTEGER, "maxItems": 3}
            for field in ("selection_marks", "selection_types", "deselect_status")},
         driver_name=STRING, actual_mm=NUMBER, **sketch_constraints.FORCE_FIELDS),
    ("document", "session_id", *_CONSTRAINT_BASE, "geometry_unchanged", "rebuilt",
     "native_type", "constraint_status", "relations_before", "relations_after"),
)
_LINK_FIELDS = {
    "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
    "segment_ids": dict(type="array", minItems=2, maxItems=16, uniqueItems=True, items=_SKETCH_ELEMENT_ID),
    "mode": {"type": "string", "enum": ["create", "set"]},
    "from_mm": NUMBER, "diameter_mm": NUMBER, "attempted": BOOL, "may_have_changed": BOOL,
    "added_pairs": {"type": "integer", "minimum": 0, "maximum": 15},
    "setter_attempted": BOOL, "cleanup_errors": STRING_LIST,
    "native_name": STRING, "configuration": STRING, "rebuilt": BOOL,
    "centers_mm": dict(type="array", minItems=2, maxItems=16,
                       items=dict(type="array", minItems=2, maxItems=2, items=NUMBER)),
    "diameters_mm": dict(type="array", minItems=2, maxItems=16, items=NUMBER),
}
_RESULT_FIELDS[segment_edit.OP] = (segment_edit.RESULT, segment_edit.SUCCESS)
_RESULT_FIELDS["sketch.link-diameter"] = (
    dict(_LINK_FIELDS, profile_id=_MATERIAL_PROFILE["properties"]["profile_id"],
         before_update_stamp={"type": "integer", "minimum": 0},
         final_update_stamp={"type": "integer", "minimum": 0},
         verified_profile_count={"type": "integer", "minimum": 1, "maximum": 16},
         other_circle_count={"type": "integer", "minimum": 0, "maximum": 254}),
    ("document", "session_id", *_LINK_FIELDS),
)
_PITCH_AXES = dict(type="array", maxItems=2, uniqueItems=True, items={"type": "string", "enum": ["x", "y"]})
_PITCH_FIELDS = {
    "sketch_id": _LINK_FIELDS["sketch_id"], "anchor_id": _SKETCH_ELEMENT_ID,
    "from_x_mm": NUMBER, "from_y_mm": NUMBER, "pitch_x_mm": NUMBER, "pitch_y_mm": NUMBER,
    "may_have_changed": BOOL, "cleanup_errors": STRING_LIST, "configuration": STRING,
    "attempted_axes": _PITCH_AXES, "completed_axes": _PITCH_AXES,
    "drivers": dict(type="array", minItems=2, maxItems=2, uniqueItems=True, items=STRING),
    "diameter_mm": {"type": "number", "exclusiveMinimum": 0},
    "centers_mm": dict(_LINK_FIELDS["centers_mm"], minItems=4, maxItems=4),
}
_RESULT_FIELDS["sketch.set-pitch"] = (_PITCH_FIELDS, ("document", "session_id", *_PITCH_FIELDS))
_GRID_FIELDS = {k: v for k, v in _PITCH_FIELDS.items()
                if k not in ("from_x_mm", "from_y_mm", "attempted_axes", "completed_axes")}
_GRID_FIELDS.update({k: {"type": "integer", "minimum": 0, "maximum": 4}
                     for k in ("added_alignments", "added_dimensions")})
_RESULT_FIELDS["sketch.dimension-pitch"] = (_GRID_FIELDS, ("document", "session_id", *_GRID_FIELDS))
_GRID_STEPS = dict(type="array", maxItems=5, uniqueItems=True, items={"type": "string", "enum": [
    "width", "center_x", "height", "center_y", "diameter"]})
_SET_GRID_FIELDS = {k: v for k, v in _PITCH_FIELDS.items() if k not in ("attempted_axes", "completed_axes")}
_SET_GRID_FIELDS.update(
    attempted_steps=_GRID_STEPS, completed_steps=_GRID_STEPS, from_diameter_mm=NUMBER,
    measured_diameter_mm=NUMBER, original_center_mm=dict(type="array", minItems=2, maxItems=2, items=NUMBER),
    drivers=dict(type="array", minItems=5, maxItems=5, uniqueItems=True, items=STRING))
_RESULT_FIELDS["sketch.set-grid"] = (_SET_GRID_FIELDS, ("document", "session_id", *_SET_GRID_FIELDS))
_RESULT_FIELDS["sketch.dimension-diameter"] = (
    {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "diameter_mm": NUMBER,
        "dimension": _DIMENSION,
        "native_status": INTEGER,
        "geometry_verification": deepcopy(_CIRCLE_FIELDS["geometry_verification"]),
        "constraint_status": INTEGER,
        "editing": BOOL,
    },
    (
        "document",
        "sketch_id",
        "dimension",
        "native_status",
        "geometry_verification",
        "constraint_status",
        "editing",
    ),
)
_RESULT_FIELDS["dimension.inspect"] = (
    {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "dimension": _DIMENSION,
        "geometry_verification": deepcopy(_CIRCLE_FIELDS["geometry_verification"]),
        "constraint_status": INTEGER,
        "editing": BOOL,
        **_DIMENSION_CONTROL_FIELDS,
    },
    (
        "document",
        "dimension",
        "geometry_verification",
        "constraint_status",
        "editing",
        "equation_control",
        "design_table_controlled",
    ),
)
_DIMENSION_DISCOVERY_STATE = _object(
    {
        "update_stamp": INTEGER,
        "configuration": {"type": "string", "minLength": 1, "pattern": r"\S"},
        "editing": BOOL,
    },
    ("update_stamp", "configuration", "editing"),
)
_LINEAR_INSPECT_GEOMETRY = _object(
    {
        "method": {"const": "sketch-local-rectangle"},
        "passed": BOOL,
        "dimension_kind": {"enum": ["width", "height"]},
        "expected_value_mm": {"type": "number", "exclusiveMinimum": 0},
        "actual_width_mm": {"type": "number", "exclusiveMinimum": 0},
        "actual_height_mm": {"type": "number", "exclusiveMinimum": 0},
        "actual_center_mm": VECTOR,
        "bounds_mm": _RECTANGLE_SIZE_GEOMETRY["properties"]["bounds_mm"],
        "profile_segment_count": {"const": 4},
        "construction_segment_count": {"type": "integer", "minimum": 0},
        "max_abs_z_mm": {"type": "number", "minimum": 0},
        "absolute_tolerance_mm": {"const": 1e-6},
    },
    (
        "method",
        "passed",
        "dimension_kind",
        "expected_value_mm",
        "actual_width_mm",
        "actual_height_mm",
        "actual_center_mm",
        "bounds_mm",
        "profile_segment_count",
        "construction_segment_count",
        "max_abs_z_mm",
        "absolute_tolerance_mm",
    ),
)
_LINEAR_OBSERVATION = _object(
    {
        "before": _DIMENSION_DISCOVERY_STATE,
        "after": _DIMENSION_DISCOVERY_STATE,
        "configuration_matched": BOOL,
        "unchanged": BOOL,
    }
)
_RESULT_FIELDS["dimension.discover-diameter"] = (
    {
        **deepcopy(_RESULT_FIELDS["dimension.inspect"][0]),
        "observation": _object(
            {
                "before": _DIMENSION_DISCOVERY_STATE,
                "after": _DIMENSION_DISCOVERY_STATE,
                "configuration_matched": BOOL,
                "unchanged": BOOL,
            }
        ),
    },
    _RESULT_FIELDS["dimension.inspect"][1] + ("sketch_id", "observation"),
)
_RESULT_FIELDS["dimension.discover-rectangle"] = (
    {
        "preflight": _object({
            "target_width_mm": {"type": "number", "exclusiveMinimum": 0.000002},
            "target_height_mm": {"type": "number", "exclusiveMinimum": 0.000002},
            "solver_verified": {"const": False},
        }, ("target_width_mm", "target_height_mm", "solver_verified")),
        "width_only": {"const": True},
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "dimensions": _LINEAR_PAIR,
        "geometry_verification": _RECTANGLE_SIZE_VERIFICATION,
        "constraint_status": INTEGER,
        "editing": BOOL,
        "observation": _LINEAR_OBSERVATION,
    },
    (
        "document",
        "sketch_id",
        "dimensions",
        "geometry_verification",
        "constraint_status",
        "editing",
        "observation",
        "inspections",
    ),
)
_RESULT_FIELDS["dimension.set"] = (
    {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "dimension": _DIMENSION,
        "value_mm": NUMBER,
        "before_value_mm": {"type": ["number", "null"]},
        "native_status": INTEGER,
        "geometry_verification": deepcopy(_CIRCLE_FIELDS["geometry_verification"]),
        "constraint_status": INTEGER,
        "editing": BOOL,
        "rebuilt": BOOL,
        "needs_rebuild": INTEGER,
        "diagnostics": DIAGNOSTICS,
        "downstream": _object(
            {
                "applicable": BOOL,
                **{
                    field: {
                        "anyOf": [
                            deepcopy(_RESULT_FIELDS["document.measure"][0]["metrics"]),
                            {"type": "null"},
                        ]
                    }
                    for field in ("measurement_before", "measurement_after")
                },
            },
            ("applicable", "measurement_before", "measurement_after"),
        ),
        **_DIMENSION_CONTROL_FIELDS,
    },
    (
        "document",
        "dimension",
        "value_mm",
        "before_value_mm",
        "native_status",
        "geometry_verification",
        "constraint_status",
        "editing",
        "rebuilt",
        "needs_rebuild",
        "diagnostics",
        "downstream",
        "equation_control",
        "design_table_controlled",
    ),
)


_RESULT_FIELDS.update(entity_result_fields())
from .assembly_target_contracts import result_fields as assembly_target_result_fields
_RESULT_FIELDS.update(assembly_target_result_fields())
from . import assembly_pose, drawing_dimension, drawing_view, drawing_sheet_edits, boolean_subtract, projected_view
from . import face_circle
_RESULT_FIELDS[face_circle.OP] = (
    {**face_circle.PARAMS, "center_sketch_mm": face_circle.POINT,
     "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$", "maxLength": 8},
     "support_verified": BOOL, "update_stamp": {"type": "integer", "minimum": 0},
     "mutation": _object({"attempted": BOOL, "may_have_changed": BOOL}, ("attempted", "may_have_changed")),
     "cleanup_errors": STRING_LIST},
    ("document", "session_id", *face_circle.PARAMS, "center_sketch_mm", "sketch_id", "support_verified", "update_stamp"))

from . import reference_planes
_RESULT_FIELDS.update(reference_planes.result_fields())
_RESULT_FIELDS.update(projected_view.result_fields())
_RESULT_FIELDS.update(boolean_subtract.result_fields())
_RESULT_FIELDS.update(drawing_sheet_edits.result_fields())
_RESULT_FIELDS.update(drawing_dimension.result_fields())
_RESULT_FIELDS.update(drawing_view.result_fields())
_RESULT_FIELDS.update(assembly_pose.result_fields())
from .assembly_mate_contracts import (
    CREATE as ASSEMBLY_MATE_CREATE, TARGETS as ASSEMBLY_MATE_TARGETS, OPERATION as ASSEMBLY_MATE_LIST,
    EDIT as ASSEMBLY_MATE_EDIT, DELETE as ASSEMBLY_MATE_DELETE, CONFIGURATIONS as ASSEMBLY_MATE_CONFIGURATIONS,
    configuration_result_fields as assembly_mate_configuration_result_fields,
    creation_result_fields as assembly_mate_creation_result_fields, result_fields as assembly_mate_result_fields,
    edit_delete_result_fields as assembly_mate_edit_delete_result_fields,
)
from .assembly_mate_contracts import (
    SUPPRESS as ASSEMBLY_MATE_SUPPRESS, SUPPRESSION_TARGETS as ASSEMBLY_MATE_SUPPRESSION_TARGETS,
    suppression_result_fields, validate_suppression_result,
)
_RESULT_FIELDS.update(suppression_result_fields())
_RESULT_FIELDS[ASSEMBLY_MATE_LIST] = assembly_mate_result_fields()
_RESULT_FIELDS[ASSEMBLY_MATE_CONFIGURATIONS] = assembly_mate_configuration_result_fields()
_RESULT_FIELDS.update(assembly_mate_creation_result_fields())
_RESULT_FIELDS.update(assembly_mate_edit_delete_result_fields())
from .topology_references import reference_result_fields
from .entity_contracts import _ENTITY, _OBSERVATION
_RESULT_FIELDS.update(reference_result_fields(_ENTITY, _OBSERVATION))
from . import assembly_reference_contracts, edge_page, face_trace, multibody_reference_contracts, surface_page

_RESULT_FIELDS[face_trace.OP] = face_trace.result_fields()

_RESULT_FIELDS[edge_page.OP] = (
    {**edge_page.FIELDS, **edge_page.EXTRA}, ("document", *edge_page.FIELDS),
)

_RESULT_FIELDS[surface_page.OP] = (
    {**surface_page.FIELDS, "next_cursor": surface_page.CURSOR, "page_samples": surface_page.PAGE_SAMPLES,
     "region_mm": surface_page.REGION, "region_checks": surface_page.REGION_CHECKS,
     "matched_offsets": surface_page.MATCHED_OFFSETS, "small_face_mm2": surface_page.AREA_LIMIT,
     "small_face_offsets": surface_page.MATCHED_OFFSETS, "tessellation": surface_page.TESSELLATION},
    ("document", *(k for k in surface_page.FIELDS if k != "faces")),
)

_RESULT_FIELDS.update(multibody_reference_contracts.result_fields())
_RESULT_FIELDS["entity.counts"] = multibody_reference_contracts.count_fields()
_RESULT_FIELDS["entity.surfaces"] = multibody_reference_contracts.surface_fields()
_RESULT_FIELDS["entity.closest-points"] = multibody_reference_contracts.closest_fields()
_RESULT_FIELDS.update(assembly_reference_contracts.result_fields())
from . import scan_preflight
_RESULT_FIELDS[scan_preflight.OP] = (scan_preflight.FIELDS, ("document", *scan_preflight.FIELDS))
from . import assembly_motion_contract as motion_contract
_RESULT_FIELDS[motion_contract.SOLIDS] = (
    {**motion_contract.FIELDS, **motion_contract.SOLID_OPTIONS, **motion_contract.PLACEMENTS,
     "peer_placement": motion_contract.PLACEMENT,
     "samples": {**motion_contract.FIELDS["samples"], "items": motion_contract.SOLID_SAMPLE},
     **motion_contract.COUPLED, **motion_contract.DRIVER_ANGLES, **motion_contract.SOLID_VOLUMES,
     **motion_contract.ADAPTIVE_RESULT, **motion_contract.DISTANCE_RESULT,
     "profile": {"type": "string", "enum": [motion_contract.SOLID_PROFILE]}},
    ("document", *motion_contract.FIELDS, *motion_contract.SECOND_SOURCE, *motion_contract.ROLES,
     *motion_contract.MOTION, *motion_contract.PLACEMENTS, *motion_contract.SOLID_VOLUMES))
_RESULT_FIELDS[motion_contract.OP] = (
    {**motion_contract.FIELDS, **motion_contract.OPTIONS, **motion_contract.GAP_FIELDS, **motion_contract.PLACEMENTS,
     **motion_contract.COUPLED},
    ("document", *motion_contract.FIELDS))

from . import experiments, volume_diff
_EXPERIMENT_FIELDS = {"request_sha256": experiments.SHA, "completed": STRING_LIST, "cleanup_errors": STRING_LIST}
_ACTIVATION_POSTCONDITIONS = {
    "revision": {"const": experiments.ACTIVATION_REVISION}, "configuration": experiments.TEXT,
    "source_stamp": INTEGER, "copy_stamp": INTEGER, "source_modified": BOOL, "copy_modified": {"const": False},
    **{k: {"const": True} for k in experiments.POSTCONDITIONS},
}
_ACTIVATION_RECEIPT = _object({
    "attempted": BOOL, "status": {"type": ["integer", "null"]}, "status_returned": BOOL,
    "verified_by": {"enum": ["already-active", "native-status", "hidden-pair-postconditions", "unverified"]},
    "postconditions": _object(_ACTIVATION_POSTCONDITIONS, tuple(_ACTIVATION_POSTCONDITIONS)),
}, ("attempted", "status", "status_returned", "verified_by"))
_TRIAL_FIELDS = {
    "activation": _ACTIVATION_RECEIPT,
    **_EXPERIMENT_FIELDS, "snapshot_sha256": experiments.SHA,
    "save_attempted": BOOL, "api_saved": BOOL, "save_errors": {"type": "integer"},
    "save_warnings": {"type": "integer"}, "copy_attempted": BOOL, "discarded": BOOL, "source_unchanged": BOOL,
    **{k: volume_diff.FIELDS[k] for k in experiments.METRICS},
}
_REPLAY_FIELDS = {**_EXPERIMENT_FIELDS, "ticket_consumed": BOOL, "attempted": BOOL,
                  "may_have_changed": BOOL, "volume_mm3": volume_diff.NONNEGATIVE}
_RESULT_FIELDS[experiments.PREVIEW] = (
    {**_TRIAL_FIELDS, **experiments.DIMENSION_RECEIPT, "preview_id": experiments.TOKEN}, ("document", "session_id", *_TRIAL_FIELDS))
_RESULT_FIELDS[experiments.APPLY] = (
    {**_REPLAY_FIELDS, **experiments.DIMENSION_RECEIPT, "trial_difference_mm3": volume_diff.NONNEGATIVE},
    ("document", "session_id", *_REPLAY_FIELDS))
_PREVIEW_METRICS = ("added_mm3", "removed_mm3", "net_mm3", "intersection_mm3")
_PREVIEW_FIELDS = {
    "source_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
    "completed": STRING_LIST, "cleanup_errors": STRING_LIST, "copy_attempted": BOOL,
    "discarded": BOOL, "source_unchanged": BOOL,
    **{k: volume_diff.FIELDS[k] for k in _PREVIEW_METRICS},
}
_RESULT_FIELDS[parametric_edits.PREVIEW] = (
    {**_PREVIEW_FIELDS, "preview_id": parametric_edits.PREVIEW_ID}, ("document", *_PREVIEW_FIELDS))
_RESULT_FIELDS[volume_diff.OP] = (
    {**volume_diff.FIELDS, **volume_diff.ROTATION, **volume_diff.ORDER,
     "reverse_intersections": volume_diff.FIELDS["intersections"]}, ("document", *volume_diff.FIELDS))
from . import sample_comparison
_RESULT_FIELDS[sample_comparison.OP] = (
    {**sample_comparison.FIELDS, **sample_comparison.PAIRING, **sample_comparison.COVERAGE_OPTION,
     **sample_comparison.COVERAGE, **sample_comparison.PAIR_REPORT}, ("document", *sample_comparison.FIELDS))


def _edge_feature_fields(size_field, shape_fields):
    return (
        {
            "entity_id": {"type": "string", "pattern": "^e-[a-z0-9]{6}$"},
            size_field: {"type": "number", "exclusiveMinimum": 0},
            "mutation": _object({key: BOOL for key in
                                 ("attempted", "creation_returned", "may_have_changed")},
                                ("attempted", "creation_returned", "may_have_changed")),
            "feature": _object({"name": STRING, "type": STRING,
                                "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"}}),
            "verification": _object({
                "passed": BOOL,
                size_field: {"type": "number", "exclusiveMinimum": 0},
                "edge_count": INTEGER,
                **shape_fields,
                "tangent_propagation": BOOL,
            }),
            "rebuilt": BOOL,
            "diagnostics": DIAGNOSTICS,
            "bodies": {"type": "integer", "minimum": 0},
            "before_volume_mm3": {"type": "number", "exclusiveMinimum": 0},
            "after_volume_mm3": {"type": "number", "exclusiveMinimum": 0},
            "cleanup_errors": {"type": "array", "items": _object(
                {"stage": STRING, "error": STRING}, ("stage", "error"))},
        },
        ("entity_id", size_field, "mutation", "feature", "verification", "rebuilt",
         "diagnostics", "bodies", "before_volume_mm3", "after_volume_mm3", "cleanup_errors"),
    )


_RESULT_FIELDS["feature.fillet"] = _edge_feature_fields("radius_mm", {"profile": {"const": "circular"}})
_RESULT_FIELDS["feature.fillet"][0].update(
    references=fillet_radius_contract.EDIT_REFERENCES, second_entity_id={"type": "string", "pattern": "^e-[a-z0-9]{6}$"})
_RESULT_FIELDS["feature.chamfer"] = _edge_feature_fields("distance_mm", {
    "target": {"enum": [hub_chamfer.TARGET, flange_chamfer.TARGET, cylinder_chamfer.TARGET, cylinder_chamfer.SECOND_TARGET]},
    "outer_radius_mm": {"type": "number", "exclusiveMinimum": 2},
    "bore_radius_mm": {"type": "number", "minimum": 0},
    "length_mm": {"type": "number", "exclusiveMinimum": 2},
    "angle_deg": {"type": "number", "exclusiveMinimum": 0},
    "second_distance_mm": {"type": "number", "exclusiveMinimum": 0},
})

_SHELL_MUTATION = ("attempted", "may_have_changed", "feature_identified")
_SHELL_PROOF = {
    "thickness_mm": NUMBER,
    "direction": {"const": "inward"},
    "removed_faces": {"const": 1},
    "multiple_thickness_faces": {"const": 0},
    "opening_face_verified": {"const": True},
    "rim_loop_count": {"const": 2},
    "solid_body_count": {"const": 1},
}
_SHELL_FIELDS = {
    "entity_id": {"type": "string", "pattern": "^e-[a-z0-9]{6}$"},
    "thickness_mm": {"type": "number", "minimum": 2, "maximum": 2},
    "mutation": _object({key: BOOL for key in _SHELL_MUTATION}, _SHELL_MUTATION),
    "feature": _object({"name": STRING, "type": STRING,
                        "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"}}),
    "verification": _object(_SHELL_PROOF, tuple(_SHELL_PROOF)),
    "diagnostics": DIAGNOSTICS,
    "before_volume_mm3": NUMBER,
    "after_volume_mm3": NUMBER,
    "cleanup_errors": {"type": "array", "items": _object(
        {"stage": STRING, "error": STRING}, ("stage", "error"))},
}
_RESULT_FIELDS["feature.shell"] = (_SHELL_FIELDS, tuple(_SHELL_FIELDS))
_RESULT_FIELDS[shell_edit.EDIT] = (shell_edit.fields(), tuple(shell_edit.fields()))
_SHELL_INSPECT_FIELDS = {key: value for key, value in shell_edit.fields().items()
                         if key not in ("feature_id", "thickness_mm", "before_volume_mm3")}
_RESULT_FIELDS[shell_edit.INSPECT] = (_SHELL_INSPECT_FIELDS, tuple(_SHELL_INSPECT_FIELDS))
_SHELL_VERIFY_FIELDS = {**_SHELL_INSPECT_FIELDS, **shell_edit.verify_fields()}
_RESULT_FIELDS[shell_edit.VERIFY] = (_SHELL_VERIFY_FIELDS, tuple(_SHELL_VERIFY_FIELDS))


_PATTERN_MUTATION = ("attempted", "creation_returned", "may_have_changed")
_PROFILE_BASE = ("session_id", "sketch_id", "profile_id", "depth_mm", "reverse", "before_update_stamp",
                 "selection_attempted", "selection_verified", "mutation", "stage", "cleanup_errors")
_PROFILE_PROOF = {
    "passed": BOOL, "method": {"const": "native-profile-solid"},
    "actual_depth_mm": NUMBER, "actual_reverse": BOOL,
    "outer_segment_count": {"type": "integer", "minimum": 2, "maximum": 64},
    "solid_body_count": {"const": 1}, "hole_count": {"type": "integer", "minimum": 0, "maximum": 16},
    "face_count": {"type": "integer", "minimum": 4, "maximum": 2048},
    "volume_mm3": {"type": "number", "exclusiveMinimum": 0},
    "area_mm2": {"type": "number", "exclusiveMinimum": 0},
}
_PROFILE_STOCK = {
    "before_face_count": {"type": "integer", "minimum": 1, "maximum": 2048},
    "before_volume_mm3": {"type": "number", "exclusiveMinimum": 0},
    "before_area_mm2": {"type": "number", "exclusiveMinimum": 0},
}
_RESULT_FIELDS["feature.extrude-profile"] = (
    {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$", "maxLength": 8},
        "profile_id": _MATERIAL_PROFILE["properties"]["profile_id"],
        "depth_mm": {"type": "number", "exclusiveMinimum": 2*TOLERANCE_MM, "maximum": 1e6},
        "reverse": BOOL, "profile": _MATERIAL_PROFILE, "plane": {"enum": [*STANDARD_REVOLVE_FRAMES, "sketch"]},
        "material": {"enum": ["add", "cut"]}, "support_distance_mm": {"type": "number", "minimum": 0},
        "before_update_stamp": {"type": "integer", "minimum": 0},
        "final_update_stamp": {"type": "integer", "minimum": 0},
        "stage": {"enum": ["preflight", "selection", "create", "verification", "complete"]},
        "selection_attempted": BOOL, "selection_verified": BOOL,
        "selected_contour_count": {"type": "integer", "minimum": 1, "maximum": 17},
        "mutation": _object({key: BOOL for key in _PATTERN_MUTATION}, _PATTERN_MUTATION),
        "feature": _object(_FEATURE_DESCRIPTOR["properties"], ("name", "type", "native_type", "kind")),
        "definition": _object({**_FEATURE_DEFINITION_FIELDS, "merge": BOOL, "feature_scope": BOOL},
                              _FEATURE_DEFINITION_FIELDS),
        "rebuilt": BOOL, "diagnostics": DIAGNOSTICS,
        "geometry_verification": _object({**_PROFILE_PROOF, **_PROFILE_STOCK}, _PROFILE_PROOF),
        "cleanup_errors": {"type": "array", "items": STRING},
    },
    ("document", "profile", "plane", "selected_contour_count", "feature", "definition", "rebuilt",
     "diagnostics", "geometry_verification", "final_update_stamp"),
)
_PATTERN_VERIFICATION = ("passed", "seed_matches", "direction_matches", "pitch_mm",
                         "total_instances", "hole_centers_x_mm")
_PATTERN_FIELDS = {
    "entity_id": {"type": "string", "pattern": "^e-[a-z0-9]{6}$"},
    "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"},
    "pitch_mm": {"type": "number", "enum": list(linear_pattern.PITCHES_MM)},
    "total_instances": {"const": 3},
    "mutation": _object({key: BOOL for key in _PATTERN_MUTATION}, _PATTERN_MUTATION),
    "feature": _object({"name": STRING, "type": STRING,
                        "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"}}),
    "verification": _object({
        **{key: {"const": True} for key in _PATTERN_VERIFICATION[:3]},
        "pitch_mm": {"type": "number", "enum": list(linear_pattern.PITCHES_MM)},
        "total_instances": {"const": 3},
        "hole_centers_x_mm": {"type": "array", "minItems": 3, "maxItems": 3, "items": NUMBER},
    }, _PATTERN_VERIFICATION),
    "rebuilt": BOOL,
    "diagnostics": DIAGNOSTICS,
    "before_volume_mm3": NUMBER,
    "after_volume_mm3": NUMBER,
    "cleanup_errors": {"type": "array", "items": _object(
        {"stage": STRING, "error": STRING}, ("stage", "error"))},
}
_RESULT_FIELDS["feature.linear-pattern"] = (
    {**_PATTERN_FIELDS, "references": linear_pattern_edit.REFERENCES}, tuple(_PATTERN_FIELDS))
_CIRCULAR_VERIFICATION = ("passed", "seed_matches", "axis_matches", "pitch_deg",
                          "total_instances", "hole_centers_xy_mm")
_CIRCULAR_PITCH = {"type": "number", "enum": [pitch for pitch, _ in CIRCULAR_PATTERN_PAIRS]}
_CIRCULAR_COUNT = {"type": "integer", "enum": sorted({count for _, count in CIRCULAR_PATTERN_PAIRS})}
_CIRCULAR_FIELDS = {
    **{key: value for key, value in _PATTERN_FIELDS.items() if key not in ("pitch_mm", "verification")},
    "pitch_deg": _CIRCULAR_PITCH,
    "total_instances": _CIRCULAR_COUNT,
    "verification": _object({
        **{key: {"const": True} for key in _CIRCULAR_VERIFICATION[:3]},
        "pitch_deg": _CIRCULAR_PITCH,
        "total_instances": _CIRCULAR_COUNT,
        "hole_centers_xy_mm": {"type": "array", "minItems": 2, "maxItems": 3, "items": {
            "type": "array", "minItems": 2, "maxItems": 2, "items": NUMBER,
        }},
    }, _CIRCULAR_VERIFICATION),
}
_RESULT_FIELDS["feature.circular-pattern"] = (_CIRCULAR_FIELDS, tuple(_CIRCULAR_FIELDS))

_RADIAL_FIELDS = {
    **radial_pattern.PARAMETERS, "feature_id": radial_pattern.FEATURE,
    "mutation": _object(dict.fromkeys(radial_pattern.FLAGS, BOOL), radial_pattern.FLAGS),
    "verification": _object({**radial_pattern.PROOF, **radial_pattern.PROOF_OPTIONS,
                              "simple_hole": radial_pattern.SIMPLE_HOLE,
                              "chamfer": radial_pattern.CHAMFER, "fillet": radial_pattern.FILLET}, tuple(radial_pattern.PROOF)),
    **{key: _PATTERN_FIELDS[key] for key in (
        "cleanup_errors", "before_volume_mm3", "after_volume_mm3", "rebuilt", "diagnostics")},
}
_RADIAL_FIELDS["verification"] = {"oneOf": [
    _RADIAL_FIELDS["verification"], radial_pattern.combo_pattern.PROOF,
]}
for _radial in radial_pattern.OPERATIONS:
    _fields = {**_RADIAL_FIELDS, **radial_pattern.OPTIONS}
    if _radial == radial_pattern.CREATE:
        _fields["simple_hole_id"] = radial_pattern.FEATURE
    _RESULT_FIELDS[_radial] = (_fields, ("document", *_RADIAL_FIELDS))

_FULL_FIELDS = {
    **{k: v for k, v in _PATTERN_FIELDS.items() if k not in ("pitch_mm", "verification")},
    "total_instances": full_circle.COUNT,
    "verification": {"oneOf": [_object(fields, tuple(fields))
                               for fields in (full_circle.PROOF, full_circle.UV_PROOF)]},
}
_RESULT_FIELDS[full_circle.OP] = (dict(_FULL_FIELDS, principal_axis=full_circle.AXIS), tuple(_FULL_FIELDS))
_LIFECYCLE_FIELDS = {
    **lifecycle.PARAMS,
    "mutation": _object({k: BOOL for k in lifecycle.FLAGS}, lifecycle.FLAGS),
    "cleanup_errors": _PATTERN_FIELDS["cleanup_errors"],
    "before_state": {"enum": ["active", "suppressed"]},
    "after_state": {"enum": ["active", "suppressed", "deleted"]},
    "dependent_names": {"type": "array", "items": STRING},
    "parent_names": {"type": "array", "items": STRING},
}
_RESULT_FIELDS[lifecycle.OP] = (dict(_LIFECYCLE_FIELDS, confirm_delete=lifecycle.CONFIRM),
                                tuple(_LIFECYCLE_FIELDS))

_COUNT_FIELDS = {
    **{k: v for k, v in _FULL_FIELDS.items() if k not in ("entity_id", "feature")},
    "expected_instances": full_circle.COUNT,
    "mutation": _object({k: BOOL for k in circle_count.MUTATION}, circle_count.MUTATION),
}
_RESULT_FIELDS[circle_count.OP] = (dict(_COUNT_FIELDS, reopen_sha256=circle_count.DIGEST,
                                              principal_axis=full_circle.AXIS), tuple(_COUNT_FIELDS))

_MIRROR_VERIFICATION = {
    **{key: {"const": True} for key in ("passed", "seed_matches", "plane_matches", "neighbors_preserved")},
    "geometry_pattern": {"const": False},
    "body_count": {"const": 1},
    "hole_centers_x_mm": {"type": "array", "minItems": 2, "maxItems": 2, "items": NUMBER},
}
_MIRROR_FIELDS = {
    **{key: _PATTERN_FIELDS[key] for key in ("feature_id", "feature", "mutation", "rebuilt", "diagnostics",
                                           "before_volume_mm3", "after_volume_mm3", "cleanup_errors")},
    "plane": {"const": "right"},
    "definition": _object({"plane_type": INTEGER, "plane_matches": BOOL,
                           "seed_count": INTEGER, "seed_matches": BOOL, "geometry_pattern": BOOL}),
    "verification": _object(_MIRROR_VERIFICATION, tuple(_MIRROR_VERIFICATION)),
}
_RESULT_FIELDS["feature.mirror"] = (_MIRROR_FIELDS, tuple(_MIRROR_FIELDS))




_REVOLVE_CLEANUP = {"type": "array", "items": _object({"stage": STRING, "error": STRING}, ("stage", "error"))}
_REVOLVE_COORDINATES = {"type": "array", "minItems": 4, "maxItems": 4, "items": NUMBER}
_SWEEP_MUTATION_KEYS = ("attempted", "creation_returned", "may_have_changed")
_SWEEP_DEFINITION = {
    "profile_matches": {"const": True},
    "path_matches": {"const": True},
    "CircularProfile": {"const": False},
    "ThinFeature": {"const": False},
    "Direction": {"enum": [-1, 0]},
    "guide_count": {"const": 0},
}
_RESULT_FIELDS["feature.sweep"] = (
    {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "path_sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "mutation": _object({key: BOOL for key in _SWEEP_MUTATION_KEYS}, _SWEEP_MUTATION_KEYS),
        "cleanup_errors": _REVOLVE_CLEANUP,
        "feature": _object({"name": STRING, "type": STRING,
                            "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"}}),
        "definition": _object({**_SWEEP_DEFINITION, "profile_matches": BOOL, "path_matches": BOOL}),
        "metrics": _FEATURE_DEPTH_METRICS,
        "diagnostics": DIAGNOSTICS,
    },
    ("document", "sketch_id", "path_sketch_id", "mutation", "cleanup_errors",
     "feature", "definition", "metrics", "diagnostics"),
)

_RESULT_FIELDS[sweep_cut.OPERATION] = sweep_cut.result_fields()

_RESULT_FIELDS[WELDMENT_OPERATION] = (
    {
        "mutation": _RESULT_FIELDS["feature.sweep"][0]["mutation"],
        "cleanup_errors": _REVOLVE_CLEANUP,
        "feature": _RESULT_FIELDS["feature.sweep"][0]["feature"],
        "profile": _object({
            "file": {"const": PROFILE_FILE},
            "configuration": {"const": PROFILE_CONFIGURATION},
            "sha256": {"const": PROFILE_SHA256},
        }, ("file", "configuration", "sha256")),
        "path_length_mm": {"const": PATH_LENGTH_MM},
        "solid_bodies": {"const": 1},
        "configurations": _object(
            {"original": STRING, "as_machined": STRING, "as_welded": STRING},
            ("original", "as_machined", "as_welded"),
        ),
        "cut_list": _object({
            "populated_folders": {"const": 1},
            "body_count": {"const": 1},
            "update_returned": BOOL,
        }, ("populated_folders", "body_count", "update_returned")),
    },
    ("document", "mutation", "cleanup_errors", "feature", "profile", "path_length_mm", "solid_bodies", "cut_list", "configurations"),
)

_LOFT_DEFINITION = _object({
    "ordered_profiles_match": {"const": True},
    "profile_count": {"const": 2},
    "thin": {"const": False},
    "guide_count": {"const": 0},
}, ("ordered_profiles_match", "profile_count", "thin", "guide_count"))
_LOFT_POINT = {"type": "array", "minItems": 3, "maxItems": 3, "items": NUMBER}
_LOFT_BOX = _object({
    "method": {"const": "IBody2.GetBodyBox"},
    "accuracy": {"const": "approximate"},
    "coordinate_system": {"const": "model"},
    "maximum_component_error_mm": {"const": 0.25},
    "minimum_mm": _LOFT_POINT,
    "maximum_mm": _LOFT_POINT,
}, ("method", "accuracy", "coordinate_system", "maximum_component_error_mm", "minimum_mm", "maximum_mm"))
_RESULT_FIELDS["feature.loft"] = (
    {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "end_sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "mutation": _RESULT_FIELDS["feature.sweep"][0]["mutation"],
        "cleanup_errors": _REVOLVE_CLEANUP,
        "feature": _RESULT_FIELDS["feature.sweep"][0]["feature"],
        "definition": _LOFT_DEFINITION,
        "metrics": _FEATURE_DEPTH_METRICS,
        "bounding_box": _LOFT_BOX,
        "diagnostics": DIAGNOSTICS,
    },
    ("document", "sketch_id", "end_sketch_id", "mutation", "cleanup_errors",
     "feature", "definition", "metrics", "bounding_box", "diagnostics"),
)


_RESULT_FIELDS["feature.sheet-metal-base-flange"] = (
    {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "mutation": _RESULT_FIELDS["feature.sweep"][0]["mutation"],
        "cleanup_errors": _REVOLVE_CLEANUP,
        "feature": _RESULT_FIELDS["feature.sweep"][0]["feature"],
        "definition": _object({
            "thickness_mm": {"type": "number", "minimum": 1.499999, "maximum": 1.500001},
            "bend_radius_mm": {"type": "number", "minimum": 0.999999, "maximum": 1.000001},
            "k_factor": {"type": "number", "minimum": 0.399999999, "maximum": 0.400000001},
            "sheet_metal": {"const": True},
            "flat_pattern_suppressed": {"const": True},
        }, ("thickness_mm", "bend_radius_mm", "k_factor", "sheet_metal", "flat_pattern_suppressed")),
        "metrics": _FEATURE_DEPTH_METRICS,
        "diagnostics": DIAGNOSTICS,
    },
    ("document", "sketch_id", "mutation", "cleanup_errors", "feature", "definition", "metrics", "diagnostics"),
)


_RESULT_FIELDS["feature.revolve"] = (
    {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "expected_profile_mm": _REVOLVE_COORDINATES,
        "axis_mm": _REVOLVE_COORDINATES,
        "angle_deg": {"type": "number", "exclusiveMinimum": 0, "maximum": 360},
        "mutation": _object({key: BOOL for key in ("attempted", "creation_returned", "may_have_changed")},
                            ("attempted", "creation_returned", "may_have_changed")),
        "cleanup_errors": _REVOLVE_CLEANUP,
        "feature": _object({"name": STRING, "type": STRING,
                            "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"}}),
        # Null native readbacks are failure evidence, not a reason to discard
        # the first error/partial mutation. Success constraints remain strict.
        "standard_front_plane_verified": BOOL,
        "construction_axis_verified": BOOL,
        "standard_origin_plane": {"enum": ["top", "right"]},
        "definition": _object({"cleanup_errors": _REVOLVE_CLEANUP,
            "axis_points_mm": {"type": "array", "minItems": 2, "maxItems": 2, "items": {
                "type": "array", "minItems": 3, "maxItems": 3, "items": NUMBER}},
            **{key: {"anyOf": [schema, {"type": "null"}]} for key, schema in {
                "angle_rad": NUMBER, "reverse": BOOL, "kind": INTEGER, "boss": BOOL,
                "thin": BOOL, "merge": BOOL, "axis_type": INTEGER, "contour_count": INTEGER,
                "axis_matches": BOOL}.items()}}),
        "model_to_sketch_transform": {"type": "array", "minItems": 16, "maxItems": 16, "items": NUMBER},
        "expected_metrics": _FEATURE_DEPTH_METRICS,
        "metrics": _FEATURE_DEPTH_METRICS,
        "diagnostics": DIAGNOSTICS,
        "verified": BOOL,
    },
    ("document", "sketch_id", "expected_profile_mm", "axis_mm", "angle_deg", "mutation", "cleanup_errors",
     "feature", "definition", "model_to_sketch_transform", "expected_metrics", "metrics", "diagnostics", "verified"),
)
_DOCUMENT_PREFERENCE_OPERATIONS = (
    "document.annotation-font", "document.annotation-font-set",
    "document.display-options", "document.display-option-set",
    "document.drafting-standard", "document.drafting-standard-set", "document.drafting-standard-identity",
)
for _preference_operation in _DOCUMENT_PREFERENCE_OPERATIONS:
    _preference_fields, _preference_required = document_preference_result_fields(_preference_operation)
    _RESULT_FIELDS[_preference_operation] = (
        _preference_fields, ("session_id", "document", *_preference_required),
    )


for _hole_operation in simple_hole.OPERATIONS:
    _RESULT_FIELDS[_hole_operation] = simple_hole.result_fields(_hole_operation)
for _pattern_edit_operation in linear_pattern_edit.OPERATIONS:
    _RESULT_FIELDS[_pattern_edit_operation] = linear_pattern_edit.fields(_pattern_edit_operation)


def operation_result_schema(name: str) -> Dict[str, Any]:
    """Describe response.result; dispatch failures can instead have no result."""

    if name == "feature.revolve-cut":
        from .revcut import result_schema
        return result_schema(DOCUMENT, ERROR)
    if name.startswith("workspace."):
        from .workspace import result_schema
        return result_schema(name)
    if name == "daemon.runtime-status":
        from .runtime_state import result_schema
        return result_schema()
    if name == "daemon.health":
        capabilities = load_schema("capabilities")
        fields = ("server_version", "protocol_versions", "worker_alive", "host_connected",
                  "recovery_required", "recovery_error", "host")
        return {
            "$schema": capabilities["$schema"],
            "$id": "https://swcli.dev/schema/v1/results/daemon.health.schema.json",
            **_object({key: capabilities["properties"][key] for key in fields}, fields),
        }
    if name == "daemon.capabilities":
        return load_schema("capabilities")
    if name == "daemon.shutdown":
        return {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "https://swcli.dev/schema/v1/results/daemon.shutdown.schema.json",
            **_object(
                {"stopping": {"const": True}, "host_already_disconnected": BOOL},
                ("stopping",),
            ),
        }
    fields, success_required = _RESULT_FIELDS[name]
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://swcli.dev/schema/v1/results/{name}.schema.json",
        "title": f"SWCLI {name} result",
        **_object(
            {
                "ok": BOOL,
                "action": {"const": name},
                "document": DOCUMENT,
                "session_id": STRING,
                "warnings": WARNINGS,
                "error": ERROR,
                **fields,
            },
            ("ok", "action"),
        ),
        "if": {"properties": {"ok": {"const": True}}},
        "then": {"required": list(success_required), "not": {"required": ["error"]}},
        "else": {"required": ["error"]},
    }
    if name == "document.set-equation":
        schema["required"].extend(("attempted", "may_have_changed"))
        schema["then"]["properties"] = {
            "attempted": {"const": True}, "may_have_changed": {"const": True},
            "rebuilt": {"const": True}, "needs_rebuild": {"const": 0},
        }
    if name == "feature.extrude-profile":
        schema["required"].extend(_PROFILE_BASE)
        schema["then"]["properties"] = {
            "stage": {"const": "complete"}, "selection_attempted": {"const": True},
            "selection_verified": {"const": True}, "rebuilt": {"const": True}, "cleanup_errors": {"maxItems": 0},
            "mutation": {"properties": {key: {"const": True} for key in _PATTERN_MUTATION}},
            "feature": {"required": ["feature_id"]},
            "geometry_verification": {"properties": {"passed": {"const": True}}},
        }
    if name == sketch_constraints.OP:
        schema["required"].extend(_CONSTRAINT_BASE)
    if name == "sketch.dimension-pitch":
        schema["required"].extend(("added_alignments", "added_dimensions", "may_have_changed", "cleanup_errors"))
    if name == "sketch.set-grid":
        schema["required"].extend(("attempted_steps", "completed_steps", "may_have_changed", "cleanup_errors",
                                   "from_x_mm", "from_y_mm", "pitch_x_mm", "pitch_y_mm",
                                   "from_diameter_mm", "diameter_mm"))
    if name == "sketch.set-pitch":
        schema["required"].extend(("attempted_axes", "completed_axes", "may_have_changed", "cleanup_errors"))
    if name == segment_edit.OP:
        schema["required"].extend(segment_edit.ALWAYS)
    if name == "sketch.link-diameter":
        schema["required"].extend(("attempted", "may_have_changed", "added_pairs", "setter_attempted", "cleanup_errors"))
    if name in parametric_edits.OPERATIONS:
        schema["required"].extend(("attempted", "may_have_changed", "completed", "cleanup_errors"))
        schema["then"]["properties"] = {"attempted": {"const": True}, "may_have_changed": {"const": True},
                                        "cleanup_errors": {"maxItems": 0}, "completed": {"minItems": 1}}
        if name == parametric_edits.APPLY:
            schema["then"]["properties"].update({"needs_rebuild": {"const": 0},
                                                  "completed": {"minItems": 2}, "restored": {"not": {}}})
        if name in (parametric_edits.VARIABLES, parametric_edits.CURVE):
            schema["then"]["properties"]["restored"] = {"const": True}
        if name == parametric_edits.loft_edit.OP:
            schema["required"].append("loft_edit")
            schema["then"]["required"].append("diagnostics_before")
        if name == parametric_edits.LOFT_SCOPE:
            schema["then"]["required"].append("loft_scope")
            schema["then"]["properties"].update({
                "loft_scope": {
                    "required": ["stamp_after", "explicit", "auto_select", "body_count", "profiles"],
                    "properties": {"explicit": {"const": True}, "auto_select": {"const": False},
                                   "body_count": {"const": 1}, "identity_verified": {"const": True},
                                   "scope_reference_status": {"not": {}},
                                   "matches_rollback_body": {"const": True},
                                   "matches_tree_end_body": {"const": True},
                                   "released": {"const": True},
                                   "profiles": {"minItems": 2, "maxItems": loft_sections.MAX_SECTIONS,
                                                "uniqueItems": True}},
                    "if": {"required": ["guides"]},
                    "then": {"properties": {"guide": {"not": {}}, "guide_intersections": {"not": {}}}},
                    "else": {"required": ["guide"],
                             "if": {"properties": {"profiles": {"minItems": 3}}},
                             "then": {"required": ["guide_intersections"]},
                             "else": {"properties": {"guide_intersections": {"not": {}}}}},
                },
                "completed": {"const": ["AccessSelections", "ReleaseSelectionAccess"]},
            })
        if name == parametric_edits.ROLLBACK:
            schema["then"]["required"].append("restored")
            schema["then"]["properties"]["restored"] = {"const": True}
    if name in drawing_sheet_edits.WRITES:
        schema["required"].extend(("mutation", "cleanup_errors"))

    if name in boolean_subtract.OPERATIONS:
        boolean_subtract.extend_result_schema(name, schema)

    if name == face_circle.OP:
        schema["required"].extend(("mutation", "cleanup_errors"))
    if name in reference_planes.OPERATIONS:
        schema["required"].extend(("mutation", "cleanup_errors"))
        schema["then"]["properties"] = {"cleanup_errors": {"maxItems": 0}}
    if name in linear_pattern_edit.OPERATIONS:
        linear_pattern_edit.refine_schema(name, schema)
    if name in move_face.OPERATIONS:
        schema["required"].extend(("inputs", "session_id", "initial_update_stamp", "mutation", "cleanup_errors"))
        schema["else"]["not"] = {"required": ["references"]}
    if name == guided_loft.OP:
        schema["required"].extend(guided_loft.BASE)
    if name in cut_end.OPERATIONS:
        schema["required"].extend(("mutation", "cleanup_errors"))
        schema["else"]["not"] = {"required": ["references"]}
    if name == fillet_edges.OP:
        schema["required"].extend(["requested", "mutation", "cleanup_errors", "rollback_restored", "native_acceptance"])
    if name == fillet_radius_contract.OPERATION:
        fillet_radius_contract.refine_result_schema(schema)


    if name in drawing_dimension.OPERATIONS:
        schema["required"].extend(key for key in drawing_dimension.base_result(name) if key not in ("ok", "action"))
    if name == "drawing.sheet.activate":
        schema["required"].append("mutation")
        schema["else"]["properties"] = {"mutation": {
            "enum": [{"attempted": flag, "may_have_changed": flag} for flag in (False, True)],
        }}
    if name in ("drawing.hole-table.insert", "drawing.revision-table.insert"):
        schema["then"]["properties"] = {
            "mutation": {"properties": {"attempted": {"const": True}, "may_have_changed": {"const": True}}},
        }
        if name == "drawing.revision-table.insert":
            schema["then"]["properties"]["row_attempted"] = {"const": True}
    if name == "drawing.revision-table.print-pdf":
        schema["then"]["properties"] = {"source_unchanged": {"const": True}, "print_attempted": {"const": True}}
    if name in ("feature.set-revolve-angle", "feature.set-chamfer-width"):
        schema["required"].extend(("feature_id", "mutation"))
        schema["then"]["properties"] = {
            "mutation": {"properties": {key: {"const": True} for key in _FEATURE_EDIT_MUTATION}},
        }
        schema["then"]["not"] = {"anyOf": [{"required": ["error"]}, {"required": ["cleanup_error"]}]}
    if name == "drawing.bom.edit":
        schema["required"].append("mutation")
        schema["then"]["properties"] = {"tables": {"minItems": 1}, "cleanup_errors": {"maxItems": 0}}
        schema["then"]["allOf"] = [{
            "if": {"properties": {"changed": {"const": changed}}},
            "then": {"properties": {"mutation": {"properties": {
                "attempted": {"const": changed}, "may_have_changed": {"const": changed},
            }}}},
        } for changed in (True, False)]
    if name == "drawing.bom.insert":
        schema["required"].append("mutation")
        schema["then"]["properties"] = {
            "source_unchanged": {"const": True},
            "tables": {"minItems": 1},
            "cleanup_errors": {"maxItems": 0},
            "mutation": {"properties": {key: {"const": True} for key in
                         ("attempted", "may_have_changed", "annotation_returned")}},
        }
    if name == ASSEMBLY_MATE_CREATE:
        schema["required"].append("mutation")
    if name in (ASSEMBLY_MATE_EDIT, ASSEMBLY_MATE_DELETE, ASSEMBLY_MATE_SUPPRESS, assembly_pose.MOVE, *drawing_view.WRITES, *projected_view.WRITES):
        schema["required"].extend(("mutation", "cleanup_errors"))
    if name == projected_view.CREATE:
        schema["required"].append("selection_attempted")
    if name == WELDMENT_OPERATION:
        schema["required"].extend(("mutation", "cleanup_errors"))
        schema["then"]["properties"] = {
            "cleanup_errors": {"maxItems": 0},
            "feature": {"required": ["name", "type", "feature_id"], "properties": {"type": {"const": "WeldMemberFeat"}}},
            "mutation": {"properties": {key: {"const": True} for key in _SWEEP_MUTATION_KEYS}},
        }
    if name == "feature.loft":
        schema["required"].extend(("sketch_id", "end_sketch_id", "mutation", "cleanup_errors"))
        schema["then"]["properties"] = {
            "cleanup_errors": {"maxItems": 0},
            "feature": {"required": ["name", "type", "feature_id"], "properties": {"type": {"const": "Blend"}}},
            "mutation": {"properties": {key: {"const": True} for key in _SWEEP_MUTATION_KEYS}},
            "diagnostics": {"properties": {"healthy": {"const": True}, "truncated": {"const": False}}},
        }
    if name == sweep_cut.OPERATION:
        sweep_cut.constrain_result(schema)
    if name == "feature.sweep":
        schema["required"].extend(("sketch_id", "path_sketch_id", "mutation", "cleanup_errors"))
        schema["then"]["properties"] = {
            "cleanup_errors": {"maxItems": 0},
            "feature": {"required": ["name", "type", "feature_id"], "properties": {"type": {"const": "Sweep"}}},
            "definition": {"required": list(_SWEEP_DEFINITION), "properties": _SWEEP_DEFINITION},
            "mutation": {"properties": {key: {"const": True} for key in _SWEEP_MUTATION_KEYS}},
            "diagnostics": {"properties": {"healthy": {"const": True}, "truncated": {"const": False}}},
        }
    if name == "feature.sheet-metal-base-flange":
        schema["required"].extend(("sketch_id", "mutation", "cleanup_errors"))
        schema["then"]["properties"] = {
            "cleanup_errors": {"maxItems": 0},
            "feature": {"required": ["name", "type", "feature_id"], "properties": {"type": {"const": "SMBaseFlange"}}},
            "mutation": {"properties": {key: {"const": True} for key in _SWEEP_MUTATION_KEYS}},
            "metrics": {"properties": {"solid_body_count": {"const": 1},
                                       "volume_mm3": {"minimum": 4799.99, "maximum": 4800.01}}},
            "diagnostics": {"properties": {"healthy": {"const": True}, "truncated": {"const": False}}},
        }
    if name == "feature.revolve":
        schema["required"].extend(["sketch_id", "mutation", "cleanup_errors"])
        schema["then"]["properties"] = {
            "angle_deg": {"enum": [*PARTIAL_REVOLVE_ANGLES, STANDARD_PLANE_REVOLVE_ANGLE, 360]},
            "feature": {"required": ["name", "type", "feature_id"], "properties": {"type": {"const": "Revolution"}}},
            "verified": {"const": True}, "cleanup_errors": {"maxItems": 0},
            "mutation": {"properties": {key: {"const": True} for key in
                         ("attempted", "creation_returned", "may_have_changed")}},
            "definition": {"required": ["cleanup_errors", "angle_rad", "reverse", "kind", "boss", "thin",
                                         "merge", "axis_type", "contour_count", "axis_matches"],
                "properties": {"cleanup_errors": {"maxItems": 0}, "angle_rad": NUMBER, "reverse": {"const": False},
                    "kind": {"const": 0}, "boss": {"const": True}, "thin": {"const": False},
                    "merge": {"const": True}, "axis_type": {"const": 10}, "contour_count": {"const": 0},
                    "axis_matches": {"const": True}}},
            "diagnostics": {"properties": {"healthy": {"const": True}, "truncated": {"const": False},
                                            "issue_count": {"const": 0}, "issues": {"maxItems": 0}}},
        }
        schema["then"]["allOf"] = [{
            "if": {"properties": {"angle_deg": {"enum": [*PARTIAL_REVOLVE_ANGLES, STANDARD_PLANE_REVOLVE_ANGLE]}}},
            "then": {"properties": {
                "definition": {"required": ["axis_points_mm"]},
            }},
        }, {
            "if": {"properties": {"expected_profile_mm": {"const": list(OFFSET_RECTANGLE_BOUNDS_MM)}}},
            "then": {
                "required": ["construction_axis_verified", "standard_front_plane_verified"],
                "properties": {"construction_axis_verified": {"const": True},
                               "standard_front_plane_verified": {"const": True},
                               "angle_deg": {"const": STANDARD_PLANE_REVOLVE_ANGLE},
                               "axis_mm": {"const": list(OFFSET_RECTANGLE_AXIS_MM)}},
            },
            "else": {
                "not": {"required": ["construction_axis_verified"]},
                "if": {"properties": {"angle_deg": {"enum": [*PARTIAL_REVOLVE_ANGLES, STANDARD_PLANE_REVOLVE_ANGLE]}}},
                "then": {"properties": {"expected_profile_mm": {"const": list(PARTIAL_REVOLVE_BOUNDS_MM)}}},
            },
        }, {
            "if": {"properties": {"angle_deg": {"const": STANDARD_PLANE_REVOLVE_ANGLE}}},
            "then": {"oneOf": [
                {
                    "required": ["standard_front_plane_verified" if plane == "front" else "standard_origin_plane"],
                    "not": {"required": ["standard_origin_plane" if plane == "front" else "standard_front_plane_verified"]},
                    "properties": {
                        **({"standard_front_plane_verified": {"const": True}} if plane == "front"
                           else {"standard_origin_plane": {"const": plane}}),
                        "model_to_sketch_transform": {"prefixItems": [
                            {"minimum": value - REVOLVE_FRAME_TOLERANCE,
                             "maximum": value + REVOLVE_FRAME_TOLERANCE} for value in frame
                        ]},
                    },
                } for plane, frame in STANDARD_REVOLVE_FRAMES.items()
            ]},
            "else": {"not": {"required": ["standard_origin_plane"]}},
        }]
    if name == "document.font-scope-set":
        schema["then"]["allOf"] = [{
            "if": {"properties": {"scope": {"const": scope}}},
            "then": {
                "required": ["before_" + scope, scope],
                "properties": {"field": {"enum": list(DRAWING_FONT_WRITE_VALUES[scope])},
                               "document": {"properties": {"type": {"const": 3}}}},
                "allOf": [{
                    "if": {"properties": {"changed": {"const": True}}},
                    "then": {"required": ["observed_fonts", "observed_" + scope]},
                    "else": {"not": {"anyOf": [{"required": [key]} for key in ("observed_fonts", "observed_" + scope)]}},
                }],
            },
            "else": {"not": {"anyOf": [{"required": [key]} for key in
                                     ("before_" + scope, scope, "observed_" + scope)]}},
        } for scope in DRAWING_FONT_CAS]
    if name in assembly_reference_contracts.OPERATIONS:
        schema["else"]["not"] = {"anyOf": [{"required": [key]} for key in
                                           ("reference", "instances", "correspondence", "observation")]}
    if name in multibody_reference_contracts.OPERATIONS:
        schema["then"]["properties"] = {
            "observation": {"required": ["after"], "properties": {"unchanged": {"const": True}}},
        }
        schema["else"]["not"] = {"anyOf": [{"required": [key]} for key in
                                           ("reference", "bodies", "correspondence")]}
    if name in ("entity.reference-create", "entity.reference-resolve"):
        schema["then"]["properties"] = {
            "observation": {"required": ["after"],
                            "properties": {"unchanged": {"const": True}}},
        }
        schema["else"]["not"] = {"anyOf": [{"required": [key]} for key in
                                           ("reference", "entity_id", "entity", "resolution", "topology_verified", "face_map", "edge_map")]}
    if name in _DOCUMENT_PREFERENCE_OPERATIONS:
        schema["then"]["properties"] = {"document": {"properties": {"update_stamp": INTEGER}}}
    if name in _DOCUMENT_PREFERENCE_OPERATIONS and name.endswith("-set"):
        schema["required"].append("mutation")
        changed_required = {
            "document.annotation-font-set": ("observed_font", "observed_native_font"),
            "document.display-option-set": ("observed_options",),
            "document.drafting-standard-set": ("after", "final", "observed_defaults_changed"),
        }[name]
        schema["then"]["allOf"] = [{
            "if": {"properties": {"changed": {"const": True}}},
            "then": {"required": list(changed_required), "properties": {
                "document": {"properties": {"modified": {"const": True}}},
                "mutation": {"properties": {"attempted": {"const": True},
                                               "may_have_changed": {"const": True}}}}},
            "else": {"properties": {"mutation": {"properties": {
                "attempted": {"const": False}, "may_have_changed": {"const": False}}}}},
        }]
    pattern_types = {full_circle.OP: "CirPattern", "feature.linear-pattern": "LPattern", "feature.circular-pattern": "CirPattern",
                     "feature.mirror": "MirrorPattern"}
    if name == "feature.mirror":
        schema["required"].extend(("feature_id", "plane", "mutation", "cleanup_errors"))
    if name in pattern_types:
        feature_type = pattern_types[name]
        schema["then"]["properties"] = {
            "feature": {"required": ["name", "type", "feature_id"],
                        "properties": {"type": {"const": feature_type}}},
            "mutation": {"properties": {key: {"const": True} for key in _PATTERN_MUTATION}},
            "rebuilt": {"const": True},
            "diagnostics": {"properties": {"healthy": {"const": True}, "truncated": {"const": False},
                                             "issue_count": {"const": 0}, "issues": {"maxItems": 0}}},
            "cleanup_errors": {"maxItems": 0},
        }
    if name == "feature.linear-pattern":
        schema["else"] = {"not": {"required": ["references"]}}
        schema["allOf"] = [
            {"if": {"required": ["pitch_mm"], "properties": {"pitch_mm": {"const": pitch}}},
             "then": {"properties": {"verification": {"properties": {"pitch_mm": {"const": pitch}}}}}}
            for pitch in linear_pattern.PITCHES_MM
        ]
    if name == lifecycle.OP:
        schema["required"].extend((*lifecycle.PARAMS, "mutation", "cleanup_errors"))
    if name == circle_count.OP:
        schema["required"].extend(("feature_id", "expected_instances", "total_instances", "mutation", "cleanup_errors"))
        schema["then"]["properties"] = {
            "mutation": {"properties": {key: {"const": True} for key in circle_count.MUTATION}},
            "cleanup_errors": {"maxItems": 0}, "rebuilt": {"const": True},
            "diagnostics": {"properties": {"healthy": {"const": True}, "truncated": {"const": False},
                                             "issue_count": {"const": 0}, "issues": {"maxItems": 0}}},
        }
    if name in radial_pattern.OPERATIONS:
        schema["required"].extend(("session_id", "cleanup_errors", "mutation", *radial_pattern.PARAMETERS))
        if name == radial_pattern.VERIFY:
            schema["required"].append("feature_id")
    if name == full_circle.OP:
        schema["required"].extend(("feature_id", "entity_id", "total_instances", "mutation", "cleanup_errors"))
    if name == "feature.circular-pattern":
        schema["description"] = CIRCULAR_PATTERN_DESCRIPTION
        schema["allOf"] = [circular_pattern.result_pair_constraint()]
    if name == "feature.mirror":
        observed = {"plane_type": 1, "plane_matches": True, "seed_count": 1,
                    "seed_matches": True, "geometry_pattern": False}
        schema["then"]["properties"]["definition"] = {
            "required": list(observed),
            "properties": {key: {"const": value} for key, value in observed.items()},
        }
    if name in (shell_edit.EDIT, shell_edit.INSPECT, shell_edit.VERIFY):
        shell_edit.constrain_result(name, schema)
    if name == "feature.shell":
        schema["then"]["properties"] = {
            "feature": {"required": ["name", "type", "feature_id"],
                        "properties": {"type": {"const": "Shell"}}},
            "mutation": {"properties": {key: {"const": True} for key in _SHELL_MUTATION}},
            "diagnostics": {"properties": {"healthy": {"const": True}, "truncated": {"const": False},
                                             "issue_count": {"const": 0}, "issues": {"maxItems": 0}}},
            "cleanup_errors": {"maxItems": 0},
        }
    if name in ("feature.fillet", "feature.chamfer"):
        fillet = name == "feature.fillet"
        mode_fields = ["radius_mm", "profile"] if fillet else ["distance_mm"]
        schema["required"].append("entity_id")
        schema["then"]["properties"] = {
            "feature": {"required": ["name", "type", "feature_id"],
                        "properties": {"type": {"const": "Fillet" if fillet else "Chamfer"}}},
            "mutation": {"properties": {key: {"const": True} for key in
                         ("attempted", "creation_returned", "may_have_changed")}},
            "verification": {
                "required": ["passed", *mode_fields, "edge_count", "tangent_propagation"],
                "properties": {"passed": {"const": True}, "edge_count": {"const": 1}},
            },
            "rebuilt": {"const": True},
            "diagnostics": {"properties": {"healthy": {"const": True},
                            "truncated": {"const": False}, "issue_count": {"const": 0},
                            "issues": {"maxItems": 0}}},
            "bodies": {"const": 1},
            "cleanup_errors": {"maxItems": 0},
        }
        if fillet:
            schema["then"]["properties"]["verification"]["properties"]["edge_count"] = {"enum": [1, 2]}
            schema["then"]["if"] = {"required": ["second_entity_id"]}
            schema["then"]["then"] = {
                "required": ["references"], "properties": {
                    "references": {"required": list(fillet_radius_contract.SECOND_ROLES)},
                    "radius_mm": {"const": 2}, "verification": {"properties": {"edge_count": {"const": 2}}}}}
            schema["then"]["else"] = {"properties": {
                "references": fillet_radius_contract.REFERENCES,
                "verification": {"properties": {"edge_count": {"const": 1}}}}}
            schema["then"]["properties"]["verification"]["properties"]["tangent_propagation"] = {"const": False}
        else:
            schema["then"]["properties"]["distance_mm"] = {"enum": [2, 2.54]}
            schema["then"]["allOf"] = [
                {
                    "if": {"properties": {"distance_mm": {"const": distance}}},
                    "then": {"properties": {"verification": {
                        "required": [measure],
                        "properties": {"tangent_propagation": {"const": tangent}},
                        "not": {"required": [other_measure]},
                    }}},
                }
                for distance, measure, other_measure, tangent in (
                    (2, "second_distance_mm", "angle_deg", False),
                    (2.54, "angle_deg", "second_distance_mm", True),
                )
            ]
    if name in (
        "document.lease.acquire",
        "document.lease.renew",
        "document.lease.release",
    ):
        schema["then"]["properties"] = {"lease": {"required": ["lease_id"]}}
    if name == "part.create-box":
        schema["then"]["properties"] = {"api_saved": {"const": True}, "saved": {"const": True}, "save_errors": {"const": 0}}
    if name == "document.save-as":
        schema["then"]["properties"] = {
            "api_saved": {"const": True},
            "save_errors": {"const": 0},
            "document": {"properties": {"modified": {"const": False}, "type": {"enum": [1, 2, 3]}}},
            "file_verification": {
                "properties": {
                    "non_empty": {"const": True},
                    "minimum_size_valid": {"const": True},
                }
            },
        }
        schema["then"]["allOf"] = [
            {
                "if": {"properties": {"document": {"properties": {"type": {"const": kind}}}}},
                "then": {"properties": {"artifact": {"properties": {"format": {"const": file_format}}}}},
            }
            for kind, file_format in ((1, "SLDPRT"), (2, "SLDASM"), (3, "SLDDRW"))
        ]
    if name in ("feature.list", "feature.inspect", "entity.list", "entity.inspect", "entity.counts", edge_page.OP, surface_page.OP, "entity.surfaces", "entity.closest-points"):
        schema["then"]["properties"] = {
            "observation": {
                "required": ["after"],
                "properties": {"unchanged": {"const": True}},
            }
        }
    if name in ("entity.list", "entity.inspect"):
        schema["then"]["allOf"] = entity_success_conditions(name)
    if name in ("feature.set-depth", _mirror_depth.OPERATION):
        schema["required"].extend(["feature_id", "mutation"])
        schema["then"]["properties"] = {
            "depth_changed": BOOL,
            "verification": {"properties": {"passed": {"const": True}}},
            "final_state": {
                "properties": {
                    "editing": {"const": False},
                    "foreground_present": {"const": True},
                }
            },
            "selection_checks": {
                "required": ["preflight"],
                "properties": {"preflight": {"properties": {"ok": {"const": True}}}},
            },
        }
    if name in ("feature.extrude", "feature.cut-extrude"):
        schema["then"]["properties"] = {
            "feature": {"required": ["feature_id"]},
            "rebuilt": {"const": True},
            "diagnostics": {"properties": {"healthy": {"const": True}, "truncated": {"const": False}}},
            "geometry_verification": {"properties": {"passed": {"const": True}}},
        }
        if name == "feature.cut-extrude":
            schema["then"]["properties"]["geometry_verification"]["properties"].update(
                {
                    "volume_removed_mm3": {"type": "number", "exclusiveMinimum": 0},
                    "both_directions": {"const": False},
                }
            )
        if name == "feature.cut-extrude":
            schema["then"]["allOf"] = [{
                "if": {"required": ["end_condition"],
                       "properties": {"end_condition": {"const": "through-all"}}},
                "then": {
                    "required": ["through_all_settings"],
                    "properties": {
                        "depth_mm": {"type": "null"},
                        "through_all_settings": {"const": dict(
                            thin=False, feature_scope=False, from_type=0,
                            forward_draft=False, needs_rebuild=0)},
                        "bodies": {"properties": {"applicable": {"const": True}, "count": {"const": 1}}},
                        "measurement_before": {"properties": {"solid_body_count": {"const": 1}}},
                        "measurement_after": {"properties": {"solid_body_count": {"const": 1}}},
                        "geometry_verification": {"properties": {
                            "end_condition": {"const": 1},
                            "actual_depth_mm": {"type": "null"},
                            "absolute_depth_tolerance_mm": {"type": "null"}}},
                    },
                },
                "else": {"properties": {
                    "depth_mm": {"type": "number", "exclusiveMinimum": 0},
                    "geometry_verification": {"properties": {
                        "end_condition": {"const": 0},
                        "actual_depth_mm": {"type": "number"},
                        "absolute_depth_tolerance_mm": {"type": "number"}}},
                }},
            }]
    if name in ("sketch.rectangle", "sketch.circle", "sketch.polygon", "sketch.contour", "sketch.loops"):
        schema["then"]["properties"] = {
            "editing": {"const": False},
            "sketch": {"required": ["sketch_id"]},
            "geometry_verification": {"properties": {"passed": {"const": True}}},
        }
        if name in ("sketch.polygon", "sketch.contour", "sketch.loops"):
            schema["then"]["properties"]["sketch"]["required"] = [
                "sketch_id", "name", "type", "constraint_status", "dimensions_created"]
        if name == "sketch.circle":
            schema["then"]["properties"]["geometry_verification"]["properties"].update(
                {
                    "complete_circle": {"const": True},
                    "profile_segment_count": {"const": 1},
                    "actual_radius_mm": {"type": "number", "exclusiveMinimum": 0},
                    "actual_center_mm": VECTOR,
                }
            )
    if name == "sketch.fix-center":
        schema["then"].update(
            properties={
                "editing": {"const": False},
                "center": {"properties": {"fixed": {"const": True}}},
                "center_in_edit": {"properties": {"fixed": {"const": True}}},
                "geometry_verification": {
                    "properties": {
                        field: {"const": True}
                        for field in ("passed", "size_matched", "center_preserved")
                    }
                },
            },
            allOf=[
                {
                    "if": {"properties": {"created": {"const": True}}},
                    "then": {
                        "required": ["center_in_edit"],
                        "properties": {
                            "constraint_status_before": {"const": 2},
                            "center_before": {
                                "properties": {"fixed": {"const": False}}
                            },
                        },
                    },
                    "else": {
                        "properties": {
                            "center_before": {"properties": {"fixed": {"const": True}}},
                        },
                    },
                }
            ],
            **{
                "not": {
                    "anyOf": [
                        {"required": ["error"]},
                        {"required": ["modification_may_have_happened"]},
                    ]
                }
            },
        )
    if name in circle_position.OPERATIONS:
        checks = {"document": {"required": ["document_id", "active"]}}
        if name == circle_position.CREATE:
            checks["created"] = {"required": ["center_x", "center_y"]}
            checks["cleanup_errors"] = {"maxItems": 0}
        if name == circle_position.MOVE:
            checks.update(native_status={"const": 0}, rebuilt={"const": True}, needs_rebuild={"const": 0},
                          diagnostics={"properties": {"healthy": {"const": True}, "truncated": {"const": False}}})
        schema["then"]["properties"] = checks
    if name == "sketch.dimension-rectangle":
        verified = {
            "properties": {
                field: {"const": True}
                for field in ("passed", "size_matched", "center_preserved")
            }
        }
        schema["then"]["properties"] = {
            "editing": {"const": False},
            "dimensions": {
                "required": ["width", "height"],
                "properties": {
                    kind: {
                        "required": list(_DIMENSION["properties"]),
                        "properties": {
                            "value": {"type": "number", "exclusiveMinimum": 0},
                            "driven_state": {"const": 2},
                            "read_only": {"const": False},
                        },
                    }
                    for kind in ("width", "height")
                },
            },
            "native_status": {
                "required": ["width", "height"],
                "properties": {kind: {"const": 0} for kind in ("width", "height")},
            },
            "steps": {
                "required": ["width", "height"],
                "properties": {kind: verified for kind in ("width", "height")},
            },
            "geometry_verification": verified,
        }
        schema["then"]["not"] = {
            "anyOf": [
                {"required": ["error"]},
                {"required": ["modification_may_have_happened"]},
            ]
        }
        schema["else"]["properties"] = {
            "dimensions": {
                "properties": {
                    kind: {"not": {"required": ["dimension_id"]}}
                    for kind in ("width", "height")
                }
            }
        }
    if name in (
        "sketch.dimension-diameter",
        "dimension.discover-diameter",
        "dimension.inspect",
        "dimension.set",
    ):
        schema["then"]["properties"] = {
            "dimension": {
                "required": list(_DIMENSION["properties"]),
                "properties": {"value": {"type": "number", "exclusiveMinimum": 0}},
            }
        }
        if name not in ("dimension.inspect", "dimension.discover-diameter"):
            schema["then"]["properties"].update(
                {
                    "native_status": {"const": 0},
                    "editing": {"const": False},
                    "geometry_verification": {
                        "properties": {
                            "passed": {"const": True},
                            "complete_circle": {"const": True},
                            "profile_segment_count": {"const": 1},
                            "actual_radius_mm": {
                                "type": "number",
                                "exclusiveMinimum": 0,
                            },
                            "actual_center_mm": VECTOR,
                        }
                    },
                }
            )
            schema["then"]["properties"]["dimension"]["properties"].update(
                {"driven_state": {"const": 2}, "read_only": {"const": False}}
            )
        if name == "dimension.discover-diameter":
            schema["then"]["properties"].update(
                {
                    "document": {"properties": {"update_stamp": INTEGER}},
                    "observation": {
                        "required": [
                            "before",
                            "after",
                            "configuration_matched",
                            "unchanged",
                        ],
                        "properties": {
                            "configuration_matched": {"const": True},
                            "unchanged": {"const": True},
                        },
                    },
                    "geometry_verification": {
                        "properties": {
                            "passed": {"const": True},
                            "complete_circle": {"const": True},
                            "profile_segment_count": {"const": 1},
                            "actual_radius_mm": {
                                "type": "number",
                                "exclusiveMinimum": 0,
                            },
                            "actual_center_mm": VECTOR,
                        }
                    },
                }
            )
            schema["then"]["properties"]["dimension"]["properties"].update(
                {
                    "driven_state": {"type": "integer", "enum": [0, 1, 2]},
                    "configuration": {
                        "type": "string",
                        "minLength": 1,
                        "pattern": r"\S",
                    },
                    "native_name": {
                        "type": "string",
                        "minLength": 1,
                        "pattern": r"\S",
                    },
                }
            )
            # A failed read must not claim that a native handle was recovered.
            schema["else"]["properties"] = {
                "dimension": {"not": {"required": ["dimension_id"]}}
            }
        if name == "dimension.set":
            schema["then"]["properties"].update(
                {
                    "value_mm": {"type": "number", "exclusiveMinimum": 0},
                    "before_value_mm": {"type": "number", "exclusiveMinimum": 0},
                    "rebuilt": {"const": True},
                    "needs_rebuild": {"const": 0},
                    "diagnostics": {
                        "properties": {
                            "healthy": {"const": True},
                            "truncated": {"const": False},
                        }
                    },
                    "equation_control": {
                        "properties": {
                            "controlled": {"const": False},
                            "equation_indices": {"maxItems": 0},
                        }
                    },
                    "design_table_controlled": {"const": False},
                    "downstream": {
                        "if": {"properties": {"applicable": {"const": True}}},
                        "then": {
                            "properties": {
                                field: {"type": "object"}
                                for field in (
                                    "measurement_before",
                                    "measurement_after",
                                )
                            }
                        },
                    },
                }
            )
    if name == "document.export":
        schema.setdefault("allOf", []).append({
            "if": {"required": ["step_preferences"], "properties": {"ok": {"const": True}}},
            "then": {"required": ["step_output"],
                     "properties": {"step_preferences": {"required": ["after"],
                                    "properties": {"restored": {"const": True}}}},
                     "not": {"required": ["preference_restore_errors"]}},
        })
    if name == "document.export":
        schema.setdefault("allOf", []).append({
            "if": {"required": ["step_preferences"], "properties": {
                "ok": {"const": True}, "step_preferences": {"properties": {
                    "before": {"required": ["swStepExportSplitPeriodic"]}}}}},
            "then": {"properties": {"step_preferences": {"required": ["stages"], "properties": {
                "requested": {"required": ["swStepExportSplitPeriodic"]},
                "after": {"required": ["swStepExportSplitPeriodic"]},
                "stages": {"minItems": 4},
            }}}},
        })
    if name == "document.export":
        schema.setdefault("allOf", []).append({
            "if": {"required": ["step_normalization"], "properties": {"ok": {"const": True}}},
            "then": {"required": ["step_output", "step_preferences"], "properties": {
                "save_warnings": {"const": 0}, "step_normalization": {
                    "required": ["manifest_path", "lossy", "original_ids_recovered", "original_sha256",
                                 "normalized_sha256", "face_count", "edits"],
                },
            }},
        })
    if name in ("document.render", "document.export"):
        if name == "document.export":
            schema["then"]["properties"] = {
                "api_saved": {"const": True}, "save_errors": {"const": 0},
                "stl_preferences": {"required": ["before", "requested", "readback", "after", "constants",
                                                   "mutation_attempted", "restored", "cleanup_errors"],
                                    "properties": {"restored": {"const": True}, "cleanup_errors": {"maxItems": 0}}},
                "stl_source_state": {"required": ["before", "after", "unchanged"],
                                     "properties": {"unchanged": {"const": True}},
                                     "not": {"required": ["observation_error"]}},
            }
        schema["properties"]["artifact"] = deepcopy(ARTIFACT)
        artifact = schema["properties"]["artifact"]
        if name == "document.render":
            artifact["properties"]["kind"] = {"const": "image"}
            artifact["properties"]["media_type"] = {"const": "image/bmp"}
            artifact["required"].append("media_type")
        else:
            artifact["properties"]["kind"] = {"const": "cad-export"}
            artifact["required"].append("format")
    if name in ("dimension.inspect", "dimension.set"):
        schema = _extend_linear_result_schema(name, schema)
        if name == point_distance.OP:
            schema = point_distance.extend_schema(schema)
    if name == "dimension.discover-rectangle":
        schema["properties"]["inspections"] = _object(
            {
                kind: _native_linear_inspection_schema(kind)
                for kind in ("width", "height")
            }
        )
        schema["then"]["properties"] = {
            "document": {"properties": {"update_stamp": INTEGER}},
            "dimensions": {
                "required": ["width"],
                "properties": {
                    kind: {"required": list(_DIMENSION["properties"])}
                    for kind in ("width", "height")
                },
            },
            "inspections": {
                "required": ["width"],
                "properties": {
                    kind: {
                        "properties": {
                            "ok": {"const": True},
                            "geometry_verification": {
                                "properties": {"passed": {"const": True}}
                            },
                        }
                    }
                    for kind in ("width", "height")
                },
            },
            "observation": {
                "required": ["before", "after", "configuration_matched", "unchanged"],
                "properties": {
                    field: {"const": True}
                    for field in ("configuration_matched", "unchanged")
                },
            },
            "geometry_verification": {
                "properties": {
                    field: {"const": True}
                    for field in ("passed", "size_matched", "center_preserved")
                }
            },
        }
        schema["else"]["properties"] = {
            "dimensions": {
                "properties": {
                    kind: {"not": {"required": ["dimension_id"]}}
                    for kind in ("width", "height")
                }
            }
        }
        schema["then"]["if"] = {"required": ["width_only"]}
        schema["then"]["then"] = {"properties": {
            field: {"not": {"required": ["height"]}} for field in ("dimensions", "inspections")
        }}
        schema["then"]["else"] = {"properties": {
            field: {"required": ["height"]} for field in ("dimensions", "inspections")
        }}
    return deepcopy(schema)


def _linear_result_schema(name, diameter_schema):
    """Rectangle role contracts, also used for native readback snapshots."""
    linear = deepcopy(diameter_schema)
    linear["properties"]["dimension"] = _linear_dimension("width")
    linear["properties"]["dimension"]["properties"]["kind"] = {
        "enum": ["width", "height"]
    }
    linear["properties"]["modification_may_have_happened"] = {"const": True}
    linear["then"]["properties"]["dimension"]["properties"].update(
        driven_state={"enum": [0, 1, 2]},
        configuration={"type": "string", "minLength": 1, "pattern": r"\S"},
        native_name={"type": "string", "minLength": 1, "pattern": r"\S"},
    )
    if name == "dimension.inspect":
        linear["properties"].update(
            geometry_verification=_LINEAR_INSPECT_GEOMETRY,
            observation=_LINEAR_OBSERVATION,
        )
        linear["then"]["required"].append("observation")
        linear["then"]["properties"]["observation"] = {
            "required": ["before", "after", "configuration_matched", "unchanged"],
            "properties": {
                field: {"const": True}
                for field in ("configuration_matched", "unchanged")
            },
        }
        linear["then"]["not"] = {
            "anyOf": [
                {"required": ["error"]},
                {"required": ["modification_may_have_happened"]},
            ]
        }
    else:
        # These two are native readback snapshots, before wire IDs/document
        # context are added. They are not nested transport responses.
        observation = _linear_result_schema(
            "dimension.inspect", _diameter_inspect_schema()
        )
        for field in ("document", "dimension_id", "sketch_id"):
            if field in observation["then"]["required"]:
                observation["then"]["required"].remove(field)
        for field in ("dimension_id", "sketch_id"):
            observation["then"]["properties"]["dimension"]["required"].remove(field)
        linear["properties"].update(
            height_anchor={"enum": ["center", "bottom", "top"]},
            width_anchor={"enum": ["center", "left", "right"]},
            geometry_verification=_RECTANGLE_SIZE_VERIFICATION,
            before=observation,
            after=observation,
            final_state=_DIMENSION_DISCOVERY_STATE,
        )
        linear["then"]["required"].extend(["before", "after", "final_state"])
        linear["then"]["properties"]["dimension"]["properties"]["driven_state"] = {
            "const": 2
        }
        linear["then"]["properties"]["geometry_verification"] = {
            "properties": {
                field: {"const": True}
                for field in ("passed", "size_matched")
            }
        }
        linear["then"]["properties"].update(
            {
                field: {
                    "properties": {
                        "ok": {"const": True},
                        "geometry_verification": {
                            "properties": {"passed": {"const": True}}
                        },
                    }
                }
                for field in ("before", "after")
            }
        )
        linear["then"]["not"] = {
            "anyOf": [
                {"required": ["error"]},
                {"required": ["modification_may_have_happened"]},
            ]
        }
    return linear


def _native_linear_inspection_schema(kind):
    schema = _linear_result_schema("dimension.inspect", _diameter_inspect_schema())
    schema["then"]["required"].remove("document")
    descriptor = schema["properties"]["dimension"]["properties"]
    descriptor["kind"] = {"const": kind}
    for field in ("dimension_id", "sketch_id"):
        del descriptor[field]
        schema["then"]["properties"]["dimension"]["required"].remove(field)
    return schema


def _diameter_inspect_schema():
    # Build the narrow original read shape directly to avoid recursive catalog
    # expansion while embedding native linear readback in a set result.
    fields, required = _RESULT_FIELDS["dimension.inspect"]
    return {
        **_object(
            {
                "ok": BOOL,
                "action": {"const": "dimension.inspect"},
                "document": DOCUMENT,
                "session_id": STRING,
                "warnings": WARNINGS,
                "error": ERROR,
                **deepcopy(fields),
            },
            ("ok", "action"),
        ),
        "if": {"properties": {"ok": {"const": True}}},
        "then": {
            "required": list(required),
            "not": {"required": ["error"]},
            "properties": {
                "dimension": {
                    "required": list(_DIMENSION["properties"]),
                    "properties": {"value": {"type": "number", "exclusiveMinimum": 0}},
                }
            },
        },
        "else": {"required": ["error"]},
    }


def _extend_linear_result_schema(name, diameter_schema):
    """Discriminated union: adding rectangle roles never weakens diameters."""
    linear = _linear_result_schema(name, diameter_schema)
    schema = deepcopy(diameter_schema)
    for key in ("if", "then", "else"):
        schema.pop(key)
    schema["properties"].update(deepcopy(linear["properties"]))
    schema["properties"]["dimension"]["properties"]["kind"] = {
        "enum": ["diameter", "width", "height"]
    }
    schema["properties"]["geometry_verification"] = {
        "oneOf": [
            diameter_schema["properties"]["geometry_verification"],
            linear["properties"]["geometry_verification"],
        ]
    }
    for branch in (diameter_schema, linear):
        for key in ("$id", "$schema", "title"):
            branch.pop(key, None)
    schema["allOf"] = [
        {
            "if": {
                "required": ["dimension"],
                "properties": {
                    "dimension": {
                        "required": ["kind"],
                        "properties": {"kind": {"enum": ["width", "height"]}},
                    }
                },
            },
            "then": linear,
            "else": diameter_schema,
        }
    ]
    return schema


@lru_cache(maxsize=32)
def _validator(name: str):
    # Lazy import keeps help/version independent of validator import costs.
    from jsonschema import Draft202012Validator
    from .operation_schemas import OPERATION_CATALOG

    return Draft202012Validator(OPERATION_CATALOG[name].result)


class OperationResultInvalid(RuntimeError):
    """An adapter returned a result outside its advertised contract."""


def _validate_result(name: str, result: Any, validator: Any) -> None:
    # jsonschema accepts Python NaN/Infinity as numbers; wire JSON does not.
    # Check the actual UTF-8 encoding too, so malformed native text cannot make
    # a later socket write fail instead of returning a structured adapter error.
    try:
        json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeError) as exc:
        raise OperationResultInvalid(
            f"{name}: result is not finite UTF-8 JSON: {exc}"
        ) from exc
    error = next(validator.iter_errors(result), None)
    if error is not None:
        path = ".".join(str(item) for item in error.absolute_path) or "result"
        raise OperationResultInvalid(f"{name}: {path}: {error.message}")


def _validate_dimension_discovery_state(result: Dict[str, Any]) -> None:
    if result["ok"] is not True:
        return
    observation = result["observation"]
    before, after = observation["before"], observation["after"]
    dimension = result["dimension"]
    if (
        before != after
        or dimension["configuration"] != before["configuration"]
        or result["editing"] != before["editing"]
        or result["document"]["update_stamp"] != after["update_stamp"]
        or ("sketch_id" in dimension and dimension["sketch_id"] != result["sketch_id"])
    ):
        raise OperationResultInvalid(
            "dimension.discover-diameter: inconsistent read-only observation state"
        )


@lru_cache(maxsize=1)
def _dimension_discovery_observation_validator():
    from jsonschema import Draft202012Validator

    schema = operation_result_schema("dimension.discover-diameter")
    # Native observations have no wire handles yet. Validate every other
    # success field before allowing registration to create/reuse an m-ID.
    required = schema["then"]["properties"]["dimension"]["required"]
    required.remove("dimension_id")
    required.remove("sketch_id")
    return Draft202012Validator(schema)


def validate_dimension_discovery_observation(result: Dict[str, Any]) -> None:
    _validate_result(
        "dimension.discover-diameter",
        result,
        _dimension_discovery_observation_validator(),
    )
    _validate_dimension_discovery_state(result)


def _validate_rectangle_creation(result: Dict[str, Any]) -> None:
    if result["ok"] is not True:
        return
    verification = result["geometry_verification"]
    before = result["geometry_before"]
    for phase, evidence in (
        ("width", result["steps"]["width"]),
        ("height", result["steps"]["height"]),
        ("final", verification),
    ):
        actual = evidence["actual"]
        expected_height = (
            before["height_mm"]
            if phase == "width"
            else verification["expected_height_mm"]
        )
        if (
            evidence["expected_width_mm"] != verification["expected_width_mm"]
            or evidence["expected_height_mm"] != expected_height
            or evidence["expected_center_mm"] != before["center_mm"]
            or any(
                not isclose(value, expected, rel_tol=0, abs_tol=1e-6)
                for value, expected in (
                    (actual["width_mm"], evidence["expected_width_mm"]),
                    (actual["height_mm"], expected_height),
                    *[
                        (actual["center_mm"][axis], before["center_mm"][axis])
                        for axis in ("x", "y", "z")
                    ],
                )
            )
        ):
            raise OperationResultInvalid(
                "sketch.dimension-rectangle: inconsistent native size/center evidence"
            )
    if (
        any(
            not isclose(
                result["dimensions"][kind]["value"],
                verification[f"expected_{kind}_mm"],
                rel_tol=0,
                abs_tol=1e-6,
            )
            or (
                "sketch_id" in result["dimensions"][kind]
                and result["dimensions"][kind]["sketch_id"] != result["sketch_id"]
            )
            for kind in ("width", "height")
        )
        or result["dimensions"]["width"]["configuration"]
        != result["dimensions"]["height"]["configuration"]
    ):
        raise OperationResultInvalid(
            "sketch.dimension-rectangle: inconsistent dimension bindings"
        )


@lru_cache(maxsize=1)
def _rectangle_creation_observation_validator():
    from jsonschema import Draft202012Validator

    schema = operation_result_schema("sketch.dimension-rectangle")
    for kind in ("width", "height"):
        required = schema["then"]["properties"]["dimensions"]["properties"][kind][
            "required"
        ]
        required.remove("dimension_id")
        required.remove("sketch_id")
    return Draft202012Validator(schema)


def validate_rectangle_creation_observation(result: Dict[str, Any]) -> None:
    _validate_result(
        "sketch.dimension-rectangle",
        result,
        _rectangle_creation_observation_validator(),
    )
    _validate_rectangle_creation(result)


def _validate_rectangle_discovery(result):
    if "preflight" in result:
        if (not result["ok"] or result.get("width_only") or result["editing"]
                or result["constraint_status"] not in (2, 3)
                or any(math.ulp(result["preflight"][key]) > 1e-6
                       for key in ("target_width_mm", "target_height_mm"))
                or any(item["dimension"]["driven_state"] != 2 or item["dimension"]["read_only"]
                       or item["design_table_controlled"] or item["equation_control"]["controlled"]
                       for item in result["inspections"].values())):
            raise OperationResultInvalid("dimension.discover-rectangle: inconsistent preflight")
    if result["ok"] is not True:
        return
    observation, geometry = result["observation"], result["geometry_verification"]
    before, after = observation["before"], observation["after"]
    actual = geometry["actual"]
    if (
        before != after
        or result["document"]["update_stamp"] != after["update_stamp"]
        or result["editing"] != after["editing"]
    ):
        raise OperationResultInvalid(
            "dimension.discover-rectangle: inconsistent read-only state"
        )
    tokens = []
    for kind in (("width",) if result.get("width_only") else ("width", "height")):
        descriptor = result["dimensions"][kind]
        native = result["inspections"][kind]
        _validate_linear_inspection(native)
        snapshot = native["geometry_verification"]
        if "dimension_id" in descriptor:
            tokens.append(descriptor["dimension_id"])
        if (
            native["observation"]["before"] != before
            or native["dimension"]
            != {
                key: value
                for key, value in descriptor.items()
                if key not in ("dimension_id", "sketch_id")
            }
            or descriptor["configuration"] != before["configuration"]
            or native["constraint_status"] != result["constraint_status"]
            or (
                "sketch_id" in descriptor
                and descriptor["sketch_id"] != result["sketch_id"]
            )
            or any(
                not isclose(value, expected, rel_tol=0, abs_tol=1e-6)
                for value, expected in (
                    (descriptor["value"], geometry[f"expected_{kind}_mm"]),
                    *[
                        (actual[f"{axis}_mm"], geometry[f"expected_{axis}_mm"])
                        for axis in ("width", "height")
                    ],
                    *[
                        (snapshot[f"actual_{axis}_mm"], actual[f"{axis}_mm"])
                        for axis in ("width", "height")
                    ],
                    *[
                        (snapshot["actual_center_mm"][axis], actual["center_mm"][axis])
                        for axis in ("x", "y", "z")
                    ],
                    *[
                        (
                            actual["center_mm"][axis],
                            geometry["expected_center_mm"][axis],
                        )
                        for axis in ("x", "y", "z")
                    ],
                )
            )
        ):
            raise OperationResultInvalid(
                "dimension.discover-rectangle: inconsistent native pair/geometry"
            )
    if len(tokens) == 2 and tokens[0] == tokens[1]:
        raise OperationResultInvalid(
            "dimension.discover-rectangle: two roles share a live ID"
        )


@lru_cache(maxsize=1)
def _rectangle_discovery_observation_validator():
    from jsonschema import Draft202012Validator

    schema = operation_result_schema("dimension.discover-rectangle")
    for kind in ("width", "height"):
        required = schema["then"]["properties"]["dimensions"]["properties"][kind][
            "required"
        ]
        required.remove("dimension_id")
        required.remove("sketch_id")
    return Draft202012Validator(schema)


def validate_rectangle_discovery_observation(result):
    _validate_result(
        "dimension.discover-rectangle",
        result,
        _rectangle_discovery_observation_validator(),
    )
    _validate_rectangle_discovery(result)


def _validate_linear_inspection(result):
    if result["ok"] is not True:
        return
    dimension, observation = result["dimension"], result["observation"]
    geometry = result["geometry_verification"]
    state = observation["after"]
    matches = isclose(
        dimension["value"],
        geometry[f"actual_{dimension['kind']}_mm"],
        rel_tol=0,
        abs_tol=1e-6,
    )
    if (
        observation["before"] != state
        or dimension["configuration"] != state["configuration"]
        or result["editing"] != state["editing"]
        or geometry["dimension_kind"] != dimension["kind"]
        or geometry["expected_value_mm"] != dimension["value"]
        or geometry["passed"] != matches
        or (
            "document" in result
            and result["document"]["update_stamp"] != state["update_stamp"]
        )
        or ("sketch_id" in result and dimension.get("sketch_id") != result["sketch_id"])
    ):
        raise OperationResultInvalid(
            "dimension.inspect: inconsistent native rectangle observation"
        )


def _validate_linear_set(result):
    before, after = result["before"], result["after"]
    _validate_linear_inspection(before)
    _validate_linear_inspection(after)
    dimension = result["dimension"]
    kind = dimension["kind"]
    other = "height" if kind == "width" else "width"
    geometry = result["geometry_verification"]
    previous = before["geometry_verification"]
    current = after["geometry_verification"]
    anchor = result.get(f"{kind}_anchor", "center")
    expected = dict(previous["actual_center_mm"])
    if anchor in ("bottom", "top"):
        delta = (result["value_mm"] - previous["actual_height_mm"]) / 2
        expected["y"] += delta if anchor == "bottom" else -delta
    if anchor in ("left", "right"):
        delta = (result["value_mm"] - previous["actual_width_mm"]) / 2
        expected["x"] += delta if anchor == "left" else -delta
    preserved = all(isclose(geometry["actual"]["center_mm"][axis], previous["actual_center_mm"][axis],
                            rel_tol=0, abs_tol=1e-6) for axis in ("x", "y"))
    if (
        any(read["dimension"]["kind"] != kind or read["constraint_status"] not in (2, 3)
            for read in (before, after))
        or result["constraint_status"] != after["constraint_status"]
        or any(
            dimension[field] != after["dimension"][field]
            for field in after["dimension"]
        )
        or before["dimension"]["configuration"] != dimension["configuration"]
        or result["before_value_mm"] != before["dimension"]["value"]
        or result["final_state"] != after["observation"]["after"]
        or f"{other}_anchor" in result
        or geometry["center_preserved"] is not preserved
        or geometry["expected_center_mm"] != expected
        or geometry[f"expected_{kind}_mm"] != result["value_mm"]
        or geometry[f"expected_{other}_mm"] != previous[f"actual_{other}_mm"]
        or ("sketch_id" in result and dimension.get("sketch_id") != result["sketch_id"])
        or any(
            not isclose(value, expected, rel_tol=0, abs_tol=1e-6)
            for value, expected in (
                (dimension["value"], result["value_mm"]),
                *[
                    (geometry["actual"][f"{axis}_mm"], geometry[f"expected_{axis}_mm"])
                    for axis in ("width", "height")
                ],
                *[
                    (geometry["actual"][f"{axis}_mm"], current[f"actual_{axis}_mm"])
                    for axis in ("width", "height")
                ],
                *[
                    (
                        geometry["actual"]["center_mm"][axis],
                        expected[axis],
                    )
                    for axis in ("x", "y", "z")
                ],
                *[
                    (
                        geometry["actual"]["center_mm"][axis],
                        current["actual_center_mm"][axis],
                    )
                    for axis in ("x", "y", "z")
                ],
            )
        )
    ):
        raise OperationResultInvalid(
            "dimension.set: inconsistent native size/center readback"
        )


def _validate_feature_state(name: str, result: Dict[str, Any]) -> None:
    if result["ok"] is not True:
        # Native failed reads publish state/error evidence only, not a usable
        # partial feature list or definition.
        if any(field in result for field in ("features", "feature", "definition")):
            raise OperationResultInvalid(
                f"{name}: failed observation published handles"
            )
        return
    observation = result["observation"]
    before, after = observation["before"], observation["after"]
    document = result["document"]
    if (
        before != after
        or not before["configuration"].strip()
        or document["type"] != 1
        or document["modified"] != after["modified"]
        or document["update_stamp"] != after["update_stamp"]
    ):
        raise OperationResultInvalid(f"{name}: inconsistent native observation state")
    features = result["features"] if name == "feature.list" else [result["feature"]]
    for feature in features:
        is_cut = feature["native_type"] == "Cut"
        native = feature["native_type"]
        family = {"Revolution": ("part-revolves", "revolve"), "Chamfer": ("part-chamfers", "chamfer"), "Fillet": ("part-fillets", "fillet"),
                  "RefAxis": ("part-reference-axes", "reference-axis"),
                  "SketchHole": ("part-simple-holes", "simple-hole"),
                  "BlendCut": ("part-loft-cuts", "loft-cut"),
                  "CirPattern": ("part-circular-patterns", "circular-pattern")}.get(native)
        scope, kind = family or ("part-extrusions", "cut-extrude" if is_cut else "boss-extrude")
        if name == "feature.list" and result["scope"] != scope:
            raise OperationResultInvalid(f"{name}: feature does not match the requested family")
        if (
            feature["kind"] != kind
            or feature["type"] not in ((native,) if family else ("ICE", native))
            or not feature["name"].strip()
            or (
                name == "feature.inspect"
                and (("feature_scope" in result["definition"]) != is_cut)
            )
        ):
            raise OperationResultInvalid(
                f"{name}: inconsistent native feature semantics"
            )
    if name == "feature.list":
        if result["count"] != len(features):
            raise OperationResultInvalid(
                f"{name}: feature count differs from observations"
            )
        ids = [feature["feature_id"] for feature in features if "feature_id" in feature]
        if len(ids) != len(set(ids)):
            raise OperationResultInvalid(f"{name}: duplicate feature handles")


@lru_cache(maxsize=2)
def _feature_observation_validator(name: str):
    from jsonschema import Draft202012Validator

    schema = operation_result_schema(name)
    descriptor = (
        schema["properties"]["features"]["items"]
        if name == "feature.list"
        else schema["properties"]["feature"]
    )
    descriptor["required"].remove("feature_id")
    del descriptor["properties"]["feature_id"]
    return Draft202012Validator(schema)


def validate_feature_observation(name: str, result: Dict[str, Any]) -> None:
    """Validate complete native reads before exposing or registering wire handles."""
    _validate_result(name, result, _feature_observation_validator(name))
    _validate_feature_state(name, result)


def _validate_entity_semantics(name: str, result: Dict[str, Any]) -> None:
    try:
        validate_entity_semantics(name, result)
    except (ValueError, OverflowError) as exc:
        raise OperationResultInvalid(str(exc)) from exc


@lru_cache(maxsize=2)
def _entity_observation_validator(name: str):
    from jsonschema import Draft202012Validator

    return Draft202012Validator(without_entity_ids(operation_result_schema(name), name))


def validate_entity_observation(name: str, result: Dict[str, Any]) -> None:
    """Validate complete private observations before registering short IDs."""
    _validate_result(name, result, _entity_observation_validator(name))
    _validate_entity_semantics(name, result)


@lru_cache(maxsize=2)
def _entity_result_validator(name: str):
    from jsonschema import Draft202012Validator

    return Draft202012Validator(operation_result_schema(name))


def validate_entity_result(name: str, result: Dict[str, Any]) -> None:
    """Check prepared entity contracts independently of operation advertisement."""
    _validate_result(name, result, _entity_result_validator(name))
    _validate_entity_semantics(name, result)


def _validate_feature_depth_result(result: Dict[str, Any]) -> None:
    def require(condition, message):
        if not condition:
            raise OperationResultInvalid("feature.set-depth: " + message)

    mutation = result["mutation"]
    flags = [
        mutation[key]
        for key in (
            "staging_attempted",
            "configuration_scope_applied",
            "commit_attempted",
            "committed",
        )
    ]
    require(
        all(not later or earlier for earlier, later in zip(flags, flags[1:])),
        "inconsistent mutation lifecycle",
    )
    if "modification_may_have_happened" in result:
        require(
            result["modification_may_have_happened"] == flags[0],
            "inconsistent possible mutation flag",
        )
    for check in result.get("selection_checks", {}).values():
        lifecycle = check["selection_access"]
        require(
            not lifecycle["acquired"] or lifecycle["attempted"],
            "access acquired without attempt",
        )
        require(
            not lifecycle["release_attempted"] or lifecycle["attempted"],
            "release without owned access",
        )
        require(
            not lifecycle["released"] or lifecycle["release_attempted"],
            "release succeeded without attempt",
        )
        require(
            not lifecycle["state_restored"] or lifecycle["released"],
            "restored without releasing access",
        )
        observation = check.get("observation", {})
        if "after" in observation:
            before, after = observation["before"], observation["after"]
            require(
                "update_stamp_changed" in observation,
                "missing selection stamp-change report",
            )
            require(
                observation["update_stamp_changed"]
                == (before["update_stamp"] != after["update_stamp"]),
                "incorrect selection stamp-change report",
            )
            if check["ok"]:
                require(
                    all(
                        before[key] == after[key]
                        for key in (
                            "configuration",
                            "modified",
                            "editing",
                            "foreground_present",
                        )
                    ),
                    "successful selection access did not restore native state",
                )
    if not result["ok"]:
        return
    require(
        result["feature_id"] == result["feature"]["feature_id"],
        "feature target mismatch",
    )
    definition = result["definition_after"]
    kind = result["feature"]["kind"]
    feature = result["feature"]
    require(
        kind == ("cut-extrude" if feature["native_type"] == "Cut" else "boss-extrude")
        and feature["type"] in ("ICE", feature["native_type"])
        and bool(feature["name"].strip()),
        "inconsistent native feature semantics",
    )
    require(
        (kind == "boss-extrude") == ("merge" in definition),
        "feature/definition kind mismatch",
    )
    require(
        definition["end_condition"] == 0
        and definition["from_type"] == 0
        and not any(
            definition[key]
            for key in ("both_directions", "thin", "forward_draft", "reverse_draft")
        )
        and (kind != "boss-extrude" or definition["merge"]),
        "unsupported successful depth definition",
    )
    require(
        isclose(
            definition["depth_mm"],
            result["requested_depth_mm"],
            rel_tol=0,
            abs_tol=1e-6,
        ),
        "native depth differs from request",
    )
    checks = result["selection_checks"]
    final_check = checks["preflight"]
    if result["depth_changed"]:
        require(
            all(flags) and result.get("rebuilt") is True,
            "uncommitted/unrebuilt depth change",
        )
        require(
            "postflight" in checks and checks["postflight"]["ok"],
            "missing successful postflight",
        )
        require(
            result["verification"]["method"]
            == "native-blind-depth-preserved-profile-and-scope",
            "wrong write verification method",
        )
        require(
            not isclose(
                result["before_depth_mm"],
                result["requested_depth_mm"],
                rel_tol=0,
                abs_tol=1e-6,
            ),
            "equal depth reported as changed",
        )
        final_check = checks["postflight"]
    else:
        require(
            not any(flags) and "rebuilt" not in result and "postflight" not in checks,
            "equal-depth call mutated/rebuilt",
        )
        require(
            result["verification"]["method"] == "guarded-equal-depth",
            "wrong equal-depth verification method",
        )
        require(
            isclose(
                result["before_depth_mm"],
                result["requested_depth_mm"],
                rel_tol=0,
                abs_tol=1e-6,
            ),
            "unequal depth reported unchanged",
        )
        require(
            result["measurement_before"] == result["measurement_after"],
            "equal-depth geometry changed",
        )
    require(
        result["final_state"] == final_check["observation"]["after"],
        "final native state drift",
    )
    require(
        result["document"]["modified"] == result["final_state"]["modified"]
        and result["document"]["update_stamp"] == result["final_state"]["update_stamp"],
        "document differs from verified final state",
    )


def _validate_document_preference_result(name, result):
    def require(condition, message):
        if not condition:
            raise ValueError(message)

    def same(first, second):
        return json.dumps(first, sort_keys=True, allow_nan=False) == json.dumps(second, sort_keys=True, allow_nan=False)

    try:
        validate_document_preference_result_values(name, result)
        if result["ok"] is not True:
            return
        document = result["document"]
        require(type(document["type"]) is int and document["type"] in (1, 2, 3),
                "preference result requires an exact native document type")
        require(type(document["update_stamp"]) is int,
                "preference result requires an exact native update stamp")
        if not name.endswith("-set"):
            return
        changed = result["changed"]
        require(result["mutation"] == {"attempted": changed, "may_have_changed": changed},
                "preference result mutation flags disagree with changed")
        require(not changed or document["modified"] is True, "changed preferences must be dirty")
        field = result.get("field")
        if name == "document.annotation-font-set":
            before, after = result["before"], result["font"]
            if field == "height_mm":
                actually_changed = (before["height_mode"] != "millimeters"
                    or not isclose(before[field], after[field], rel_tol=1e-12, abs_tol=1e-12))
                require(after["height_mode"] == "millimeters", "millimeter write returned wrong font height mode")
            elif field == "height_points":
                actually_changed = before["height_mode"] != "points" or before[field] != after[field]
                require(after["height_mode"] == "points", "point write returned wrong font height mode")
            else:
                actually_changed = type(before[field]) is not type(after[field]) or before[field] != after[field]
            require(actually_changed == changed, "font changed flag disagrees with requested field")
            if not changed:
                require(same(before, after) and same(result["native_before"], result["native_font"])
                        and result["native_normalizations"] == [], "font no-op changed an observed field")
            else:
                require(same(result["observed_font"], after)
                        and same(result["observed_native_font"], result["native_font"]),
                        "font final values disagree with post-setter observation")
        elif name == "document.display-option-set":
            before, after = result["before"], result["options"]
            require(before.keys() == after.keys() and field in after,
                    "display field/profile changed during edit")
            from .document_display_options import DISPLAY_FIELDS
            if DISPLAY_FIELDS[field]["kind"] == "Double":
                actually_changed = not isclose(before[field]["value"], after[field]["value"],
                                               rel_tol=1e-12, abs_tol=1e-12)
            else:
                actually_changed = not same(before[field], after[field])
            require(actually_changed == changed, "display changed flag disagrees with selected field")
            require(all(same(before[key], after[key]) for key in before if key != field),
                    "display edit changed an unrequested field")
            if changed:
                require(same(result["observed_options"], after), "display final values disagree with post-setter observation")
            else:
                require(same(before, after), "display no-op changed an observed field")
        else:
            before = result["before"]
            after = {key: result[key] for key in ("standard", "observed_defaults")}
            require(before["observed_defaults"]["document_type"] == document["type"],
                    "standard before snapshot belongs to another document type")
            require(before["standard"]["value"] not in ("custom", "other"),
                    "custom/unknown standard source is read-only")
            require(after["standard"]["value"] not in ("custom", "other"),
                    "custom/unknown standard target is read-only")
            require((before["standard"]["native_value"] != after["standard"]["native_value"]) == changed,
                    "standard changed flag disagrees with native standard")
            if changed:
                require(same(result["after"], after) and same(result["final"], after),
                        "standard after/final/readback snapshots disagree")
                observed_change = not same(before["observed_defaults"], after["observed_defaults"])
                require(result["observed_defaults_changed"] is observed_change,
                        "standard observed-defaults change flag disagrees with snapshots")
            else:
                require(same(before, after), "standard no-op changed observed defaults")
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise OperationResultInvalid(name + ": " + str(error)) from error


def validate_operation_result(name: str, result: Any) -> None:
    _validate_result(name, result, _validator(name))
    if name in ("document.equations", "document.set-equation"):
        from . import equation_edit
        try:
            equation_edit.validate_result(name, result)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == "document.diagnose" and "assembly_references" in result:
        try:
            assembly_diagnostics.validate(result)
        except (KeyError, TypeError, ValueError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == "document.open" and "load_diagnostics" in result:
        try:
            expected = document_load.explain(result["api_errors"], result["api_warnings"])
        except (KeyError, ValueError) as exc:
            raise OperationResultInvalid("missing or invalid file load masks") from exc
        if result["load_diagnostics"] != expected:
            raise OperationResultInvalid("inconsistent file load diagnostics")
    if name == "feature.extrude-profile":
        from .profile_extrusion_replies import validate_result

        try:
            validate_result(result)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == parametric_edits.loft_edit.OP:
        try:
            parametric_edits.loft_edit.check_result(result)
        except (KeyError, TypeError, ValueError) as exc:
            raise OperationResultInvalid(f"invalid loft edit proof: {exc}") from exc
    if name == parametric_edits.LOFT_SCOPE and "loft_scope" in result:
        scope = result["loft_scope"]
        solids = scope.get("solid_count", 1)
        if (type(solids) is not int or type(scope.get("target_body_index", 0)) is not int
                or ("target_body_index" in scope) != (solids > 1)
                or ("target_reference_sha256" in scope) != (solids > 1)
                or scope.get("target_body_index", 0) >= solids
                or ("diagnostics_before" in scope) != ("needs_rebuild_before" in scope)
                or (scope["identity_verified"] and (not scope["released"] or result["cleanup_errors"]))):
            raise OperationResultInvalid("inconsistent loft target or prior diagnostics")
        if result["ok"] and (solids > 1 or "guides" in scope) and not {
                "stamp_during", "diagnostics_before", "passive_explicit", "passive_auto_select",
                "passive_body_count", "matches_rollback_body", "matches_tree_end_body"} <= scope.keys():
            raise OperationResultInvalid("incomplete multibody or dual-guide loft verification")
    if name == parametric_edits.LOFT_SCOPE and (
            result["ok"] or "empty_scope_rollback_order" in result.get("loft_scope", {})):
        scope = result["loft_scope"]
        try:
            if "empty_scope_rollback_order" in scope:
                loft_sections.validate_empty_context(result)
            frame = result["parametric"]
            loft_sections.validate_scope_frame(scope, frame)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"invalid loft section proof: {exc}") from exc
        if (scope["stamp_before"] >= scope["stamp_after"] or
                not scope["stamp_before"] <= scope.get("stamp_during", scope["stamp_before"]) <= scope["stamp_after"] or
                scope["stamp_after"] != frame["update_stamp"] or
                scope["stamp_after"] != result["document"].get("update_stamp") or
                frame["scope"] != "tree_end" or not any(
                    f["index"] == scope["feature_index"] and f["name"] == scope["feature_name"]
                    and f["kind"] == "BlendCut" and not f["suppressed"] and not f["rolled_back"]
                    for f in frame["features"])):
            raise OperationResultInvalid("inconsistent loft scope verification")
    if name == "feature.revolve-cut":
        from .revcut import validate_result
        try:
            validate_result(result)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == face_circle.OP:
        mutation = result["mutation"]
        if (mutation["attempted"] or result["cleanup_errors"]) and not mutation["may_have_changed"]:
            raise OperationResultInvalid("unsafe face circle mutation state")
        if result["ok"]:
            doc = result["document"]
            if (not mutation["attempted"] or result["cleanup_errors"] or not result["support_verified"]
                    or doc["type"] != 1 or not doc["active"] or not doc["modified"] or doc["path"]
                    or doc["update_stamp"] != result["update_stamp"] or result["center_sketch_mm"][2] != 0
                    or not all(math.isfinite(v) for v in (*result["center_mm"], *result["center_sketch_mm"],
                                                          result["radius_mm"]))):
                raise OperationResultInvalid("incomplete face circle verification")
        elif "sketch_id" in result or result.get("support_verified"):
            raise OperationResultInvalid("refused face circle cannot issue a verified sketch")
    if name in reference_planes.OPERATIONS:
        try:
            reference_planes.validate_result(name, result)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name in simple_hole.OPERATIONS and result["ok"]:
        try:
            simple_hole.verify_success(name, result)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name in linear_pattern_edit.OPERATIONS:
        try:
            linear_pattern_edit.validate_result(name, result)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in perpendicular_lines.OPERATIONS and result["ok"]:
        try:
            perpendicular_lines.check_result(name, result)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == sweep_cut.OPERATION:
        try:
            sweep_cut.validate_result(result)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name in (line_constraints.CREATE, line_constraints.INSPECT, line_length.CREATE, line_length.INSPECT) and result["ok"]:
        try:
            if name in (line_length.CREATE, line_length.INSPECT):
                line_length.check_length(result)
                if name == line_length.CREATE and type(result["setter_status"]) is not int:
                    raise ValueError("expected native integer dimension setter status")
            else:
                line_constraints.check_lines(result)
            doc = result["document"]
            writing = name in (line_constraints.CREATE, line_length.CREATE)
            if (result["modification_may_have_happened"] is not writing or result.get("warnings")
                    or not doc.get("document_id") or doc["type"] != 1 or not doc.get("active")
                    or doc["update_stamp"] != result["update_stamp"]
                    or (writing and (doc["path"] or not doc["modified"]))):
                raise ValueError("inconsistent constraint document or mutation")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name in (three_hole_plate.OPERATION, three_hole_plate.INSPECT) and result["ok"]:
        try:
            three_hole_plate.verify_result(result, writing=name == three_hole_plate.OPERATION)
        except (KeyError, TypeError, RuntimeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == two_hole_plate.OPERATION and result["ok"]:
        try:
            expected = two_hole_plate.validate(**result["dimensions"])
            two_hole_plate.verify_metrics(result["metrics"], expected, depth_mm=result["dimensions"]["depth_mm"])
            doc = result["document"]
            if (not result["modification_may_have_happened"] or result.get("warnings")
                    or not doc.get("document_id") or doc["type"] != 1 or doc["path"]
                    or doc["update_stamp"] != result["update_stamp"] or not doc["modified"]
                    or not doc.get("active")):
                raise ValueError("inconsistent plate document or mutation")
        except (KeyError, TypeError, RuntimeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name in drawing_sheet_edits.OPERATIONS:
        try:
            drawing_sheet_edits.validate_result(name, result)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in ("drawing.sheet.list", "drawing.sheet.current", "drawing.sheet.activate") and result["ok"]:
        names = result["sheet_names"]
        doc = result["document"]
        if (len(set(n.casefold() for n in names)) != len(names)
                or any(not n.strip() or "\0" in n for n in names)
                or result["current_sheet"] not in names or doc["type"] != 3 or not doc["path"]
                or not doc.get("document_id") or doc.get("active") is not True or doc["modified"]
                or type(result["update_stamp"]) is not int or result["update_stamp"] != doc["update_stamp"]):
            raise OperationResultInvalid(name + ": inconsistent drawing sheet observation")
        if name == "drawing.sheet.activate":
            changed = result["previous_sheet"] != result["current_sheet"]
            if (result["previous_sheet"] not in names or result["current_sheet"] != result["requested_sheet"]
                    or result["changed"] is not changed
                    or result["mutation"] != {"attempted": changed, "may_have_changed": changed}):
                raise OperationResultInvalid(name + ": inconsistent sheet activation evidence")
    if name in circle_position.OPERATIONS and result["ok"]:
        try:
            circle_position.verify_success(name, result)
        except (TypeError, ValueError, OverflowError, KeyError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name in ("drawing.detail", "drawing.detail-create", "drawing.detail-label-set",
                "drawing.section", "drawing.section-create") and result["ok"] is True:
        create = name.endswith("-create")
        section = name.startswith("drawing.section")
        detail = result["section" if section else "detail"]
        label_edit = name == "drawing.detail-label-set"
        changed = create or (label_edit and result["previous_label"] != detail["label"])
        views = result["views"]
        parent = [view for view in views if view["name"] == detail["parent_view"]]
        if (result["verified"] is not True or result["cleanup_errors"]
                or result["mutation"] != {"attempted": changed, "may_have_changed": changed}
                or result["document"]["type"] != 3
                or len(parent) != 1 or detail["view"] == parent[0]
                or views.count(detail["view"]) != 1
                or (not section and detail["parent_sketch_circle_m"][2] <= 0)
                or (changed and not result["document"]["modified"])
                or (create and len(views) != 4)):
            raise OperationResultInvalid(name + ": inconsistent derived view evidence")
    if name in ("document.detailing-part-slot-option-set", "document.detailing-assembly-option-set") and result["ok"] is True:
        before, after, field = result["before"], result["options"], result["field"]
        part_slot = name == "document.detailing-part-slot-option-set"
        guards = PART_SLOT_GUARDS if part_slot else assembly_center_mark_guards(field)
        changed = before[field] != after[field]
        if (result["write_enabled"] is not True or result["document"]["active"] is not False
                or any(before[key] is not value or after[key] is not value for key, value in guards.items())
                or result["changed"] is not changed
                or result["mutation"] != {"attempted": changed, "may_have_changed": changed}
                or (changed and (result["document"]["modified"] is not True
                                 or result.get("native_return") is not True
                                 or result.get("after_set") != after or result.get("after_dirty") != after))
                or (not changed and any(key in result for key in ("native_return", "after_set", "after_dirty")))):
            label = "part-slot" if part_slot else "assembly center-mark"
            raise OperationResultInvalid(name + f": inconsistent {label} mutation lifecycle")
    if name == "document.detailing-line-option-set" and result["ok"] is True:
        before, after, field = result["before"], result["options"], result["field"]
        changed = before[field] != after[field]
        if (result["write_enabled"] is not True or result["changed"] != changed or result["mutation"] !=
                {"attempted": changed, "may_have_changed": changed}
                or any(before[key] != after[key] for key in DETAILING_LINE_SNAPSHOT_FIELDS if key != field)
                or (changed and (result["document"]["modified"] is not True
                                 or result.get("native_return") is not True))):
            raise OperationResultInvalid(name + ": inconsistent drawing line mutation lifecycle")
    if name == "document.detailing-option-set" and result["ok"] is True:
        before, after, field = result["before"], result["options"], result["field"]
        changed = before[field] != after[field]
        if (result["changed"] != changed or result["mutation"] !=
                {"attempted": changed, "may_have_changed": changed}
                or any(before[key] != after[key] for key in DETAILING_FIELDS if key != field)
                or (changed and (result["document"]["modified"] is not True
                                 or result.get("native_return") is not True))):
            raise OperationResultInvalid(name + ": inconsistent detailing mutation lifecycle")
    if name == "document.tolerance-set" and result["ok"] is True:
        before, after, field = result["before"], result["options"], result["field"]
        changed = before[field] != after[field]
        if (changed != result["changed"] or result["mutation"] != {"attempted": changed, "may_have_changed": changed}
                or any(before[key] != after[key] for key in before if key != field)
                or (changed and result["document"]["modified"] is not True)):
            raise OperationResultInvalid(name + ": inconsistent tolerance edit lifecycle")
    if name in ("document.font-scopes", "document.font-scope-set"):
        for key in ("fonts", "before", "observed_fonts"):
            if key in result:
                try:
                    validate_font_scopes(result[key])
                except ValueError as exc:
                    raise OperationResultInvalid(str(exc)) from exc
    if name in ("document.font-scopes", "document.font-scope-set"):
        optional = []
        for scope in DRAWING_FONT_CAS:
            if name == "document.font-scopes":
                optional.append(scope)
                continue
            snapshots = ("before_" + scope, scope, "observed_" + scope)
            if result.get("scope") != scope and any(key in result for key in snapshots):
                raise OperationResultInvalid(f"{name}: {scope} snapshots require the {scope} scope")
            optional.extend(snapshots)
        for key in optional:
            if key in result:
                try:
                    validate_font_snapshot(result[key])
                except ValueError as exc:
                    raise OperationResultInvalid(str(exc)) from exc
    if name == "document.font-scope-set" and result["ok"] is True:
        before, after = result["before"], result["fonts"]
        scope, field = result["scope"], result["field"]
        if scope in DRAWING_FONT_CAS:
            old = result["before_" + scope]
            new = result[scope]
            observed = "observed_" + scope
            values = (old[field], new[field])
            changed = values[0] != values[1]
            if field == "height_points":
                if scope == GENERAL_TABLE_SCOPE:
                    point_source, point_target = general_table_points_source_supported, general_table_points_target_supported
                else:
                    point_source, point_target = linear_points_source_supported, linear_points_target_supported
                endpoints = point_target(new) and (point_source(old) if changed else point_target(old))
                permits_change = endpoints
            else:
                if scope == GENERAL_TABLE_SCOPE and field == "height_mm":
                    supported = general_table_height_mm_snapshot_supported
                    transition = GENERAL_TABLE_HEIGHT_MM_TRANSITION
                elif scope == GENERAL_TABLE_SCOPE and field == "bold":
                    supported = general_table_bold_snapshot_supported
                    transition = GENERAL_TABLE_BOLD_TRANSITION
                elif scope == GENERAL_TABLE_SCOPE and field in GENERAL_TABLE_DECORATION_FIELDS:
                    def supported(font):
                        return general_table_decoration_snapshot_supported(font, field)
                    transition = (False, True)
                elif scope == GENERAL_TABLE_SCOPE and field == "italic":
                    supported = general_table_italic_snapshot_supported
                    transition = GENERAL_TABLE_ITALIC_TRANSITION
                elif scope == LINEAR_SCOPE and field == "height_mm":
                    supported = linear_height_mm_snapshot_supported
                    transition = LINEAR_HEIGHT_MM_TRANSITION
                elif scope == LINEAR_SCOPE and field == "bold":
                    supported = linear_bold_snapshot_supported
                    transition = LINEAR_BOLD_TRANSITION
                elif scope == LINEAR_SCOPE and field in LINEAR_DECORATION_FIELDS:
                    def supported(font):
                        return linear_decoration_snapshot_supported(font, field)
                    transition = (False, True)
                elif scope == LINEAR_SCOPE and field == "italic":
                    supported = linear_italic_snapshot_supported
                    transition = LINEAR_ITALIC_TRANSITION
                else:
                    supported = drawing_typeface_snapshot_supported
                    transition = GENERAL_TABLE_TYPEFACES
                endpoints = supported(old) and supported(new)
                permits_change = values == transition
            coherent = (result["document"]["type"] == 3 and before == after and endpoints
                        and (not changed and old == new
                             and observed not in result and "observed_fonts" not in result
                             or changed and permits_change
                             and new == result.get(observed) and after == result.get("observed_fonts"))
                        and font_unrequested_fields_match(old, new, field))
        else:
            changed = before != after
            coherent = (all(before[key] == after[key] for key in FONT_SCOPES if key != scope)
                        and font_unrequested_fields_match(before[scope], after[scope], field))
        if (result["changed"] is not changed or not coherent
                or result["mutation"] != {"attempted": changed, "may_have_changed": changed}
                or (changed and result["document"]["modified"] is not True)):
            raise OperationResultInvalid(name + ": inconsistent scoped font mutation evidence")
    if name == "document.line-font-set" and result["ok"] is True:
        before, after, field = result["before"], result["options"], result["field"]
        changed = before[field] != after[field]
        if (changed != result["changed"] or result["mutation"] != {"attempted": changed, "may_have_changed": changed}
                or any(before[k] != after[k] for k in LINE_FONT_FIELDS if k != field)
                or (changed and result["document"]["modified"] is not True)):
            raise OperationResultInvalid(name + ": inconsistent line font mutation")
    if name == SET_PRECISION and result["ok"] is True:
        before, after = result["before"], result["profile"]
        old, new = before["values"]["diameter"], after["values"]["diameter"]
        changed = old != new
        expected = {**before, "values": {**before["values"], "diameter": new}}
        if (not permits_transition(old, new) or not exact_snapshot(expected, after)
                or result["changed"] is not changed or result["mutation"] != {"attempted": changed, "may_have_changed": changed}
                or result["document"]["type"] != 1 or result["document"]["active"] is not False
                or (changed and (result["document"]["modified"] is not True or result.get("native_return") is not True))
                or (not changed and "native_return" in result)):
            raise OperationResultInvalid(name + ": inconsistent Diameter precision lifecycle")
    if name == "document.dimension-format-set" and result["ok"] is True:
        before, after, field = result["before"], result["format"], result["field"]
        changed = before[field] != after[field]
        if (changed != result["changed"] or result["mutation"]["attempted"] != changed
                or result["mutation"]["may_have_changed"] != changed
                or any(before[key] != after[key] for key in DIMENSION_FORMAT_FIELDS if key != field)
                or (changed and (result["document"]["modified"] is not True
                                 or result.get("native_return") is not True))):
            raise OperationResultInvalid(name + ": inconsistent dimension display mutation lifecycle")
    if name in ("document.image-quality", "document.image-quality-set"):
        try:
            for key in ("before", "quality", "observed_quality"):
                if key in result:
                    validate_quality(result[key])
            if name.endswith("-set") and result["ok"] is True:
                before, after = result["before"], result["quality"]
                changed = not exact_snapshot(before, after)
                expected_mutation = {"attempted": changed, "may_have_changed": changed}
                if (result["changed"] is not changed or result["mutation"] != expected_mutation
                        or result["linked_changes"] != linked_changes(before, after, result["field"])
                        or (changed and (result["document"]["modified"] is not True
                            or result.get("native_return") is not True
                            or not exact_snapshot(result.get("observed_quality"), after)))
                        or (not changed and ("native_return" in result or "observed_quality" in result))):
                    raise ValueError("image quality lifecycle or coupled-change evidence disagrees")
        except (ValueError, RuntimeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in _DOCUMENT_PREFERENCE_OPERATIONS:
        _validate_document_preference_result(name, result)
    if name in TABLE_READ_OPERATIONS + TABLE_WRITE_OPERATIONS:
        hole = name.startswith("document.hole-table-")
        fields = HOLE_TABLE_SNAPSHOT_FIELDS if hole else TABLE_FIELDS
        if hole and "document" in result and result["document"]["type"] != 3:
            raise OperationResultInvalid(name + ": hole table defaults require a drawing")
        for key in ("before", "options"):
            if key in result:
                try:
                    validate_table_options(result[key], hole=hole)
                    for field, entry in result[key].items():
                        if "document" in result:
                            unavailable = result["document"]["type"] not in fields[field]["types"]
                            if unavailable != ("unavailable" in entry):
                                raise ValueError("inconsistent table field applicability")
                except ValueError as error:
                    raise OperationResultInvalid(name + ": " + str(error)) from error
        if name.endswith("-set") and result["ok"] is True:
            before, after, field = result["before"], result["options"], result["field"]
            changed = before[field] != after[field]
            if ("unavailable" in after[field] or changed != result["changed"]
                    or result["mutation"] != {"attempted": changed, "may_have_changed": changed}
                    or (changed and result.get("native_returned") is not True)
                    or (not changed and "native_returned" in result)
                    or any(before[key] != after[key] for key in fields if key != field)
                    or (changed and result["document"]["modified"] is not True)):
                raise OperationResultInvalid(name + ": inconsistent table edit lifecycle")
    if name in ("document.unit-profile", "document.unit-profile-set"):
        try:
            for field in ("before", "unit_profile", "observed"):
                if field in result: validate_unit_profile(result[field])
            if result.get("ok") is True:
                if result["unit_profile"]["document_type"] != result["document"]["type"]:
                    raise ValueError("unit profile document type differs")
                if name.endswith("-set"):
                    before, after = result["before"], result["unit_profile"]
                    changed = unit_profile_key(before) != unit_profile_key(after)
                    if result["changed"] is not changed or result["mutation"] != {"attempted": changed, "may_have_changed": changed}:
                        raise ValueError("unit profile mutation receipt differs")
                    if changed:
                        if result.get("native_return_value") is not True or result["document"]["modified"] is not True:
                            raise ValueError("unit profile change lacks native success/dirty evidence")
                        if result["field"] == "system":verify_calibrated_system_after(before, after)
                        else:verify_scalar_after(before, after, result["field"], after["values"][result["field"]]["native_value"])
        except (ValueError, RuntimeError, KeyError, TypeError) as error:
            raise OperationResultInvalid(name + ": " + str(error)) from error
    if name in ("document.annotation-options", "document.annotation-option-set"):
        for key in ("before", "options"):
            if key not in result:
                continue
            for field, entry in result[key].items():
                kind = ANNOTATION_FIELDS[field]["kind"]
                valid = (entry["value"] == entry["native_value"] if kind == "Toggle" else
                         isclose(entry["value"], entry["native_value"] * 1000.0,
                                 rel_tol=1e-12, abs_tol=1e-12) if kind == "Double" else True)
                if not valid:
                    raise OperationResultInvalid(name + ": inconsistent annotation scalar/native value")
        if name.endswith("-set") and result["ok"] is True:
            before, after, field = result["before"], result["options"], result["field"]
            changed = before[field] != after[field]
            attempted = result["mutation"]["attempted"]
            possible = result["mutation"]["may_have_changed"]
            if (changed != result["changed"] or attempted != changed or possible != changed
                    or any(before[key] != after[key] for key in ANNOTATION_FIELDS if key != field)
                    or (changed and result["document"]["modified"] is not True)):
                raise OperationResultInvalid(name + ": inconsistent annotation edit lifecycle")
    if name == point_distance.OP and "point_distance" in result:
        try:
            point_distance.validate_result(result)
        except (ValueError, TypeError, OverflowError, KeyError) as exc:
            raise OperationResultInvalid("inconsistent distance edit") from exc
    if name == sketch_constraints.OP:
        try:
            sketch_constraints.validate_result(result)
        except (ValueError, TypeError, OverflowError, KeyError) as exc:
            raise OperationResultInvalid("inconsistent sketch constraint") from exc
    if name in ("sketch.set-pitch", "sketch.dimension-pitch", "sketch.set-grid"):
        from .hole_pitch import validate_creation, validate_grid, validate_receipt
        try:
            if name == "sketch.set-pitch":
                validate_receipt(result)
            elif name == "sketch.set-grid":
                validate_grid(result)
            else:
                validate_creation(result)
        except (ValueError, TypeError, OverflowError, KeyError) as exc:
            raise OperationResultInvalid("inconsistent pitch result") from exc
    if name == segment_edit.OP:
        try:
            segment_edit.validate_result(result)
        except (TypeError, KeyError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(str(exc)) from exc
    if name == "sketch.link-diameter":
        from .linked_diameter import validate_receipt
        try:
            validate_receipt(result)
        except (ValueError, TypeError, OverflowError, KeyError) as exc:
            raise OperationResultInvalid("inconsistent linked diameter result") from exc
    if name == "sketch.inspect" and result["ok"] is True:
        rows = result["segments"]
        if result.get("segment_references"):
            try:
                segment_edit.validate_snapshot(result)
            except (TypeError, KeyError, ValueError, OverflowError) as exc:
                raise OperationResultInvalid(str(exc)) from exc
        elif ("material_profiles" in result or "matched_element_id" in result or "circle_relations" in result
                or any("references" in row for row in rows)):
            if (not 1 <= len(rows) <= 256 or result["editing"] or not result["geometry_complete"]
                    or len(rows) != result["segment_count"] or len(rows) != result["profile_segment_count"]):
                raise OperationResultInvalid("invalid sketch reference scope")
            elements, contours = set(), set()
            for i, row in enumerate(rows):
                geometry, refs = row["geometry"], row.get("references", {})
                if not geometry or row["construction"] or row["index"] != i:
                    raise OperationResultInvalid("invalid referenced sketch geometry")
                roles = {"segment", "contour"}
                roles.update(k for k in ("start", "end", "center") if k + "_mm" in geometry)
                if set(refs) != roles:
                    raise OperationResultInvalid("incomplete sketch references")
                contours.add(refs["contour"])
                for role in roles - {"contour"}:
                    if refs[role] in elements:
                        raise OperationResultInvalid("duplicate sketch reference")
                    elements.add(refs[role])
            if elements & contours or ("matched_element_id" in result
                                       and result["matched_element_id"] not in elements | contours):
                raise OperationResultInvalid("unbound sketch reference")
            if "material_profiles" in result:
                from .material_profile_replies import validate_profiles
                try:
                    validate_profiles(result)
                except (KeyError, ValueError, TypeError, OverflowError) as exc:
                    raise OperationResultInvalid("inconsistent material profiles") from exc
            if "circle_relations" in result:
                from .circle_relations import validate_relations
                try:
                    validate_relations(rows, result["circle_relations"])
                except (KeyError, ValueError, OverflowError) as exc:
                    raise OperationResultInvalid("inconsistent circle relation evidence") from exc
        if not result.get("segment_references") and "material_profiles" not in result and any(
                "rotation" in row or "length_mm" in row for row in rows):
            raise OperationResultInvalid("unexpected material profile measurements")
    if name == "sketch.loops" and result["ok"] is True:
        from .sketch_loop_replies import validate_success
        try:
            validate_success(result)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid("sketch.loops: " + str(exc)) from exc
    if name == "sketch.contour" and result["ok"] is True:
        try:
            dimensions = result["dimensions"]
            expected = validate_public_contour(result["plane"], dimensions["start_mm"], dimensions["segments"],
                                               profile=dimensions.get("profile"), holes=dimensions.get("holes"))
            holes = result["geometry_verification"].get("holes", [])
            rows = result["geometry_verification"]["segments"]
            if (match_contour_segments(rows, expected) != rows or match_holes(holes, expected) != holes
                    or not isclose(expected.signed_area_mm2, dimensions["signed_area_mm2"], rel_tol=0, abs_tol=1e-9)
                    or not isclose(expected.perimeter_mm, dimensions["perimeter_mm"], rel_tol=0, abs_tol=1e-9)
                    or result["document"]["type"] != 1 or result.get("warnings")):
                raise ValueError("inconsistent contour evidence")
        except (ValueError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid("sketch.contour: " + str(exc)) from exc
    if name == "sketch.polygon" and result["ok"] is True:
        try:
            expected = validate_polygon(result["dimensions"]["vertices_mm"])
            proof = result["geometry_verification"]
            actual = validate_polygon(proof["actual_vertices_mm"])
            if (len(expected.vertices_mm) != proof["segment_count"]
                    or len(expected.vertices_mm) != proof["vertex_count"]
                    or len(expected.vertices_mm) != len(actual.vertices_mm)
                    or any(dist(a, b) > TOLERANCE_MM for a, b in zip(expected.vertices_mm, actual.vertices_mm))
                    or not isclose(actual.signed_area_mm2, proof["signed_area_mm2"], rel_tol=0, abs_tol=1e-9)
                    or not isclose(actual.perimeter_mm, proof["perimeter_mm"], rel_tol=0, abs_tol=1e-9)
                    or dist(actual.centroid_mm, (proof["centroid_mm"]["x"], proof["centroid_mm"]["y"])) > TOLERANCE_MM):
                raise ValueError("polygon geometry evidence is inconsistent")
        except (ValueError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid("sketch.polygon: " + str(exc)) from exc
    if name == "drawing.standard-views" and result["ok"] is True:
        source, sheet, views = result["source"], result["sheet"], result["views"]
        from .hosts.drawing_geometry import standard_layout
        try:
            standard_layout(result, sheet["projection"])
        except (RuntimeError, KeyError, TypeError, ValueError) as exc:
            raise OperationResultInvalid("drawing.standard-views: invalid layout evidence: " + str(exc)) from exc
        roles = {"front", "top", "left" if sheet["projection"] == "first-angle" else "right"}
        if (result["document"]["type"] != 3 or source.get("type") not in (1, 2)
                or not source.get("path") or not source.get("configuration")
                or source.get("modified") is not False or source.get("needs_rebuild") != 0
                or len(views) != 3 or {view.get("role") for view in views} != roles
                or any(view["path"].replace("/", "\\").casefold() != source["path"].replace("/", "\\").casefold()
                       or view["configuration"] != source["configuration"] for view in views)
                or any(result["verification"].get(key) is not True for key in
                       ("passed", "source_unchanged", "layout_verified"))
                or not result["rebuilt"] or result["cleanup_errors"]
                or not result["diagnostics"]["healthy"]):
            raise OperationResultInvalid("drawing.standard-views: inconsistent successful drawing evidence")
    if name == "document.create" and result["ok"] is True and result["document"]["type"] == 3:
        if "sheet" not in result or result.get("cleanup_errors"):
            raise OperationResultInvalid("document.create: drawing requires sheet evidence and clean completion")
    if name in ("feature.set-revolve-angle", "feature.set-chamfer-width"):
        mutation = result["mutation"]
        if ((mutation["committed"] and not mutation["commit_attempted"])
                or (mutation["commit_attempted"] and not mutation["setter_attempted"])):
            raise OperationResultInvalid(f"{name}: inconsistent mutation order")
    if name in move_face.OPERATIONS:
        try:
            move_face.validate_result(name, result)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == guided_loft.OP:
        try:
            guided_loft.check_result(result)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name in cut_end.OPERATIONS:
        try:
            cut_end.validate_result(name, result)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == fillet_edges.OP:
        try:
            fillet_edges.validate_result(result)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == fillet_radius_contract.OPERATION:
        try:
            fillet_radius_contract.validate_result(result)
            if result["ok"] and (result["document"]["type"] != 1 or result["document"]["modified"] is not True):
                raise ValueError("edited fillet document must be a modified part")
        except ValueError as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == "feature.set-chamfer-width" and result["ok"]:
        if result["document"]["type"] != 1 or result["document"]["modified"] is not True:
            raise OperationResultInvalid(f"{name}: inconsistent edited document")
        for phase, width, volume in (("before", 2, 11980), ("after", 3, 11955)):
            observed = result[phase]
            if (not isclose(observed["volume_mm3"], volume, rel_tol=0, abs_tol=1e-5)
                    or any(not isclose(observed["definition"][key], width, rel_tol=0, abs_tol=1e-9)
                           for key in ("distance_mm", "second_distance_mm"))):
                raise OperationResultInvalid(f"{name}: inconsistent distance or geometry evidence")
    if name == "feature.set-revolve-angle":
        if result["ok"]:
            from .revolve_geometry import OFFSET_RECTANGLE_POINTS_MM, offset_rectangle_expectation, verify_sector_metrics

            try:
                for field, angle in (("before", 120), ("after", 90)):
                    observed = result[field]
                    if (not isclose(observed["definition"]["angle_rad"], radians(angle), rel_tol=0, abs_tol=1e-12)
                            or any(not isclose(actual, expected, rel_tol=0, abs_tol=1e-6)
                                   for row, reference in zip(observed["definition"]["axis_points_mm"],
                                                             OFFSET_RECTANGLE_POINTS_MM)
                                   for actual, expected in zip(row, reference))
                            or not observed["diagnostics"]["healthy"] or observed["diagnostics"]["truncated"]):
                        raise ValueError("native angle, axis or diagnostics differ")
                    verify_sector_metrics(observed["metrics"], offset_rectangle_expectation(angle))
            except ValueError as exc:
                raise OperationResultInvalid(f"feature.set-revolve-angle: {exc}") from exc
    if name == "feature.loft" and result["ok"] is True:
        from .loft_geometry import verify_loft_box, verify_loft_metrics

        try:
            verify_loft_metrics(result["metrics"])
            bounds = result["bounding_box"]
            verify_loft_box(bounds["minimum_mm"], bounds["maximum_mm"])
            if result["sketch_id"] == result["end_sketch_id"]:
                raise ValueError("loft section IDs must be distinct")
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid("feature.loft: " + str(exc)) from exc
    if name == "feature.sweep" and result["ok"] is True:
        from .sweep_geometry import verify_supported_sweep_metrics

        try:
            verify_supported_sweep_metrics(result["metrics"])
            if result["sketch_id"] == result["path_sketch_id"]:
                raise ValueError("sweep source IDs must be distinct")
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid("feature.sweep: " + str(exc)) from exc
    if (name == "feature.revolve" and result["ok"] is False
            and result["error"]["type"] == "RevolveNotCalibrated"
            and any(result["mutation"].values())):
        raise OperationResultInvalid("feature.revolve: unsupported native scope cannot report a mutation")
    if name == "feature.revolve" and result["ok"] is True:
        from .revolve_geometry import (
            validate_revolve_intent, cylinder_expectation, verify_cylinder_metrics,
            calibrated_revolve_plane, PARTIAL_REVOLVE_ROTATION_SIGN, sector_expectation,
            verify_sector_metrics, offset_revolve_intent, offset_rectangle_expectation,
        )
        try:
            bounds, axis, angle = (result[key] for key in ("expected_profile_mm", "axis_mm", "angle_deg"))
            validate_revolve_intent(bounds, axis, angle)
            transform = result["model_to_sketch_transform"]
            definition = result["definition"]
            if angle == 360:
                expected = cylinder_expectation(bounds, transform)
                verify_metrics = verify_cylinder_metrics
            else:
                plane = calibrated_revolve_plane(transform)
                if plane is None:
                    raise ValueError("partial revolve requires a calibrated origin-plane frame")
                if angle == STANDARD_PLANE_REVOLVE_ANGLE:
                    verified_plane = "front" if result.get("standard_front_plane_verified") is True else result.get("standard_origin_plane")
                    if verified_plane != plane:
                        raise ValueError("120-degree standard-plane evidence does not match the calibrated frame")
                wanted = ((axis[0], axis[1], 0), (axis[2], axis[3], 0))
                if not all(isclose(a, b, rel_tol=0, abs_tol=TOLERANCE_MM)
                           for point, target in zip(definition["axis_points_mm"], wanted)
                           for a, b in zip(point, target)):
                    raise ValueError("partial revolve ordered axis endpoints differ from +Y intent")
                if offset_revolve_intent(bounds, axis, angle):
                    expected = offset_rectangle_expectation()
                else:
                    expected = sector_expectation(bounds, transform, angle, rotation_sign=PARTIAL_REVOLVE_ROTATION_SIGN)
                verify_metrics = verify_sector_metrics
            verify_metrics(result["metrics"], expected)
            verify_metrics(result["expected_metrics"], expected)
            if result["document"]["type"] != 1 or not isclose(definition["angle_rad"],
                    radians(angle), rel_tol=0, abs_tol=1e-12):
                raise ValueError("native revolve angle/document evidence is inconsistent")
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise OperationResultInvalid("feature.revolve: " + str(exc)) from exc
    if name == "feature.fillet" and "second_entity_id" in result:
        if result["second_entity_id"] == result["entity_id"] or result["radius_mm"] != 2:
            raise OperationResultInvalid("invalid paired fillet targets or radius")
        if result["ok"] and not (
                fillet_radius_contract.close(result["before_volume_mm3"], 12000)
                and fillet_radius_contract.close(result["after_volume_mm3"],
                                                  fillet_radius_contract.volume(2, paired=True))):
            raise OperationResultInvalid("paired fillet volume mismatch")
    if name == "feature.fillet" and "references" in result:
        if not result["ok"] or result["radius_mm"] != 2:
            raise OperationResultInvalid("unexpected fillet references")
        try:
            fillet_radius_contract.decode_references(result["references"])
        except ValueError as exc:
            raise OperationResultInvalid(str(exc)) from exc
    if name == "feature.fillet" and result["ok"] is True:
        if (not isclose(result["radius_mm"], result["verification"]["radius_mm"],
                        rel_tol=0, abs_tol=1e-9)
                or result["after_volume_mm3"] == result["before_volume_mm3"]):
            raise OperationResultInvalid("feature.fillet: inconsistent radius/volume evidence")
    if name in assembly_reference_contracts.OPERATIONS:
        try:
            assembly_reference_contracts.validate_result(name, result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in multibody_reference_contracts.OPERATIONS:
        try:
            multibody_reference_contracts.validate_result(name, result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name == "feature.linear-pattern" and result["ok"] is True:
        from math import pi
        if "references" in result:
            try:
                linear_pattern_edit.decode_references(result["references"])
            except ValueError as exc:
                raise OperationResultInvalid(name + ": " + str(exc)) from exc
        pitch = result["pitch_mm"]
        if (result["feature_id"] == result["feature"]["feature_id"]
                or any(not isclose(actual, expected, rel_tol=0, abs_tol=1e-5)
                       for actual, expected in zip(result["verification"]["hole_centers_x_mm"], (0, pitch, 2*pitch)))
                or not isclose(result["before_volume_mm3"], 18000 - 16 * pi, rel_tol=0, abs_tol=1e-5)
                or not isclose(result["after_volume_mm3"], 18000 - 48 * pi, rel_tol=0, abs_tol=1e-5)):
            raise OperationResultInvalid("feature.linear-pattern: inconsistent seed, centers or volume")
    if name == lifecycle.OP:
        try:
            lifecycle.validate_result(result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == circle_count.OP:
        try:
            circle_count.validate_result(result)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name in radial_pattern.OPERATIONS:
        try:
            radial_pattern.validate_result(name, result)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == full_circle.OP and result["ok"] is True:
        try:
            full_circle.validate_success(result)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(f"{name}: {exc}") from exc
    if name == "feature.circular-pattern" and result["ok"] is True:
        try:
            circular_pattern.validate_success(result)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid("feature.circular-pattern: " + str(exc)) from exc
    if name == "feature.mirror" and result["ok"] is True:
        from math import pi
        if (result["feature_id"] == result["feature"]["feature_id"]
                or any(not isclose(actual, expected, rel_tol=0, abs_tol=1e-5)
                       for actual, expected in zip(result["verification"]["hole_centers_x_mm"], (-10, 10)))
                or not isclose(result["before_volume_mm3"], 18000 - 16 * pi, rel_tol=0, abs_tol=1e-5)
                or not isclose(result["after_volume_mm3"], 18000 - 32 * pi, rel_tol=0, abs_tol=1e-5)):
            raise OperationResultInvalid("feature.mirror: inconsistent seed, centers or volume")
    if name in (shell_edit.EDIT, shell_edit.INSPECT, shell_edit.VERIFY):
        try:
            shell_edit.validate_result(name, result)
        except ValueError as exc:
            raise OperationResultInvalid(str(exc)) from exc
    if name == "feature.shell" and result["ok"] is True:
        if any(not isclose(actual, expected, rel_tol=0, abs_tol=tolerance)
               for actual, expected, tolerance in (
                   (result["verification"]["thickness_mm"], 2, 1e-9),
                   (result["before_volume_mm3"], 12000, 1e-5),
                   (result["after_volume_mm3"], 4512, 1e-5),
               )):
            raise OperationResultInvalid("feature.shell: inconsistent wall thickness or volume")
    if name == "feature.chamfer" and result["ok"] is True:
        proof = result["verification"]
        distance = result["distance_mm"]
        symmetric = distance == 2
        other_measure = proof["second_distance_mm"] if symmetric else proof["angle_deg"]
        hub = {m.TARGET: m for m in (hub_chamfer, flange_chamfer)}.get(proof.get("target"))
        second = proof.get("target") == cylinder_chamfer.SECOND_TARGET
        cylinder = second or proof.get("target") == cylinder_chamfer.TARGET
        dimensions = ("outer_radius_mm", "bore_radius_mm", "length_mm")
        if any((key in proof) != cylinder for key in dimensions):
            raise OperationResultInvalid("feature.chamfer: inconsistent cylinder evidence")
        if (hub or cylinder) and not symmetric:
            raise OperationResultInvalid("feature.chamfer: outer rim requires equal distances")
        before = hub.STOCK_VOLUME_MM3 if hub else 12000
        after = result["before_volume_mm3"] - hub.REMOVAL_MM3 if hub else before - 5*distance**2
        if cylinder:
            try:
                before, after = cylinder_chamfer.volumes(*(proof[key] for key in dimensions), opposite=second)
            except (ValueError, OverflowError) as exc:
                raise OperationResultInvalid("feature.chamfer: invalid cylinder dimensions") from exc
        if (not isclose(proof["distance_mm"], distance, rel_tol=0, abs_tol=1e-9)
                or not isclose(other_measure, 2 if symmetric else 45, rel_tol=0, abs_tol=1e-8)
                or not isclose(result["before_volume_mm3"], before, rel_tol=0, abs_tol=1e-5)
                or not isclose(result["after_volume_mm3"], after, rel_tol=0,
                               abs_tol=hub.REMOVAL_TOLERANCE_MM3 if hub else 1e-5)):
            raise OperationResultInvalid("feature.chamfer: inconsistent fixture or definition evidence")
    if name in ("entity.reference-create", "entity.reference-resolve"):
        from .topology_references import validate_reference_result
        try:
            validate_reference_result(name, result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in ("assembly.targets.list", "assembly.targets.validate"):
        from .assembly_target_contracts import validate_result
        try:
            validate_result(name, result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in projected_view.OPERATIONS:
        try:
            projected_view.validate(name, result)
        except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in drawing_dimension.OPERATIONS:
        try:
            drawing_dimension.validate_result(name, result)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in drawing_view.OPERATIONS:
        try:
            drawing_view.validate(name, result)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in boolean_subtract.OPERATIONS:
        try:
            boolean_subtract.validate_result(name, result)
        except boolean_subtract.SubtractError as error:
            raise OperationResultInvalid(str(error)) from error
    if name in assembly_pose.OPERATIONS:
        try:
            assembly_pose.validate(name, result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in (ASSEMBLY_MATE_LIST, ASSEMBLY_MATE_CONFIGURATIONS):
        from .assembly_mate_contracts import validate_configuration_result, validate_result
        validator = validate_result if name == ASSEMBLY_MATE_LIST else validate_configuration_result
        try:
            validator(result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in (ASSEMBLY_MATE_CREATE, ASSEMBLY_MATE_TARGETS):
        from .assembly_mate_contracts import validate_creation_result
        try:
            validate_creation_result(name, result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in (ASSEMBLY_MATE_SUPPRESS, ASSEMBLY_MATE_SUPPRESSION_TARGETS):
        try:
            validate_suppression_result(name, result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in (ASSEMBLY_MATE_EDIT, ASSEMBLY_MATE_DELETE):
        from .assembly_mate_contracts import validate_edit_delete_result
        try:
            validate_edit_delete_result(name, result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in ("entity.list", "entity.inspect"):
        _validate_entity_semantics(name, result)
    if name == volume_diff.OP and not result["ok"] and set(result).intersection(
            set(volume_diff.FIELDS) | set(volume_diff.ORDER) | {"reverse_intersections"}):
        raise OperationResultInvalid("failed volume analysis must not publish partial measurements")
    if name in experiments.OPERATIONS:
        try:
            experiments.check_result(name, result)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(str(exc)) from exc
    if name == parametric_edits.APPLY and result["ok"]:
        if (result["completed"][-1] != "ForceRebuild3" or not result["diagnostics"]["healthy"]
                or result["document"]["update_stamp"] != result["parametric"]["update_stamp"]
                or not result["document"]["modified"]):
            raise OperationResultInvalid("incomplete variable application")
    if name == parametric_edits.PREVIEW:
        if not result["ok"]:
            if "preview_id" in result or set(_PREVIEW_METRICS).intersection(result):
                raise OperationResultInvalid("failed preview cannot publish measurements")
        elif (not all(result[k] is True for k in ("discarded", "source_unchanged", "copy_attempted"))
              or result["cleanup_errors"] or len(result["completed"]) < 2
              or result["completed"][-1] != "ForceRebuild3"
              or not all(math.isfinite(result[k]) for k in _PREVIEW_METRICS)
              or not isclose(result["added_mm3"] - result["removed_mm3"],
                             result["net_mm3"], abs_tol=1e-6)):
            raise OperationResultInvalid("incomplete variable preview")
    if name == scan_preflight.OP:
        try:
            scan_preflight.validate(result)
        except (KeyError, TypeError, ValueError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name in (motion_contract.OP, motion_contract.SOLIDS):
        try:
            motion_contract.validate_result(result)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name == volume_diff.OP and result["ok"]:
        try:
            volume_diff.validate_result(result)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name == sample_comparison.OP:
        try:
            sample_comparison.validate_result(result)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name == face_trace.OP:
        try:
            face_trace.validate_result(result)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name == edge_page.OP:
        try:
            edge_page.validate(result)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise OperationResultInvalid(str(exc)) from exc
    if name == surface_page.OP:
        try:
            surface_page.validate(result)
        except (KeyError, ValueError, OverflowError) as exc:
            raise OperationResultInvalid(str(exc)) from exc
    if name == "entity.counts":
        try:
            multibody_reference_contracts.validate_counts(result)
        except ValueError as exc:
            raise OperationResultInvalid(str(exc)) from exc
    if name in ("entity.surfaces", "entity.closest-points"):
        try:
            multibody_reference_contracts.validate_surfaces(result)
            if name == "entity.closest-points":
                multibody_reference_contracts.validate_closest(result)
        except (ValueError, OverflowError) as exc:
            raise OperationResultInvalid(str(exc)) from exc
    if name in ("feature.list", "feature.inspect"):
        _validate_feature_state(name, result)
    if name in ("feature.set-depth", _mirror_depth.OPERATION):
        _validate_feature_depth_result(result)
    if name == _mirror_depth.OPERATION:
        try:
            _mirror_depth.validate_result(result)
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationResultInvalid(name + ": " + str(exc)) from exc
    if name == "dimension.discover-diameter":
        _validate_dimension_discovery_state(result)
    if name == "sketch.dimension-rectangle":
        _validate_rectangle_creation(result)
    if name == "dimension.discover-rectangle":
        _validate_rectangle_discovery(result)
    if result.get("ok") is True and result.get("dimension", {}).get("kind") in (
        "width",
        "height",
    ):
        if name == "dimension.inspect":
            _validate_linear_inspection(result)
        elif name == "dimension.set":
            _validate_linear_set(result)
    if name == "sketch.fix-center" and result["ok"] is True:
        before, after = result["center_before"], result["center"]
        verification = result["geometry_verification"]
        expected = before["geometry"]
        observations = [after]
        if result["created"]:
            observations.append(result["center_in_edit"])
        if (
            any(
                before[field] != observation[field]
                for observation in observations
                for field in (
                    "native_point_id",
                    "native_diagonal_ids",
                    "identity_scope",
                )
            )
            or verification["actual"] != after["geometry"]
            or verification["expected_width_mm"] != expected["width_mm"]
            or verification["expected_height_mm"] != expected["height_mm"]
            or verification["expected_center_mm"] != expected["center_mm"]
            or any(
                not isclose(value, reference, rel_tol=0, abs_tol=1e-6)
                for observation in observations
                for value, reference in (
                    (observation["geometry"]["width_mm"], expected["width_mm"]),
                    (observation["geometry"]["height_mm"], expected["height_mm"]),
                    *[
                        (
                            observation["geometry"]["center_mm"][axis],
                            expected["center_mm"][axis],
                        )
                        for axis in ("x", "y", "z")
                    ],
                    *zip(observation["geometry"]["bounds_mm"], expected["bounds_mm"]),
                )
            )
        ):
            raise OperationResultInvalid(
                "sketch.fix-center: inconsistent native center/geometry evidence"
            )
