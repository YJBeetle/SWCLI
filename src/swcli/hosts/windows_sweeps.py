"""Native swept boss with an explicit circular sketch and bounded sketch path."""

from functools import lru_cache
import math
from pathlib import Path

from .native_trace import native_call
from .windows import _com_value, _dispatch, _error
from .windows_document_detailing import _native_windows
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _FeatureError, _same, _state
from .windows_feature_selections import _null_dispatch
from .windows_measurements import measure_part_windows
from .windows_sketch_inspection import inspect_sketch_windows
from .windows_sketches import _unabsorbed_profile
from ..sweep_geometry import (SWEEP_ARC_RADIUS_MM, SWEEP_PATH_LENGTHS_MM,
                              SWEEP_QUARTER_ARC, verify_sweep_metrics)

ROLES = {"profile": 1, "path": 4}


def _require(condition, code, message):
    if not condition:
        raise _FeatureError(code, message)


@lru_cache(maxsize=4)
def _sweep_constant(path):
    import pythoncom

    library = pythoncom.LoadTypeLib(path)
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        attributes = info.GetTypeAttr()
        if attributes.typekind != pythoncom.TKIND_ENUM or info.GetDocumentation(-1)[0] != "swFeatureNameID_e":
            continue
        for offset in range(attributes.cVars):
            descriptor = info.GetVarDesc(offset)
            if info.GetDocumentation(descriptor[0])[0] == "swFmSweep" and type(descriptor.value) is int:
                return descriptor.value
    raise _FeatureError("SweepConstantUnavailable", "installed swconst.tlb lacks swFmSweep")


def _native_sweep_id(app):
    _require(_native_windows() and _com_value(app, "RevisionNumber") == "33.5.0",
             "SweepRevisionUnsupported", "requires native SOLIDWORKS 2025 SP5 (33.5.0)")
    directory = Path(_com_value(app, "GetExecutablePath"))
    if directory.suffix.lower() == ".exe":
        directory = directory.parent
    path = directory / "swconst.tlb"
    _require(path.is_absolute() and path.is_file(), "SweepConstantUnavailable",
             "installed swconst.tlb is unavailable beside SOLIDWORKS")
    return _sweep_constant(str(path))


def _near(actual, expected):
    return math.isclose(actual, expected, rel_tol=0, abs_tol=1e-6)


def _point_matches(point, expected):
    return all(_near(point[axis], value) for axis, value in zip("xyz", expected))


def verify_sweep_source_geometry(app, document, feature, role):
    result = inspect_sketch_windows(app=app, document=document, sketch_feature=feature, max_segments=1)
    code = "SweepProfileConflict" if role == "profile" else "SweepPathConflict"
    _require(result["ok"] and len(result["segments"]) == 1, code,
             f"{role} must contain exactly one readable segment")
    segment = result["segments"][0]
    transform = result["model_to_sketch_transform"]
    # Rigid front and top origin frames. The front sketch's local +Y is model +Y.
    rotation = (1, 0, 0, 0, 0, 1, 0, -1, 0) if role == "profile" else (1, 0, 0, 0, 1, 0, 0, 0, 1)
    _require(all(math.isclose(a, b, rel_tol=0, abs_tol=1e-12)
                 for a, b in zip(transform, (*rotation, 0, 0, 0, 1, 0, 0, 0))) and
             segment["construction"] is False, code, f"{role} frame or construction flag differs")
    geometry = segment["geometry"] or {}
    if role == "profile":
        matches = (geometry.get("kind") == "arc" and geometry["complete_circle"] and
                   _near(geometry["radius_mm"], 5) and _point_matches(geometry["center_mm"], (0, 0, 0)))
        _require(matches, code, "profile must be an origin-centered 10 mm circle")
        return None
    if geometry.get("kind") == "line" and _point_matches(geometry["start_mm"], (0, 0, 0)):
        for length in SWEEP_PATH_LENGTHS_MM:
            if _point_matches(geometry["end_mm"], (0, length, 0)):
                return length
    radius = SWEEP_ARC_RADIUS_MM
    if (geometry.get("kind") == "arc" and geometry["complete_circle"] is False and
            _near(geometry["radius_mm"], radius) and
            _point_matches(geometry["center_mm"], (radius, 0, 0)) and
            _point_matches(geometry["start_mm"], (0, 0, 0)) and
            _point_matches(geometry["end_mm"], (radius, radius, 0))):
        sketch = _com_value(feature, "GetSpecificFeature2")
        segments = tuple(_com_value(sketch, "GetSketchSegments") or ())
        _require(len(segments) == 1, code, "arc path must have exactly one native segment")
        length_mm = float(_com_value(_dispatch(segments[0]), "GetLength")) * 1000
        _require(_near(length_mm, radius * math.pi / 2), code,
                 "arc path must follow the 90 degree minor arc")
        return SWEEP_QUARTER_ARC
    raise _FeatureError(code, "path must be a 30 or 40 mm +Y line or the supported origin-tangent quarter arc")


def _is_source(app, native, feature):
    if isinstance(native, (list, tuple)):
        if len(native) != 1:
            return False
        native = native[0]
    if native is None:
        return False
    native = _dispatch(native)
    sketch = _com_value(feature, "GetSpecificFeature2")
    if _same(app, native, feature) or _same(app, native, sketch):
        return True
    segments = tuple(_com_value(sketch, "GetSketchSegments") or ())
    return len(segments) == 1 and _same(app, native, _dispatch(segments[0]))


def observe_sweep_definition(app, document, feature, sources, evidence, cleanup):
    """Read both role bindings while owning selection access, then release it."""
    data = _com_value(feature, "GetDefinition")
    _require(data is not None, "SweepDefinitionUnavailable", "native sweep definition is absent")
    try:
        _require(data.AccessSelections(document, _null_dispatch()) is True, "SweepSelectionAccessFailed",
                 "native sweep definition refused selection access")
        for role, source in sources.items():
            matches = _is_source(app, _com_value(data, role.title()), source)
            evidence[f"{role}_matches"] = matches
            _require(matches, "SweepDefinitionMismatch", f"definition {role} differs from the selected sketch")
        for member, expected in (("CircularProfile", False), ("ThinFeature", False)):
            value = _com_value(data, member)
            _require(type(value) is type(expected) and value == expected, "SweepDefinitionMismatch",
                     f"unexpected definition value for {member}")
            evidence[member] = value
        # SW2025 SP5 reports the inapplicable Direction sentinel for
        # an endpoint-only path. Exact source roles and the cylinder
        # centroid independently verify the physical extent.
        direction = _com_value(data, "Direction")
        _require(type(direction) is int and direction in (-1, 0), "SweepDefinitionMismatch",
                 f"unexpected endpoint sweep Direction: {direction!r}")
        evidence["Direction"] = direction
        count = _com_value(data, "GetGuideCurvesCount")
        _require(type(count) is int and count == 0, "SweepDefinitionMismatch",
                 "sweep must have no guide curves")
        evidence["guide_count"] = count
    finally:
        cleanup("ReleaseSelectionAccess", lambda: _com_value(data, "ReleaseSelectionAccess"))


def create_sweep_windows_with_handle(*, app, document, profile, path, expected_update_stamp):
    result = dict(ok=False, action="feature.sweep", cleanup_errors=[],
                  mutation=dict(attempted=False, creation_returned=False, may_have_changed=False))
    sources = {"profile": profile, "path": path}
    feature = before = None
    owns_selection = False
    stage = "preflight"

    def call(name, function):
        return native_call("sweep", name, function)

    def cleanup(name, function):
        try:
            call(name, function)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=name, error=str(exc)))

    try:
        sweep_id = _native_sweep_id(app)
        _require(_com_value(document, "GetType") == 1, "UnsupportedDocumentType", "sweep requires a part")
        before, edit, foreground = _state(app, document)
        _require(before["update_stamp"] == expected_update_stamp, "DocumentUpdateConflict",
                 "part update stamp changed during activation")
        _require(not before["editing"] and _same(app, document, foreground),
                 "DocumentNotActive", "exact part must be active outside sketch edit")
        _require(_com_value(document, "IsOpenedReadOnly") is False and
                 _com_value(document, "IsOpenedViewOnly") is False,
                 "DocumentReadOnly", "sweep requires a writable part")
        _require(_com_value(document, "GetConfigurationCount") == 1, "UnsupportedSweepConfiguration",
                 "sweep requires exactly one configuration")
        _require(not _running_command(app)["ui_active"], "NativeCommandInProgress", "native command is active")
        selection = _com_value(document, "SelectionManager")
        _require(selection.GetSelectedObjectCount2(-1) == 0, "SelectionNotEmpty", "existing selection is not owned")
        bodies = document.GetBodies2(-1, False)
        _require(bodies is None or isinstance(bodies, (list, tuple)) and len(bodies) == 0,
                 "SweepBodyConflict", "first sweep requires a part with no existing bodies")
        _require(not _same(app, profile, path), "SweepSourceConflict", "profile and path must be distinct sketches")
        for role, source in sources.items():
            _require(_unabsorbed_profile(app, document, source) is not None, "SweepSourceUnavailable",
                     f"{role} must be an exact unabsorbed 2D sketch")
            source_geometry = verify_sweep_source_geometry(app, document, source, role)
            if role == "path":
                path_geometry = source_geometry
        ready, ready_edit, ready_foreground = _state(app, document)
        _require(ready == before and _same(app, edit, ready_edit) and _same(app, foreground, ready_foreground),
                 "DocumentUpdateConflict", "native state changed during sweep preflight")

        stage = "select-sources"
        owns_selection = True
        for role, mark in ROLES.items():
            source = sources[role]
            _require(call(f"{role}.Select2", lambda: source.Select2(role == "path", mark)) is True,
                     "SweepSelectionFailed", f"{role} selection failed")
        _require(selection.GetSelectedObjectCount2(-1) == 2 and all(
            selection.GetSelectedObjectCount2(mark) == 1 and
            _is_source(app, selection.GetSelectedObject6(1, mark), sources[role])
            for role, mark in ROLES.items()), "SweepSelectionMismatch", "marked roles differ from exact sketches")

        stage = "create-definition"
        manager = _com_value(document, "FeatureManager")
        data = call("CreateDefinition", lambda: manager.CreateDefinition(sweep_id))
        _require(data is not None, "SweepDefinitionUnavailable", "CreateDefinition(swFmSweep) returned no definition")
        data.CircularProfile = False
        data.ThinFeature = False
        data.Direction = 0
        data.Merge = True
        stage = "create-feature"
        result["mutation"].update(attempted=True, may_have_changed=True)
        feature = call("CreateFeature", lambda: manager.CreateFeature(data))
        result["mutation"]["creation_returned"] = feature is not None
        _require(feature is not None, "SweepCreationFailed", "CreateFeature returned no feature")
        stage = "read-definition"
        kind = _com_value(feature, "GetTypeName2")
        name = _com_value(feature, "Name")
        if isinstance(kind, str) and isinstance(name, str):
            result["feature"] = dict(type=kind, name=name)
        _require(kind == "Sweep" and isinstance(name, str) and name.strip(), "SweepDefinitionMismatch",
                 "creation did not return a named native swept boss")
        document.ClearSelection2(True)
        result["definition"] = {}
        call("read-definition", lambda: observe_sweep_definition(
            app, document, feature, sources, result["definition"], cleanup))
        _require(not result["cleanup_errors"], "SweepRestorationFailed", "selection access release failed")
        stage = "verify-geometry"
        _require(call("EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True, "ModelInvalid",
                 "sweep rebuild failed")
        _require(len(tuple(document.GetBodies2(-1, False) or ())) == 1,
                 "SweepGeometryMismatch", "sweep must leave exactly one body of any kind")
        diagnostics = _diagnose_features(document, 500)
        result["diagnostics"] = diagnostics
        _require(diagnostics["healthy"] is True and diagnostics["truncated"] is False,
                 "ModelInvalid", "sweep diagnostics are unhealthy or incomplete")
        measured = measure_part_windows(document=document)
        _require(measured["ok"], "MeasurementUnavailable", "sweep body metrics unavailable")
        _require(measured["metrics"]["solid_body_count"] == 1, "SweepGeometryMismatch",
                 "sweep must produce one solid body")
        result["metrics"] = measured["metrics"]
        verify_sweep_metrics(result["metrics"], path_geometry)
    except Exception as exc:
        result["error"] = dict(type=exc.code, message=str(exc)) if isinstance(exc, _FeatureError) else _error(exc)
        result["error"]["stage"] = stage
    finally:
        if owns_selection:
            cleanup("ClearSelection2", lambda: document.ClearSelection2(True))
        if before is not None:
            def restored():
                after, after_edit, after_foreground = _state(app, document)
                if after["update_stamp"] != before["update_stamp"]:
                    result["mutation"]["may_have_changed"] = True
                _require(after["configuration"] == before["configuration"] and
                         _same(app, edit, after_edit) and _same(app, foreground, after_foreground),
                         "SweepRestorationFailed", "configuration, edit state or foreground changed")
                if owns_selection:
                    _require(selection.GetSelectedObjectCount2(-1) == 0,
                             "SweepRestorationFailed", "owned selections remain")
            cleanup("verify-restoration", restored)
    if result["cleanup_errors"]:
        result.setdefault("error", dict(type="SweepRestorationFailed", message="native cleanup failed"))
    result["ok"] = "error" not in result
    return result, feature
