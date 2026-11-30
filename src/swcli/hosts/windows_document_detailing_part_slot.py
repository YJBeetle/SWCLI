"""Storage of bounded native GB A4 center-mark defaults."""

from math import isclose

from ..document_detailing_assembly import assembly_center_mark_guards, validate_assembly_center_mark_edit
from ..document_detailing_part_slot import (
    PART_SLOT_FIELD, PART_SLOT_GUARDS, PART_SLOT_SNAPSHOT_FIELDS, validate_part_slot_edit,
)
from . import windows_document_detailing as detailing
from .native_trace import native_call
from .windows import _com_value, _error
from .windows_custom_properties import _require_writable
from .windows_feature_inspection import _same

READ = "document.detailing-part-slot-options"
SET = "document.detailing-part-slot-option-set"
ASSEMBLY_SET = "document.detailing-assembly-option-set"
REVISION = "33.5.0"
STANDARD = "swDetailingDimensionStandard"
GB = "swDetailingStandardGB"

# Private 40dfa74 Windows receipts, docs/evidence/detailing-part-slot-private-20261130.json.
_REQUIRED_ENUMS = {
    "swDetailingAutoInsertCenterLines": 190,
    "swDetailingAutoInsertCenterMarksForHoles": 308,
    "swDetailingAutoInsertCenterMarksForFillets": 309,
    "swDetailingConnectionLinesHolePatternsCenterMarks": 599,
    "swDetailingAutoInsertCenterMarksForSlots": 402,
    "swDetailingAutoInsertCenterMarksForSlotsAsm": 449,
    "swDetailingAutoInsertCenterMarksForHolesAsm": 447,
    "swDetailingAutoInsertCenterMarksForFilletsAsm": 448,
    "swDetailingNoOptionSpecified": 0,
    STANDARD: 13,
    GB: 7,
}


def _constants(app):
    if not detailing._native_windows() or _com_value(app, "RevisionNumber") != REVISION:
        raise ValueError("part-slot drawing defaults require native Windows SOLIDWORKS 33.5.0")
    constants = detailing._constants(app, fields={**PART_SLOT_SNAPSHOT_FIELDS, "standard": STANDARD, "gb": GB})
    if constants != _REQUIRED_ENUMS or any(type(value) is not int for value in constants.values()):
        raise RuntimeError("installed part-slot enum map differs from the calibrated type library")
    return constants


def _layout(app, document, state, constants):
    foreground, edit = state[1:3]
    if (foreground is None or _same(app, foreground, document)
            or _com_value(foreground, "GetType") != 1 or not detailing._writable_context(app, edit)
            or _com_value(document, "IsDetailingMode") is not False):
        return None
    views = _com_value(document, "GetViews")
    if (not isinstance(views, (list, tuple)) or len(views) != 1
            or not isinstance(views[0], (list, tuple)) or len(views[0]) != 1):
        return None
    props = _com_value(edit["sheet"], "GetProperties2")
    # ISheet.GetProperties2 returned doubles 6.0 (A4) and 1.0 (first angle).
    if (not isinstance(props, (list, tuple)) or len(props) != 8
            or type(props[0]) not in (int, float) or props[0] != 6
            or type(props[4]) not in (bool, int, float) or props[4] != 1
            or any(type(value) not in (int, float) for value in props[5:7])
            or not all(isclose(value, expected, abs_tol=0.001)
                       for value, expected in zip(sorted(props[5:7]), (0.210, 0.297)))):
        return None
    extension = _com_value(document, "Extension")
    standard = native_call(
        "part-slot-layout", "IModelDocExtension.GetUserPreferenceInteger",
        lambda: extension.GetUserPreferenceInteger(constants[STANDARD], constants["swDetailingNoOptionSpecified"]),
    )
    if type(standard) is not int or standard != constants[GB]:
        return None
    return tuple(props), standard


def _options(document, constants):
    return detailing._read_options(document, constants, fields=PART_SLOT_SNAPSHOT_FIELDS)


def _guards_match(options, guards=PART_SLOT_GUARDS):
    return all(options[key] is value for key, value in guards.items())


def read_part_slot_options_windows(*, app, document):
    result = dict(ok=False, action=READ, write_enabled=False)
    try:
        constants = _constants(app)
        state = detailing._snapshot(app, document)
        options = _options(document, constants)
        writable = (_com_value(document, "IsOpenedReadOnly") is False
                    and _com_value(document, "IsOpenedViewOnly") is False)
        enabled = writable and _guards_match(options) and _layout(app, document, state, constants) is not None
        detailing._verify(app, document, state)
        result.update(ok=True, options=options, write_enabled=enabled)
    except Exception as exc:
        result["error"] = _error(exc)
    return result


def set_part_slot_option_windows(*, app, document, field, value, expected_options):
    return _set_option(
        app, document, field, value, expected_options, action=SET, label="part-slot",
        validate=validate_part_slot_edit, guards=PART_SLOT_GUARDS,
    )


def set_assembly_option_windows(*, app, document, field, value, expected_options):
    return _set_option(
        app, document, field, value, expected_options, action=ASSEMBLY_SET, label="assembly center-mark",
        validate=validate_assembly_center_mark_edit, guards=assembly_center_mark_guards(field),
    )


def _set_option(app, document, field, value, expected_options, *, action, label, validate, guards):
    result = dict(ok=False, action=action, write_enabled=False,
                  mutation=dict(attempted=False, may_have_changed=False))
    try:
        validate(field, value, expected_options)
        constants = _constants(app)
        _require_writable(document)
        state = detailing._snapshot(app, document)
        layout = _layout(app, document, state, constants)
        if layout is None:
            raise ValueError(f"{label} writes require an empty first-angle GB A4 drawing behind a part")
        before = _options(document, constants)
        result.update(field=field, before=before)
        if not _guards_match(before, guards):
            raise ValueError(f"the other seven drawing defaults must match the calibrated {label} guards")
        result["write_enabled"] = True
        if before != expected_options:
            raise ValueError(f"{label} defaults no longer match the complete expected_options snapshot")
        detailing._verify(app, document, state)
        if before[field] is value:
            result.update(ok=True, options=before, changed=False)
            return result

        desired = {**before, field: value}
        extension = _com_value(document, "Extension")
        result["mutation"] = dict(attempted=True, may_have_changed=True)
        returned = native_call(label.replace(" ", "-") + "-write", "IModelDocExtension.SetUserPreferenceToggle",
                               lambda: extension.SetUserPreferenceToggle(
                                   constants[PART_SLOT_SNAPSHOT_FIELDS[field]], constants["swDetailingNoOptionSpecified"], value))
        result["native_return"] = returned if type(returned) is bool else None
        if returned is not True:
            raise RuntimeError(f"native {label} setter did not return strict True")
        observed = detailing._snapshot(app, document)
        result["after_set"] = _options(document, constants)
        detailing._verify(app, document, observed)
        if result["after_set"] != desired or _layout(app, document, observed, constants) != layout:
            raise RuntimeError(f"native {label} setter failed readback or changed a guard or drawing layout")
        detailing._verify(app, document, state, changed=True)
        final = detailing._snapshot(app, document)
        result["after_dirty"] = _options(document, constants)
        if result["after_dirty"] != desired or _layout(app, document, final, constants) != layout:
            raise RuntimeError(f"{label} defaults or drawing layout changed while marking for saving")
        detailing._verify(app, document, (final[0], *state[1:]))
        result.update(ok=True, options=result["after_dirty"], changed=True)
    except Exception as exc:
        result["error"] = _error(exc)
    return result
