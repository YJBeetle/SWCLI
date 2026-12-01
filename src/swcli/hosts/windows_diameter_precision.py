"""Read the native part document Diameter primary precision default."""

from .native_trace import native_call
from .windows import _com_value, _error
from .windows_custom_properties import _state
from .windows_dimension_format import _foreground_snapshot, _identity, _native_windows, _verify
from .windows_document_annotations import _edit_context


PRIMARY_ID = 24
DIAMETER_OPTION = 204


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
