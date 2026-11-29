"""Guard the measured Linear drawing typeface transition with two dimension witnesses."""
from math import isfinite
from pathlib import PureWindowsPath

from ..document_font_scopes import (
    GENERAL_TABLE_FONT_SCOPE, GENERAL_TABLE_STANDARD_STYLE, GENERAL_TABLE_TYPEFACES,
    LINEAR_FONT_SCOPE, drawing_typeface_snapshot_supported,
)
from ..font_snapshot import FONT_MEMBERS, font_native_normalizations, font_snapshot
from . import windows_document_font_scopes as fonts
from .native_trace import native_call
from .windows import _com_value as get


SOURCE_FACE, TARGET_FACE = GENERAL_TABLE_TYPEFACES
TRACE = "document-font-scopes-linear"


def _require(condition, message):
    if not condition:
        raise fonts.DocumentFontScopeNotCalibrated(message)


def _raw_font(obj):
    _require(obj is not None, "Linear text format is unavailable")
    raw = {member: fonts._read_member(obj, member) for member in FONT_MEMBERS.values()}
    font_snapshot(raw)
    return raw


def _dimension(app, annotation, constants, drawing_name):
    name = get(annotation, "GetName")
    display = get(annotation, "GetSpecificAnnotation")
    _require(type(name) is str and bool(name), "Linear dimension annotation name is unreadable")
    _require(display is not None and fonts._same(app, annotation, get(display, "GetAnnotation"))
             and get(display, "Type2") == constants["swHorLinearDimension"],
             "Linear typeface requires horizontal display dimensions with verified annotation identity")
    parameter = display.GetDimension2(0)
    parameter_type = get(parameter, "GetType") if parameter is not None else None
    _require(type(parameter_type) is int and parameter_type == 0,
             "Linear typeface requires the measured underlying dimension type")
    full_name = get(parameter, "FullName")
    suffix = "@" + drawing_name
    _require(type(full_name) is str and full_name.casefold().endswith(suffix.casefold()),
             "Linear dimension has no verified drawing identity")
    owner = full_name[:-len(suffix)]
    prefix = name + "@"
    _require(owner.startswith(prefix) and len(owner) > len(prefix),
             "Linear dimension has no verified sheet sketch identity")
    sketch = owner[len(prefix):]
    formats = get(annotation, "GetTextFormatCount")
    _require(type(formats) is int and formats == 1,
             "Linear dimension must have exactly one annotation text format")
    use_document_font = annotation.GetUseDocTextFormat(0)
    _require(type(use_document_font) is bool, "Linear dimension inheritance is unreadable")
    raw = _raw_font(annotation.GetTextFormat(0))
    data = get(display, "GetDisplayData")
    segments = get(data, "GetTextCount") if data is not None else None
    _require(type(segments) is int and segments == 1,
             "Linear dimension must have exactly one display text segment")
    text, face, height = data.GetTextAtIndex(0), data.GetTextFontAtIndex(0), data.GetTextHeightAtIndex(0)
    _require(type(text) is str and bool(text.strip()) and type(face) is str and bool(face)
             and type(height) in (int, float) and isfinite(height) and height > 0,
             "Linear dimension display text is unreadable")
    return use_document_font, dict(full_name=full_name, sketch=sketch,
                                   raw=raw, text=text, face=face, height=height)


def _dimensions(app, document, constants, path):
    view = get(document, "GetFirstView")
    sheets = get(document, "GetSheetCount")
    _require(type(sheets) is int and sheets == 1 and view is not None
             and get(view, "GetNextView") is None and get(view, "GetReferencedModelName") == "",
             "Linear typeface requires a single sheet without model views")
    drawing_name = PureWindowsPath(path).stem + ".Drawing"
    roles = {}
    annotation = get(view, "GetFirstAnnotation3")
    for _ in range(100):
        if annotation is None:
            break
        kind = get(annotation, "GetType")
        _require(type(kind) is int and kind > 0, "Sheet annotation type is unreadable")
        if kind == constants["swDisplayDimension"]:
            role, dimension = _dimension(app, annotation, constants, drawing_name)
            _require(role not in roles, "Linear typeface requires exactly one dimension per inheritance role")
            roles[role] = dimension
        annotation = get(annotation, "GetNext3")
    _require(annotation is None and roles.keys() == {True, False},
             "Linear typeface requires exactly two observable horizontal dimensions")
    inherited, local = roles[True], roles[False]
    _require(inherited["full_name"] != local["full_name"] and inherited["sketch"] == local["sketch"],
             "Linear typeface requires two distinct dimensions on the same sheet sketch")
    return inherited, local


def _observe(app, document, constants, path):
    _, defaults, raw_defaults = fonts._read_fonts(document, constants)
    extension = get(document, "Extension")
    buffer, linear, raw_linear = fonts._read_font(extension, constants, LINEAR_FONT_SCOPE, "linear")
    _, _, raw_general = fonts._read_font(extension, constants, GENERAL_TABLE_FONT_SCOPE, "general_table")
    inherited, local = _dimensions(app, document, constants, path)
    return buffer, dict(defaults=defaults, raw_defaults=raw_defaults, raw_general=raw_general,
                        linear=linear, raw_linear=raw_linear, inherited=inherited, local=local)


def _qualified(observation):
    raw = observation["raw_linear"]
    inherited, local = observation["inherited"], observation["local"]
    local_font = local["raw"]
    _require(drawing_typeface_snapshot_supported(observation["linear"]) and inherited["raw"] == raw
             and (inherited["face"], inherited["height"]) == (raw["TypeFaceName"], raw["CharHeight"])
             and local_font["TypeFaceName"] == "Courier New" and local_font["IsHeightSpecifiedInPts"] is True
             and local_font["CharHeightInPts"] == 20
             and all(local_font[FONT_MEMBERS[field]] == value for field, value in GENERAL_TABLE_STANDARD_STYLE.items())
             and (local["face"], local["height"]) == ("Courier New", 0.005291666666666666),
             "Linear defaults, inheritance or local override are outside the measured typeface profile")


def _check_typeface(old, new):
    if (old["TypeFaceName"], new["TypeFaceName"], old["CharHeightInPts"], new["CharHeightInPts"]) != (
            SOURCE_FACE, TARGET_FACE, 13, 14):
        raise RuntimeError("Linear typeface or inactive point-height differs from the measured transition")
    font_native_normalizations(old, new, "TypeFaceName")


def _check_change(before, after):
    _check_typeface(before["raw_linear"], after["raw_linear"])
    if before["raw_defaults"] != after["raw_defaults"] or before["raw_general"] != after["raw_general"]:
        raise RuntimeError("Linear setter changed another document font default")
    if before["local"] != after["local"]:
        raise RuntimeError("Linear setter changed the local dimension override")
    expected = dict(before["inherited"], raw=after["raw_linear"], face=TARGET_FACE)
    if after["inherited"] != expected:
        raise RuntimeError("Inheriting dimension did not follow Linear or changed its identity or display text")


def apply_linear_typeface(app, document, value, expected_fonts, expected_linear,
                          expected_update_stamp, check_binding, result):
    _require(callable(check_binding) and type(expected_update_stamp) is int,
             "Linear typeface requires explicit document, lease and update stamp")
    foreground = get(app, "ActiveDoc")
    state, edit = fonts._state(document), fonts._edit_context(document)
    identity = get(document, "GetPathName"), get(document, "GetTitle")
    _require(type(identity[0]) is str and bool(identity[0]) and fonts._same(app, document, foreground)
             and fonts._writable_context(app, edit),
             "Linear typeface requires a saved, active normal drawing sheet")
    if state[1] != expected_update_stamp:
        raise fonts.DocumentFontScopeConflict("Linear drawing update stamp changed before the font read")

    def check(expected):
        check_binding()
        fonts._require_writable(document)
        _require(get(document, "IsDetailingMode") is False,
                 "Linear typeface requires a standard drawing outside Detailing mode")
        rebuild = get(get(document, "Extension"), "NeedsRebuild2")
        _require(type(rebuild) is int and rebuild == 0,
                 "Linear typeface requires a drawing with no pending rebuild")
        fonts._verify_identity(app, document, foreground, edit, expected, identity, None)

    def observe():
        return _observe(app, document, constants, identity[0])

    check(state)
    constants = fonts._installed_constants(include_general_table=True, linear_write=True)
    pair = tuple(constants[name] for name in LINEAR_FONT_SCOPE)
    _require(pair == (1, 206) and constants["swDisplayDimension"] == 4 and constants["swHorLinearDimension"] == 11,
             "Installed Linear dimension type library binding is unsupported")
    buffer, before = observe()
    result.update(before=before["defaults"], before_linear=before["linear"])
    if before["defaults"] != expected_fonts or before["linear"] != expected_linear:
        raise fonts.DocumentFontScopeConflict("Legacy or Linear font snapshot changed before mutation")
    check(state)
    _qualified(before)
    if before["linear"]["typeface"] == value:
        result.update(ok=True, changed=False, fonts=before["defaults"], linear=before["linear"])
        return result
    _require(state[2] is False and (before["linear"]["typeface"], value) == GENERAL_TABLE_TYPEFACES,
             "Linear typeface change requires a clean drawing and the measured Century Gothic to Arial transition")

    result["mutation"] = {"attempted": True, "may_have_changed": True}
    native_call(TRACE, "ITextFormat.TypeFaceName.set", lambda: setattr(buffer, "TypeFaceName", value))
    _check_typeface(before["raw_linear"], _raw_font(buffer))
    if observe()[1] != before:
        raise RuntimeError("Live Linear format changed before the document setter")
    check(state)
    extension = get(document, "Extension")
    returned = native_call(TRACE, "IModelDocExtension.SetUserPreferenceTextFormat",
                           lambda: extension.SetUserPreferenceTextFormat(*pair, buffer))
    if returned is not True:
        raise RuntimeError("Linear font setter did not return success")

    post = fonts._state(document)
    _, after = observe()
    result.update(observed_fonts=after["defaults"], observed_linear=after["linear"])
    _check_change(before, after)
    check(post)
    fonts._verify_identity(app, document, foreground, edit, state, identity, None, changed=True)
    dirty = fonts._state(document)
    if observe()[1] != after:
        raise RuntimeError("Linear dimension witness changed while marking the drawing for saving")
    check(dirty)
    result.update(ok=True, changed=True, fonts=after["defaults"], linear=after["linear"])
    return result
