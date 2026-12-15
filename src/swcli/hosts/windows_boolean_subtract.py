"""B10 fixed-box adapter. Public writes stay closed pending supervised SDK qualification.

No environment, request, witness file or caller-provided switch grants admission.
"""
from dataclasses import dataclass

from .. import boolean_subtract as contract
from ..boolean_subtract import require, close
from .native_trace import native_call
from .windows import _com_value as read
from .windows_documents import _diagnose_features
from .windows_feature_depth import _controls, _running_command
from .windows_feature_inspection import _state, _same, _read_exact_extrusion
from .windows_sketch_inspection import _list_features, _feature_id
from .windows_sketches import _features
from .windows_feature_depth_profiles import _profile
from .windows_part_template import _TEMPLATE, check_controls
from .windows_entity_observation import _sequence, _integer, _identical, _geometry
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_multibody_references import (
    BodyCensus, observe_census, confirm_census, _members, _unique_index,
)
from .windows_edge_geometry import observe_edge_geometry

CREATE_ENUM = 15902                 # swBodyOperationType_e.SWBODYCUT
DEFINITION_ENUM = 1                 # swCombineBodiesOperationType_e.Subtract
STAGE = "feature-subtract"
_MANAGER = "{6B39655E-381B-4BD0-89F5-640D48593F15}"
_DEFINITION = "{526D5A18-6855-411A-9003-7345DD56E5E3}"


def require_native_calibration(app):
    # Do not accept a revision string, an environment flag, a caller-provided
    # certificate or an isolated-host assertion as missing native evidence.
    raise contract.SubtractError("SubtractNativeCalibrationRequired",
        "B10 public SDK creation is not qualified; no write attempted")


@dataclass(frozen=True)
class Operands:
    state: dict
    census: tuple
    bodies: tuple
    references: tuple
    features: tuple
    foreground: object


def _idle(app, document):
    state, edit, foreground = _state(app, document)
    require(_integer(read(document, "GetType"), "GetType") == 1 and
            not state["editing"] and _same(app, document, foreground), "an active idle part is required")
    require(read(document, "IsOpenedReadOnly") is False and read(document, "IsOpenedViewOnly") is False,
            "part must be writable")
    require(_integer(read(document, "GetConfigurationCount"), "GetConfigurationCount") == 1 and
            _sequence(read(document, "GetConfigurationNames"), "configuration names") == (state["configuration"],),
            "exactly one configuration is required")
    require(_running_command(app)["ui_active"] is False, "finish the existing native command")
    count = read(document, "SelectionManager").GetSelectedObjectCount2(-1)
    require(type(count) is int and count == 0, "selection must already be empty")
    return state, foreground


def _properties(body, volume, area, center):
    values = body.GetMassProperties(1.)
    require(isinstance(values, (list, tuple)) and len(values) == 12, "mass property array incomplete")
    require(all(type(v) in (int, float) for v in values[:5]), "native mass properties are not numbers")
    require(close(values[3] * 1e9, volume) and close(values[4] * 1e6, area) and
            all(close(values[i] * 1000, center[i], 1e-6) for i in range(3)),
            "volume, area or centroid is outside the fixed fixture")


def _edge_points(edge):
    row = observe_edge_geometry(edge)
    require(row["curve_kind"] == "line" and row["curve_geometry"]["available"] is True,
            "only analytic line edges are admitted")
    points = row["parameter_data"]
    return points["start_point_mm"], points["end_point_mm"]


def _edge_matches(actual, expected):
    def ordered(a, b):
        return all(close(x, y, 1e-6) for ap, bp in zip(a, b) for x, y in zip(ap, bp))
    return ordered(actual, expected) or ordered(actual[::-1], expected)


def _shape(app, row, faces, edges):
    geometries = [_geometry(face) for face in row.faces]
    def matches(observed, expected):
        axis, sign, position, area = expected
        plane = observed.get("surface_geometry", {}).get("plane", {})
        normal, point = plane.get("outward_normal"), plane.get("point_mm")
        return (observed.get("surface_kind") == "plane" and close(observed.get("area_mm2"), area) and
                isinstance(normal, (tuple, list)) and isinstance(point, (tuple, list)) and
                len(normal) == len(point) == 3 and close(point[axis], position, 1e-6) and
                all(close(value, sign if i == axis else 0, 1e-6) for i, value in enumerate(normal)))
    # Keep B10's analytic tolerances; shell's looser plane tolerance is not authority.
    require(len(geometries) == len(faces) and
            all(sum(matches(observed, expected) for observed in geometries) == 1 for expected in faces),
            "complete planar face set differs from the fixture")
    locations = [_edge_points(edge) for edge in row.edges]
    require(len(locations) == len(edges) and
            all(sum(_edge_matches(location, expected) for location in locations) == 1 for expected in edges),
            "complete edge endpoints differ from the fixture")
    for face in row.faces:
        count = read(face, "GetLoopCount")
        expected = 2 if len(faces) == 10 and abs(_geometry(face)["surface_geometry"]["plane"]["outward_normal"][2]) > .9 else 1
        require(type(count) is int and count == expected, "face trimming loop count differs")


# Positions in the depth-first expansion, excluding annotations, lights and
# the table. GetNextFeature sees only roots. Absorbed sketches appear twice
# in traversal but must each represent exactly one live feature.
_ROOT_INDICES = (*range(6), 9, 10, *range(16, 26))


def _same_both(app, a, b):
    forward = _identical(app, a, b)
    require(forward == _identical(app, b, a), "asymmetric native identity")
    return forward


def _fixture_tree(app, document, main, tool):
    rows = tuple((f, read(f, "GetTypeName2")) for f in _list_features(app, document))
    kinds = tuple(kind for _, kind in rows)
    require(kinds[:len(_TEMPLATE)] == _TEMPLATE, "unrecognized B10 standard part template")
    tail = kinds[len(_TEMPLATE):]
    # SW 33.5 can display the second boss as ICE. Only the tool slot
    # may use the alias, and its native type must still be a boss.
    if tail == ("ProfileFeature", "Extrusion", "ProfileFeature", "ICE"):
        underlying = read(rows[-1][0], "GetTypeName")
        require(underlying in ("Boss", "Extrusion"), "ICE is not an extrusion")
        tail = (*tail[:-1], underlying)
    require(tail in (("ProfileFeature", "Extrusion", "ProfileFeature", "Boss"),
                     ("ProfileFeature", "Extrusion", "ProfileFeature", "Extrusion")),
            "expected exactly two sketch/boss pairs")
    roots = tuple(_features(document))
    indices = (*_ROOT_INDICES, *range(len(_TEMPLATE), len(rows)))
    require(len(roots) == len(indices) and all(
        read(root, "GetTypeName2") == kinds[i] and _same_both(app, root, rows[i][0])
        for root, i in zip(roots, indices)), "root and expanded feature identities differ")
    check_controls(app, document, rows, read=read, require=require, identical=_identical)
    sources = (rows[-3][0], rows[-1][0])
    for role, boss, sketch in zip((main, tool), sources, (rows[-4][0], rows[-2][0])):
        require(_same_both(app, role, boss), "source role does not match feature order")
        child = read(boss, "GetFirstSubFeature")
        require(_same_both(app, child, sketch) and _same_both(app, read(child, "GetOwnerFeature"), boss)
                and read(child, "GetNextSubFeature") is None and read(child, "GetFirstSubFeature") is None,
                "source sketch ownership or absorption differs")
    return sources, (rows[-4][0], rows[-2][0])


def _check_box_profile(app, document, boss, sketch, bounds):
    data = _profile(app, document, boss)
    shape = data["geometry"]
    require(data["native_profile_id"] == _feature_id(sketch)
            and shape["kind"] == "rectangle" and data["segment_count"] == 4
            and shape["construction_segment_count"] == 0,
            "source has no exact four-line rectangle")
    frame = data["model_to_sketch_transform"]
    require(len(frame) == 16 and all(close(a, b, 1e-9) for a, b in zip(
        frame, (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1))),
        "source is not on the standard front frame")
    require(close(shape["width_mm"], bounds[3]-bounds[0])
            and close(shape["height_mm"], bounds[4]-bounds[1])
            and all(close(shape["center_mm"][axis], value) for axis, value in zip(
                "xyz", ((bounds[0]+bounds[3])/2, (bounds[1]+bounds[4])/2, 0))),
            "source rectangle position or dimensions differ")


def _check_source(app, document, feature, *, main):
    detail, definition = _read_exact_extrusion(app, document, feature)
    d = detail["definition"]
    require(detail["feature"]["kind"] == "boss-extrude" and d["merge"] is main
            and d["both_directions"] is (not main) and d["reverse_direction"] is False
            and d["thin"] is False and d["from_type"] == d["end_condition"] == 0
            and d["forward_draft"] is False and d["reverse_draft"] is False
            and close(d["depth_mm"], 10 if main else 12, 1e-6), "source definition mismatch")
    if not main:
        end = native_call(STAGE, "GetEndCondition", lambda: definition.GetEndCondition(False))
        depth = native_call(STAGE, "GetDepth", lambda: definition.GetDepth(False))
        require(type(end) is int and end == 0 and close(depth, .002, 1e-9),
                "tool must extend 2 mm behind the front plane")


def observe_operands(app, document, main_feature, tool_feature):
    """Bind explicit source features to their entire, distinct native bodies."""
    before, foreground = _idle(app, document)
    require(not _identical(app, main_feature, tool_feature), "main/tool source features must differ")
    sources, profiles = _fixture_tree(app, document, main_feature, tool_feature)
    census = tuple(observe_census(app, document))
    require(len(census) == 2, "no spectator or hidden extra bodies are supported")
    extension = read(document, "Extension")
    bodies, references = [], []
    for feature, bounds, volume in ((main_feature, contract.MAIN_BOUNDS, contract.MAIN_VOLUME),
                                    (tool_feature, contract.TOOL_BOUNDS, contract.TOOL_VOLUME)):
        index = _unique_index(app, feature, sources, "source feature")
        _check_box_profile(app, document, feature, profiles[index], bounds)
        _check_source(app, document, feature, main=index == 0)
        controls = _controls(app, document, feature)
        require(not any(controls[k] for k in ("has_design_table", "equation_count", "read_only", "view_only",
                                               "suppressed", "frozen", "rolled_back")), "source controls are unsupported")
        feature_faces = _sequence(read(feature, "GetFaces"), "source faces")
        require(len(feature_faces) == 6, "source feature must own all six box faces")
        body = read(feature_faces[0], "GetBody")
        row = census[_unique_index(app, body, [r.body for r in census], "source body")]
        require(len(row.faces) == 6 and read(body, "Visible") is True, "hidden or non-box source body")
        indices = [_unique_index(app, face, row.faces, "source face") for face in feature_faces]
        require(len(set(indices)) == 6, "source feature does not own the complete body")
        require(all(_identical(app, read(face, "GetBody"), body) for face in feature_faces), "source spans bodies")
        faces = contract.box_faces(bounds)
        _shape(app, row, faces, contract.box_edges(bounds))
        _properties(body, volume, sum(f[3] for f in faces), tuple((bounds[i] + bounds[i+3]) / 2 for i in range(3)))
        bodies.append(body)
        references.append(capture_verified_reference(app, extension, body))
    require(not _identical(app, *bodies) and references[0] != references[1], "ambiguous role bindings")
    confirm_census(app, census, observe_census(app, document))
    after, active = _idle(app, document)
    require(before == after and _same(app, foreground, active), "preparation changed document state")
    return Operands(before, census, tuple(bodies), tuple(references), (main_feature, tool_feature), foreground)


def revalidate(app, document, original):
    current = observe_operands(app, document, *original.features)
    require(current.state == original.state and _same(app, current.foreground, original.foreground),
            "document scope changed", "SubtractTicketStale")
    extension = read(document, "Extension")
    for old, new, ref in zip(original.bodies, current.bodies, original.references):
        require(_same_both(app, old, new) and _same_both(app, resolve_verified_reference(extension, ref), new),
                "role body identity changed", "SubtractTicketStale")
    confirm_census(app, original.census, current.census)
    return current


def _tool_array(tool):
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, (tool,))


def _dispatch(obj, iid):
    import pythoncom
    from pywintypes import IID
    from win32com.client.dynamic import DumbDispatch

    raw = native_call(STAGE, "QueryInterface", lambda: obj._oleobj_.QueryInterface(
        IID(iid), pythoncom.IID_IDispatch))
    require(raw is not None, "required dispatch interface is unavailable")
    wrapped = DumbDispatch(raw)
    if iid == _MANAGER:
        wrapped._FlagAsMethod("InsertCombineFeature")
    else:
        wrapped._FlagAsMethod("AccessSelections")
        wrapped._FlagAsMethod("ReleaseSelectionAccess")
    return wrapped


def _verify_role(app, observed, source, resolved, solids, bounds):
    require(_same_both(app, observed, resolved), "rollback role reference mismatch")
    hits = [i for i, body in enumerate(solids) if _same_both(app, observed, body)]
    require(len(hits) == 1, "rollback body is absent or duplicated")
    row = BodyCensus(observed, _members(app, observed, "Face", 6), _members(app, observed, "Edge", 12))
    faces = _sequence(read(source, "GetFaces"), "rollback source faces")
    require(len(faces) == 6 and all(_same_both(app, read(f, "GetBody"), observed) for f in faces),
            "rollback source dependency mismatch")
    membership = [[i for i, candidate in enumerate(row.faces) if _same_both(app, f, candidate)]
                  for f in faces]
    require(sorted(membership) == [[i] for i in range(6)], "incomplete rollback face membership")
    _shape(app, row, contract.box_faces(bounds), contract.box_edges(bounds))
    if bounds == contract.MAIN_BOUNDS:
        _properties(observed, contract.MAIN_VOLUME, 3800., (20., 15., 5.))
    else:
        _properties(observed, contract.TOOL_VOLUME, 488., (16., 11., 5.))
    return hits[0]


def _expect_state(app, document, operands, delta):
    # On the unsaved result, insertion advances 5, access and release 1 each.
    # A reopened copy is a different observation domain and is not admitted.
    actual, _, foreground = _state(app, document)
    expected = dict(operands.state, modified=True, update_stamp=operands.state["update_stamp"] + delta)
    require(actual == expected and _same_both(app, foreground, operands.foreground)
            and read(document, "IsOpenedReadOnly") is False and read(document, "IsOpenedViewOnly") is False,
            "unexpected combine state or update stamp")
    return actual


def observe_definition(app, document, feature, operands, cleanup_errors):
    from .windows_fillets import _null_dispatch
    require(read(feature, "GetTypeName2") == "CombineBodies", "native feature is not CombineBodies")
    raw = read(feature, "GetDefinition")
    require(raw is not None, "combine definition missing")
    definition = _dispatch(raw, _DEFINITION)
    null = _null_dispatch()
    _expect_state(app, document, operands, 5)
    try:
        require(native_call(STAGE, "AccessSelections", lambda: definition.AccessSelections(document, null)) is True,
                "combine selection access failed")
        _expect_state(app, document, operands, 6)
        operation = read(definition, "OperationType")
        require(type(operation) is int and operation == DEFINITION_ENUM, "wrong definition enum")
        main = read(definition, "MainBody")
        tools = _sequence(read(definition, "BodiesToCombine"), "combine tools")
        require(main is not None and len(tools) == 1 and not _same_both(app, main, tools[0]),
                "missing, repeated or aliased operands")
        solids = _sequence(document.GetBodies2(0, False), "rollback solids")
        require(len(solids) == 2 and not _sequence(document.GetBodies2(1, False), "rollback sheets"),
                "unexpected rollback body census")
        extension = read(document, "Extension")
        seen = set()
        for i, (observed, bounds) in enumerate(((main, contract.MAIN_BOUNDS), (tools[0], contract.TOOL_BOUNDS))):
            resolved = resolve_verified_reference(extension, operands.references[i])
            seen.add(_verify_role(app, observed, operands.features[i], resolved, solids, bounds))
        require(len(seen) == 2, "ambiguous rollback roles")
        _expect_state(app, document, operands, 6)
    finally:
        # Failed/raising access can still have started rollback. Never retry.
        try:
            returned = native_call(STAGE, "ReleaseSelectionAccess", lambda: read(definition, "ReleaseSelectionAccess"))
            require(returned is None, "unexpected release result")
            _expect_state(app, document, operands, 7)
            require(read(feature, "IsRolledBack") is False, "feature remains rolled back")
        except Exception as error:
            cleanup_errors.append(dict(type=type(error).__name__, message=str(error)))
    require(not cleanup_errors, "selection access restoration failed")


def _result_body(document):
    solids = _sequence(document.GetBodies2(0, False), "result solids")
    require(len(solids) == 1 and not _sequence(document.GetBodies2(1, False), "result sheets"),
            "tools were not consumed into one active result")
    body, = solids
    require(read(body, "Visible") is True, "result body hidden")
    _properties(body, contract.RESULT_VOLUME, 3984., (121/6, 91/6, 5.))
    return body


def create_candidate(app, document, operands, *, commit, mutation, cleanup_errors, on_returned):
    """One shot on the verified two-box fixture. No public admission yet."""
    require_native_calibration(app)
    tools = _tool_array(operands.bodies[1])
    require(type(tools.varianttype) is int and tools.varianttype == 0x2009, "wrong dispatch SAFEARRAY type")
    rows = _sequence(tools.value, "tool array")
    require(len(rows) == 1 and _same_both(app, rows[0], operands.bodies[1]), "tool array role changed")
    manager = _dispatch(read(document, "FeatureManager"), _MANAGER)
    extension = read(document, "Extension")
    refs = [capture_verified_reference(app, extension, item) for item in operands.features]
    require(len(set([*refs, *operands.references])) == 4, "ambiguous source references")
    commit()  # final native revalidation and irrevocable ticket retirement
    mutation.update(attempted=True, may_have_changed=True)
    feature = native_call(STAGE, "InsertCombineFeature", lambda:
                          manager.InsertCombineFeature(CREATE_ENUM, operands.bodies[0], tools))
    require(feature is not None, "InsertCombineFeature returned null", "SubtractCreationFailed")
    mutation["creation_returned"] = True
    on_returned(feature)
    _expect_state(app, document, operands, 5)
    refs.append(capture_verified_reference(app, extension, feature))
    require(len(set([*refs, *operands.references])) == 5, "ambiguous result reference")
    _result_body(document)
    observe_definition(app, document, feature, operands, cleanup_errors)
    require(_idle(app, document)[0] == _expect_state(app, document, operands, 7), "restored context differs")
    require(native_call(STAGE, "EditRebuild3", lambda: read(document, "EditRebuild3")) is True,
            "combine rebuild failed", "SubtractVerificationFailed")
    _expect_state(app, document, operands, 7)
    diagnostics = _diagnose_features(document, 200)
    require(diagnostics["healthy"] is True and diagnostics["truncated"] is False and
            diagnostics["issue_count"] == 0, "combine diagnostics are unhealthy or incomplete")
    body = _result_body(document)
    row = BodyCensus(body, _members(app, body, "Face", 10), _members(app, body, "Edge", 24))
    _shape(app, row, contract.RESULT_FACES, contract.RESULT_EDGES)
    live = tuple(_list_features(app, document))
    models = [f for f in live if read(f, "GetTypeName2") in ("CombineBodies", "Extrusion", "Boss", "ICE")]
    require(len(models) == 3 and sum(read(f, "GetTypeName2") == "CombineBodies" for f in models) == 1,
            "unexpected retained feature set")
    for item, ref in zip((*operands.features, feature), refs):
        resolved = resolve_verified_reference(extension, ref)
        require(_same_both(app, item, resolved) and sum(_same_both(app, item, f) for f in models) == 1,
                "source or result identity changed")
    final = _expect_state(app, document, operands, 7)
    require(_idle(app, document)[0] == final, "final context differs")
    return feature, final["update_stamp"]
