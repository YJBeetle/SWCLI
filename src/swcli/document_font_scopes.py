"""Closed catalog of document font defaults; no caller-supplied COM names."""

from .font_snapshot import FONT_MEMBERS, FONT_WRITABLE_FIELDS, validate_font_snapshot, validate_font_value

FONT_SCOPES = {
    "dimensions": ("swDetailingDimensionTextFormat", "swDetailingDimension"),
    "notes": ("swDetailingNoteTextFormat", "swDetailingNoOptionSpecified"),
    "tables": ("swDetailingTableTextFormat", "swDetailingNoOptionSpecified"),
    "annotations": ("swDetailingAnnotationTextFormat", "swDetailingNoOptionSpecified"),
}
LINEAR_FONT_SCOPE = ("swDetailingDimensionTextFormat", "swDetailingLinearDimension")
GENERAL_TABLE_FONT_SCOPE = ("swDetailingGeneralTableTextFormat", "swDetailingNoOptionSpecified")
GENERAL_TABLE_SCOPE = "general_table"
GENERAL_TABLE_RELATED_PREFERENCES = (
    "swDetailingBillOfMaterialTextFormat", "swDetailingHoleTableTextFormat",
    "swDetailingRevisionTableTextFormat", "swDetailingTitleBlockTableTextFormat",
)
GENERAL_TABLE_TYPEFACES = ("Century Gothic", "Arial")
WRITABLE_FONT_SCOPES = ("dimensions", "notes", "tables")
FONT_WRITE_SCOPES = (*WRITABLE_FONT_SCOPES, GENERAL_TABLE_SCOPE)

# Internal native evidence is audited independently from public CLI acceptance.
NATIVE_FONT_WRITE_PROFILES = {
    "notes": {
        "runtime": "native-windows", "solidworks_revision": "33.5.0",
        "document_types": [1, 2, 3], "fields": list(FONT_WRITABLE_FIELDS),
        "native_evidence_head": "3f5434c593da2ae2c00c4a3b2ecd7e7a313af626",
        "native_evidence_run": "https://github.com/YJBeetle/SWCLI/actions/runs/42266956658",
        "native_artifact_sha256": "615b979b4adb667cade7bf3448a7c3c898392d1638b862904debba8bfca37eca",
    },
    GENERAL_TABLE_SCOPE: {
        "runtime": "native-windows", "solidworks_revision": "33.5.0",
        "document_types": [3], "fields": ["typeface"],
        "native_evidence_head": "4234464ff316f03650124367bacfffe564dcb902",
        "native_artifact_sha256": "91fb729cfec76f1cbc05af50393e07c55b5f1db7dd9a0248dfa0e78ae83d2138",
    },
}


def validate_font_scopes(snapshot):
    if type(snapshot) is not dict or snapshot.keys() != FONT_SCOPES.keys():
        raise ValueError("expected_fonts must contain all four complete scope snapshots")
    for font in snapshot.values():
        validate_font_snapshot(font)
    return snapshot


def validate_font_edit(scope, field, value, expected_fonts, expected_general_table=None):
    if type(scope) is not str or scope not in FONT_WRITE_SCOPES:
        raise ValueError("unsupported document font scope")
    validate_font_value(field, value)
    validate_font_scopes(expected_fonts)
    if scope == GENERAL_TABLE_SCOPE:
        if field != "typeface" or value not in GENERAL_TABLE_TYPEFACES:
            raise ValueError("General table supports only the calibrated typeface values")
        if expected_general_table is None:
            raise ValueError("General table requires expected_general_table")
        validate_font_snapshot(expected_general_table)
    elif expected_general_table is not None:
        raise ValueError("expected_general_table is only valid for the general_table scope")


def font_schema():
    booleans = {"bold", "italic", "underline", "strikeout", "backwards", "upside_down", "vertical"}
    props = {field: ({"type": "boolean"} if field in booleans else
                    {"type": "string"} if field == "typeface" else
                    {"type": "string", "enum": ["millimeters", "points"]} if field == "height_mode" else
                    {"type": "integer", "minimum": 0, "maximum": 2147483647} if field == "height_points" else
                    {"type": "number"}) for field in FONT_MEMBERS}
    props["height_mm"]["exclusiveMinimum"] = 0
    return {"type": "object", "additionalProperties": False,
            "properties": props, "required": list(props),
            "allOf": [{"if": {"properties": {"height_mode": {"const": "points"}}},
                       "then": {"properties": {"height_points": {"minimum": 1}}}}]}


def font_scopes_schema():
    return {"type": "object", "additionalProperties": False,
            "properties": {scope: font_schema() for scope in FONT_SCOPES}, "required": list(FONT_SCOPES)}


def font_value_schema(field):
    if field == "typeface":
        return {"type": "string", "minLength": 1, "pattern": r"^[^\s\x00-\x1f\x7f](?:[^\x00-\x1f\x7f]*[^\s\x00-\x1f\x7f])?$"}
    if field == "height_mm":
        return {"type": "number", "exclusiveMinimum": 0}
    if field == "height_points":
        return {"type": "integer", "minimum": 1, "maximum": 2147483647}
    return {"type": "boolean"}
