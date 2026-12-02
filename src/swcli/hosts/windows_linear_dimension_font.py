"""Guard measured Linear drawing font transitions with two dimension witnesses."""
from math import isfinite
from pathlib import PureWindowsPath

from ..document_font_scopes import (
    GENERAL_TABLE_FONT_SCOPE, GENERAL_TABLE_RELATED_PREFERENCES, GENERAL_TABLE_STANDARD_STYLE, GENERAL_TABLE_TYPEFACES,
    LINEAR_BOLD_TRANSITION, LINEAR_DIMENSION_TEXT_PARTS, LINEAR_FONT_SCOPE, LINEAR_HEIGHT_MM_TRANSITION,
    LINEAR_ITALIC_TRANSITION,
    LINEAR_TARGET_POINTS, LINEAR_TARGET_POINTS_HEIGHT_M, drawing_typeface_snapshot_supported,
    LINEAR_DECORATION_FIELDS, linear_decoration_snapshot_supported,
    linear_bold_snapshot_supported, linear_height_mm_snapshot_supported, linear_italic_snapshot_supported,
    linear_points_source_supported,
    linear_points_target_supported,
)
from ..font_snapshot import FONT_MEMBERS, font_native_normalizations, font_snapshot
from . import windows_document_font_scopes as fonts
from .native_trace import native_call
from .windows_document_units import _read_units
from .windows import _com_value as get


SOURCE_FACE, TARGET_FACE = GENERAL_TABLE_TYPEFACES
TRACE = "document-font-scopes-linear"
PRECISION_METHODS = ("GetPrimaryPrecision2", "GetAlternatePrecision2",
                     "GetPrimaryTolPrecision2", "GetAlternateTolPrecision2")
LINEAR_3_5_MM_HEIGHT = (0.0035, 13, False)
LINEAR_POINT_TARGET = (LINEAR_TARGET_POINTS_HEIGHT_M, LINEAR_TARGET_POINTS, True)
LINEAR_POINT_DISPLAY_M = 0.005820833333333332
HEIGHT_TEXTS = {0.0035: " 1.57 ", 0.0045: "1.57", LINEAR_TARGET_POINTS_HEIGHT_M: "1.57"}


def _require(condition, message):
    if not condition:
        raise fonts.DocumentFontScopeNotCalibrated(message)


def _raw_font(obj):
    _require(obj is not None, "Linear text format is unavailable")
    raw = {member: fonts._read_member(obj, member) for member in FONT_MEMBERS.values()}
    font_snapshot(raw)
    return raw


def _persistent_dimension(parameter, display, constants):
    # Drawing sheet sketch dimensions use the empty configuration name.
    system_value = parameter.GetSystemValue2("")
    _require(type(system_value) in (int, float) and isfinite(system_value) and system_value > 0,
             "Linear system dimension value is unreadable")
    _require(get(display, "GetOverride") is False, "Linear height change requires a value without an override")
    formatting = {name: get(display, name) for name in (*PRECISION_METHODS, "GetUnits", "GetUseDocUnits")}
    _require(all(type(formatting[name]) is int for name in (*PRECISION_METHODS, "GetUnits"))
             and type(formatting["GetUseDocUnits"]) is bool, "Linear dimension units or precision are unreadable")
    logical = {name: display.GetText(constants[name]) for name in LINEAR_DIMENSION_TEXT_PARTS}
    _require(all(type(value) is str for value in logical.values()), "Linear dimension logical text is unreadable")
    return dict(system_value_m=system_value, formatting=formatting, logical_text=logical)


def _dimension(app, annotation, constants, drawing_name, *, height_edit=False):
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
    witness = dict(full_name=full_name, sketch=sketch, raw=raw, text=text, face=face, height=height)
    if height_edit:
        witness["persistent"] = _persistent_dimension(parameter, display, constants)
    return use_document_font, witness


def _dimensions(app, document, constants, path, *, height_edit=False):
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
            role, dimension = _dimension(app, annotation, constants, drawing_name, height_edit=height_edit)
            _require(role not in roles, "Linear typeface requires exactly one dimension per inheritance role")
            roles[role] = dimension
        annotation = get(annotation, "GetNext3")
    _require(annotation is None and roles.keys() == {True, False},
             "Linear typeface requires exactly two observable horizontal dimensions")
    inherited, local = roles[True], roles[False]
    _require(inherited["full_name"] != local["full_name"] and inherited["sketch"] == local["sketch"],
             "Linear typeface requires two distinct dimensions on the same sheet sketch")
    return inherited, local


def _observe(app, document, constants, path, *, height_edit=False):
    _, defaults, raw_defaults = fonts._read_fonts(document, constants)
    extension = get(document, "Extension")
    buffer, linear, raw_linear = fonts._read_font(extension, constants, LINEAR_FONT_SCOPE, "linear")
    _, _, raw_general = fonts._read_font(extension, constants, GENERAL_TABLE_FONT_SCOPE, "general_table")
    inherited, local = _dimensions(app, document, constants, path, height_edit=height_edit)
    observation = dict(defaults=defaults, raw_defaults=raw_defaults, raw_general=raw_general,
                       linear=linear, raw_linear=raw_linear, inherited=inherited, local=local)
    if height_edit:
        observation["units"] = _read_units(document)["native_units"]
        observation["related"] = {
            name: fonts._read_font(extension, constants, (name, GENERAL_TABLE_FONT_SCOPE[1]), name)[2]
            for name in GENERAL_TABLE_RELATED_PREFERENCES
        }
    return buffer, observation


def _native_height(raw):
    return raw["CharHeight"], raw["CharHeightInPts"], raw["IsHeightSpecifiedInPts"]


def _qualified(observation, field):
    raw = observation["raw_linear"]
    inherited, local = observation["inherited"], observation["local"]
    local_font = local["raw"]
    linear = observation["linear"]
    display_height = raw["CharHeight"]
    if field == "height_points":
        at_target = linear_points_target_supported(linear)
        supported = (at_target and _native_height(raw) == LINEAR_POINT_TARGET
                     or linear_points_source_supported(linear) and _native_height(raw) == LINEAR_3_5_MM_HEIGHT)
        if at_target:
            display_height = LINEAR_POINT_DISPLAY_M
    elif field == "height_mm":
        supported = linear_height_mm_snapshot_supported(linear)
    elif field == "bold":
        supported = linear_bold_snapshot_supported(linear) and _native_height(raw) == LINEAR_3_5_MM_HEIGHT
    elif field in LINEAR_DECORATION_FIELDS:
        supported = linear_decoration_snapshot_supported(linear, field) and _native_height(raw) == LINEAR_3_5_MM_HEIGHT
    elif field == "italic":
        supported = linear_italic_snapshot_supported(linear) and _native_height(raw) == LINEAR_3_5_MM_HEIGHT
    else:
        supported = drawing_typeface_snapshot_supported(linear)
    profile = field if field in ("typeface", "bold", "italic", *LINEAR_DECORATION_FIELDS) else "height"
    _require(supported and inherited["raw"] == raw
             and (inherited["face"], inherited["height"]) == (raw["TypeFaceName"], display_height)
             and local_font["TypeFaceName"] == "Courier New" and local_font["IsHeightSpecifiedInPts"] is True
             and local_font["CharHeightInPts"] == 20
             and all(local_font[FONT_MEMBERS[field]] == value for field, value in GENERAL_TABLE_STANDARD_STYLE.items())
             and (local["face"], local["height"]) == ("Courier New", 0.005291666666666666),
             f"Linear defaults, inheritance or local override are outside the measured {profile} profile")
    if field != "typeface":
        _require_detailed_witness(observation, f"Linear {profile} change")


def _require_detailed_witness(observation, label):
    inherited, local = observation["inherited"], observation["local"]
    units = observation["units"]
    _require(units == dict(length_unit=3, fraction_base=1, fraction_value=8,
                           significant_digits=2, round_to_fraction=0),
             f"{label} requires the measured document inch and precision settings")
    _require(HEIGHT_TEXTS.get(observation["raw_linear"]["CharHeight"]) == inherited["text"]
             and local["text"] == "2.17", f"{label} requires the measured display fragments")
    formatting = dict.fromkeys(PRECISION_METHODS, -2)
    formatting.update(GetUnits=-1, GetUseDocUnits=True)
    for witness, expected in ((inherited, 0.04000000000000001), (local, 0.05500000000000001)):
        persistent = witness["persistent"]
        _require(persistent["system_value_m"] == expected and persistent["formatting"] == formatting
                 and all(value == "" for value in persistent["logical_text"].values()),
                 f"{label} requires the measured system values and logical text formats")


def _check_typeface(old, new):
    if (old["TypeFaceName"], new["TypeFaceName"], old["CharHeightInPts"], new["CharHeightInPts"]) != (
            SOURCE_FACE, TARGET_FACE, 13, 14):
        raise RuntimeError("Linear typeface or inactive point-height differs from the measured transition")
    font_native_normalizations(old, new, "TypeFaceName")


def _check_height_mm(old, new):
    if ((old["CharHeight"], old["CharHeightInPts"], old["IsHeightSpecifiedInPts"]) != (0.0035, 13, False)
            or (new["CharHeight"], new["CharHeightInPts"], new["IsHeightSpecifiedInPts"]) != (0.0045, 17, False)):
        raise RuntimeError("Linear millimeter height or inactive point height differs from the measured transition")
    font_native_normalizations(old, new, "CharHeight")


def _check_height_points(old, new):
    if _native_height(old) != LINEAR_3_5_MM_HEIGHT or _native_height(new) != LINEAR_POINT_TARGET:
        raise RuntimeError("Linear point height, active mode or inactive meter height differs from the measured transition")
    font_native_normalizations(old, new, "CharHeightInPts")


def _check_bold(old, new):
    normalizations = font_native_normalizations(old, new, "Bold")
    if ((old["Bold"], new["Bold"]) != LINEAR_BOLD_TRANSITION
            or _native_height(old) != LINEAR_3_5_MM_HEIGHT or normalizations):
        raise RuntimeError("Linear bold or a non-requested native font field differs from the measured transition")


def _check_italic(old, new):
    normalizations = font_native_normalizations(old, new, "Italic")
    if ((old["Italic"], new["Italic"]) != LINEAR_ITALIC_TRANSITION
            or _native_height(old) != LINEAR_3_5_MM_HEIGHT or normalizations):
        raise RuntimeError("Linear italic or a non-requested native font field differs from the measured transition")


def _check_change(before, after, *, field, check_requested):
    check_requested(before["raw_linear"], after["raw_linear"])
    if before["raw_defaults"] != after["raw_defaults"] or before["raw_general"] != after["raw_general"]:
        raise RuntimeError("Linear setter changed another document font default")
    if before["local"] != after["local"]:
        raise RuntimeError("Linear setter changed the local dimension override")
    expected = dict(before["inherited"], raw=after["raw_linear"])
    if field != "typeface":
        if before["related"] != after["related"]:
            raise RuntimeError("Linear setter changed another table font default")
        if before["units"] != after["units"] or before["inherited"]["persistent"] != after["inherited"]["persistent"]:
            raise RuntimeError("Linear setter changed a persistent dimension field")
        if field == "height_points":
            expected.update(height=LINEAR_POINT_DISPLAY_M, text="1.57")
        elif field == "height_mm":
            expected.update(height=0.0045, text="1.57")
    else:
        expected["face"] = TARGET_FACE
    if after["inherited"] != expected:
        raise RuntimeError("Inheriting dimension did not follow Linear or changed its identity or display text")


def apply_linear_font(app, document, field, value, expected_fonts, expected_linear,
                      expected_update_stamp, check_binding, result):
    detailed_witness = field != "typeface"
    decoration = field in LINEAR_DECORATION_FIELDS
    label = f"Linear {field}" if decoration else {"height_mm": "Linear millimeter height", "height_points": "Linear point height",
             "typeface": "Linear typeface", "bold": "Linear bold", "italic": "Linear italic"}[field]
    _require(callable(check_binding) and type(expected_update_stamp) is int,
             f"{label} requires explicit document, lease and update stamp")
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
        return _observe(app, document, constants, identity[0], height_edit=detailed_witness)

    check(state)
    constants = (fonts._installed_constants(include_general_table=True, linear_write=True, linear_height=True)
                 if detailed_witness else fonts._installed_constants(include_general_table=True, linear_write=True))
    if detailed_witness:
        _require({name: constants[name] for name in LINEAR_DIMENSION_TEXT_PARTS} == LINEAR_DIMENSION_TEXT_PARTS,
                 "Installed Linear logical text bindings differ")
    pair = tuple(constants[name] for name in LINEAR_FONT_SCOPE)
    _require(pair == (1, 206) and constants["swDisplayDimension"] == 4 and constants["swHorLinearDimension"] == 11,
             "Installed Linear dimension type library binding is unsupported")
    buffer, before = observe()
    result.update(before=before["defaults"], before_linear=before["linear"])
    if before["defaults"] != expected_fonts or before["linear"] != expected_linear:
        raise fonts.DocumentFontScopeConflict("Legacy or Linear font snapshot changed before mutation")
    check(state)
    _qualified(before, field)
    linear = before["linear"]
    unchanged = linear_points_target_supported(linear) if field == "height_points" else linear[field] == value
    if unchanged:
        result.update(ok=True, changed=False, fonts=before["defaults"], linear=before["linear"])
        return result
    if field == "height_points":
        _require(state[2] is False, "Linear point height change requires a clean drawing")
    elif field == "bold":
        _require(state[2] is False and (linear[field], value) == LINEAR_BOLD_TRANSITION,
                 "Linear bold change requires a clean drawing and the measured false to true transition")
    elif decoration:
        _require(state[2] is False and (linear[field], value) == (False, True),
                 f"{label} change requires a clean drawing and the measured false to true transition")
    elif field == "italic":
        _require(state[2] is False and (linear[field], value) == LINEAR_ITALIC_TRANSITION,
                 "Linear italic change requires a clean drawing and the measured false to true transition")
    else:
        transition = LINEAR_HEIGHT_MM_TRANSITION if field == "height_mm" else GENERAL_TABLE_TYPEFACES
        _require(state[2] is False and (linear[field], value) == transition,
                 "Linear millimeter height change requires a clean drawing and the measured 3.5 to 4.5 mm transition"
                 if field == "height_mm" else "Linear typeface change requires a clean drawing and the measured Century Gothic to Arial transition")

    member = FONT_MEMBERS[field]
    native_value = value / 1000 if field == "height_mm" else value
    def check_decoration(old, new):
        if old[member] is not False or new[member] is not True or font_native_normalizations(old, new, member):
            raise RuntimeError(f"{label} or a non-requested native font field differs from the measured transition")

    check_requested = check_decoration if decoration else {"height_mm": _check_height_mm, "height_points": _check_height_points,
                       "typeface": _check_typeface, "bold": _check_bold, "italic": _check_italic}[field]
    result["mutation"] = {"attempted": True, "may_have_changed": True}
    native_call(TRACE, f"ITextFormat.{member}.set", lambda: setattr(buffer, member, native_value))
    check_requested(before["raw_linear"], _raw_font(buffer))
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
    _check_change(before, after, field=field, check_requested=check_requested)
    check(post)
    fonts._verify_identity(app, document, foreground, edit, state, identity, None, changed=True)
    dirty = fonts._state(document)
    if observe()[1] != after:
        raise RuntimeError("Linear dimension witness changed while marking the drawing for saving")
    check(dirty)
    result.update(ok=True, changed=True, fonts=after["defaults"], linear=after["linear"])
    return result
