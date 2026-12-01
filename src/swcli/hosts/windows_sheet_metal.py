"""Native Base Flange/Tab calibrated on SOLIDWORKS 2025 SP5.0."""

import hashlib
import math
import os
from pathlib import Path
import stat

from ..revolve_geometry import calibrated_revolve_plane
from .native_trace import native_call
from .windows import _com_value, _error
from .windows_document_detailing import _native_windows
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _FeatureError, _same, _state
from .windows_measurements import measure_part_windows
from .windows_rectangle_profiles import observe_rectangle_profile
from .windows_revolves import _sketch_has_plane, _sketch_transform
from .windows_sketches import _features, _standard_plane, _unabsorbed_profile


ACTION = "feature.sheet-metal-base-flange"
TEMPLATE_SHA256 = "87c9d60f05af1e294b66dbd8302ab0c77ee79f235e5fd7ca90ded92065695c9e"
PROFILE_BOUNDS_MM = (-40, -20, 40, 20)
# Installed SOLIDWORKS 2025 SP5.0 type libraries. Native calibration add7a5b,
# independent saved part reopen 7adbc4a.
_SW_FM_BASE_FLANGE = 34
_SW_K_FACTOR = 2
_SW_RECTANGULAR_RELIEF = 1
_SW_THIS_CONFIGURATION = 1


def calibrated_part_template(path):
    """Recognize the exact GB part template without changing general create behavior."""
    if not path or Path(path).name.casefold() != "gb_part.prtdot":
        return False
    try:
        candidate = Path(path)
        before = candidate.stat()
        if not stat.S_ISREG(before.st_mode) or before.st_size > 1024 * 1024:
            return False
        with candidate.open("rb") as stream:
            actual = os.fstat(stream.fileno())
            if not stat.S_ISREG(actual.st_mode) or not os.path.samestat(before, actual):
                return False
            data = stream.read(1024 * 1024 + 1)
        return len(data) <= 1024 * 1024 and hashlib.sha256(data).hexdigest() == TEMPLATE_SHA256
    except OSError:
        return False


def _require(condition, code, message):
    if not condition:
        raise _FeatureError(code, message)


def _observe(document, app, feature):
    by_type = {}
    for item in _features(document):
        by_type.setdefault(_com_value(item, "GetTypeName2"), []).append(item)
    for kind in ("SMBaseFlange", "SheetMetal", "FlatPattern"):
        _require(len(by_type.get(kind, ())) == 1, "SheetMetalDefinitionMismatch",
                 f"expected exactly one native {kind} feature")
    _require(_same(app, by_type["SMBaseFlange"][0], feature), "SheetMetalDefinitionMismatch",
             "the saved feature tree did not identify the exact created Base Flange/Tab")
    flat = by_type["FlatPattern"][0]
    _require(tuple(flat.IsSuppressed2(_SW_THIS_CONFIGURATION, None) or ()) == (True,)
             and _com_value(flat, "GetDefinition") is not None
             and _com_value(by_type["SheetMetal"][0], "GetDefinition") is not None,
             "SheetMetalDefinitionMismatch", "expected an editable SheetMetal and suppressed FlatPattern")
    definition = _com_value(feature, "GetDefinition")
    allowance = _com_value(definition, "GetCustomBendAllowance")
    thickness = _com_value(definition, "Thickness")
    radius = _com_value(definition, "BendRadius")
    factor = _com_value(allowance, "KFactor")
    _require(_com_value(allowance, "Type") == _SW_K_FACTOR and
             all(type(value) in (int, float) and math.isclose(value, expected, rel_tol=0, abs_tol=1e-9)
                 for value, expected in ((thickness, 0.0015), (radius, 0.001), (factor, 0.4))),
             "SheetMetalDefinitionMismatch", "native sheet-metal thickness, radius or K factor differed")
    bodies = tuple(document.GetBodies2(-1, False) or ())
    _require(len(bodies) == 1 and _com_value(bodies[0], "IsSheetMetal") is True,
             "SheetMetalGeometryMismatch", "expected one native sheet-metal body")
    measurement = measure_part_windows(document=document)
    _require(measurement["ok"] and measurement["metrics"]["solid_body_count"] == 1
             and math.isclose(measurement["metrics"]["volume_mm3"], 4800, rel_tol=0, abs_tol=0.01),
             "SheetMetalGeometryMismatch", "expected a native 4800 mm³ sheet-metal solid")
    diagnostics = _diagnose_features(document, 500)
    _require(diagnostics["healthy"] is True and diagnostics["truncated"] is False, "ModelInvalid",
             "native sheet-metal feature diagnostics are unhealthy or incomplete")
    return {
        "definition": {
            "thickness_mm": thickness * 1000, "bend_radius_mm": radius * 1000, "k_factor": factor,
            "sheet_metal": True, "flat_pattern_suppressed": True,
        },
        "metrics": measurement["metrics"],
        "diagnostics": diagnostics,
    }


def create_sheet_metal_base_flange_windows(
    *, app, document, sketch_feature, expected_update_stamp, template_verified,
):
    result = {
        "ok": False, "action": ACTION, "cleanup_errors": [],
        "mutation": {"attempted": False, "creation_returned": False, "may_have_changed": False},
    }
    feature = before = selection = None
    selection_owned = False

    def call(name, callback):
        return native_call("sheet-metal-base-flange", name, callback)

    def cleanup(stage, callback):
        try:
            callback()
        except Exception as exc:
            result["cleanup_errors"].append({"stage": stage, "error": str(exc)})
            result.setdefault("error", {"type": "SheetMetalFinalizationFailed", "message": str(exc)})

    try:
        _require(_native_windows() and _com_value(app, "RevisionNumber") == "33.5.0",
                 "SheetMetalNotCalibrated", "requires native Windows SOLIDWORKS 2025 SP5.0")
        _require(template_verified is True, "SheetMetalTemplateUnverified",
                 "create the target part with the calibrated GB part template")
        before, edit, foreground = _state(app, document)
        _require(before["update_stamp"] == expected_update_stamp, "DocumentUpdateConflict",
                 "native update stamp changed before sheet-metal creation")
        _require(_com_value(document, "GetType") == 1 and not before["editing"]
                 and _same(app, foreground, document), "SheetMetalDocumentUnavailable",
                 "requires the exact active part outside sketch edit")
        _require(_com_value(document, "IsOpenedReadOnly") is False
                 and _com_value(document, "IsOpenedViewOnly") is False,
                 "DocumentReadOnly", "requires a writable, resolved part")
        _require(tuple(_com_value(document, "GetConfigurationNames") or ()) == (before["configuration"],),
                 "SheetMetalConfigurationUnsupported", "requires one configuration")
        _require(not _running_command(app)["ui_active"], "NativeCommandInProgress", "native UI command is active")
        selection = _com_value(document, "SelectionManager")
        _require(selection.GetSelectedObjectCount2(-1) == 0, "SelectionNotEmpty", "existing selection is not owned")
        bodies = document.GetBodies2(-1, False)
        _require(bodies is None or isinstance(bodies, (list, tuple)) and not bodies,
                 "SheetMetalBodyScopeUnsupported", "requires a part without existing solid or surface bodies")
        sketch_feature = _unabsorbed_profile(app, document, sketch_feature)
        _require(sketch_feature is not None, "SketchUnavailable", "exact unabsorbed profile is unavailable")
        sketch = _com_value(sketch_feature, "GetSpecificFeature2")
        _require(_com_value(sketch, "Is3D") is False, "SheetMetalProfileUnsupported", "requires a 2D profile")
        plane = _standard_plane(document, "front", primary_only=True)
        _require(plane is not None and calibrated_revolve_plane(_sketch_transform(sketch)) == "front"
                 and _sketch_has_plane(app, sketch, plane, trace_scope="sheet-metal-base-flange"),
                 "SheetMetalPlaneUnsupported", "requires the exact standard Front origin plane")
        profile = observe_rectangle_profile(sketch)
        _require(profile.native_segment_count == 6 and profile.construction_segment_count == 2
                 and all(math.isclose(actual, expected, rel_tol=0, abs_tol=1e-6)
                         for actual, expected in zip(profile.bounds_mm, PROFILE_BOUNDS_MM)),
                 "SheetMetalProfileUnsupported", "requires the centered 80 × 40 mm rectangular sketch")
        ready, ready_edit, ready_foreground = _state(app, document)
        _require(ready == before and _same(app, ready_edit, edit) and _same(app, ready_foreground, foreground),
                 "DocumentUpdateConflict", "native state changed during sheet-metal preflight")
        _require(selection.GetSelectedObjectCount2(-1) == 0, "SelectionNotEmpty", "selection changed during preflight")
        selection_owned = True
        _require(call("ISketchFeature.Select2", lambda: sketch_feature.Select2(False, 0)) is True
                 and selection.GetSelectedObjectCount2(-1) == 1
                 and _same(app, selection.GetSelectedObject6(1, -1), sketch_feature),
                 "SketchSelectionFailed", "could not select the exact native rectangle")
        manager = _com_value(document, "FeatureManager")
        data = call("IFeatureManager.CreateDefinition", lambda: manager.CreateDefinition(_SW_FM_BASE_FLANGE))
        _require(data is not None, "SheetMetalDefinitionUnavailable", "native Base Flange/Tab definition is absent")
        data.OverrideDefaultSheetMetalParameters = True
        data.OverrideThickness = True
        data.Thickness = 0.0015
        data.ReverseThickness = False
        data.ReverseDirection = False
        data.SymmetricThickness = False
        data.OverrideRadius = True
        data.BendRadius = 0.001
        data.OverrideKFactor = True
        data.KFactor = 0.4
        allowance = _com_value(data, "GetCustomBendAllowance")
        allowance.Type = _SW_K_FACTOR
        allowance.KFactor = 0.4
        call("IBaseFlangeFeatureData.Initialize", lambda: data.Initialize(
            False, True, allowance, False, _SW_RECTANGULAR_RELIEF, False, 0.0, 0.0, 0.0))
        result["mutation"].update(attempted=True, may_have_changed=True)
        feature = call("IFeatureManager.CreateFeature", lambda: manager.CreateFeature(data))
        result["mutation"]["creation_returned"] = feature is not None
        _require(feature is not None, "SheetMetalCreationFailed", "native creation returned no feature; inspect the part")
        name = _com_value(feature, "Name")
        kind = _com_value(feature, "GetTypeName2")
        _require(isinstance(name, str) and name.strip() and isinstance(kind, str) and kind.strip(),
                 "SheetMetalFeatureMetadataUnavailable", "native feature metadata is missing")
        result["feature"] = {"name": name, "type": kind}
        _require(kind == "SMBaseFlange", "SheetMetalDefinitionMismatch", "wrong native feature type")
        call("ClearSelection2", lambda: document.ClearSelection2(True))
        result.update(_observe(document, app, feature))
    except Exception as exc:
        result["error"] = ({"type": exc.code, "message": str(exc)} if hasattr(exc, "code") else _error(exc))
    finally:
        if selection_owned:
            cleanup("clear-selection", lambda: document.ClearSelection2(True))
        if before is not None:
            def verify_restoration():
                after, after_edit, after_foreground = _state(app, document)
                if (after["update_stamp"], after["modified"]) != (before["update_stamp"], before["modified"]):
                    result["mutation"]["may_have_changed"] = True
                _require(after["configuration"] == before["configuration"] and _same(app, edit, after_edit)
                         and _same(app, foreground, after_foreground)
                         and (not selection_owned or selection.GetSelectedObjectCount2(-1) == 0),
                         "SheetMetalFinalizationFailed", "native configuration, edit state or selection changed")
            cleanup("verify-restoration", verify_restoration)
    result["ok"] = "error" not in result
    return result, feature
