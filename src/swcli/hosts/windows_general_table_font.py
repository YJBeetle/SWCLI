"""Measured General table font transitions and their inheritance witness."""
from ..document_font_scopes import (
    GENERAL_TABLE_DECORATION_FIELDS, general_table_decoration_snapshot_supported,
    GENERAL_TABLE_BOLD_TRANSITION, GENERAL_TABLE_FONT_SCOPE, GENERAL_TABLE_HEIGHT_MM_TRANSITION,
    GENERAL_TABLE_ITALIC_TRANSITION, GENERAL_TABLE_RELATED_PREFERENCES,
    GENERAL_TABLE_STANDARD_STYLE, GENERAL_TABLE_TARGET_POINTS, GENERAL_TABLE_TARGET_POINTS_HEIGHT_M,
    GENERAL_TABLE_TYPEFACES, LINEAR_FONT_SCOPE, general_table_bold_snapshot_supported,
    general_table_height_mm_snapshot_supported, general_table_italic_snapshot_supported,
    general_table_points_source_supported, general_table_points_target_supported,
    general_table_typeface_snapshot_supported,
)
from ..font_snapshot import FONT_MEMBERS, font_native_normalizations, font_snapshot
from . import windows_document_font_scopes as fonts
from .native_trace import native_call
from .windows import _com_value as get


SOURCE_FACE, TARGET_FACE = GENERAL_TABLE_TYPEFACES
MEASURED_3_5_MM_HEIGHT = (0.0035, 13, False)
POINT_TARGET_HEIGHT = (GENERAL_TABLE_TARGET_POINTS_HEIGHT_M, GENERAL_TABLE_TARGET_POINTS, True)


def _require(condition, message):
    if not condition:
        raise fonts.DocumentFontScopeNotCalibrated(message)


def _raw_font(obj):
    _require(obj is not None, "General table text format is unreadable")
    raw = {member: fonts._read_member(obj, member) for member in FONT_MEMBERS.values()}
    font_snapshot(raw)
    return raw


def _table_witness(document, constants):
    count = get(document, "GetSheetCount")
    _require(type(count) is int and count == 1,
             "General typeface requires a single sheet")
    view = get(document, "GetFirstView")
    _require(view is not None and get(view, "GetNextView") is None and get(view, "GetReferencedModelName") == "",
             "General typeface requires a sheet without model views")
    table = get(view, "GetFirstTableAnnotation2")
    _require(table is not None and get(table, "GetNext") is None
             and get(table, "Type") == constants["swTableAnnotation_General"]
             and (get(table, "RowCount"), get(table, "ColumnCount")) == (1, 2),
             "General typeface requires exactly one General 1×2 table")
    name = get(get(table, "GetAnnotation"), "GetName")
    _require(type(name) is str and name and get(table, "GetUseDocTextFormat") is True
             and table.GetCellUseDocTextFormat(0, 0) is True and table.GetCellUseDocTextFormat(0, 1) is False,
             "General table requires an inheriting table and left cell, and a local right cell")
    # Text2 is an indexed property on ITableAnnotation, as in the calibration.
    dispatch = table._oleobj_
    member = dispatch.GetIDsOfNames("Text2")
    from pythoncom import DISPATCH_PROPERTYGET
    text = tuple(dispatch.Invoke(member, 0, DISPATCH_PROPERTYGET, True, 0, column, False) for column in range(2))
    _require(all(type(value) is str for value in text), "General table cell text is unreadable")
    return dict(name=name, text=text, table=_raw_font(get(table, "GetTextFormat")),
                inherited=_raw_font(table.GetCellTextFormat(0, 0)), local=_raw_font(table.GetCellTextFormat(0, 1)))


def _observe(document, constants, *, include_linear=False):
    _, defaults, native_defaults = fonts._read_fonts(document, constants)
    extension = get(document, "Extension")
    buffer, general, native_general = fonts._read_font(extension, constants, GENERAL_TABLE_FONT_SCOPE, "general_table")
    related = {
        preference: fonts._read_font(extension, constants, (preference, GENERAL_TABLE_FONT_SCOPE[1]), preference)[2]
        for preference in GENERAL_TABLE_RELATED_PREFERENCES
    }
    if include_linear:
        related["linear"] = fonts._read_font(extension, constants, LINEAR_FONT_SCOPE, "linear")[2]
    return buffer, dict(defaults=defaults, raw_defaults=native_defaults, general=general, raw_general=native_general,
                        related=related, witness=_table_witness(document, constants))


def _qualified(observation, supported, *, typeface_edit=False):
    general = observation["raw_general"]
    witness = observation["witness"]
    local = witness["local"]
    _require(supported(observation["general"])
             and witness["table"] == witness["inherited"] == general
             and local["TypeFaceName"] == "Courier New" and local["IsHeightSpecifiedInPts"] is True
             and local["CharHeightInPts"] == 20
             and all(local[FONT_MEMBERS[field]] == value for field, value in GENERAL_TABLE_STANDARD_STYLE.items()),
             "General table or local cell format is outside the measured typeface profile" if typeface_edit
             else "General table or local cell format is outside the measured font profile")


def _check_typeface(old, new):
    if (old["TypeFaceName"], new["TypeFaceName"], old["CharHeightInPts"], new["CharHeightInPts"]) != (
            SOURCE_FACE, TARGET_FACE, 13, 14):
        raise RuntimeError("General typeface or inactive point-height readback differs from the calibrated transition")
    font_native_normalizations(old, new, "TypeFaceName")


def _check_height_mm(old, new):
    if ((old["CharHeight"], old["CharHeightInPts"], old["IsHeightSpecifiedInPts"]) != (0.0035, 13, False)
            or (new["CharHeight"], new["CharHeightInPts"], new["IsHeightSpecifiedInPts"]) != (0.0045, 17, False)):
        raise RuntimeError("General millimeter height or inactive point-height differs from the measured transition")
    font_native_normalizations(old, new, "CharHeight")


def _native_height(font):
    return font["CharHeight"], font["CharHeightInPts"], font["IsHeightSpecifiedInPts"]


def _check_height_points(old, new):
    if _native_height(old) != MEASURED_3_5_MM_HEIGHT or _native_height(new) != POINT_TARGET_HEIGHT:
        raise RuntimeError("General point height, active mode or inactive meter-height differs from the measured transition")
    font_native_normalizations(old, new, "CharHeightInPts")


def _check_bold(old, new):
    normalizations = font_native_normalizations(old, new, "Bold")
    if ((old["Bold"], new["Bold"]) != GENERAL_TABLE_BOLD_TRANSITION
            or _native_height(old) != MEASURED_3_5_MM_HEIGHT or normalizations):
        raise RuntimeError("General bold or a non-requested native font field differs from the measured transition")


def _check_italic(old, new):
    normalizations = font_native_normalizations(old, new, "Italic")
    if ((old["Italic"], new["Italic"]) != GENERAL_TABLE_ITALIC_TRANSITION
            or _native_height(old) != MEASURED_3_5_MM_HEIGHT or normalizations):
        raise RuntimeError("General italic or a non-requested native font field differs from the measured transition")


def _check_change(before, after, check_requested):
    check_requested(before["raw_general"], after["raw_general"])
    if before["raw_defaults"] != after["raw_defaults"] or before["related"] != after["related"]:
        raise RuntimeError("General setter changed another document font default")
    old, new = before["witness"], after["witness"]
    if any(old[key] != new[key] for key in ("name", "text", "local")):
        raise RuntimeError("General setter changed the table identity, contents or local font")
    if new["table"] != new["inherited"] or new["table"] != after["raw_general"]:
        raise RuntimeError("General table and inheriting cell did not follow the verified font")


def apply_general_table_font(app, document, field, value, expected_fonts, expected_general_table,
                             expected_update_stamp, check_binding, result):
    """Reuse the regular font write receipt, bound to the selected foreground drawing."""
    include_linear = field != "typeface"
    decoration = field in GENERAL_TABLE_DECORATION_FIELDS
    label = f"General {field}" if decoration else {"height_mm": "General millimeter height", "height_points": "General point height",
             "typeface": "General typeface", "bold": "General bold", "italic": "General italic"}[field]
    _require(callable(check_binding) and type(expected_update_stamp) is int,
             f"{label} requires explicit document, lease and update stamp")
    foreground = get(app, "ActiveDoc")
    state, edit = fonts._state(document), fonts._edit_context(document)
    identity = get(document, "GetPathName"), get(document, "GetTitle")
    _require(fonts._same(app, document, foreground) and fonts._writable_context(app, edit)
             and bool(identity[0]), f"{label} requires a saved, active normal drawing sheet")
    if state[1] != expected_update_stamp:
        raise fonts.DocumentFontScopeConflict("General drawing update stamp changed before the font read")

    def check(expected):
        check_binding()
        fonts._require_writable(document)
        _require(fonts._general_table_read_access(document) == (False, False, False),
                 f"{label} requires a writable drawing outside Detailing mode")
        if include_linear:
            rebuild = get(get(document, "Extension"), "NeedsRebuild2")
            _require(type(rebuild) is int and rebuild == 0,
                     f"{label} requires a drawing with no pending rebuild" if (decoration or field in ("bold", "italic"))
                     else "General millimeter height requires a drawing with no pending rebuild")
        fonts._verify_identity(app, document, foreground, edit, expected, identity, None)

    def observe():
        return _observe(document, constants, include_linear=include_linear)

    check(state)
    constants = (fonts._installed_constants(general_table_write=True, include_linear=True) if include_linear else
                 fonts._installed_constants(general_table_write=True))
    pair = tuple(constants[name] for name in GENERAL_TABLE_FONT_SCOPE)
    _require(pair == (7, 0) and constants["swTableAnnotation_General"] == 0,
             "Installed General table type library binding is unsupported")
    if include_linear:
        _require(tuple(constants[name] for name in LINEAR_FONT_SCOPE) == (1, 206),
                 "Installed Linear font read binding is unsupported")
    buffer, before = observe()
    result.update(before=before["defaults"], before_general_table=before["general"])
    if before["defaults"] != expected_fonts or before["general"] != expected_general_table:
        raise fonts.DocumentFontScopeConflict("Legacy or General font snapshot changed before mutation")
    check(state)
    general = before["general"]
    if field == "height_points":
        at_target = general_table_points_target_supported(general)
        supported = general_table_points_target_supported if at_target else general_table_points_source_supported
        _qualified(before, supported)
        _require(_native_height(before["raw_general"]) == (POINT_TARGET_HEIGHT if at_target else MEASURED_3_5_MM_HEIGHT),
                 "General raw height is outside the measured point profile")
        unchanged = at_target
    elif decoration:
        _qualified(before, lambda font: general_table_decoration_snapshot_supported(font, field))
        _require(_native_height(before["raw_general"]) == MEASURED_3_5_MM_HEIGHT,
                 f"{label} raw height is outside the measured profile")
        unchanged = general[field] == value
    else:
        supported = {"bold": general_table_bold_snapshot_supported, "italic": general_table_italic_snapshot_supported,
                     "height_mm": general_table_height_mm_snapshot_supported,
                     "typeface": general_table_typeface_snapshot_supported}[field]
        _qualified(before, supported, typeface_edit=field == "typeface")
        if (decoration or field in ("bold", "italic")):
            _require(_native_height(before["raw_general"]) == MEASURED_3_5_MM_HEIGHT,
                     f"General raw height is outside the measured {field} profile")
        unchanged = general[field] == value
    if unchanged:
        result.update(ok=True, changed=False, fonts=before["defaults"], general_table=before["general"])
        return result
    if field == "height_points":
        _require(state[2] is False, "General point height change requires a clean drawing")
    elif decoration:
        _require(state[2] is False and (general[field], value) == (False, True),
                 f"{label} change requires a clean drawing and the measured false to true transition")
    elif field == "bold":
        _require(state[2] is False and (general[field], value) == GENERAL_TABLE_BOLD_TRANSITION,
                 "General bold change requires a clean drawing and the measured false to true transition")
    elif field == "italic":
        _require(state[2] is False and (general[field], value) == GENERAL_TABLE_ITALIC_TRANSITION,
                 "General italic change requires a clean drawing and the measured false to true transition")
    elif field == "height_mm":
        _require(state[2] is False and (general[field], value) == GENERAL_TABLE_HEIGHT_MM_TRANSITION,
                 "General millimeter height change requires a clean drawing and the measured 3.5 to 4.5 mm transition")
    else:
        _require(state[2] is False and (before["general"][field], value) == GENERAL_TABLE_TYPEFACES,
                 "General typeface change requires a clean drawing and the calibrated Century Gothic to Arial transition")

    member = FONT_MEMBERS[field]
    def check_decoration(old, new):
        if old[member] is not False or new[member] is not True or font_native_normalizations(old, new, member):
            raise RuntimeError(f"{label} or a non-requested native field differs from the measured transition")

    check_requested = check_decoration if decoration else {"height_mm": _check_height_mm, "height_points": _check_height_points,
                       "typeface": _check_typeface, "bold": _check_bold, "italic": _check_italic}[field]
    native_value = value / 1000 if field == "height_mm" else value
    result["mutation"] = {"attempted": True, "may_have_changed": True}
    native_call("document-font-scopes-general", f"ITextFormat.{member}.set",
                lambda: setattr(buffer, member, native_value))
    check_requested(before["raw_general"], _raw_font(buffer))
    if observe()[1] != before:
        raise RuntimeError("Live General table font changed before the document setter")
    check(state)
    extension = get(document, "Extension")
    returned = native_call("document-font-scopes-general", "IModelDocExtension.SetUserPreferenceTextFormat",
                           lambda: extension.SetUserPreferenceTextFormat(*pair, buffer))
    if returned is not True:
        raise RuntimeError("General table font setter did not return success")

    post = fonts._state(document)
    _, after = observe()
    result.update(observed_fonts=after["defaults"], observed_general_table=after["general"])
    _check_change(before, after, check_requested)
    check(post)
    fonts._verify_identity(app, document, foreground, edit, state, identity, None, changed=True)
    dirty = fonts._state(document)
    if observe()[1] != after:
        raise RuntimeError("General table witness changed while marking the drawing for saving")
    check(dirty)
    result.update(ok=True, changed=True, fonts=after["defaults"], general_table=after["general"])
    return result
