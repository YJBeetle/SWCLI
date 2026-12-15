"""S14 native candidate, deliberately gated pending installation calibration.

No request option, environment variable or external JSON unlocks this writer.
The private transaction is executable under mock COM tests, but production must
first gain a reviewed, installation-bound contract in require_native_contract.
Do not reuse the swept-boss Direction sentinel or Merge property here.
"""
from __future__ import annotations

from .native_trace import native_call
from .windows import _com_value, _dispatch
from .windows_documents import _diagnose_features
from .windows_entity_geometry import _numbers, observe_surface_geometry
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _same, _state
from .windows_feature_selections import _null_dispatch
from .windows_sketch_inspection import inspect_sketch_windows, _list_features, _feature_id
from .windows_sketches import _unabsorbed_profile
from ..sweep_cut import (
    OPERATION, FIXTURE, BASE_VOLUME, MINIMUM, MAXIMUM, SweepCutRejected,
    failure, require, near, verify_sources, verify_volume, verify_volumes,
)

ROLES = {"profile": 1, "path": 4}
PENDING_CONTRACT = (
    "S14 has no reviewed installation-bound native contract: swFmSweepCut and "
    "swProfileSweep owner/member values; Direction/TwistControlType/PathAlignmentType; "
    "FeatureScope/AutoSelect and target binding; selection-access restoration; "
    "independent saved-part readback. Refused before native selection or creation."
)


def require_native_contract(app):
    """Fail closed until Codex supplies independently reviewed native originals.

    Returning a dictionary from a user file is NOT a calibration mechanism.
    A future implementation must bind revision, installed TLB fingerprints and
    exact owner/member signatures, and contain frozen setters and readbacks.
    This branch intentionally supplies no guessed values and no production allowlist.
    """
    raise SweepCutRejected("SweepCutNativeContractUnverified", PENDING_CONTRACT)


def _inventory(document):
    all_bodies = document.GetBodies2(-1, False)
    solids = document.GetBodies2(0, False)
    require(isinstance(all_bodies, (list, tuple)) and len(all_bodies) == 1 and
            isinstance(solids, (list, tuple)) and len(solids) == 1,
            "SweepCutBodyConflict", "exactly one solid including hidden bodies and no other bodies required")
    return _dispatch(all_bodies[0]), _dispatch(solids[0])


def _body_volume(body):
    values = native_call("sweep-cut", "GetMassProperties", lambda: body.GetMassProperties(1.0))
    # The 12-element solid-body array's fourth value is m^3, not mass or area.
    raw = _numbers(values, 12, "GetMassProperties")
    return raw[3] * 1e9


def verify_box(app, document):
    """Exact plane/linear-edge/corner census, not a bounding-box approximation."""
    body, solid = _inventory(document)
    require(_same(app, body, solid), "SweepCutBodyConflict", "solid and all-body inventories disagree")
    faces = tuple(_com_value(body, "GetFaces") or ())
    edges = tuple(_com_value(body, "GetEdges") or ())
    require(len(faces) == 6 and len(edges) == 12,
            "SweepCutBodyConflict", "base must have six planar faces and twelve linear edges")
    planes = set()
    for face in faces:
        surface = _com_value(face, "GetSurface")
        require(_com_value(surface, "IsPlane") is True,
                "SweepCutBodyConflict", "nonplanar base face")
        plane = observe_surface_geometry(face, surface, "plane")["plane"]
        matches = []
        for axis in range(3):
            for side, bound in enumerate((MINIMUM[axis], MAXIMUM[axis])):
                expected = [0, 0, 0]
                expected[axis] = -1 if side == 0 else 1
                if (all(near(a, b, 1e-9) for a, b in zip(plane["outward_normal"], expected)) and
                        near(plane["point_mm"][axis], bound)):
                    matches.append((axis, side))
        require(len(matches) == 1 and matches[0] not in planes,
                "SweepCutBodyConflict", "base plane bounds/normals are not the exact box")
        planes.add(matches[0])
    corners = set()
    edge_pairs = set()
    for edge in edges:
        require(_com_value(_com_value(edge, "GetCurve"), "IsLine") is True,
                "SweepCutBodyConflict", "base edge is not a line")
        pair = []
        for member in ("GetStartVertex", "GetEndVertex"):
            vertex = _com_value(edge, member)
            require(vertex is not None, "SweepCutBodyConflict", "base edge has no exact endpoints")
            xyz = [v * 1000 for v in _numbers(_com_value(vertex, "GetPoint"), 3, "vertex.GetPoint")]
            bits = []
            for axis, value in enumerate(xyz):
                matches = [side for side, bound in enumerate((MINIMUM[axis], MAXIMUM[axis])) if near(value, bound)]
                require(len(matches) == 1, "SweepCutBodyConflict", "vertex outside fixed box corners")
                bits.append(matches[0])
            pair.append(tuple(bits))
            corners.add(tuple(bits))
        key = tuple(sorted(pair))
        require(sum(a != b for a, b in zip(*pair)) == 1 and key not in edge_pairs,
                "SweepCutBodyConflict", "duplicate/diagonal/degenerate box edge")
        edge_pairs.add(key)
    require(len(corners) == 8, "SweepCutBodyConflict", "box corner census is incomplete")
    volume = verify_volume(_body_volume(body), BASE_VOLUME)
    return body, volume


def source_geometry(app, document, profile, path):
    observations = [inspect_sketch_windows(app=app, document=document, sketch_feature=source, max_segments=count)
                    for source, count in ((profile, 1), (path, 2))]
    sketch = _com_value(path, "GetSpecificFeature2")
    native_segments = tuple(_com_value(sketch, "GetSketchSegments") or ())
    require(len(native_segments) == 2, "SweepCutGeometryConflict", "native path census changed")
    # Reobserve each native segment in the same census used for GetLength, avoiding
    # an assumption that separate COM enumerations have a stable ordering.
    from .windows_sketch_inspection import _segment
    observations[1] = dict(observations[1], segments=[_segment(_dispatch(s), i) for i, s in enumerate(native_segments)])
    lengths = []
    for segment in native_segments:
        raw = _com_value(_dispatch(segment), "GetLength")
        from ..sweep_cut import number
        lengths.append(number(raw) * 1000)
    return verify_sources(*observations, lengths)


def _exact_source(app, value, source):
    if isinstance(value, (list, tuple)):
        if len(value) != 1:
            return False
        value = value[0]
    if value is None:
        return False
    value = _dispatch(value)
    # Multi-segment paths require the whole exact sketch, not a coincident segment.
    return _same(app, value, source) or _same(app, value, _com_value(source, "GetSpecificFeature2"))


def observe_definition(app, document, feature, sources, contract, cleanup, body):
    require(_com_value(feature, "GetTypeName2") == "SweepCut",
            "SweepCutDefinitionMismatch", "native type must be SweepCut, not Sweep/Cut/ICE")
    data = _com_value(feature, "GetDefinition")
    require(data is not None, "SweepCutDefinitionUnavailable", "cut definition missing")
    evidence = {}
    try:
        require(data.AccessSelections(document, _null_dispatch()) is True,
                "SweepCutSelectionAccessFailed", "cut definition denied selection access")
        for role, source in sources.items():
            same = _exact_source(app, _com_value(data, role.title()), source)
            require(same, "SweepCutDefinitionMismatch", "definition source identity differs: " + role)
            evidence[role + "_matches"] = same
        expected = {"IsBossFeature": False, "CircularProfile": False, "ThinFeature": False,
                    "GetCutSweepOption": contract["profile_option"], **contract["readback"]}
        for member, want in expected.items():
            value = _com_value(data, member)
            require(type(value) is type(want) and value == want,
                    "SweepCutDefinitionMismatch", "unverified definition value: " + member)
            evidence[member] = value
        count = _com_value(data, "GetGuideCurvesCount")
        require(type(count) is int and count == 0, "SweepCutDefinitionMismatch", "guides not supported")
        evidence["guide_count"] = count
        # Only selection access exposes the actual scope of the created cut.
        require(evidence.get("FeatureScope") is True and evidence.get("AutoSelect") is False,
                "SweepCutBodyConflict", "explicit single-body scope required")
        scope_count = _com_value(data, "GetFeatureScopeBodiesCount")
        require(type(scope_count) is int and scope_count == 1,
                "SweepCutBodyConflict", "expected exactly one scope body")
        scoped = _com_value(data, "FeatureScopeBodies")
        require(isinstance(scoped, (tuple, list)) and len(scoped) == 1 and scoped[0] is not None,
                "SweepCutBodyConflict", "scope array must identify exactly one body")
        target = _dispatch(scoped[0])
        current, solid = _inventory(document)
        for other in (body, current, solid):
            require(target is not None and _same(app, target, other) and _same(app, other, target),
                    "SweepCutBodyConflict", "scope does not match the original and current solid")
    finally:
        cleanup("ReleaseSelectionAccess", lambda: _com_value(data, "ReleaseSelectionAccess"))
    return evidence


def _healthy(document):
    diagnostics = _diagnose_features(document, 500)
    require(diagnostics["healthy"] is True and diagnostics["truncated"] is False and
            diagnostics["issue_count"] == 0 and diagnostics["issues"] == [],
            "ModelInvalid", "complete healthy native diagnostics required")


def create_sweep_cut_windows_with_handle(*, app, document, profile, path, expected_update_stamp, recheck_context):
    """One possible native attempt; preserve first error, partial handle and cleanup.

    The native contract gate precedes every document read/write. The operation does
    not activate a document: callers must make the exact part active explicitly.
    """
    result = dict(ok=False, action=OPERATION, fixture=FIXTURE, cleanup_errors=[],
                  mutation=dict(attempted=False, creation_returned=False, may_have_changed=False))
    feature = before = None
    owns_selection = False
    stage = "native-contract"

    def call(name, function):
        return native_call("sweep-cut", name, function)

    def cleanup(name, function):
        try:
            call(name, function)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=name, error=str(exc)))

    try:
        contract = require_native_contract(app)
        stage = "preflight"
        require(callable(recheck_context), "SweepCutContextUnavailable", "lease/CAS recheck is required")
        recheck_context()
        require(_com_value(document, "GetType") == 1, "UnsupportedDocumentType", "cut requires a part")
        before, edit, foreground = _state(app, document)
        require(before["update_stamp"] == expected_update_stamp,
                "DocumentUpdateConflict", "part update stamp changed")
        require(not before["editing"] and _same(app, document, foreground),
                "DocumentNotActive", "exact part must already be active outside sketch edit")
        require(_com_value(document, "IsOpenedReadOnly") is False and _com_value(document, "IsOpenedViewOnly") is False,
                "DocumentReadOnly", "cut requires a writable resolved part")
        require(_com_value(document, "GetConfigurationCount") == 1,
                "SweepCutConfigurationConflict", "exactly one configuration required")
        require(not _running_command(app)["ui_active"], "NativeCommandInProgress", "native command active")
        selection = _com_value(document, "SelectionManager")
        require(selection.GetSelectedObjectCount2(-1) == 0, "SelectionNotEmpty", "existing selection is not owned")
        require(not _same(app, profile, path), "SweepCutSourceConflict", "distinct source sketches required")
        sources = {"profile": profile, "path": path}
        for source in sources.values():
            require(_unabsorbed_profile(app, document, source) is not None,
                    "SweepCutSourceUnavailable", "exact unabsorbed 2D sketches required; repeated cut refused")
        result.update(source_geometry(app, document, profile, path))
        body, result["before_volume_mm3"] = verify_box(app, document)
        _healthy(document)
        original_features = {_feature_id(f): f for f in _list_features(app, document)}

        def unchanged():
            recheck_context()
            ready, ready_edit, ready_foreground = _state(app, document)
            require(ready == before and _same(app, edit, ready_edit) and _same(app, foreground, ready_foreground),
                    "DocumentUpdateConflict", "state changed during cut preflight")
            current, solid = _inventory(document)
            require(_same(app, current, body) and _same(app, solid, body),
                    "SweepCutBodyConflict", "target identity changed before creation")

        unchanged()
        stage = "select-sources"
        owns_selection = True  # Own even a partly failed first selection; never clear a pre-existing selection.
        for role, mark in ROLES.items():
            require(call(role + ".Select2", lambda: sources[role].Select2(role == "path", mark)) is True,
                    "SweepCutSelectionFailed", "exact source selection failed")
        require(selection.GetSelectedObjectCount2(-1) == 2 and all(
            selection.GetSelectedObjectCount2(mark) == 1 and
            _exact_source(app, selection.GetSelectedObject6(1, mark), sources[role])
            for role, mark in ROLES.items()), "SweepCutSelectionMismatch", "marked source roles differ")
        stage = "create-definition"
        manager = _com_value(document, "FeatureManager")
        data = call("CreateDefinition", lambda: manager.CreateDefinition(contract["sweep_cut_id"]))
        require(data is not None, "SweepCutDefinitionUnavailable", "CreateDefinition(swFmSweepCut) returned null")
        for member, value in contract["setters"].items():
            call("definition." + member, lambda: setattr(data, member, value))
        # No native write has occurred yet. Expired lease/changed target must still refuse.
        unchanged()
        stage = "create-feature"
        result["mutation"].update(attempted=True, may_have_changed=True)
        feature = call("CreateFeature", lambda: manager.CreateFeature(data))
        result["mutation"]["creation_returned"] = feature is not None
        require(feature is not None, "SweepCutCreationFailed", "CreateFeature returned null; outcome may have changed")
        stage = "read-definition"
        kind, name = _com_value(feature, "GetTypeName2"), _com_value(feature, "Name")
        if isinstance(kind, str) and isinstance(name, str):
            result["feature"] = dict(type=kind, name=name)
        require(kind == "SweepCut" and isinstance(name, str) and bool(name.strip()),
                "SweepCutDefinitionMismatch", "creation did not return a named SweepCut")
        call("ClearSelection2", lambda: document.ClearSelection2(True))
        result["definition"] = observe_definition(app, document, feature, sources, contract, cleanup, body)
        require(not result["cleanup_errors"], "SweepCutRestorationFailed", "selection access release failed")
        stage = "verify-geometry"
        require(call("EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True,
                "ModelInvalid", "cut rebuild failed")
        result["rebuilt"] = True
        _healthy(document)
        after_body, after_solid = _inventory(document)
        require(_same(app, after_body, after_solid), "SweepCutBodyConflict", "after-body inventory differs")
        result["solid_body_count"] = 1
        result["after_volume_mm3"] = _body_volume(after_body)
        result["removed_volume_mm3"] = verify_volumes(result["before_volume_mm3"], result["after_volume_mm3"])
        final_features = {_feature_id(f): f for f in _list_features(app, document)}
        require(set(final_features) - set(original_features) == {_feature_id(feature)} and
                set(original_features) <= set(final_features) and all(
                    _same(app, f, final_features[k]) for k, f in original_features.items()),
                "SweepCutUnexpectedMutation", "unrelated features changed or extra features were created")
    except Exception as exc:
        result["error"] = failure(exc, stage)
    finally:
        if owns_selection:
            cleanup("ClearSelection2", lambda: document.ClearSelection2(True))
        if before is not None:
            def restored():
                after, after_edit, after_foreground = _state(app, document)
                if after["update_stamp"] != before["update_stamp"] or after["modified"] != before["modified"]:
                    result["mutation"]["may_have_changed"] = True
                require(after["configuration"] == before["configuration"] and
                        _same(app, edit, after_edit) and _same(app, foreground, after_foreground),
                        "SweepCutRestorationFailed", "native configuration/edit/foreground changed")
                if owns_selection:
                    require(selection.GetSelectedObjectCount2(-1) == 0,
                            "SweepCutRestorationFailed", "owned selections remain")
            cleanup("verify-restoration", restored)
        if result["cleanup_errors"]:
            result.setdefault("error", dict(type="SweepCutRestorationFailed", message="native cleanup failed"))
    result["ok"] = "error" not in result
    return result, feature
