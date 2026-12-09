"""Edit the verified single-edge box chamfer on the resident COM STA."""

from contextlib import contextmanager
import math
import sys

from .native_trace import native_call
from .windows import _com_value
from .windows_documents import _diagnose_features
from .windows_edge_geometry import observe_edge_geometry
from .windows_edge_observation import observe_part_edges_with_handles
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _FeatureError, _same, _state
from .windows_feature_selections import _null_dispatch
from .windows_fillets import (
    _CHAMFER_EDGE,
    _EDITED_CHAMFER_MM,
    _EQUAL_CHAMFER_MM,
    _chamfer_line,
    _chamfer_settings,
    _supported_chamfer_host,
    _volume,
)
from .windows_sketch_inspection import _feature_id, _list_features


def _require(condition, code, message):
    if not condition:
        raise _FeatureError(code, message)


def _call(method, function):
    return native_call("chamfer-width-edit", method, function)


def _prism_edges(width):
    outline = [(-20, -15), (20, -15), (20, 15 - width), (20 - width, 15), (-20, 15)]
    perimeter = zip(outline, outline[1:] + outline[:1])
    horizontal = {tuple(sorted(((*a, z), (*b, z)))) for a, b in perimeter for z in (0, 10)}
    return horizontal | {((*p, 0), (*p, 10)) for p in outline}


def _geometry(app, document, width):
    observed, _ = observe_part_edges_with_handles(app, document)
    _require(observed["ok"], "ChamferEditGeometryMismatch", "complete edge observation failed")
    lines = [_chamfer_line(row) for row in observed["edges"]]
    expected = _prism_edges(width)
    volume = _volume(document, "chamfer-width-edit")
    _require(len(lines) == len(expected) and set(lines) == expected
             and math.isclose(volume, 12000 - 5 * width**2, rel_tol=0, abs_tol=1e-5),
             "ChamferEditGeometryMismatch", "part differs from the verified chamfered box")
    return volume


def _only_chamfer(app, document, feature):
    matches = [item for item in _list_features(app, document)
               if _com_value(item, "GetTypeName2") == "Chamfer"]
    _require(len(matches) == 1 and _same(app, feature, matches[0]),
             "ChamferEditTargetMismatch", "expected the exact sole native Chamfer in this part")


@contextmanager
def _access(feature, document, evidence, *, commit=False):
    data = _call("GetDefinition", lambda: _com_value(feature, "GetDefinition"))
    _require(data is not None, "ChamferEditDefinitionMismatch", "native chamfer definition is unavailable")
    acquired = False
    try:
        acquired = _call("AccessSelections", lambda: data.AccessSelections(document, _null_dispatch())) is True
        _require(acquired, "ChamferEditSelectionAccessFailed", "could not access chamfer selections")
        yield data
    finally:
        if acquired and not (commit and evidence["mutation"]["committed"]):
            primary = sys.exc_info()[1]
            try:
                _call("ReleaseSelectionAccess", lambda: _com_value(data, "ReleaseSelectionAccess"))
            except Exception as exc:
                evidence.setdefault("cleanup_error", str(exc))
                if primary is None:
                    raise


def _definition(app, extension, data, width, reference=None):
    settings = _chamfer_settings(data, width, _call)
    edges = _com_value(data, "Edges")
    _require(_com_value(data, "EqualDistance") is False and isinstance(edges, (list, tuple)) and len(edges) == 1,
             "ChamferEditDefinitionMismatch", "distance-distance mode or target count differs")
    edge = edges[0]
    _require(_chamfer_line(observe_edge_geometry(edge)) == _CHAMFER_EDGE,
             "ChamferEditTargetMismatch", "rolled-back edge is not the verified straight edge")
    if reference is None:
        reference = capture_verified_reference(app, extension, edge)
    else:
        _require(_same(app, edge, resolve_verified_reference(extension, reference)),
                 "ChamferEditTargetMismatch", "the original native edge identity changed")
    return dict(settings, native_type=2, equal_distance=False, edge_count=1), reference


def edit_chamfer_width(app, document, feature, *, expected_update_stamp, distance_mm, evidence):
    """Resize the fixed 2 mm chamfer to 3 mm, leaving the document unsaved."""
    mutation = evidence["mutation"] = dict(setter_attempted=False, commit_attempted=False, committed=False)
    _require(type(distance_mm) in (int, float) and distance_mm == _EDITED_CHAMFER_MM,
             "UnsupportedChamferEditWidth", "this edit requires a 3 mm target width")
    _require(_supported_chamfer_host(app),
             "UnsupportedChamferEditHost", "width edit requires native Windows SOLIDWORKS 33.5.0")
    before, edit, foreground = _state(app, document)
    _require(before["update_stamp"] == expected_update_stamp, "DocumentUpdateConflict", "stale document stamp")
    _require(_com_value(document, "IsOpenedReadOnly") is False
             and _com_value(document, "IsOpenedViewOnly") is False,
             "DocumentReadOnly", "width edit requires writable part access")
    names = _com_value(document, "GetConfigurationNames")
    _require(_com_value(document, "GetType") == 1 and _com_value(document, "GetConfigurationCount") == 1
             and isinstance(names, (list, tuple)) and list(names) == [before["configuration"]]
             and not before["modified"] and not before["editing"] and _same(app, document, foreground),
             "ChamferEditStateConflict", "width edit requires a clean active single-configuration part")
    selection = _com_value(document, "SelectionManager")
    _require(not _running_command(app)["ui_active"] and selection.GetSelectedObjectCount2(-1) == 0,
             "ChamferEditStateConflict", "width edit requires no active command or selection")
    _only_chamfer(app, document, feature)
    native_id = _feature_id(feature)
    extension = _com_value(document, "Extension")
    volume = _geometry(app, document, _EQUAL_CHAMFER_MM)
    current, current_edit, current_foreground = _state(app, document)
    _require(current == before and _same(app, edit, current_edit)
             and _same(app, foreground, current_foreground),
             "DocumentUpdateConflict", "state changed during width preflight")

    try:
        with _access(feature, document, evidence, commit=True) as data:
            original, reference = _definition(app, extension, data, _EQUAL_CHAMFER_MM)
            evidence["before"] = dict(definition=original, volume_mm3=volume)
            for side in (0, 1):
                mutation["setter_attempted"] = True
                returned = _call("SetEdgeChamferDistance",
                                 lambda: data.SetEdgeChamferDistance(side, distance_mm / 1000))
                _require(returned is None or returned is True, "ChamferEditSetterFailed",
                         "native distance setter refused")
            _definition(app, extension, data, distance_mm, reference)
            mutation["commit_attempted"] = True
            mutation["committed"] = _call(
                "ModifyDefinition", lambda: feature.ModifyDefinition(data, document, _null_dispatch())
            ) is True
            _require(mutation["committed"], "ChamferEditCommitFailed",
                     "native definition commit did not return true")
        _require(_call("EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True,
                 "ModelInvalid", "edited chamfer did not rebuild")
        diagnostics = _diagnose_features(document, 200)
        _require(diagnostics["healthy"] is True and diagnostics["truncated"] is False,
                 "ModelInvalid", "edited chamfer diagnostics are incomplete or unhealthy")
        _only_chamfer(app, document, feature)
        _require(_feature_id(feature) == native_id, "ChamferEditTargetMismatch", "feature identity changed")
        volume = _geometry(app, document, distance_mm)
        with _access(feature, document, evidence) as data:
            definition, _ = _definition(app, extension, data, distance_mm, reference)
        evidence["after"] = dict(definition=definition, volume_mm3=volume)
    finally:
        primary = sys.exc_info()[1]
        try:
            state, current_edit, current_foreground = _state(app, document)
            _require(state["configuration"] == before["configuration"] and _same(app, edit, current_edit)
                     and _same(app, foreground, current_foreground) and selection.GetSelectedObjectCount2(-1) == 0
                     and (primary is not None or state["modified"] is True),
                     "ChamferEditRestorationFailed", "width edit left an unexpected document state")
        except Exception as exc:
            evidence.setdefault("cleanup_error", str(exc))
            if primary is None:
                raise
