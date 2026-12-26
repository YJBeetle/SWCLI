"""One verified change per generated fillet binding; no repair/retry/save/activation.

Native BOOLs, modes, references and geometry are strict. An uncertain selection
access or commit is not cleaned up speculatively and permanently burns authority.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
import sys
from typing import Optional

from ..fillet_radius_contract import (
    MUTATION_KEYS, SOURCE_RADIUS_MM, close, distinct_radii, support_signs, supported_radius, vector, vertical_corner,
)
from ..windows_tray import is_wine
from .native_trace import native_call
from .windows import _com_value
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_entity_observation import _identical, _single_body, _geometry
from .windows_edge_geometry import observe_edge_geometry
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _FeatureError, _same, _state
from .windows_feature_selections import _null_dispatch
from .windows_sketch_inspection import _list_features
from .windows_fillet_geometry import adjacent_faces, observe_existing_pair, observe_fillet_geometry, _plane_role


@dataclass
class FilletEditBinding:
    """Private, process-local authority; never reconstructed from geometry/JSON."""
    feature: object
    document: object
    configuration: str
    session_id: str
    lease_id: str = field(repr=False)
    edge_reference: bytes = field(repr=False)
    support_references: tuple = field(repr=False)
    feature_tree: tuple = field(repr=False)
    consumed: bool = False
    source_radius_mm: float = SOURCE_RADIUS_MM
    reopened: bool = False
    second_edge_reference: Optional[bytes] = field(default=None, repr=False)
    second_support_references: tuple = field(default=(), repr=False)


def require(condition, message, code="FilletEditStateConflict"):
    if not condition:
        raise _FeatureError(code, message)


def call(name, function):
    return native_call("fillet-radius-edit", name, function)


def supported_host(app):
    return sys.platform == "win32" and not is_wine() and _com_value(app, "RevisionNumber") == "33.5.0"


def capture_source(app, document, edge_binding):
    """Read exact original edge and supports BEFORE creation consumes topology."""
    row = observe_edge_geometry(edge_binding.edge)
    p = row["parameter_data"]
    require(row["curve_kind"] == "line" and (
        vector(p["start_point_mm"], [20, 15, 0]) and vector(p["end_point_mm"], [20, 15, 10])
        or vector(p["end_point_mm"], [20, 15, 0]) and vector(p["start_point_mm"], [20, 15, 10])),
        "source is not the positive-X/Y original edge", "FilletEditSourceMismatch")
    body = _single_body(document)
    require(_identical(app, body, edge_binding.body), "source edge body differs")
    extension = _com_value(document, "Extension")
    reference = capture_verified_reference(app, extension, edge_binding.edge)
    require(reference == edge_binding.reference, "source edge reference changed")
    supports = {}
    for face in adjacent_faces(app, edge_binding.edge, body):
        geometry = _geometry(face)
        require(geometry["surface_kind"] == "plane", "original support is not a plane")
        role = _plane_role(geometry["surface_geometry"])
        require(role not in supports, "original support repeated")
        supports[role] = capture_verified_reference(app, extension, face)
    require(set(supports) == {"x+", "y+"}, "source support planes differ")
    return reference, tuple(supports[key] for key in ("x+", "y+"))


def check_tree(app, document, binding):
    actual = tuple(_list_features(app, document))
    require(len(actual) == len(binding.feature_tree) and all(
        _same(app, a, b) for a, b in zip(actual, binding.feature_tree)),
        "generated feature tree changed", "FilletEditSourceMismatch")
    fillets = [f for f in actual if _com_value(f, "GetTypeName2") == "Fillet"]
    require(len(fillets) == 1 and _same(app, fillets[0], binding.feature),
            "exact sole generated Fillet required", "FilletEditSourceMismatch")


def _radius_accessors(data):
    """33.5.0 ISimpleFilletFeatureData2.DefaultRadius, DISPID 2 in metres."""
    import pythoncom
    iid = pythoncom.MakeIID("{9FE7C8DB-8A4C-41BB-8E3B-7600692DBC92}")
    dispatch = data._oleobj_.QueryInterface(iid, pythoncom.IID_IDispatch)

    def get():
        return dispatch.InvokeTypes(2, 0, pythoncom.DISPATCH_PROPERTYGET, (pythoncom.VT_R8, 0), ())

    def put(metres):
        return dispatch.InvokeTypes(2, 0, pythoncom.DISPATCH_PROPERTYPUT, (pythoncom.VT_VOID, 0),
                                    ((pythoncom.VT_R8, 1),), metres)
    return get, put


def _verify_radius(value, radius, stage):
    if not close(value, radius / 1000, 1e-12):
        actual = repr(value) if type(value) in (float, int) else type(value).__name__
        raise _FeatureError("FilletEditDefinitionMismatch",
                            f"fillet radius differs at {stage}: expected_m={radius / 1000}, actual_m={actual}")


def _matches(app, first, second):
    forward = _identical(app, first, second)
    require(forward == _identical(app, second, first),
            "asymmetric native identity", "FilletEditSourceMismatch")
    return forward


def _edge_groups(binding):
    groups = [(binding.edge_reference, binding.support_references)]
    if binding.second_edge_reference is not None or binding.second_support_references:
        require(binding.reopened is True and type(binding.second_edge_reference) is bytes
                and binding.second_edge_reference and len(binding.second_support_references) == 2,
                "second edge requires a complete reopened binding", "FilletEditSourceMismatch")
        try:
            support_signs(binding.support_references, binding.second_support_references)
        except ValueError as exc:
            require(False, str(exc), "FilletEditSourceMismatch")
        groups.append((binding.second_edge_reference, binding.second_support_references))
    return groups


def _verify_edges(app, document, edges, groups, reopened, corners):
    extension = _com_value(document, "Extension")
    body = _single_body(document)
    used_edges = set()
    supports = []
    ordered = []
    for edge_reference, support_references in groups:
        edge = resolve_verified_reference(extension, edge_reference)
        indices = [i for i, candidate in enumerate(edges) if _matches(app, edge, candidate)]
        require(len(indices) == 1 and indices[0] not in used_edges,
                "original edge identity differs or repeated", "FilletEditSourceMismatch")
        used_edges.add(indices[0])
        require(_matches(app, body, _com_value(edge, "GetBody")), "rolled-back body differs")
        faces = adjacent_faces(app, edge, body)
        require(len(support_references) == 2, "two support references required", "FilletEditSourceMismatch")
        corner = vertical_corner(observe_edge_geometry(edge)) if reopened else (1, 1)
        require(corner in corners and corner not in ordered,
                "reopened source edge differs", "FilletEditSourceMismatch")
        if ordered:
            require(tuple(a*b for a, b in zip(ordered[0], corner)) == support_signs(groups[0][1], support_references),
                    "reopened source edge differs", "FilletEditSourceMismatch")
        ordered.append(corner)
        matched = set()
        for axis, sign, reference in zip("xy", corner, support_references):
            resolved = resolve_verified_reference(extension, reference)
            indices = [i for i, face in enumerate(faces) if _matches(app, resolved, face)]
            require(len(indices) == 1 and indices[0] not in matched,
                    "original support identity missing or repeated", "FilletEditSourceMismatch")
            matched.add(indices[0])
            if reopened:
                role = axis + ("+" if sign == 1 else "-")
                for prior, previous in supports:
                    require(_matches(app, resolved, previous) == (role == prior),
                            "original support identity differs", "FilletEditSourceMismatch")
                supports.append((role, resolved))
                plane = _geometry(resolved)
                require(plane["surface_kind"] == "plane" and _plane_role(plane["surface_geometry"]) == role,
                        "reopened support role differs", "FilletEditSourceMismatch")

    # Before selection access only the two cylinders are known. After resolving
    # the source references, lock their order for staging and postflight.
    ordered = tuple(ordered)
    require((frozenset(ordered) if isinstance(corners, frozenset) else ordered) == corners,
            "fillet edge order changed", "FilletEditSourceMismatch")
    return ordered


def definition(app, document, data, radius, binding, corners):
    groups = _edge_groups(binding)
    # Documented getters only; missing/ill-typed members never default to False.
    for member, expected in (("Type", 0), ("ConicTypeForCrossSectionProfile", 0),
                             ("GetEdgeCount", len(groups)), ("GetFaceCount", 0), ("GetLoopCount", 0),
                             ("GetFeatureCount", 0), ("GetHoldLineCount", 0), ("GetSetbackVerticesCount", 0)):
        if member == "GetFaceCount":
            # swSimpleFilletSingleRadius is the face list for the verified Type 0.
            value = call(member, lambda: data.GetFaceCount(0))
        else:
            value = call(member, lambda m=member: _com_value(data, m))
        require(type(value) is int and value == expected, member + " is unreadable/unsupported",
                "FilletEditDefinitionMismatch")
    modes = {"AsymmetricFillet": "asymmetric", "IsMultipleRadius": "multiple_radius",
             "ConstantWidth": "constant_width", "CurvatureContinuous": "curvature_continuous",
             "EnablePartialEdgeParameters": "partial_edge", "PropagateToTangentFaces": "tangent_propagation"}
    for member in modes:
        require(call(member, lambda m=member: _com_value(data, m)) is False,
                member + " must be an explicit false", "FilletEditDefinitionMismatch")
    value = call("DefaultRadius", lambda: _com_value(data, "DefaultRadius"))
    _verify_radius(value, radius, "definition")
    edges = call("Edges", lambda: _com_value(data, "Edges"))
    require(isinstance(edges, (tuple, list)) and len(edges) == len(groups) and all(e is not None for e in edges),
            "exact edge set required", "FilletEditDefinitionMismatch")
    ordered = _verify_edges(app, document, edges, groups, binding.reopened, corners)
    return dict(radius_mm=value*1000, type=0, profile="circular", edge_count=len(groups),
                **{key: False for key in modes.values()}), ordered


def _warning_variant():
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, False)


def diagnose(app, document):
    for feature in _list_features(app, document):
        warning = _warning_variant()
        code = call("IFeature.GetErrorCode2", lambda: feature.GetErrorCode2(warning))
        require(type(code) is int and code == 0 and type(warning.value) is bool,
                "native feature diagnosis is unknown or unhealthy", "ModelInvalid")


@contextmanager
def access(feature, document, result, *, guard, committing=False):
    data = call("GetDefinition", lambda: _com_value(feature, "GetDefinition"))
    require(data is not None, "fillet definition unavailable", "FilletEditDefinitionMismatch")
    guard()
    acquired = False
    result["mutation"]["selection_access_attempted"] = True
    result["mutation"]["may_have_changed"] = True
    result["rollback_restored"] = None
    try:
        acquired = call("AccessSelections", lambda: data.AccessSelections(document, _null_dispatch())) is True
        require(acquired, "selection access uncertain; no speculative release or retry", "FilletEditAccessUncertain")
        yield data
    finally:
        if committing and result["mutation"]["commit_attempted"]:
            # A failed/exceptional commit may already have restored access.
            # Do not invoke ReleaseSelectionAccess on uncertain ownership.
            if result["mutation"]["committed"]:
                result["rollback_restored"] = True
        elif acquired:
            primary = sys.exc_info()[1]
            try:
                call("ReleaseSelectionAccess", lambda: _com_value(data, "ReleaseSelectionAccess"))
                result["rollback_restored"] = True
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="ReleaseSelectionAccess", error=str(exc)))
                # Keep the primary exception even when release also fails.
                if primary is None:
                    raise


def edit_fillet_radius(app, document, feature, *, binding, radius_mm, expected_update_stamp,
                       check_target, consume, result):
    """Mutates result ledger before every possibly affecting call."""
    result.update(mutation={key: False for key in MUTATION_KEYS}, ticket_consumed=False,
                  rollback_restored=True, cleanup_errors=[], native_acceptance=False)
    before = None
    try:
        require(supported_radius(radius_mm),
                "expected a 0.1–0.3, 1.5, 2.5 or 3 mm target", "UnsupportedFilletEditRadius")
        require(supported_host(app), "candidate requires native Windows SOLIDWORKS 33.5.0", "UnsupportedFilletEditHost")
        require(isinstance(binding, FilletEditBinding) and not binding.consumed,
                "unconsumed generated fillet authority required", "FilletEditSourceMismatch")
        source = binding.source_radius_mm
        require(supported_radius(source, source=True) and distinct_radii(source, radius_mm),
                "unsupported source or radius change no greater than 0.00002 mm", "FilletEditSourceMismatch")
        require(_same(app, document, binding.document) and _same(app, feature, binding.feature),
                "generated document/feature identity differs", "FilletEditSourceMismatch")
        before, edit, foreground = _state(app, document)
        require(type(expected_update_stamp) is int and before["update_stamp"] == expected_update_stamp,
                "stale document stamp", "DocumentUpdateConflict")
        require(_com_value(document, "IsOpenedReadOnly") is False and _com_value(document, "IsOpenedViewOnly") is False,
                "fillet edit requires writable access", "DocumentReadOnly")
        count = _com_value(document, "GetConfigurationCount")
        kind = _com_value(document, "GetType")
        names = _com_value(document, "GetConfigurationNames")
        require(type(kind) is int and kind == 1 and type(count) is int and count == 1
                and isinstance(names, (tuple, list)) and list(names) == [binding.configuration]
                and before["configuration"] == binding.configuration and not before["modified"]
                and not before["editing"] and _same(app, foreground, document),
                "clean active single-configuration generated part required")
        selection = _com_value(document, "SelectionManager")
        selected = selection.GetSelectedObjectCount2(-1)
        require(type(selected) is int and selected == 0 and _running_command(app)["ui_active"] is False,
                "active command or selection is unsupported")
        check_target(expected_update_stamp)
        check_tree(app, document, binding)
        diagnose(app, document)
        groups = _edge_groups(binding)
        if len(groups) == 2:
            geometry, corners = observe_existing_pair(app, document, source)
        else:
            geometry = observe_fillet_geometry(app, document, source)
            corners = ((1, 1),)

        def guard(expected):
            current, current_edit, current_foreground = _state(app, document)
            require(current == expected and _same(app, edit, current_edit)
                    and _same(app, foreground, current_foreground),
                    f"fillet context changed (stamp {expected['update_stamp']} vs {current['update_stamp']})",
                    "DocumentUpdateConflict")
            check_target(expected["update_stamp"])

        # The lease remains mandatory at every boundary. Permit exactly the
        # transition caused by entering rollback, never a stamp read from an
        # untrusted intervening operation.
        live = dict(before, update_stamp=expected_update_stamp + 1)
        with access(feature, document, result, committing=True, guard=lambda: guard(before)) as data:
            guard(live)
            original, ordered = definition(app, document, data, source, binding, corners)
            result["before"] = dict(definition=original, geometry=geometry)
            get_radius, put_radius = call("DefaultRadius.QI", lambda: _radius_accessors(data))
            _verify_radius(call("DefaultRadius.before-set", get_radius), source, "typed preflight")
            guard(live)
            consume()
            result["ticket_consumed"] = True
            result["mutation"]["setter_attempted"] = True
            target_m = radius_mm / 1000
            require(call("set.DefaultRadius", lambda: put_radius(target_m)) is None,
                    "unexpected typed radius setter result", "FilletEditDefinitionMismatch")
            staged = call("DefaultRadius.after-set", get_radius)
            # SW 33.5 can expose the pre-commit value until ModifyDefinition.
            # Neither allowed observation establishes the committed radius.
            require(type(staged) is float and staged in (source / 1000, target_m),
                    "unknown radius immediately after setter", "FilletEditDefinitionMismatch")
            definition(app, document, data, source if staged == source / 1000 else radius_mm, binding, ordered)
            guard(live)
            result["mutation"]["commit_attempted"] = True
            returned = call("ModifyDefinition", lambda: feature.ModifyDefinition(data, document, _null_dispatch()))
            result["mutation"]["committed"] = returned is True
            require(returned is True, "commit uncertain; retain feature and do not retry", "FilletEditCommitUncertain")
        require(call("EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True,
                "edited fillet did not rebuild", "ModelInvalid")
        diagnose(app, document)
        check_tree(app, document, binding)
        rebuilt = _state(app, document)[0]
        require(rebuilt["update_stamp"] > live["update_stamp"] and rebuilt["modified"] is True
                and rebuilt == dict(before, modified=True, update_stamp=rebuilt["update_stamp"]),
                "unexpected state after fillet rebuild", "DocumentUpdateConflict")
        observing = dict(rebuilt, update_stamp=rebuilt["update_stamp"] + 1)
        restored = dict(rebuilt, update_stamp=rebuilt["update_stamp"] + 2)
        with access(feature, document, result, guard=lambda: guard(rebuilt)) as data:
            guard(observing)
            observed, _ = definition(app, document, data, radius_mm, binding, ordered)
            guard(observing)
        guard(restored)
        require(not result["cleanup_errors"], "postflight selection release failed", "FilletEditRestorationFailed")
        geometry_options = dict(paired=True, first_corner=ordered[0], second_corner=ordered[1]) if len(ordered) == 2 else {}
        geometry = observe_fillet_geometry(app, document, radius_mm, **geometry_options)
        guard(restored)
        result["after"] = dict(definition=observed, geometry=geometry)
    finally:
        primary = sys.exc_info()[1]
        if before is not None:
            try:
                after, current_edit, current_foreground = _state(app, document)
                count = _com_value(document, "SelectionManager").GetSelectedObjectCount2(-1)
                require(after["configuration"] == before["configuration"] and _same(app, edit, current_edit)
                        and _same(app, foreground, current_foreground)
                        and (not result["mutation"]["selection_access_attempted"] or type(count) is int and count == 0),
                        "document context was not restored", "FilletEditRestorationFailed")
                if not result["mutation"]["setter_attempted"]:
                    if after == before and result["rollback_restored"] is True and not result["cleanup_errors"]:
                        result["mutation"]["may_have_changed"] = False
                    else:
                        result["mutation"]["may_have_changed"] = True
                elif primary is None:
                    require(after == restored,
                            "successful edit must change stamp and dirty flag", "FilletEditRestorationFailed")
            except Exception as exc:
                result["mutation"]["may_have_changed"] = True
                result["cleanup_errors"].append(dict(stage="verify-restoration", error=str(exc)))
                if primary is None:
                    raise
            finally:
                if result["mutation"]["may_have_changed"] and not result["ticket_consumed"]:
                    consume()
                    result["ticket_consumed"] = True
