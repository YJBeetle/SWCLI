"""Stage and create one aligned standard mate in the active writable assembly."""
import math

from . import windows_assembly_mates as native
from .native_trace import native_call
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command

STAGE = "assembly-mate-create"
TYPES = {"coincident": (0, "plane", "ICoincidentMateFeatureData"),
         "concentric": (1, "cylinder", "IConcentricMateFeatureData")}


def census_value(inventory):
    raw = inventory.census.value
    return {key: raw[key] for key in ("assembly", "components", "face_count", "all_faces_observed")}


def _geometry_check(inventory, mate):
    components = inventory.census.value["components"]
    surface = TYPES[mate["kind"]][1]
    coordinates = []
    for component, end in zip(components, mate["endpoints"]):
        native.require(component["name"] == end["component_name"], "mate endpoint order changed")
        geometry = component["faces"][end["face_index"]]["geometry"]["surface_geometry"][surface]
        if surface == "plane":
            point, direction = geometry["point_mm"], geometry["surface_normal"]
        else:
            point, direction = geometry["axis_point_mm"], geometry["axis_direction"]
        pose = component["transform"]
        rotated_point = [sum(point[j] * pose[j * 3 + i] for j in range(3)) for i in range(3)]
        rotated_direction = [sum(direction[j] * pose[j * 3 + i] for j in range(3)) for i in range(3)]
        coordinates.append(([p + pose[9+i] * 1000 for i, p in enumerate(rotated_point)], rotated_direction))

    (origin, axis), (other_origin, other_axis) = coordinates
    delta = [a - b for a, b in zip(origin, other_origin)]
    axial = sum(a * b for a, b in zip(delta, axis))
    error = abs(axial) if surface == "plane" else math.hypot(
        *(a - axial * b for a, b in zip(delta, axis))
    )
    parallel = abs(1 - abs(sum(a * b for a, b in zip(axis, other_axis))))
    native.require(error <= 1e-5 and parallel <= 1e-8, "mate geometry did not solve", "MateSolveFailed")


def _root_health(document):
    report = native_call(STAGE, "Assembly.root-diagnostics", lambda: _diagnose_features(document, native.MAX_FEATURES))
    native.require(report["healthy"] is True and report["truncated"] is False
                   and report["scanned_feature_count"] > 0, "assembly root diagnostics failed", "MateSolveFailed")


def _stage(app, document, kind, faces):
    code, _, interface = TYPES[kind]
    data = native.read(document, "CreateMateData", code)
    native.require(data is not None, "CreateMateData returned no definition", "MateCreationFailed")
    data = native.OfficialInterfaces(app).bind_dispatch(data, interface)
    stage_entities(data, faces, stage=STAGE)
    native_call(STAGE, "MateFeatureData.MateAlignment.set", lambda: setattr(data, "MateAlignment", 0))
    if kind == "concentric":
        native_call(STAGE, "ConcentricMateFeatureData.LockRotation.set", lambda: setattr(data, "LockRotation", False))
        native.require(native.read(data, "LockRotation") is False, "staged rotation lock differs")
    native.require(native.integer(native.read(data, "MateAlignment"), "staged mate alignment") == 0,
                   "staged alignment differs")
    verify_staged_entities(app, data, faces)
    return data


def stage_entities(data, faces, *, stage):
    import pythoncom
    from win32com.client import VARIANT

    entities = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, faces)
    native_call(stage, "MateFeatureData.EntitiesToMate.set", lambda: setattr(data, "EntitiesToMate", entities))


def verify_staged_entities(app, data, faces):
    staged = native.sequence(native.read(data, "EntitiesToMate"), "staged mate faces", 2)
    native.require(len(staged) == 2 and all(native.same(app, a, b) for a, b in zip(staged, faces)),
                   "staged faces differ from the assembly-context endpoints")


def _bindings(inventory, indices, surface):
    selected = []
    offset = 0
    for component, index in zip(inventory.census.value["components"], indices):
        faces = component["faces"]
        native.require(index < len(faces) and faces[index]["geometry"]["surface_kind"] == surface,
                       "face index is missing or has the wrong analytic surface", "MateTargetMismatch")
        selected.append(inventory.census.bindings[offset + index].resolved)
        offset += len(faces)
    return tuple(selected)


def verify_assembly_change(app, before, after):
    native.require(after.assembly["modified"] is True and
                   after.assembly["update_stamp"] != before.assembly["update_stamp"] and
                   all(after.assembly[key] == before.assembly[key] for key in ("path", "configuration")),
                   "assembly state did not reflect exactly the requested edit", "MateVerificationFailed")
    for previous, current in zip(before.components, after.components):
        native.require(native.same(app, previous.native, current.native) and native.same(app, previous.source, current.source),
                       "component or source native identity changed", "MateVerificationFailed")
        invariant = previous.facts.keys() - (set() if previous.facts["fixed"] else {"pose"})
        native.require(all(previous.facts[key] == current.facts[key] for key in invariant),
                       "fixed pose, component scope or source state changed", "MateVerificationFailed")
    native.require(len(before.census.bindings) == len(after.census.bindings), "face count changed", "MateVerificationFailed")
    for old, new in zip(before.census.bindings, after.census.bindings):
        native.require(native.same(app, old.component, new.component) and native.same(app, old.source, new.source),
                       "source face census changed during solve", "MateVerificationFailed")
    for old, new in zip(before.census.value["components"], after.census.value["components"]):
        native.require([row["geometry"] for row in old["faces"]] == [row["geometry"] for row in new["faces"]],
                       "source face geometry changed during solve", "MateVerificationFailed")



def _verify_create(app, before, after, created, kind, indices):
    verify_assembly_change(app, before, after)
    native.require(len(after.tree) == len(before.tree) + 1, "MateGroup did not gain exactly one feature", "MateVerificationFailed")
    inserted = native.unique_index(app, created, after.tree, "returned mate feature")
    occupied = {inserted}
    for feature, old in zip(before.tree, before.mates):
        index = native.unique_index(app, feature, after.tree, "prior mate feature")
        row = after.mates[index]
        native.require(index not in occupied and all(row[key] == old[key] for key in ("name", "kind", "alignment", "endpoints")),
                       "an existing mate changed", "MateVerificationFailed")
        occupied.add(index)
    row = after.mates[inserted]
    endpoints = [(end["component_name"], end["face_index"]) for end in row["endpoints"]]
    native.require(row["kind"] == kind and endpoints == list(zip(
        (component.facts["name"] for component in after.components), indices)),
        "native mate has a different type or endpoint", "MateVerificationFailed")
    for mate in after.mates:
        _geometry_check(after, mate)
    return row


def create(app, document, before, *, kind, indices, inspect_again, commit, mutation):
    """The draft is detached; mark possible modification immediately before CreateMate."""
    native.require(not before.mates or ([mate["kind"] for mate in before.mates] == ["coincident"]
                   and kind == "concentric"), "this scope permits a first mate or concentric after one coincident",
                   "UnsupportedAssemblyMateScope")
    for mate in before.mates:
        _geometry_check(before, mate)
    _root_health(document)
    native.require(_running_command(app)["ui_active"] is False, "native UI command is active", "CommandInProgress")
    surface = TYPES[kind][1]
    faces = _bindings(before, indices, surface)
    data = _stage(app, document, kind, faces)
    current = inspect_again()
    native.require(all(native.same(app, a, b) for a, b in zip(faces, _bindings(current, indices, surface))),
                   "staged face identity changed before commit", "AssemblyMateStale")
    current.verify_context()
    native.require(_running_command(app)["ui_active"] is False, "native UI command is active", "CommandInProgress")
    commit()
    mutation.update(attempted=True, may_have_changed=True)
    created = native.read(document, "CreateMate", data)
    native.require(created is not None, "CreateMate returned no feature", "MateCreationFailed")
    mutation["creation_returned"] = True
    native.require(native.read(document, "EditRebuild3") is True, "native mate rebuild failed", "MateSolveFailed")
    stamp = native.integer(native.read(document, "GetUpdateStamp"), "post-create stamp")
    after = inspect_again(stamp)
    mate = _verify_create(app, before, after, created, kind, indices)
    _root_health(document)
    return after, mate
