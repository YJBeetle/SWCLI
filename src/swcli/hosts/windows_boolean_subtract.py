"""B10 native candidate. The write gate is intentionally CLOSED until N0 review.

Read-only preparation is real native observation, not imported JSON authority.
The candidate call shape and rollback-domain readback below are NOT calibrated.
There is no protocol/environment override. Codex must review native evidence and
change this module before this build can mutate a SOLIDWORKS document.
"""
from dataclasses import dataclass

from .. import boolean_subtract as contract
from ..boolean_subtract import require, close
from .native_trace import native_call
from .windows import _com_value as read
from .windows_documents import _diagnose_features
from .windows_feature_depth import _controls, _running_command
from .windows_feature_inspection import _state, _same, _read_exact_extrusion
from .windows_sketch_inspection import _list_features
from .windows_entity_observation import _sequence, _integer, _identical, _geometry
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_multibody_references import observe_census, confirm_census, _members, _unique_index
from .windows_edge_geometry import observe_edge_geometry

CREATE_ENUM = 15902                 # swBodyOperationType_e.SWBODYCUT
DEFINITION_ENUM = 1                 # swCombineBodiesOperationType_e.Subtract
STAGE = "feature-subtract"


def require_native_calibration(app):
    # Do not accept a revision string, an environment flag, a caller-provided
    # certificate or an isolated-host assertion as missing native evidence.
    raise contract.SubtractError("SubtractNativeCalibrationRequired",
        "B10 native SAFEARRAY, rollback role identity and consumption are not calibrated; no write attempted")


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


def observe_operands(app, document, main_feature, tool_feature):
    """Bind explicit source features to their entire, distinct native bodies."""
    before, foreground = _idle(app, document)
    require(not _identical(app, main_feature, tool_feature), "main/tool source features must differ")
    features = tuple(_list_features(app, document))
    allowed = {"HistoryFolder", "CommentsFolder", "FavoriteFolder", "SelectionSetFolder", "SensorFolder",
               "DetailCabinet", "MaterialFolder", "SolidBodyFolder", "SurfaceBodyFolder", "EqnFolder",
               "OriginProfileFeature", "RefPlane", "ProfileFeature", "Boss", "Extrusion", "BaseBody"}
    require(all(read(feature, "GetTypeName2") in allowed for feature in features),
            "unreviewed feature family in the source tree")
    sources = tuple(f for f in features if read(f, "GetTypeName2") in ("Boss", "Extrusion", "BaseBody"))
    require(len(sources) == 2, "exactly two source extrusions are required")
    census = tuple(observe_census(app, document))
    require(len(census) == 2, "no spectator or hidden extra bodies are supported")
    extension = read(document, "Extension")
    bodies, references = [], []
    for feature, bounds, volume in ((main_feature, contract.MAIN_BOUNDS, contract.MAIN_VOLUME),
                                    (tool_feature, contract.TOOL_BOUNDS, contract.TOOL_VOLUME)):
        _unique_index(app, feature, sources, "source feature")
        _read_exact_extrusion(app, document, feature)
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
        require(_identical(app, old, new) and _identical(app, resolve_verified_reference(extension, ref), new),
                "role body identity changed", "SubtractTicketStale")
    confirm_census(app, original.census, current.census)
    return current


def _tool_array(tool):
    # Candidate only. N0 must verify this exact dispatch-array shape; never retry
    # with an alternate shape after an exception from InsertCombineFeature.
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, (tool,))


def observe_definition(app, document, feature, operands, cleanup_errors):
    from .windows_fillets import _null_dispatch
    require(read(feature, "GetTypeName2") == "CombineBodies", "native feature is not CombineBodies")
    definition = read(feature, "GetDefinition")
    require(definition is not None, "combine definition missing")
    primary = None
    try:
        # Release even after a false/raising AccessSelections: rollback may have started.
        require(native_call(STAGE, "AccessSelections", lambda: definition.AccessSelections(document, _null_dispatch())) is True,
                "combine selection access failed")
        operation = read(definition, "OperationType")
        require(type(operation) is int and operation == DEFINITION_ENUM, "wrong definition enum")
        tools = _sequence(read(definition, "BodiesToCombine"), "combine tools")
        require(len(tools) == 1, "definition tool count differs")
        extension = read(document, "Extension")
        for observed, ref, source in zip((read(definition, "MainBody"), tools[0]), operands.references, operands.features):
            resolved = resolve_verified_reference(extension, ref)
            require(_identical(app, observed, resolved), "rollback role reference mismatch")
            source_faces = _sequence(read(source, "GetFaces"), "rollback source faces")
            require(len(source_faces) == 6 and all(_identical(app, read(face, "GetBody"), observed) for face in source_faces),
                    "rollback source dependency mismatch")
    except Exception as error:
        primary = error
    finally:
        try:
            native_call(STAGE, "ReleaseSelectionAccess", lambda: read(definition, "ReleaseSelectionAccess"))
        except Exception as error:
            cleanup_errors.append(dict(type=type(error).__name__, message=str(error)))
    if primary is not None:
        raise primary
    require(not cleanup_errors, "selection access restoration failed")


def create_candidate(app, document, operands, *, commit, mutation, cleanup_errors, on_returned):
    """Real one-shot implementation, unreachable until source-reviewed calibration.

    Geometry below is bounded readback, not a general CSG equivalence proof or a
    substitute for the independently recorded B10 native B-rep/reopen oracle.
    """
    require_native_calibration(app)
    tools = _tool_array(operands.bodies[1])
    manager = read(document, "FeatureManager")
    require(manager is not None, "feature manager unavailable")
    revalidate(app, document, operands)
    commit()  # recheck lease/stamp/identity and irreversibly retire all old handles
    mutation.update(attempted=True, may_have_changed=True)
    feature = native_call(STAGE, "InsertCombineFeature", lambda:
                          manager.InsertCombineFeature(CREATE_ENUM, operands.bodies[0], tools))
    require(feature is not None, "InsertCombineFeature returned null", "SubtractCreationFailed")
    mutation["creation_returned"] = True
    on_returned(feature)
    observe_definition(app, document, feature, operands, cleanup_errors)
    require(native_call(STAGE, "EditRebuild3", lambda: read(document, "EditRebuild3")) is True,
            "combine rebuild failed", "SubtractVerificationFailed")
    diagnostics = _diagnose_features(document, 200)
    require(diagnostics["healthy"] is True and diagnostics["truncated"] is False and
            diagnostics["issue_count"] == 0, "combine diagnostics are unhealthy or incomplete")
    solids = _sequence(document.GetBodies2(0, False), "final solids")
    require(len(solids) == 1 and not _sequence(document.GetBodies2(1, False), "final sheets"),
            "tools were not consumed into one active result")
    body, = solids
    require(read(body, "Visible") is True, "result body hidden")
    from .windows_multibody_references import BodyCensus
    row = BodyCensus(body, _members(app, body, "Face", 10), _members(app, body, "Edge", 24))
    _shape(app, row, contract.RESULT_FACES, contract.RESULT_EDGES)
    _properties(body, contract.RESULT_VOLUME, 3984., (121/6, 91/6, 5.))
    state, active = _idle(app, document)
    require(state["configuration"] == operands.state["configuration"] and
            state["update_stamp"] != operands.state["update_stamp"] and state["modified"] is True,
            "combine final context differs")
    live = tuple(_list_features(app, document))
    for source in (*operands.features, feature):
        _unique_index(app, source, live, "retained source or combine feature")
    return feature, state["update_stamp"]
