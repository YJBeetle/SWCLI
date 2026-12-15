"""Bounded single-body swept cut for the tested SOLIDWORKS installation."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from .windows_perpendicular_lines import _native_amd64
from .windows_sweep_engineering import before_mass, verify_after
from .native_trace import native_call
from .windows import _com_value, _dispatch
from .windows_documents import _diagnose_features
from .windows_entity_geometry import _numbers, observe_surface_geometry
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _same, _state
from .windows_feature_selections import _null_dispatch
from .windows_sketch_inspection import inspect_sketch_windows, _list_features, _feature_id
from .windows_sketches import _unabsorbed_profile
from ..sweep_cut import (
    OPERATION, FIXTURE, BASE_VOLUME, MINIMUM, MAXIMUM, SweepCutRejected,
    failure, require, near, verify_sources, verify_volume, verify_engineering,
)

ROLES = {"profile": 1, "path": 4}
PINS = {
    "sldworks.tlb": "585e008c1322754e313dfb23d34b681b40fe4664a9c32d2c00f6250cb8741159",
    "swconst.tlb": "95e36f79890b9dcfb6048218af1f46e2244df60e689a7fba62091e37d47005d6",
}
# ISweepFeatureData dispatch ID, invocation kind and return type.
READS = {
    "Direction": (46, 2, 3), "TwistControlType": (6, 2, 2),
    "PathAlignmentType": (37, 2, 3), "FeatureScope": (28, 2, 11),
    "AutoSelect": (29, 2, 11), "CircularProfile": (44, 2, 11),
    "ThinFeature": (53, 2, 11), "IsBossFeature": (20, 1, 11),
    "GetCutSweepOption": (43, 1, 3), "GetGuideCurvesCount": (19, 1, 2),
    "AdvancedSmoothing": (8, 2, 11),
}
DEFAULTS = dict(Direction=-1, TwistControlType=0, PathAlignmentType=0, FeatureScope=True,
                AutoSelect=True, CircularProfile=False, ThinFeature=False)


def require_native_contract(app):
    code = "SweepCutNativeContractUnverified"
    require(app is not None and _native_amd64(), code, "native Windows AMD64 required")
    try:
        require(_com_value(app, "RevisionNumber") == "33.5.0" and _com_value(app, "Visible") is False,
                code, "hidden SOLIDWORKS 2025 SP5 required")
        folder = Path(_com_value(app, "GetExecutablePath")).resolve(strict=True)
        if folder.suffix.lower() == ".exe":
            folder = folder.parent
        require(all(sha256((folder / name).read_bytes()).hexdigest() == digest
                    for name, digest in PINS.items()), code, "unverified sweep type libraries")
    except (OSError, TypeError, AttributeError) as exc:
        raise SweepCutRejected(code, "cannot verify local sweep installation") from exc
    return dict(sweep_cut_id=18, profile_option=1,
                readback=dict(DEFAULTS, AutoSelect=False, AdvancedSmoothing=True, MaintainTangency=False))


def _read(data, name):
    if name == "MaintainTangency":
        return _com_value(data, name)
    member, kind, vt = READS[name]
    require(data._oleobj_.GetIDsOfNames(name) == member,
            "SweepCutDefinitionMismatch", "unexpected sweep member: " + name)
    return data._oleobj_.InvokeTypes(member, 0, kind, (vt, 0), ())


def _configure(data):
    # IsBossFeature is valid only on the created feature.
    for name, wanted in DEFAULTS.items():
        value = _read(data, name)
        require(type(value) is type(wanted) and value == wanted,
                "SweepCutDefinitionMismatch", "unexpected default: " + name)
    require(_read(data, "AdvancedSmoothing") is False and _read(data, "MaintainTangency") is False,
            "SweepCutDefinitionMismatch", "unexpected smoothing defaults")
    data._oleobj_.InvokeTypes(8, 0, 4, (24, 0), ((11, 1),), True)
    require(_read(data, "AdvancedSmoothing") is True and _read(data, "MaintainTangency") is False,
            "SweepCutDefinitionMismatch", "smoothing was not isolated")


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
        value = _dispatch(value[0])
    if value is None:
        return False
    direct = (_same(app, value, source), _same(app, source, value))
    if direct != (False, False):
        return direct == (True, True)
    sketch = _com_value(source, "GetSpecificFeature2")
    return sketch is not None and _same(app, value, sketch) and _same(app, sketch, value)


def _match_body(app, first, second, label):
    pair = (_same(app, first, second), _same(app, second, first))
    require(pair == (True, True), "SweepCutBodyConflict", f"{label}: {pair}")


def _resolve_body(document, reference):
    return resolve_verified_reference(_com_value(document, "Extension"), reference)


def _bind_body(app, document, body):
    reference = capture_verified_reference(app, _com_value(document, "Extension"), body)
    _match_body(app, body, _resolve_body(document, reference), "stock reference")
    return reference


def observe_definition(app, document, feature, sources, contract, cleanup, body, *, reference=None):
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
            value = _read(data, member)
            require(type(value) is type(want) and value == want,
                    "SweepCutDefinitionMismatch", "unverified definition value: " + member)
            evidence[member] = value
        count = _read(data, "GetGuideCurvesCount")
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
        # AccessSelections rolls the feature tree back. Resolve the pre-cut
        # reference in that state, never infer identity from the body count.
        original = body if reference is None else _resolve_body(document, reference)
        for label, other in (("all", current), ("solid", solid), ("original", original)):
            _match_body(app, target, other, "scope vs " + label)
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
        require(before["modified"] is False and _com_value(document, "GetPathName")
                and _com_value(app, "GetDocumentCount") == 1,
                "SweepCutContextUnavailable", "one clean saved stock part required")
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
        reference = _bind_body(app, document, body)
        original_features = {_feature_id(f): f for f in _list_features(app, document)}

        require(not any(_com_value(f, "GetTypeName2") == "SweepCut" for f in original_features.values()),
                "SweepCutBodyConflict", "existing sweep cut")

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

        def check_selection():
            require(selection.GetSelectedObjectCount2(-1) == 2 and all(
                selection.GetSelectedObjectCount2(mark) == 1 and
                _exact_source(app, selection.GetSelectedObject6(1, mark), sources[role])
                for role, mark in ROLES.items()), "SweepCutSelectionMismatch", "marked source roles differ")

        check_selection()
        stage = "create-definition"
        manager = _com_value(document, "FeatureManager")
        data = call("CreateDefinition", lambda: manager.CreateDefinition(contract["sweep_cut_id"]))
        require(data is not None, "SweepCutDefinitionUnavailable", "CreateDefinition(swFmSweepCut) returned null")
        call("definition.AdvancedSmoothing", lambda: _configure(data))
        mass = before_mass(app, document, saved_stock=True)
        unchanged()
        check_selection()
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
        result["definition"] = observe_definition(app, document, feature, sources, contract, cleanup, body, reference=reference)
        require(not result["cleanup_errors"], "SweepCutRestorationFailed", "selection access release failed")
        stage = "verify-geometry"
        require(call("EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True,
                "ModelInvalid", "cut rebuild failed")
        result["rebuilt"] = True
        _healthy(document)
        after_body, after_solid = _inventory(document)
        require(_same(app, after_body, after_solid), "SweepCutBodyConflict", "after-body inventory differs")
        result["solid_body_count"] = 1
        _match_body(app, _resolve_body(document, reference), after_body, "rebuilt stock reference")
        sample = verify_after(app, document, after_body, mass, saved_stock=True)
        result["before_volume_mm3"] = mass["volume_mm3"]
        result["after_volume_mm3"] = sample["volume_mm3"]
        result["removed_volume_mm3"] = verify_engineering(
            result["before_volume_mm3"], result["after_volume_mm3"], sample)
        result["engineering"] = sample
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
