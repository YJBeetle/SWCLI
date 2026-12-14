"""H8 SimpleHole2 candidate. One write; explicit scope access requires a lease.

This adapter has NOT passed native acceptance. Unsupported/unknown readback is
an error with retained mutation evidence, not a reason to guess native defaults.
"""

import math
import sys

from ..simple_hole import CREATE, INSPECT, VERIFY, CENTER, NATIVE_ARGUMENTS, close, require, validate_values
from ..windows_tray import is_wine
from .native_trace import native_call
from .windows import _com_value as read
from .windows_fillets import _null_dispatch
from .windows_documents import _diagnose_features
from .windows_entity_geometry import _numbers
from .windows_entity_observation import _identical
from .windows_feature_depth import _running_command
from .windows_feature_depth_profiles import _profile
from .windows_feature_inspection import _boolean, _integer, _state
from .windows_simple_hole_geometry import array, inspect_geometry, single_body, vector
from .windows_simple_hole_dispatch import closest_point
from .windows_sketch_inspection import _list_features

# Official IFeatureManager.SimpleHole2 order, in API meters/radians. The depth
# placeholders are NOT reported as travel. Dir is not copied from FeatureCut4.


def _cast_definition(data):
    import pythoncom
    from pywintypes import IID
    from win32com.client.dynamic import DumbDispatch

    require(data is not None, "simple-hole definition is absent")
    # SW 33.5.0 installed type library. CastTo attempts makepy on a
    # dynamically returned definition, which failed after creation on r3.
    iid = IID("{D98E9F26-73DB-4BD2-A967-31BF7EF35B5B}")
    raw = native_call("simple-hole-scope", "QueryInterface(ISimpleHoleFeatureData2)",
                      lambda: data._oleobj_.QueryInterface(iid, pythoncom.IID_IDispatch))
    require(raw is not None, "ISimpleHoleFeatureData2 unavailable")
    typed = DumbDispatch(raw)
    typed._FlagAsMethod("AccessSelections")
    return typed


def _guard(app, document, *, write, selected=0):
    require(sys.platform == "win32" and not is_wine() and read(app, "RevisionNumber") == "33.5.0",
            "H8 candidate requires native Windows SOLIDWORKS 2025 SP5 (33.5.0)")
    require(read(app, "Visible") is False and _integer(read(app, "GetDocumentCount"), "documents") == 1
            and _identical(app, read(app, "ActiveDoc"), document), "expected one active hidden part")
    require(_integer(read(document, "GetType"), "document type") == 1
            and _boolean(read(document, "IsOpenedViewOnly"), "view only") is False, "expected resolved part")
    readonly = _boolean(read(document, "IsOpenedReadOnly"), "read only")
    if write:
        require(not readonly and read(document, "GetPathName") == "", "create only in an unsaved writable part")
    state, edit, _ = _state(app, document)
    require(edit is None and _running_command(app)["ui_active"] is False, "finish native edit/command first")
    require(_integer(read(document, "GetConfigurationCount"), "configurations") == 1
            and array(read(document, "GetConfigurationNames"), "configuration names", 1) == (state["configuration"],),
            "expected one matching configuration")
    require(_integer(read(document, "SelectionManager").GetSelectedObjectCount2(-1), "selections") == selected,
            "unexpected selection")
    require(_integer(read(read(document, "Extension"), "NeedsRebuild2"), "needs rebuild") == 0,
            "model requires rebuilding")
    return dict(state, read_only=readonly, path=read(document, "GetPathName"))


# SW 33.5.0, flattened tree before the stock sketch. This is a sequence,
# not a set of extra types allowed at arbitrary positions in the model.
_TEMPLATE = (
    "FavoriteFolder", "HistoryFolder", "SelectionSetFolder", "SensorFolder",
    "DocsFolder", "DetailCabinet", "NotesAreaFtrFolder", "AnnotationViewFeat",
    "FtrFolder", "InkMarkupFolder", "EnvFolder", "AmbientLight",
    "DirectionLight", "DirectionLight", "DirectionLight", "DirectionLight",
    "SolidBodyFolder", "SurfaceBodyFolder", "CommentsFolder", "EqnFolder",
    "MaterialFolder", "RefPlane", "RefPlane", "RefPlane", "OriginProfileFeature",
    "ConfigTableFolder", "NativeConfigurationTableFeature",
)


def _check_template(app, document, kinds, hole):
    types = tuple(kind for _, kind in kinds)
    require(types[:len(_TEMPLATE)] == _TEMPLATE, "unrecognized H8 template")
    tail = types[len(_TEMPLATE):]
    stock = ("ProfileFeature", "Extrusion")
    allowed = (stock + ("SketchHole",), stock + ("SketchHole", "ProfileFeature")) if hole else (stock,)
    require(tail in allowed, "unexpected stock features")
    if hole and tail[-1] == "ProfileFeature":
        owner = read(kinds[-1][0], "GetOwnerFeature")
        require(_identical(app, owner, kinds[-2][0]) and _identical(app, kinds[-2][0], owner),
                "trailing sketch not owned by SketchHole")
    require(read(read(document, "Extension"), "HasDesignTable") is False,
            "stock has a design table or unknown design table state")
    require(_integer(read(read(document, "GetEquationMgr"), "GetCount"), "equation count") == 0,
            "stock equations are not supported")
    folder, table = (kinds[i][0] for i in (len(_TEMPLATE)-2, len(_TEMPLATE)-1))
    child = read(folder, "GetFirstSubFeature")
    require(_identical(app, child, table) and _identical(app, table, child)
            and read(child, "GetNextSubFeature") is None and read(child, "GetFirstSubFeature") is None,
            "unexpected configuration table contents")


def _stock(app, document, *, hole, evidence):
    features = tuple(_list_features(app, document))
    kinds = [(item, read(item, "GetTypeName2")) for item in features]
    require(all(type(kind) is str and kind for _, kind in kinds), "unknown native feature type")
    evidence["feature_tree_types"] = [kind for _, kind in kinds]
    evidence["enumerated_hole_count"] = sum(kind == "SketchHole" for _, kind in kinds)
    # Common non-geometric SW part folders/datums; unknown types are not ignored.
    passive = {"HistoryFolder", "SensorFolder", "DetailCabinet", "CommentsFolder", "FavoriteFolder",
               "SelectionSetFolder", "SolidBodyFolder", "SurfaceBodyFolder", "MaterialFolder",
               "OriginProfileFeature", "RefPlane", "ProfileFeature", "Attribute"}
    if not all(kind in passive | {"Extrusion", "Boss", "BaseBody", "SketchHole"} for _, kind in kinds):
        _check_template(app, document, kinds, hole)
    bosses = [item for item, kind in kinds if kind in ("Extrusion", "Boss", "BaseBody")]
    holes = [item for item, kind in kinds if kind == "SketchHole"]
    require(len(bosses) == 1 and len(holes) == int(hole), "expected one stock boss and exact hole count")
    profile = _profile(app, document, bosses[0])
    shape = profile["geometry"]
    frame = profile["model_to_sketch_transform"]
    require(shape["kind"] == "rectangle" and close(shape["width_mm"], 40) and close(shape["height_mm"], 30)
            and all(close(v, 0) for v in shape["center_mm"].values())
            and vector(frame[:13], (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1)), "stock is not the centered front rectangle")
    return holes[0] if holes else None


def _access_scope(app, document, feature, original, result, *, checkpoint=None):
    """Prove scope within the write before the separate passive observation."""
    creating = checkpoint is None
    before = _guard(app, document, write=creating)
    data = _cast_definition(read(feature, "GetDefinition"))
    if read(data, "FeatureScope") is not True or read(data, "AutoSelect") is not False:
        return None
    passive = _integer(read(data, "GetFeatureScopeBodiesCount"), "passive scope count")
    if passive != -1:
        require(passive == 1, "unexpected passive scope count")
        return None
    current = single_body(document)
    data = _cast_definition(read(feature, "GetDefinition"))
    require(_guard(app, document, write=creating) == before, "scope preflight changed state")
    if checkpoint is not None:
        checkpoint(before)
        result["mutation"].update(attempted=True, may_have_changed=True)
    proof = result["native_evidence"]["scope_access"] = dict(
        passive_count=passive, stamp_before=before["update_stamp"], released=False)
    require(native_call("simple-hole-scope", "ISimpleHoleFeatureData2.AccessSelections",
                        lambda: data.AccessSelections(document, _null_dispatch())) is True,
            "scope access failed")
    try:
        require(read(data, "FeatureScope") is True and read(data, "AutoSelect") is False,
                "scope mode changed under selection access")
        count = _integer(read(data, "GetFeatureScopeBodiesCount"), "accessed scope count")
        proof["count"] = count
        require(count == 1, "selection access did not prove one scope body")
        scoped, = array(read(data, "FeatureScopeBodies"), "scope bodies", 1)
        for body in (original, current):
            require(_identical(app, scoped, body) and _identical(app, body, scoped),
                    "scope differs from pre/post hole body")
        proof["identity_verified"] = True
    finally:
        try:
            native_call("simple-hole-scope", "ISimpleHoleFeatureData2.ReleaseSelectionAccess",
                        lambda: read(data, "ReleaseSelectionAccess"))
            proof["released"] = True
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage="scope-release", error=str(exc)))
    require(proof["released"], "scope release failed")
    after = _guard(app, document, write=creating)
    proof["stamp_after"] = after["update_stamp"]
    require(dict(after, update_stamp=before["update_stamp"]) == before
            and after["update_stamp"] != before["update_stamp"], "unexpected scope restoration")
    restored = single_body(document)
    require(_identical(app, current, restored) and _identical(app, restored, current),
            "scope release changed the body")
    return after


def read_definition(app, document, feature, evidence, *, verified_scope=False):
    require(read(feature, "GetTypeName2") == "SketchHole", "native feature is not SketchHole")
    data = read(feature, "GetDefinition")
    raw = evidence.setdefault("definition_readback", {})
    def get(name):
        value = read(data, name)
        serializable = value is None or type(value) in (str, bool, int) or (type(value) is float and math.isfinite(value))
        raw[name] = dict(python_type=type(value).__name__, value=value if serializable else None)
        return value
    # Preserve exactly observed values even if interface verification or the
    # subsequent (previously unobserved) AutoSelect getter refuses.
    values = {name: get(name) for name in ("Diameter", "Type", "ReverseDirection", "DraftWhileExtruding", "DraftAngle", "FeatureScope")}
    data = _cast_definition(data)
    evidence["definition_interface_verified"] = True
    result = dict(
        diameter_mm=_numbers((values["Diameter"],), 1, "Diameter")[0] * 1000,
        end_condition=_integer(values["Type"], "Type"),
        reverse_direction=_boolean(values["ReverseDirection"], "ReverseDirection"),
        draft_while_extruding=_boolean(values["DraftWhileExtruding"], "DraftWhileExtruding"),
        draft_angle_rad=_numbers((values["DraftAngle"],), 1, "DraftAngle")[0],
        feature_scope=_boolean(values["FeatureScope"], "FeatureScope"),
        auto_select=None, scope_mode="all-bodies", scope_body_count=None,
    )
    require(close(result["diameter_mm"], 6) and result["end_condition"] == 1
            and result["draft_while_extruding"] is False and close(result["draft_angle_rad"], 0, 1e-9),
            "native diameter/draft/through-all definition differs")
    body = single_body(document)
    if result["feature_scope"]:
        # AutoSelect is only documented as available when FeatureScope is true.
        auto = _boolean(get("AutoSelect"), "AutoSelect")
        result.update(auto_select=auto, scope_mode="auto-all-bodies" if auto else "explicit-single-body")
        if not auto:
            # This phase never enters selection rollback.
            count = _integer(get("GetFeatureScopeBodiesCount"), "scope body count")
            if verified_scope:
                require(count == -1, "passive scope changed after selection access")
                result["scope_body_count"] = evidence["scope_access"]["count"]
                return result
            require(count == 1, "explicit scope requires exactly one native body")
            bodies = array(read(data, "FeatureScopeBodies"), "scope bodies", 1)
            require(_identical(app, bodies[0], body), "explicit scope is not the exact single solid")
            result["scope_body_count"] = count
    return result


def observe(app, document, *, expected_feature=None, evidence, scope_state=None):
    before = _guard(app, document, write=False)
    feature = _stock(app, document, hole=True, evidence=evidence)
    if expected_feature is not None:
        require(_identical(app, feature, expected_feature), "hole identity changed")
        evidence["returned_feature_matches_tree"] = True
    if scope_state is not None:
        require(expected_feature is not None and scope_state == before, "scope proof expired")
    definition = read_definition(app, document, feature, evidence, verified_scope=scope_state is not None)
    if scope_state is not None:
        require(definition["scope_mode"] == "explicit-single-body", "scope mode drift")
    geometry, _ = inspect_geometry(app, document, feature=feature)
    diagnostics = _diagnose_features(document, 500)
    require(diagnostics["healthy"] is True and diagnostics["truncated"] is False, "unhealthy/incomplete feature diagnostics")
    require(_guard(app, document, write=False) == before, "observation changed the document")
    return dict(feature_type="SketchHole", definition_interface="ISimpleHoleFeatureData2",
                definition=definition, geometry=geometry, update_stamp=before["update_stamp"],
                observation_unchanged=True), feature


def failure(result, exc, stage="operation"):
    result["ok"] = False
    error = dict(type=getattr(exc, "code", "SimpleHoleVerificationFailed"), message=str(exc))
    if "error" not in result:
        result["error"] = error
    else:
        result["cleanup_errors"].append(dict(stage=stage, error=str(exc)))


def base_result(action):
    return dict(ok=False, action=action, mutation=dict(attempted=False, creation_returned=False, may_have_changed=False),
                cleanup_errors=[], native_acceptance="pending", native_evidence={})


def inspect_simple_hole(*, app, document, expected_feature=None):
    result = base_result(INSPECT)
    try:
        facts, feature = observe(app, document, expected_feature=expected_feature, evidence=result["native_evidence"])
        result.update(facts, ok=True)
        return result, feature
    except Exception as exc:
        failure(result, exc)
        return result, None


def verify_simple_hole_scope(*, app, document, expected_stamp, check_target):
    """Explicit rollback on an isolated read-only reopen. Never called by inspect."""
    result = base_result(VERIFY)
    try:
        initial = _guard(app, document, write=False)
        require(initial["read_only"] and not initial["modified"]
                and initial["path"].lower().endswith(".sldprt")
                and initial["update_stamp"] == expected_stamp, "expected a clean read-only saved part at the original stamp")
        feature = _stock(app, document, hole=True, evidence=result["native_evidence"])
        original = single_body(document)

        def checkpoint(state):
            require(state == initial, "document changed before scope access")
            check_target(expected_stamp)

        restored = _access_scope(app, document, feature, original, result, checkpoint=checkpoint)
        require(restored is not None, "explicit verification requires passive count -1")
        require(dict(restored, update_stamp=expected_stamp) == initial, "scope access changed the document")
        facts, matched = observe(app, document, expected_feature=feature,
                                 evidence=result["native_evidence"], scope_state=restored)
        check_target(restored["update_stamp"])
        facts["observation_unchanged"] = False
        result.update(facts, ok=True)
        return result, matched
    except Exception as exc:
        failure(result, exc)
        return result, None


def create_simple_hole(*, app, document, binding, values, expected_stamp, check_target):
    result = base_result(CREATE)
    feature = None
    selected = False
    try:
        validate_values(values)
        before = _guard(app, document, write=True)
        require(before["update_stamp"] == expected_stamp, "stale H8 request")
        _stock(app, document, hole=False, evidence=result["native_evidence"])
        original = single_body(document)
        _, face = inspect_geometry(app, document, target=binding)
        point = [v / 1000 for v in CENTER]
        closest = closest_point(face, point, result["native_evidence"])
        require(all(close(a, b, 1e-12) for a, b in zip(closest, point)), "center is off the exact entry face")
        manager = read(document, "FeatureManager")
        create = getattr(manager, "SimpleHole2")
        require(callable(create), "dedicated SimpleHole2 unavailable")
        check_target(expected_stamp)
        require(_guard(app, document, write=True) == before, "state changed before selection")
        selection = read(document, "SelectionManager")
        select_data = read(selection, "CreateSelectData")
        require(select_data is not None, "selection data unavailable")
        select_data.Mark = 0
        select_data.X, select_data.Y, select_data.Z = point
        require(_integer(read(select_data, "Mark"), "selection data mark") == 0
                and vector(_numbers([read(select_data, n) for n in ("X", "Y", "Z")], 3, "selection data point"), point),
                "selection data setters did not retain requested point/mark")
        selected = True  # Select4 failure can still affect selection.
        require(native_call("simple-hole-select", "IEntity.Select4", lambda: face.Select4(False, select_data)) is True,
                "exact face selection failed")
        require(_integer(selection.GetSelectedObjectCount2(-1), "selected count") == 1
                and _integer(selection.GetSelectedObjectType3(1, -1), "selected type") == 2
                and _integer(selection.GetSelectedObjectMark(1), "selected mark") == 0
                and _identical(app, selection.GetSelectedObject6(1, -1), face), "selection identity/type/mark mismatch")
        actual = _numbers(selection.GetSelectionPoint2(1, -1), 3, "selection point")
        require(all(close(a, b, 1e-12) for a, b in zip(actual, point)), "selection point differs")
        result["selection_verified"] = True
        check_target(expected_stamp)
        require(_guard(app, document, write=True, selected=1) == before, "state changed before native write")
        result["mutation"].update(attempted=True, may_have_changed=True)
        result["native_evidence"]["simple_hole2_arguments"] = list(NATIVE_ARGUMENTS)
        feature = native_call("simple-hole-create", "IFeatureManager.SimpleHole2", lambda: create(*NATIVE_ARGUMENTS))
        result["mutation"]["creation_returned"] = feature is not None
        require(feature is not None, "SimpleHole2 returned no feature; do not retry")
        require(read(feature, "GetTypeName2") == "SketchHole", "creation returned a non-SketchHole feature")
        # Clear only our own verified empty-at-entry selection, never somebody's.
        document.ClearSelection2(True)
        require(_integer(selection.GetSelectedObjectCount2(-1), "post selection") == 0, "selection cleanup failed")
        selected = False
        result["rebuilt"] = native_call("simple-hole-rebuild", "IModelDoc2.EditRebuild3", lambda: read(document, "EditRebuild3"))
        require(result["rebuilt"] is True, "native rebuild failed")
        scope_state = _access_scope(app, document, feature, original, result)
        facts, _ = observe(app, document, expected_feature=feature, evidence=result["native_evidence"],
                           scope_state=scope_state)
        require(facts["geometry"]["thickness_mm"] == 10, "stock thickness changed")
        result.update(facts, ok=True)
    except Exception as exc:
        failure(result, exc)
    finally:
        if selected:
            try:
                document.ClearSelection2(True)
                require(_integer(read(document, "SelectionManager").GetSelectedObjectCount2(-1), "cleanup selections") == 0,
                        "cleanup did not leave an empty selection")
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="selection-cleanup", error=str(exc)))
                failure(result, exc)
        # No guessed SetPickMode/rollback on failed SimpleHole2. If native
        # command state is no longer idle, retain an explicit cleanup blocker.
        if result["mutation"]["attempted"]:
            try:
                require(_running_command(app)["ui_active"] is False, "native command remains active; coordinator must inspect")
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="command-state", error=str(exc)))
                failure(result, exc)
    return result, feature
