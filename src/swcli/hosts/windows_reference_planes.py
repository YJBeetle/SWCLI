"""P7 native candidate. One bounded attempt; unknown interfaces/values fail closed.

No CAD startup, document activation, implicit save, fallback selection or retry.
All COM work runs on the existing worker STA. Native acceptance is still pending.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from .. import reference_planes as contract
from ..topology_references import _b64, _unb64, document_path
from .native_trace import native_call
from .windows import _com_value
from .windows_document_detailing import _native_windows
from .windows_documents import _diagnose_features
from .windows_entity_references import _reference_bytes, resolve_verified_reference
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _same, _state
from .windows_feature_selections import _null_dispatch
from .windows_owned_selection import OwnedSelection
from .windows_revolves import _REF_PLANE_IID, _sketch_has_plane
from .windows_sketches import _features, _sketch_feature, _circle_verification, _create_circle_without_inference

require = contract.require


def same(app, first, second):
    return first is not None and second is not None and _same(app, first, second) and _same(app, second, first)


def as_plane(entity):
    import pythoncom
    from pywintypes import IID
    from win32com.client.dynamic import DumbDispatch

    require(entity is not None, "absent plane interface")
    return DumbDispatch(DumbDispatch(entity)._oleobj_.QueryInterface(IID(_REF_PLANE_IID), pythoncom.IID_IDispatch))


def frame(feature):
    specific = _com_value(feature, "GetSpecificFeature2")
    return list(_com_value(_com_value(specific, "Transform"), "ArrayData"))


def inventory(document):
    return [f for f in _features(document) if _com_value(f, "GetTypeName2") == "RefPlane"]


def member(app, document, feature):
    require(feature is not None and _com_value(feature, "GetTypeName2") == "RefPlane",
            "persistent plane must resolve to an IFeature of type RefPlane")
    matches = [f for f in inventory(document) if same(app, f, feature)]
    require(len(matches) == 1, "plane is not a unique exact member of this document")
    return matches[0]


def base_plane(document):
    expected = contract.PLANE_FRAME.copy()
    expected[10] = 0
    primary, found_origin = [], False
    for feature in _features(document):
        kind = _com_value(feature, "GetTypeName2")
        if kind == "OriginProfileFeature":
            found_origin = True
            break
        if kind == "RefPlane":
            primary.append(feature)
    require(found_origin and len(primary) == 3, "unverified standard-plane prelude")
    matches = []
    for feature in primary:
        values = frame(feature)
        # Geometry only discovers the standard prelude; all later reuse is exact identity.
        try:
            contract.near(values, expected)
        except ValueError:
            continue
        matches.append(feature)
    require(len(matches) == 1, "unique positive-Y standard Top frame unavailable")
    return matches[0]


def definition(app, document, feature, base, cleanup, *, postwrite=False):
    data = _com_value(feature, "GetDefinition")
    require(data is not None, "plane definition unavailable")
    accessed = False
    try:
        # Selection rollback advanced the stamp during native read-only inspection.
        # Do not fall back to rollback if a passive reference is unavailable.
        if postwrite:
            accessed = data.AccessSelections(document, _null_dispatch()) is True
            require(accessed, "plane definition refused selection access")
        constraints = [data.Constraint(index) for index in range(3)]
        require(all(type(value) is int for value in constraints) and constraints == [8, 0, 0],
                "only the single distance constraint mask 8 is supported")
        distance = data.AngleOrDistance(0)
        contract.near([distance], [0.03], 1e-12)
        reverse = data.ReversedReferenceDirection(0)
        require(reverse is False, "reversed or unreadable plane reference direction is unsupported")
        actual = data.Reference(0)
        require(actual is not None, "plane definition lacks a base reference")
        # Compare feature identities before requesting a specific plane interface.
        forward = _same(app, actual, base)
        reverse_match = _same(app, base, actual)
        require(forward == reverse_match, "asymmetric base feature identity")
        if not forward:
            require(same(app, as_plane(actual), as_plane(_com_value(base, "GetSpecificFeature2"))),
                    "plane definition refers to a different base")
        require(data.Reference(1) is None and data.Reference(2) is None,
                "additional native plane references are unsupported")
        return dict(constraints=constraints, angle_or_distance_m=distance,
                    reversed_reference_direction=reverse)
    finally:
        if accessed:
            cleanup("ReleaseSelectionAccess", lambda: _com_value(data, "ReleaseSelectionAccess"))


def observe_plane(app, document, feature, cleanup, *, postwrite=False):
    feature = member(app, document, feature)
    base = base_plane(document)
    require(not same(app, feature, base) and len(inventory(document)) == 4,
            "P7 requires exactly the three standard planes and one offset plane")
    values = frame(feature)
    contract.near(values, contract.PLANE_FRAME)
    data = definition(app, document, feature, base, cleanup, postwrite=postwrite)
    name = _com_value(feature, "Name")
    require(type(name) is str and name.strip(), "unreadable plane display name")
    return dict(type="RefPlane", name=name, plane_to_model=values, definition=data,
                base_identity_verified=True, document_membership_verified=True,
                signed_offset_mm=30, normal=[0, 1, 0]), base


def guard(app, document, expected_stamp, *, writing=False, empty=False, selection_count=0):
    require(_native_windows() and _com_value(app, "RevisionNumber") == "33.5.0",
            "P7 requires native Windows SOLIDWORKS 2025 SP5 (33.5.0)")
    state, edit, foreground = _state(app, document)
    require(state["update_stamp"] == expected_stamp, "DocumentUpdateConflict")
    require(not state["editing"] and same(app, document, foreground), "exact idle active part required")
    require(type(_com_value(document, "GetType")) is int and _com_value(document, "GetType") == 1
            and type(_com_value(document, "GetConfigurationCount")) is int
            and _com_value(document, "GetConfigurationCount") == 1,
            "P7 requires a single-configuration part")
    ro = _com_value(document, "IsOpenedReadOnly")
    require(type(ro) is bool and (not writing or ro is False)
            and _com_value(document, "IsOpenedViewOnly") is False, "read-only/view-only write refused")
    require(_running_command(app)["ui_active"] is False, "active native command refused")
    selection = _com_value(document, "SelectionManager")
    count = selection.GetSelectedObjectCount2(-1)
    require(type(count) is int and count == selection_count, "unowned native selection refused")
    if empty:
        bodies = document.GetBodies2(-1, False)
        require(bodies is None or isinstance(bodies, (list, tuple)) and not bodies,
                "plane/sketch creation requires an empty part")
    return state, ro


def saved_scope(document, configuration):
    require(_com_value(document, "GetSaveFlag") is False, "save the part before capturing/resolving a reference")
    native_path = _com_value(document, "GetPathName")
    normalized = document_path(native_path)
    path = Path(native_path)
    require(path.is_file() and not path.is_symlink(), "saved part is not a regular file")
    digest = hashlib.sha256()
    before = path.stat()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    after = path.stat()
    require((before.st_size, before.st_mtime_ns, before.st_ino) ==
            (after.st_size, after.st_mtime_ns, after.st_ino), "saved part changed during fingerprinting")
    return dict(document_path=normalized, file_sha256=digest.hexdigest(), configuration=configuration)


def capture(app, document, feature):
    feature = member(app, document, feature)
    extension = _com_value(document, "Extension")
    raw = _reference_bytes(native_call("plane-reference", "GetPersistReference3(IFeature)",
                                      lambda: extension.GetPersistReference3(feature)))
    resolved = member(app, document, resolve_verified_reference(extension, raw))
    require(same(app, feature, resolved), "plane reference failed bidirectional IFeature roundtrip")
    return _b64(raw)


def support(app, document, sketch_feature, plane):
    # Discover the exact feature again, never a same-name sketch or a matching frame.
    matches = [f for f in _features(document) if
               _com_value(f, "GetTypeName2") == "ProfileFeature" and same(app, f, sketch_feature)]
    require(len(matches) == 1, "sketch is not an exact top-level member; absorbed sketches are outside P7")
    sketch = _com_value(matches[0], "GetSpecificFeature2")
    require(_com_value(matches[0], "GetOwnerFeature") is None, "absorbed sketch reuse/inspection is outside P7")
    require(_sketch_has_plane(app, sketch, plane, trace_scope="p7-plane"), "sketch support identity mismatch")
    values = list(_com_value(_com_value(sketch, "ModelToSketchTransform"), "ArrayData"))
    contract.near(values, contract.SKETCH_FRAME)
    geometry = _circle_verification(sketch, 5, 0, 0)
    require(geometry["passed"] is True and geometry["segment_count"] == 1,
            "only one nonconstruction origin-centered radius 5 mm circle is supported")
    return dict(support_verified=True, model_to_sketch=values, radius_mm=5)


def run(*, app, document, operation, values, expected_stamp, check_live,
        plane=None, sketch_feature=None):
    receipt = dict(ok=False, action=operation, scope=contract.SCOPE, cleanup_errors=[],
                   mutation=dict(attempted=False, creation_returned=False, may_have_changed=False))
    new_plane = new_sketch = None
    before = None
    owned = None
    entered_sketch = None
    stage = "preflight"

    def cleanup(label, call):
        try:
            call()
        except Exception as exc:
            receipt["cleanup_errors"].append(dict(stage=label, error=str(exc)))

    try:
        require(operation in contract.OPERATIONS, "unknown plane operation")
        if operation == contract.CIRCLE:
            require(values["radius_mm"] == 5 and type(values["radius_mm"]) in (int, float),
                    "unsupported circle radius")
        writing = operation in contract.WRITES
        before, ro = guard(app, document, expected_stamp, writing=writing, empty=writing)
        check_live()
        selection = _com_value(document, "SelectionManager")
        if operation == contract.OFFSET:
            require(values == {"base_plane": "top", "distance_mm": 30}, "unsupported offset parameters")
            require(len(inventory(document)) == 3, "an existing nonstandard plane prevents another offset")
            base = base_plane(document)
            original = inventory(document)
            selected = base
        elif operation == contract.RESOLVE:
            require(ro, "P7 saved reference resolve requires a read-only resolved part")
            payload = contract.decode_reference(values["reference"])
            scope = saved_scope(document, before["configuration"])
            require(all(payload[key] == value for key, value in scope.items()), "saved plane scope/file mismatch")
            extension = _com_value(document, "Extension")
            base = member(app, document, resolve_verified_reference(extension, _unb64(payload["base"])))
            require(same(app, base, base_plane(document)), "old base token resolved to another plane")
            plane = member(app, document, resolve_verified_reference(extension, _unb64(payload["plane"])))
            new_plane = plane
        if operation != contract.OFFSET:
            observation, base = observe_plane(app, document, plane, cleanup)
            require(not receipt["cleanup_errors"], "plane definition cleanup failed")
            receipt["plane"] = observation
            selected = plane
        if operation == contract.CAPTURE:
            scope = saved_scope(document, before["configuration"])
            payload = dict(version=1, scope=contract.SCOPE, **scope,
                           base=capture(app, document, base), plane=capture(app, document, plane))
            receipt["reference"] = contract.encode_reference(payload)
        if operation in (contract.CAPTURE, contract.RESOLVE):
            require(saved_scope(document, before["configuration"]) == scope, "saved part changed during reference access")
            receipt.update(reference=receipt.get("reference", values.get("reference")),
                           file_sha256=scope["file_sha256"], native_status=0,
                           identity_policy="saved-file-feature-roundtrip-bidirectional")
        if operation == contract.SUPPORT:
            receipt.update(support(app, document, sketch_feature, plane))
        if writing:
            ready, _ = guard(app, document, expected_stamp, writing=True, empty=True)
            require(ready == before, "document changed during preflight")
            check_live()
            stage = "select-plane"
            owned = OwnedSelection(app, document, selection)
            require(owned.append(0, selected, lambda: selected.Select2(True, 0)), "exact plane selection failed")
            stage = "verify-plane-selection"
            require(selection.GetSelectedObjectCount2(-1) == 1 and selection.GetSelectedObjectCount2(0) == 1,
                    "expected exactly one unmarked selection")
            kind = selection.GetSelectedObjectType3(1, -1)
            mark = selection.GetSelectedObjectMark(1)
            require(type(kind) is int and kind == 4 and type(mark) is int and mark == 0,
                    "selected plane type or mark differs")
            # The selection manager returns the feature, not its IRefPlane interface.
            stage = "verify-plane-feature"
            require(same(app, selected, selection.GetSelectedObject6(1, -1)),
                    "selected feature does not match the exact plane")
            ready, _ = guard(app, document, expected_stamp, writing=True, empty=True, selection_count=1)
            require(ready == before, "document changed while selecting plane")
            check_live()
            if operation == contract.OFFSET:
                stage = "InsertRefPlane"
                receipt["mutation"].update(attempted=True, may_have_changed=True)
                raw = native_call("p7-plane", "InsertRefPlane(8,0.03,0,0,0,0)", lambda:
                    _com_value(document, "FeatureManager").InsertRefPlane(8, 0.03, 0, 0.0, 0, 0.0))
                receipt["mutation"]["creation_returned"] = raw is not None
                require(raw is not None, "native plane creation returned NULL")
                matches = [f for f in inventory(document) if same(app, as_plane(raw),
                           as_plane(_com_value(f, "GetSpecificFeature2")))]
                require(len(matches) == 1 and not any(same(app, matches[0], old) for old in original),
                        "InsertRefPlane did not return exactly one new document plane")
                plane = new_plane = matches[0]
            else:
                require(values["radius_mm"] == 5 and type(values["radius_mm"]) in (int, float),
                        "unsupported circle radius")
                stage = "InsertSketch"
                manager = _com_value(document, "SketchManager")
                receipt["mutation"].update(attempted=True, may_have_changed=True)
                native_call("p7-plane", "InsertSketch.enter", lambda: manager.InsertSketch(True))
                entered_sketch = _com_value(manager, "ActiveSketch")
                require(entered_sketch is not None, "new sketch was not entered")
                new_sketch = _sketch_feature(app, document, entered_sketch)
                require(new_sketch is not None, "new sketch exact feature unavailable")
                receipt["mutation"]["creation_returned"] = True
                require(_sketch_has_plane(app, entered_sketch, plane, trace_scope="p7-plane"),
                        "new sketch has the wrong support; circle not attempted")
                contract.near(list(_com_value(_com_value(entered_sketch, "ModelToSketchTransform"), "ArrayData")),
                              contract.SKETCH_FRAME)
                stage = "CreateCircleByRadius"
                warnings = []
                try:
                    segment = native_call("p7-plane", "CreateCircleByRadius", lambda:
                                          _create_circle_without_inference(manager, 0, 0, 0.005, warnings))
                    require(segment is not None, "circle creation returned NULL")
                finally:
                    for warning in warnings:
                        receipt["cleanup_errors"].append(dict(stage="restore-AddToDB", error=warning["message"]))
                stage = "close-sketch"
                require(same(app, entered_sketch, _com_value(manager, "ActiveSketch")), "active sketch changed")
                native_call("p7-plane", "InsertSketch.exit", lambda: manager.InsertSketch(True))
                require(_com_value(manager, "ActiveSketch") is None, "sketch did not exit")
                entered_sketch = None
            stage = "postwrite-verification"
            cleanup("ClearSelection2", lambda: owned.clear(new_plane if new_plane is not None else new_sketch))
            require(not receipt["cleanup_errors"], "native cleanup failed")
            stage = "postwrite-rebuild"
            require(_com_value(document, "EditRebuild3") is True, "native rebuild failed")
            stage = "postwrite-diagnostics"
            diagnostics = _diagnose_features(document, 500)
            require(diagnostics["healthy"] is True and diagnostics["truncated"] is False,
                    "native diagnostics unhealthy or truncated")
            stage = "postwrite-observe-plane"
            receipt["plane"], _ = observe_plane(app, document, plane, cleanup, postwrite=True)
            if operation == contract.CIRCLE:
                receipt.update(support(app, document, new_sketch, plane))
        require(not receipt["cleanup_errors"], "native cleanup failed")
        after, _ = _state(app, document)[:2]
        receipt.update(configuration=after["configuration"], update_stamp=after["update_stamp"], read_only=ro)
    except Exception as exc:
        receipt["error"] = dict(type=getattr(exc, "code", type(exc).__name__), message=str(exc), stage=stage)
    finally:
        if entered_sketch is not None:
            def close_owned():
                require(same(app, entered_sketch, _com_value(manager, "ActiveSketch")),
                        "refusing to close an unowned sketch")
                manager.InsertSketch(True)
                require(_com_value(manager, "ActiveSketch") is None, "owned sketch remains active")
            cleanup("close-owned-sketch", close_owned)
        if owned is not None and not owned.finished:
            cleanup("ClearSelection2", owned.clear)
        if before is not None:
            def restore_check():
                after, _ = guard(app, document, _com_value(document, "GetUpdateStamp"))
                if after["update_stamp"] != before["update_stamp"] or after["modified"] != before["modified"]:
                    receipt["mutation"]["may_have_changed"] = True
                require(after["configuration"] == before["configuration"], "configuration changed")
                if not receipt["mutation"]["attempted"]:
                    require(after == before, "read/preflight changed document state")
            cleanup("verify-state", restore_check)
    if receipt["cleanup_errors"]:
        receipt.setdefault("error", dict(type="PlaneCleanupFailed", message="native cleanup failed", stage=stage))
    receipt["ok"] = "error" not in receipt
    return receipt, new_plane, new_sketch
