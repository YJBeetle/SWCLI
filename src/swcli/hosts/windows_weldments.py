"""Create a native SOLIDWORKS 2025 SP5 single-member weldment."""

import hashlib
import os
from pathlib import Path

from ..weldment_contract import (
    PATH_LENGTH_MM, PROFILE_CONFIGURATION, PROFILE_FILE, PROFILE_SHA256, WELDMENT_OPERATION,
)
from .native_trace import native_call
from .windows import _com_value as get, _dispatch, _error
from .windows_document_detailing import _native_windows
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _FeatureError, _same, _state

_STANDARD_FEATURES = frozenset({
    "CommentsFolder", "FavoriteFolder", "HistoryFolder", "SelectionSetFolder", "SensorFolder",
    "DocsFolder", "SurfaceBodyFolder", "SolidBodyFolder", "EnvFolder", "InkMarkupFolder",
    "DetailCabinet", "EqnFolder", "MaterialFolder", "RefPlane", "OriginProfileFeature",
    "ConfigTableFolder",
})
_SIMPLE_CUT = 1  # swConnectedSegments_SimpleCut
_PROFILE_SIZE_BYTES = 102516


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _top_features(document):
    feature = get(document, "FirstFeature")
    for _ in range(100):
        if feature is None:
            return
        yield feature, get(feature, "GetTypeName2")
        feature = get(feature, "GetNextFeature")
    raise ValueError("part feature tree exceeds the supported bound")


def _digest(path):
    with path.open("rb") as stream:
        data = stream.read(_PROFILE_SIZE_BYTES + 1)
    _require(len(data) == _PROFILE_SIZE_BYTES, "installed weldment profile size changed")
    return hashlib.sha256(data).hexdigest()


def _verified_profile():
    root = Path(os.environ["ProgramData"]).resolve(strict=True)
    relative = Path("SOLIDWORKS", "SOLIDWORKS 2025", "weldment profiles", "ansi", PROFILE_FILE)
    profile = (root / relative).resolve(strict=True)
    _require(profile == root / relative and profile.is_file(), "installed weldment profile is redirected or missing")
    _require(_digest(profile) == PROFILE_SHA256,
             "installed weldment profile does not match the supported file")
    return profile


def observe_weldment(document, *, update_cut_list=False):
    types = set()
    counts = []
    updated = None
    for feature, kind in _top_features(document):
        types.add(kind)
        if kind != "SolidBodyFolder":
            continue
        if update_cut_list:
            updated = get(get(feature, "GetSpecificFeature2"), "UpdateCutList") is True
        child = get(feature, "GetFirstSubFeature")
        for _ in range(100):
            if child is None:
                break
            if get(child, "GetTypeName2") == "CutListFolder":
                folder = get(child, "GetSpecificFeature2")
                counts.append(get(folder, "GetBodyCount"))
            child = get(child, "GetNextSubFeature")
        else:
            raise ValueError("cut-list folder tree exceeds the supported bound")
    _require({"WeldmentFeature", "WeldMemberFeat"} <= types and get(document, "IsWeldment") is True,
             "expected the native weldment and structural member")
    _require(len(document.GetBodies2(-1, False) or ()) == len(document.GetBodies2(0, False) or ()) == 1,
             "expected exactly one solid and no other bodies")
    _require([count for count in counts if count] == [1], "expected one populated cut-list folder with one body")
    return {"populated_folders": 1, "body_count": 1, "update_returned": updated}


def read_path_segment(sketch):
    segments = get(sketch, "GetSketchSegments") or ()
    _require(len(segments) == 1, "expected one path segment")
    line = _dispatch(segments[0])
    endpoints = []
    for getter in ("GetStartPoint2", "GetEndPoint2"):
        point = get(line, getter)
        endpoints.append([get(point, axis) for axis in ("X", "Y", "Z")])
    _require(endpoints == [[0.0, 0.0, 0.0], [0.0, 0.0, PATH_LENGTH_MM / 1000]],
             "native path endpoints differ")
    return line


def read_member_profile(member):
    profile = _verified_profile()
    definition = get(member, "GetDefinition")
    _require(Path(get(definition, "WeldmentProfilePath")).samefile(profile)
             and get(definition, "ConfigurationName") == PROFILE_CONFIGURATION,
             "native member profile does not match the installed input")
    return {"file": PROFILE_FILE, "configuration": PROFILE_CONFIGURATION, "sha256": PROFILE_SHA256}


class _EmptyPartConflict(_FeatureError):
    def __init__(self, reason, message):
        super().__init__("WeldmentPartConflict", message)
        self.stage = f"preflight-{reason}"


def _require_empty_part(document):
    if get(document, "GetPathName") != "":
        raise _EmptyPartConflict("saved-part", "weldment creation requires an unsaved part")
    count = get(document, "GetConfigurationCount")
    if type(count) is not int or count != 1:
        raise _EmptyPartConflict("configurations", "weldment creation requires exactly one readable configuration")
    if get(document, "IsWeldment") is not False:
        raise _EmptyPartConflict("existing-weldment", "weldment creation requires a part without an existing weldment")
    bodies = document.GetBodies2(-1, False)
    if bodies is not None and (not isinstance(bodies, (list, tuple)) or bodies):
        raise _EmptyPartConflict("bodies", "weldment creation requires a part with no existing bodies")
    has_design_table = get(get(document, "Extension"), "HasDesignTable")
    if type(has_design_table) is not bool:
        raise _EmptyPartConflict("design-table-unavailable", "could not verify the absence of a design table")
    if has_design_table:
        raise _EmptyPartConflict("design-table", "weldment creation requires a part without a design table")
    for feature, kind in _top_features(document):
        if kind not in _STANDARD_FEATURES:
            raise _EmptyPartConflict("feature-tree", f"unsupported top-level feature type {kind!r}")
        if kind == "ConfigTableFolder":
            child = get(feature, "GetFirstSubFeature")
            # The blank GB template includes an internal configuration table node.
            if child is not None and (get(child, "GetTypeName2") != "NativeConfigurationTableFeature"
                                      or get(child, "GetNextSubFeature") is not None
                                      or get(child, "GetFirstSubFeature") is not None):
                raise _EmptyPartConflict("configuration-table-content",
                                         "configuration table folder has unsupported contents")


def _active_configuration(document):
    return get(get(document, "ConfigurationManager"), "ActiveConfiguration")


def observe_weldment_configurations(app, document):
    active = _active_configuration(document)
    children = get(active, "GetChildren") or ()
    _require(get(active, "Type") == 1 and get(active, "IsDerived") is False
             and get(active, "GetParent") is None and len(children) == 1
             and get(document, "GetConfigurationCount") == 2,
             "expected one active native as-machined root and one derived configuration")
    child = _dispatch(children[0])
    _require(get(child, "Type") == 2 and get(child, "IsDerived") is True
             and _same(app, get(child, "GetParent"), active),
             "expected a native as-welded child of the active as-machined configuration")
    return {"as_machined": get(active, "Name"), "as_welded": get(child, "Name")}


def create_weldment_windows_with_handle(*, app, document, expected_update_stamp):
    """Create the calibrated member and retain partial-mutation evidence on failure."""
    receipt = {"ok": False, "action": WELDMENT_OPERATION, "cleanup_errors": [],
               "mutation": dict(attempted=False, creation_returned=False, may_have_changed=False)}
    member = selection = sketches = before = None
    owns_sketch = False
    stage = "preflight"

    def cleanup(name, action):
        try:
            action()
        except Exception as exc:
            receipt["cleanup_errors"].append({"stage": name, "error": str(exc)})

    try:
        if not _native_windows() or get(app, "RevisionNumber") != "33.5.0":
            raise _FeatureError("WeldmentRevisionUnsupported", "native SOLIDWORKS 2025 SP5 required")
        before, edit, foreground = _state(app, document)
        if before["update_stamp"] != expected_update_stamp:
            raise _FeatureError("DocumentUpdateConflict", "part update stamp changed during activation")
        _require(not before["editing"] and _same(app, document, foreground)
                 and not _running_command(app)["ui_active"], "exact idle part must be active")
        _require(get(document, "GetType") == 1, "a part is required")
        if get(document, "IsOpenedReadOnly") is not False or get(document, "IsOpenedViewOnly") is not False:
            raise _FeatureError("DocumentReadOnly", "weldment creation requires a writable part")
        _require_empty_part(document)
        original_configuration = _active_configuration(document)
        original_id = get(original_configuration, "GetID")
        _require(get(original_configuration, "Type") == 0 and type(original_id) is int,
                 "expected the original standard configuration identity")
        selection = get(document, "SelectionManager")
        _require(selection.GetSelectedObjectCount2(-1) == 0, "existing selection is not owned")
        profile = _verified_profile()
        manager = get(document, "FeatureManager")
        sketches = get(document, "SketchManager")
        import pythoncom
        from win32com.client import VARIANT

        ready, ready_edit, ready_foreground = _state(app, document)
        _require(ready == before and _same(app, edit, ready_edit) and _same(app, foreground, ready_foreground)
                 and selection.GetSelectedObjectCount2(-1) == 0, "document changed during preflight")
        stage = "InsertWeldmentFeature"
        receipt["mutation"].update(attempted=True, may_have_changed=True)
        weldment = get(manager, stage)
        _require(weldment is not None and get(weldment, "GetTypeName2") == "WeldmentFeature",
                 "native weldment insertion failed")

        stage = "create-3d-path"
        document.ClearSelection2(True)
        owns_sketch = True
        sketches.Insert3DSketch(True)
        end_z = PATH_LENGTH_MM / 1000
        created = sketches.CreateLine(0.0, 0.0, 0.0, 0.0, 0.0, end_z)
        _require(created is not None, "native path insertion failed")
        active = get(sketches, "ActiveSketch")
        _require(active is not None, "native 3D sketch is not active")
        line = read_path_segment(active)
        sketches.Insert3DSketch(True)
        owns_sketch = False
        _require(get(sketches, "ActiveSketch") is None, "native 3D sketch is still active")
        document.ClearSelection2(True)

        stage = "bind-path"
        group = get(manager, "CreateStructuralMemberGroup")
        select_data = get(selection, "CreateSelectData")
        select_data.Mark = 0
        _require(line.Select4(False, select_data) is True and selection.GetSelectedObjectCount2(-1) == 1
                 and selection.GetSelectedObjectMark(1) == 0, "expected one mark-0 path segment")
        selected = selection.GetSelectedObject6(1, 0)
        _require(selected is not None, "could not read the selected path")
        group.Segments = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [selected])
        _require(get(group, "GetSegmentsCount") == 1, "native group did not retain one path segment")
        groups = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [group])

        stage = "InsertStructuralWeldment5"
        member = native_call("weldment", "IFeatureManager.InsertStructuralWeldment5",
                             lambda: manager.InsertStructuralWeldment5(
                                 str(profile), _SIMPLE_CUT, False, groups, PROFILE_CONFIGURATION))
        receipt["mutation"]["creation_returned"] = member is not None
        _require(member is not None, "native structural member insertion returned no feature")
        name, kind = get(member, "Name"), get(member, "GetTypeName2")
        _require(isinstance(name, str) and name and kind == "WeldMemberFeat", "expected a named structural member")
        receipt["feature"] = {"name": name, "type": kind}

        stage = "verify-member"
        document.ClearSelection2(True)
        receipt["profile"] = read_member_profile(member)
        receipt["path_length_mm"] = PATH_LENGTH_MM
        _require(get(document, "EditRebuild3") is True, "native weldment rebuild failed")
        receipt["cut_list"] = observe_weldment(document, update_cut_list=True)
        receipt["solid_bodies"] = 1
    except Exception as exc:
        receipt["error"] = dict(type=exc.code, message=str(exc)) if isinstance(exc, _FeatureError) else _error(exc)
        receipt["error"]["stage"] = exc.stage if isinstance(exc, _EmptyPartConflict) else stage
    finally:
        if owns_sketch:
            def close_sketch():
                if get(sketches, "ActiveSketch") is not None:
                    sketches.Insert3DSketch(True)
            cleanup("close-owned-3d-sketch", close_sketch)
        if receipt["mutation"]["attempted"]:
            cleanup("clear-owned-selection", lambda: document.ClearSelection2(True))

            def verify_restoration():
                after, after_edit, after_foreground = _state(app, document)
                try:
                    active = _active_configuration(document)
                    _require(get(active, "GetID") == original_id and _same(app, original_configuration, active),
                             "active weldment configuration replaced the original native object")
                    receipt["configurations"] = {
                        "original": before["configuration"], **observe_weldment_configurations(app, document),
                    }
                except Exception as exc:
                    receipt["cleanup_errors"].append({
                        "stage": "verify-active-configuration",
                        "error": f"{before['configuration']!r} -> {after['configuration']!r}: {exc}",
                    })
                if not _same(app, edit, after_edit):
                    receipt["cleanup_errors"].append({
                        "stage": "verify-sketch-edit", "error": "native sketch edit state changed",
                    })
                if not _same(app, foreground, after_foreground):
                    receipt["cleanup_errors"].append({
                        "stage": "verify-foreground", "error": "native foreground identity changed",
                    })
                selected_count = selection.GetSelectedObjectCount2(-1)
                if selected_count != 0:
                    receipt["cleanup_errors"].append({
                        "stage": "verify-selection", "error": f"native selection count is {selected_count!r}",
                    })
            cleanup("verify-restoration", verify_restoration)
    if receipt["cleanup_errors"]:
        receipt.setdefault("error", {"type": "WeldmentCleanupFailed", "message": "native cleanup failed"})
    receipt["ok"] = "error" not in receipt
    return receipt, member
