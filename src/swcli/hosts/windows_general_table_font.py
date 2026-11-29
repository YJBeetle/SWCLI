"""The measured native General typeface transition and its table witness."""
from ..document_font_scopes import (
    GENERAL_TABLE_FONT_SCOPE, GENERAL_TABLE_RELATED_PREFERENCES, GENERAL_TABLE_TYPEFACES,
)
from ..font_snapshot import FONT_MEMBERS, font_native_normalizations, font_snapshot
from . import windows_document_font_scopes as fonts
from .native_trace import native_call
from .windows import _com_value as get


SOURCE_FACE, TARGET_FACE = GENERAL_TABLE_TYPEFACES
STANDARD_STYLE = {
    "Bold": False, "Italic": False, "Underline": False, "Strikeout": False, "BackWards": False,
    "UpsideDown": False, "Vertical": False, "WidthFactor": 1.0, "CharSpacingFactor": 1.0,
    "Escapement": 0.0, "LineSpacing": 0.0, "LineLength": 0.0, "ObliqueAngle": 0.0,
}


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


def _observe(document, constants):
    _, defaults, native_defaults = fonts._read_fonts(document, constants)
    extension = get(document, "Extension")
    buffer, general, native_general = fonts._read_font(extension, constants, GENERAL_TABLE_FONT_SCOPE, "general_table")
    related = {
        preference: fonts._read_font(extension, constants, (preference, GENERAL_TABLE_FONT_SCOPE[1]), preference)[2]
        for preference in GENERAL_TABLE_RELATED_PREFERENCES
    }
    return buffer, dict(defaults=defaults, raw_defaults=native_defaults, general=general, raw_general=native_general,
                        related=related, witness=_table_witness(document, constants))


def _qualified(observation):
    general = observation["raw_general"]
    witness = observation["witness"]
    face = general["TypeFaceName"]
    local = witness["local"]
    _require(face in GENERAL_TABLE_TYPEFACES
             and general["IsHeightSpecifiedInPts"] is False and general["CharHeight"] == 0.0035
             and general["CharHeightInPts"] == (13 if face == SOURCE_FACE else 14)
             and all(general[member] == value for member, value in STANDARD_STYLE.items())
             and witness["table"] == witness["inherited"] == general
             and local["TypeFaceName"] == "Courier New" and local["IsHeightSpecifiedInPts"] is True
             and local["CharHeightInPts"] == 20
             and all(local[member] == value for member, value in STANDARD_STYLE.items()),
             "General table or local cell format is outside the measured typeface profile")


def _check_typeface(old, new):
    if (old["TypeFaceName"], new["TypeFaceName"], old["CharHeightInPts"], new["CharHeightInPts"]) != (
            SOURCE_FACE, TARGET_FACE, 13, 14):
        raise RuntimeError("General typeface or inactive point-height readback differs from the calibrated transition")
    font_native_normalizations(old, new, "TypeFaceName")


def _check_change(before, after):
    _check_typeface(before["raw_general"], after["raw_general"])
    if before["raw_defaults"] != after["raw_defaults"] or before["related"] != after["related"]:
        raise RuntimeError("General setter changed another document font default")
    old, new = before["witness"], after["witness"]
    if any(old[key] != new[key] for key in ("name", "text", "local")):
        raise RuntimeError("General setter changed the table identity, contents or local font")
    if new["table"] != new["inherited"] or new["table"] != after["raw_general"]:
        raise RuntimeError("General table and inheriting cell did not follow the verified font")


def apply_general_table_typeface(app, document, value, expected_fonts, expected_general_table,
                                expected_update_stamp, check_binding, result):
    """Reuse the regular font write receipt, bound to the selected foreground drawing."""
    _require(callable(check_binding) and type(expected_update_stamp) is int,
             "General typeface requires explicit document, lease and update stamp")
    foreground = get(app, "ActiveDoc")
    state, edit = fonts._state(document), fonts._edit_context(document)
    identity = get(document, "GetPathName"), get(document, "GetTitle")
    _require(fonts._same(app, document, foreground) and fonts._writable_context(app, edit)
             and bool(identity[0]), "General typeface requires a saved, active normal drawing sheet")
    if state[1] != expected_update_stamp:
        raise fonts.DocumentFontScopeConflict("General drawing update stamp changed before the font read")

    def check(expected):
        check_binding()
        fonts._require_writable(document)
        _require(fonts._general_table_read_access(document) == (False, False, False),
                 "General typeface requires a writable drawing outside Detailing mode")
        fonts._verify_identity(app, document, foreground, edit, expected, identity, None)

    check(state)
    constants = fonts._installed_constants(general_table_write=True)
    pair = tuple(constants[name] for name in GENERAL_TABLE_FONT_SCOPE)
    _require(pair == (7, 0) and constants["swTableAnnotation_General"] == 0,
             "Installed General table type library binding is unsupported")
    buffer, before = _observe(document, constants)
    result.update(before=before["defaults"], before_general_table=before["general"])
    if before["defaults"] != expected_fonts or before["general"] != expected_general_table:
        raise fonts.DocumentFontScopeConflict("Legacy or General font snapshot changed before mutation")
    check(state)
    _qualified(before)
    if before["general"]["typeface"] == value:
        result.update(ok=True, changed=False, fonts=before["defaults"], general_table=before["general"])
        return result
    _require(state[2] is False and (before["general"]["typeface"], value) == GENERAL_TABLE_TYPEFACES,
             "General typeface change requires a clean drawing and the calibrated Century Gothic to Arial transition")

    result["mutation"] = {"attempted": True, "may_have_changed": True}
    native_call("document-font-scopes-general", "ITextFormat.TypeFaceName.set",
                lambda: setattr(buffer, "TypeFaceName", value))
    _check_typeface(before["raw_general"], _raw_font(buffer))
    if _observe(document, constants)[1] != before:
        raise RuntimeError("Live General table font changed before the document setter")
    check(state)
    extension = get(document, "Extension")
    returned = native_call("document-font-scopes-general", "IModelDocExtension.SetUserPreferenceTextFormat",
                           lambda: extension.SetUserPreferenceTextFormat(*pair, buffer))
    if returned is not True:
        raise RuntimeError("General table font setter did not return success")

    post = fonts._state(document)
    _, after = _observe(document, constants)
    result.update(observed_fonts=after["defaults"], observed_general_table=after["general"])
    _check_change(before, after)
    check(post)
    fonts._verify_identity(app, document, foreground, edit, state, identity, None, changed=True)
    dirty = fonts._state(document)
    if _observe(document, constants)[1] != after:
        raise RuntimeError("General table witness changed while marking the drawing for saving")
    check(dirty)
    result.update(ok=True, changed=True, fonts=after["defaults"], general_table=after["general"])
    return result
