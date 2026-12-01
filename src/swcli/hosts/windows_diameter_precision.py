"""Native part Diameter primary precision and the guarded default edit."""

from ..document_diameter_precision import BINDINGS, DIAMETER, PRIMARY, READ_PROFILE, SET_PRECISION, permits_transition
from ..document_image_quality import exact_snapshot

from .native_trace import native_call
from .windows import _com_value, _error
from .windows_custom_properties import _require_writable, _state
from .windows_dimension_format import _foreground_snapshot, _identity, _native_windows, _read_format, _verify
from .windows_document_annotations import _edit_context, _read_options, _writable_context
from .windows_document_units import _read_units


PRIMARY_ID = PRIMARY
DIAMETER_OPTION = DIAMETER
PROFILE_STAGE = "document-diameter-precision-profile"
WRITE_STAGE = "document-diameter-precision-set"


class DiameterPrecisionConflict(RuntimeError):
    """The document no longer has the observed Diameter CAS profile."""


class DiameterPrecisionNotCalibrated(RuntimeError):
    """The requested transition is outside the accepted Windows evidence."""


def read_diameter_precision_windows(*, app, document):
    """Read the scoped document default without changing any local dimension."""
    result = {"ok": False, "action": "document.diameter-precision"}
    try:
        state = _state(document)
        if state[0] != 1 or not _native_windows() or _com_value(app, "RevisionNumber") != "33.5.0":
            raise ValueError("Diameter primary precision requires a part in native Windows revision 33.5.0")
        foreground = _com_value(app, "ActiveDoc")
        peer = _foreground_snapshot(app, document, foreground)
        edit, identity = _edit_context(document), _identity(document)
        # Installed SOLIDWORKS 2025 swconst.tlb, independently checked in the gate.
        precision = native_call(
            "document-diameter-precision", "IModelDocExtension.GetUserPreferenceInteger",
            lambda: identity[2].GetUserPreferenceInteger(PRIMARY_ID, DIAMETER_OPTION),
        )
        if type(precision) is not int or not 0 <= precision <= 8:
            raise RuntimeError("native Diameter primary precision is outside 0 through 8")
        _verify(app, document, state, foreground, edit, identity, peer)
        result.update(ok=True, primary_precision=precision)
    except Exception as error:
        result["error"] = _error(error)
    return result


def _profile(document, extension, stage):
    values = {}
    for key, (preference, option) in BINDINGS.items():
        value = native_call(
            stage, "IModelDocExtension.GetUserPreferenceInteger",
            lambda: extension.GetUserPreferenceInteger(preference, option),
        )
        if type(value) is not int:
            raise RuntimeError("unreadable Diameter precision setting: " + key)
        values[key] = value
    if not 0 <= values["diameter"] <= 8:
        raise RuntimeError("native Diameter primary precision is outside 0 through 8")
    return {
        "values": values, "units": _read_units(document),
        "annotations": {name: value["native_value"] for name, value in _read_options(document).items()},
        "general_format": _read_format(document),
    }


def _context(app, document):
    state = _state(document)
    if state[0] != 1 or not _native_windows() or _com_value(app, "RevisionNumber") != "33.5.0":
        raise ValueError("Diameter primary precision requires a part in native Windows revision 33.5.0")
    foreground = _com_value(app, "ActiveDoc")
    return state, foreground, _edit_context(document), _identity(document), _foreground_snapshot(app, document, foreground)


def read_diameter_precision_profile_windows(*, app, document):
    result = {"ok": False, "action": READ_PROFILE}
    try:
        context = _context(app, document)
        profile = _profile(document, context[3][2], PROFILE_STAGE)
        _verify(app, document, *context)
        result.update(ok=True, profile=profile)
    except Exception as error:
        result["error"] = _error(error)
    return result


def set_diameter_precision_windows(*, app, document, value, expected_profile, expected_update_stamp, check_binding):
    result = {"ok": False, "action": SET_PRECISION, "mutation": {"attempted": False, "may_have_changed": False}}
    try:
        if type(value) is not int or not 0 <= value <= 8:
            raise ValueError("Diameter precision value must be an integer from 0 to 8")
        _require_writable(document)
        context = _context(app, document)
        state, _, edit, identity, peer = context
        if peer is None or not _writable_context(app, edit):
            raise ValueError("Diameter precision edits require a background part with no active sketch")
        if state[1] != expected_update_stamp:
            raise DiameterPrecisionConflict("Diameter precision update stamp changed")
        extension = identity[2]
        before = result["before"] = _profile(document, extension, WRITE_STAGE)
        if not exact_snapshot(before, expected_profile):
            raise DiameterPrecisionConflict("Diameter precision profile no longer matches expected_profile")
        _verify(app, document, *context)
        current = before["values"]["diameter"]
        if not permits_transition(current, value):
            raise DiameterPrecisionNotCalibrated(f"Diameter primary precision transition {current} to {value} is not calibrated")
        if current == value:
            check_binding()
            _require_writable(document)
            _verify(app, document, *context)
            return dict(result, ok=True, changed=False, profile=before)
        if not exact_snapshot(_profile(document, extension, WRITE_STAGE), before):
            raise DiameterPrecisionConflict("Diameter precision profile changed before write")
        check_binding()
        _require_writable(document)
        _verify(app, document, *context)

        desired = {**before, "values": {**before["values"], "diameter": value}}
        result["mutation"] = {"attempted": True, "may_have_changed": True}
        returned = native_call(
            WRITE_STAGE, "IModelDocExtension.SetUserPreferenceInteger",
            lambda: extension.SetUserPreferenceInteger(PRIMARY, DIAMETER, value),
        )
        if type(returned) is bool:
            result["native_return"] = returned
        if returned is not True:
            raise RuntimeError("native Diameter primary precision setter did not report success")
        post = _state(document)
        _require_writable(document)
        if state[2] and not post[2]:
            raise RuntimeError("native Diameter primary precision setter cleared the dirty flag")
        after = result["profile"] = _profile(document, extension, WRITE_STAGE)
        if not exact_snapshot(after, desired):
            raise RuntimeError("Diameter precision readback changed a protected setting or differs from the target")
        _verify(app, document, post, *context[1:])
        _require_writable(document)
        _verify(app, document, *context, changed=True)
        post = _state(document)
        if not exact_snapshot(_profile(document, extension, WRITE_STAGE), after):
            raise RuntimeError("Diameter precision profile changed while marking the document for saving")
        _require_writable(document)
        _verify(app, document, post, *context[1:])
        result.update(ok=True, changed=True)
    except Exception as error:
        result["error"] = _error(error)
    return result
