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
LINEAR_SCOPE = "linear"
LINEAR_BOLD_TRANSITION = (False, True)
LINEAR_ITALIC_TRANSITION = (False, True)
LINEAR_DECORATION_FIELDS = ("underline", "strikeout")
LINEAR_HEIGHT_MM_TRANSITION = (3.5, 4.5)
LINEAR_TARGET_POINTS = 22
LINEAR_TARGET_POINTS_HEIGHT_M = 0.005820833333333333
LINEAR_DIMENSION_TEXT_PARTS = {
    "swDimensionTextPrefix": 1, "swDimensionTextSuffix": 2,
    "swDimensionTextCalloutAbove": 3, "swDimensionTextCalloutBelow": 4,
    "swDimensionTextPrefixDefinition": 5, "swDimensionTextSuffixDefinition": 6,
    "swDimensionTextCalloutAboveDefinition": 7, "swDimensionTextCalloutBelowDefinition": 8,
}
GENERAL_TABLE_RELATED_PREFERENCES = (
    "swDetailingBillOfMaterialTextFormat", "swDetailingHoleTableTextFormat",
    "swDetailingRevisionTableTextFormat", "swDetailingTitleBlockTableTextFormat",
)
GENERAL_TABLE_TYPEFACES = ("Century Gothic", "Arial")
GENERAL_TABLE_BOLD_TRANSITION = (False, True)
GENERAL_TABLE_ITALIC_TRANSITION = (False, True)
GENERAL_TABLE_DECORATION_FIELDS = ("underline", "strikeout")
GENERAL_TABLE_HEIGHT_MM_INACTIVE_POINTS = {3.5: 13, 4.5: 17}
GENERAL_TABLE_HEIGHT_MM_TRANSITION = tuple(GENERAL_TABLE_HEIGHT_MM_INACTIVE_POINTS)
GENERAL_TABLE_TARGET_POINTS = 22
GENERAL_TABLE_TARGET_POINTS_HEIGHT_M = 0.005820833333333333
GENERAL_TABLE_STANDARD_STYLE = {
    "bold": False, "italic": False, "underline": False, "strikeout": False, "backwards": False,
    "upside_down": False, "vertical": False, "width_factor": 1.0, "char_spacing_factor": 1.0,
    "escapement": 0.0, "line_spacing": 0.0, "line_length": 0.0, "oblique_angle": 0.0,
}
WRITABLE_FONT_SCOPES = ("dimensions", "notes", "tables")
DRAWING_FONT_CAS = {GENERAL_TABLE_SCOPE: "expected_general_table", LINEAR_SCOPE: "expected_linear"}
FONT_WRITE_SCOPES = (*WRITABLE_FONT_SCOPES, *DRAWING_FONT_CAS)
DRAWING_FONT_WRITE_VALUES = {
    GENERAL_TABLE_SCOPE: {
        "typeface": GENERAL_TABLE_TYPEFACES, "height_mm": GENERAL_TABLE_HEIGHT_MM_TRANSITION,
        "height_points": (GENERAL_TABLE_TARGET_POINTS,),
        "bold": GENERAL_TABLE_BOLD_TRANSITION,
        "italic": GENERAL_TABLE_ITALIC_TRANSITION,
        **dict.fromkeys(GENERAL_TABLE_DECORATION_FIELDS, (False, True)),
    },
    LINEAR_SCOPE: {
        "typeface": GENERAL_TABLE_TYPEFACES, "height_mm": LINEAR_HEIGHT_MM_TRANSITION,
        "height_points": (LINEAR_TARGET_POINTS,),
        "bold": LINEAR_BOLD_TRANSITION,
        "italic": LINEAR_ITALIC_TRANSITION,
        **dict.fromkeys(LINEAR_DECORATION_FIELDS, (False, True)),
    },
}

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
        "document_types": [3], "fields": list(DRAWING_FONT_WRITE_VALUES[GENERAL_TABLE_SCOPE]),
        "native_evidence_head": "4234464ff316f03650124367bacfffe564dcb902",
        "native_artifact_sha256": "91fb729cfec76f1cbc05af50393e07c55b5f1db7dd9a0248dfa0e78ae83d2138",
        "height_mm_native_evidence": {
            "native_evidence_head": "e9c2447ca82080ef48a4963570acf702335b2f41",
            "native_artifact_sha256": "c3695ece9c2f8153f4a1e371f8999aae31eaf67c925266b7eee2b82beb96fe07",
        },
        "height_points_native_evidence": {
            "native_evidence_head": "82661820e048a4a5f241458742b0fd2b44fa05db",
            "native_artifact_sha256": "37428bdb257cb9197e0aade24d99cbab7022b0532aead5b0818d10c6577a479e",
        },
        "bold_native_evidence": {
            "native_evidence_head": "82661820e048a4a5f241458742b0fd2b44fa05db",
            "native_artifact_sha256": "9dcb88120826f453e29df54bf8ea78db9c272d4e5ea2992604814bfdae4ce835",
        },
        "decoration_native_evidence": {
            "native_evidence_head": "d9afb97aa7dd55fed0ed3320cdf6cd5561cdc28d",
            "native_artifact_sha256": "99b2e7829ba08a57ae03b0b0050791ee0e7c973e4d07b7bc521f2c6d6a31a8f7",
        },
        "italic_native_evidence": {
            "native_evidence_head": "285e0460a9639854d05dafec6409d23334b5dd5e",
            "native_artifact_sha256": "d501f3e419a1b6d8a90ba966a7b9d2fac88a7a13dadf781d325a15d4b91abd4e",
        },
    },
    LINEAR_SCOPE: {
        "runtime": "native-windows", "solidworks_revision": "33.5.0",
        "document_types": [3], "fields": list(DRAWING_FONT_WRITE_VALUES[LINEAR_SCOPE]),
        "native_evidence_head": "e7d8c1b67b77e21b0330219fc0a727df8244b2c0",
        "native_artifact_sha256": "1d76794c883bcec8c058b9c97ff0271eed81df62953fcdfb0b4111a2116668da",
        "height_mm_native_evidence": {
            "native_evidence_head": "44a1e45bb0cc2b2f1b888a488db44c5695dd6b31",
            "native_artifact_sha256": "0460886d8bcf3a8e6e9aafefeeeaf1b4ec2dea0b4512750818bf4f74e7fbb4f6",
        },
        "height_points_native_evidence": {
            "native_evidence_head": "82661820e048a4a5f241458742b0fd2b44fa05db",
            "native_artifact_sha256": "a76d88708997535c9f379a73ed444dcf192cf9453b2cbd0a560af4329797ab61",
        },
        "bold_native_evidence": {
            "native_evidence_head": "82661820e048a4a5f241458742b0fd2b44fa05db",
            "native_artifact_sha256": "5bc24692f6e49099ae160cd9dd7d0bc37e20b763edd46e061ce4000bd2f6f753",
        },
        "decoration_native_evidence": {
            "native_evidence_head": "6c115e120aabd82e2b3131b5888336da73f9bc3e",
            "native_artifact_sha256": "0b66f2c45646c2ca069405a8455aad31508413015b2cb37b20d28704363d0c4f",
        },
        "italic_native_evidence": {
            "native_evidence_head": "6c115e120aabd82e2b3131b5888336da73f9bc3e",
            "native_artifact_sha256": "ef1284ef85e74af92fcfc03e4f2d3182f7b78a7db1064d01d0ae8487f973dd88",
        },
    },
}


def validate_font_scopes(snapshot):
    if type(snapshot) is not dict or snapshot.keys() != FONT_SCOPES.keys():
        raise ValueError("expected_fonts must contain all four complete scope snapshots")
    for font in snapshot.values():
        validate_font_snapshot(font)
    return snapshot


def validate_font_edit(scope, field, value, expected_fonts, expected_general_table=None, *, expected_linear=None):
    if type(scope) is not str or scope not in FONT_WRITE_SCOPES:
        raise ValueError("unsupported document font scope")
    validate_font_value(field, value)
    validate_font_scopes(expected_fonts)
    for drawing_scope, snapshot in ((GENERAL_TABLE_SCOPE, expected_general_table), (LINEAR_SCOPE, expected_linear)):
        key = DRAWING_FONT_CAS[drawing_scope]
        if scope == drawing_scope:
            label = "General table" if drawing_scope == GENERAL_TABLE_SCOPE else "Linear"
            allowed = DRAWING_FONT_WRITE_VALUES[drawing_scope].get(field, ())
            if value not in allowed:
                if drawing_scope == GENERAL_TABLE_SCOPE:
                    if field == "height_points":
                        raise ValueError("General table point height supports only 22 pt")
                    raise ValueError("General table supports only the calibrated typeface and millimeter height values")
                if field == "height_mm":
                    raise ValueError("Linear supports only the calibrated millimeter height values")
                if field == "height_points":
                    raise ValueError("Linear point height supports only 22 pt")
                raise ValueError(f"{label} supports only the calibrated typeface values")
            if snapshot is None:
                raise ValueError(f"{label} requires {key}")
            validate_font_snapshot(snapshot)
        elif snapshot is not None:
            raise ValueError(f"{key} is only valid for the {drawing_scope} scope")


def drawing_typeface_snapshot_supported(font):
    """Check the common format profile measured for General table and Linear writes."""
    face = font["typeface"]
    return (face in GENERAL_TABLE_TYPEFACES
            and font["height_mode"] == "millimeters" and font["height_mm"] == 3.5
            and font["height_points"] == (13 if face == GENERAL_TABLE_TYPEFACES[0] else 14)
            and all(font[field] == value for field, value in GENERAL_TABLE_STANDARD_STYLE.items()))


general_table_typeface_snapshot_supported = drawing_typeface_snapshot_supported


def general_table_height_mm_snapshot_supported(font):
    return (font["typeface"] == GENERAL_TABLE_TYPEFACES[0]
            and font["height_mode"] == "millimeters"
            and GENERAL_TABLE_HEIGHT_MM_INACTIVE_POINTS.get(font["height_mm"]) == font["height_points"]
            and all(font[field] == value for field, value in GENERAL_TABLE_STANDARD_STYLE.items()))


def linear_height_mm_snapshot_supported(font):
    return (font["typeface"] == GENERAL_TABLE_TYPEFACES[0]
            and font["height_mode"] == "millimeters"
            and (font["height_mm"], font["height_points"]) in ((3.5, 13), (4.5, 17))
            and all(font[field] == value for field, value in GENERAL_TABLE_STANDARD_STYLE.items()))


def linear_bold_snapshot_supported(font):
    return (font["typeface"] == GENERAL_TABLE_TYPEFACES[0]
            and drawing_typeface_snapshot_supported({**font, "bold": False}))


def linear_decoration_snapshot_supported(font, field):
    return (field in LINEAR_DECORATION_FIELDS and font["typeface"] == GENERAL_TABLE_TYPEFACES[0]
            and drawing_typeface_snapshot_supported({**font, field: False}))


def linear_italic_snapshot_supported(font):
    return (font["typeface"] == GENERAL_TABLE_TYPEFACES[0]
            and drawing_typeface_snapshot_supported({**font, "italic": False}))


def linear_points_source_supported(font):
    return linear_height_mm_snapshot_supported(font) and font["height_mm"] == LINEAR_HEIGHT_MM_TRANSITION[0]


def linear_points_target_supported(font):
    return (font["typeface"] == GENERAL_TABLE_TYPEFACES[0]
            and (font["height_mode"], font["height_points"], font["height_mm"]) ==
                ("points", LINEAR_TARGET_POINTS, LINEAR_TARGET_POINTS_HEIGHT_M * 1000.0)
            and all(font[field] == value for field, value in GENERAL_TABLE_STANDARD_STYLE.items()))


def general_table_bold_snapshot_supported(font):
    return (font["typeface"] == GENERAL_TABLE_TYPEFACES[0]
            and drawing_typeface_snapshot_supported({**font, "bold": False}))


def general_table_italic_snapshot_supported(font):
    return (font["typeface"] == GENERAL_TABLE_TYPEFACES[0]
            and drawing_typeface_snapshot_supported({**font, "italic": False}))


def general_table_decoration_snapshot_supported(font, field):
    return (field in GENERAL_TABLE_DECORATION_FIELDS and font["typeface"] == GENERAL_TABLE_TYPEFACES[0]
            and drawing_typeface_snapshot_supported({**font, field: False}))


def general_table_points_source_supported(font):
    return general_table_height_mm_snapshot_supported(font) and font["height_mm"] == 3.5


def general_table_points_target_supported(font):
    return (font["typeface"] == GENERAL_TABLE_TYPEFACES[0]
            and (font["height_mode"], font["height_points"], font["height_mm"]) ==
                ("points", GENERAL_TABLE_TARGET_POINTS, GENERAL_TABLE_TARGET_POINTS_HEIGHT_M * 1000.0)
            and all(font[field] == value for field, value in GENERAL_TABLE_STANDARD_STYLE.items()))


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
