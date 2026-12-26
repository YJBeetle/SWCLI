"""Stage and create one standard mate in the active writable assembly."""
import math

from ..assembly_mate_contracts import ANGLE_SOLVE_TOLERANCE_DEG
from . import windows_assembly_mates as native
from .windows_assembly_guide import check_guide, signed_gap
from .native_trace import native_call
from .windows_assembly_mate_geometry import (
    LINEAR_TOLERANCE_MM, PARALLEL_TOLERANCE, separation, signed_plane_angle,
)
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command

STAGE = "assembly-mate-create"
TYPES = {"coincident": (0, "plane", "ICoincidentMateFeatureData"),
         "concentric": (1, "cylinder", "IConcentricMateFeatureData"),
         "distance": (5, "plane", "IDistanceMateFeatureData"),
         "angle": (6, "plane", "IAngleMateFeatureData"),
         "parallel": (3, "plane", "IParallelMateFeatureData")}


def census_value(inventory):
    raw = inventory.census.value
    return {key: raw[key] for key in ("assembly", "components", "face_count", "all_faces_observed")}


def _geometry_check(inventory, mate):
    if mate["kind"] in ("angle", "parallel"):
        # The authoritative inventory has already checked the geometry for angle and parallel mates.
        return
    surface = TYPES[mate["kind"]][1]
    gap, parallel = separation(inventory.census.value["components"], mate["endpoints"], surface)
    expected = mate.get("distance_mm", 0)
    native.require(abs(gap - expected) <= LINEAR_TOLERANCE_MM and parallel <= PARALLEL_TOLERANCE,
                   "mate geometry did not solve", "MateSolveFailed")


def verify_rebuild_target(app, document, previous, verify_lease, *, configuration_ids=None):
    """Recheck the live assembly after a native write, before issuing another one."""
    native.require_active_assembly(app, document, stage=native.STAGE)
    # The mate operation may itself change the stamp, dirty flag and rebuild
    # requirement. The full pre-write inventory no longer describes this state.
    if configuration_ids is None:
        current = native.require_writable_assembly(document, allow_modified=True)
    else:
        # Named suppression is the only supported two-configuration write.
        def read_active(doc):
            active, ids = native.read_configurations(doc)
            native.require(ids == configuration_ids, "assembly configurations changed before rebuild",
                           "AssemblyMateStale")
            return active
        current = native.require_writable_assembly(document, allow_modified=True, configuration_reader=read_active)
    native.require(all(current[key] == previous[key] for key in ("path", "configuration")),
                   "assembly path or configuration changed before rebuild", "AssemblyMateStale")
    component = native.read(document, "GetEditTargetComponent")
    native.require((component is None or native.read(component, "IsRoot") is True)
                   and native.same(app, native.read(document, "GetEditTarget"), document),
                   "assembly edit target changed before rebuild", "AssemblyMateStale")
    # Empty selection is checked by both inventories. Never change a transient
    # native selection to make the assembly pass either check.
    native.require(_running_command(app)["ui_active"] is False,
                   "native UI command active before rebuild", "CommandInProgress")
    verify_lease()
    native.require(native.same(app, native.read(app, "ActiveDoc"), document),
                   "active assembly changed before rebuild", "AssemblyNotActive")


def _root_health(document):
    report = native_call(STAGE, "Assembly.root-diagnostics", lambda: _diagnose_features(document, native.MAX_FEATURES))
    native.require(report["healthy"] is True and report["truncated"] is False
                   and report["scanned_feature_count"] > 0, "assembly root diagnostics failed", "MateSolveFailed")


def _stage(app, document, kind, faces, distance_mm, angle_deg, reference, alignment=0):
    code, _, interface = TYPES[kind]
    data = native.read(document, "CreateMateData", code)
    native.require(data is not None, "CreateMateData returned no definition", "MateCreationFailed")
    data = native.OfficialInterfaces(app).bind_dispatch(data, interface)
    stage_entities(data, faces, stage=STAGE)
    native_call(STAGE, "MateFeatureData.MateAlignment.set", lambda: setattr(data, "MateAlignment", alignment))
    if kind == "concentric":
        native_call(STAGE, "ConcentricMateFeatureData.LockRotation.set", lambda: setattr(data, "LockRotation", False))
        native.require(native.read(data, "LockRotation") is False, "staged rotation lock differs")
    if kind == "distance":
        for field, value in (("IsAdvancedMate", False), ("FlipDimension", False), ("Distance", distance_mm / 1000)):
            native_call(STAGE, "DistanceMateFeatureData." + field + ".set",
                        lambda: setattr(data, field, value))
        native.require(abs(native.distance_value(data) - distance_mm) <= LINEAR_TOLERANCE_MM,
                       "staged distance differs", "MateTargetMismatch")
    if kind == "angle":
        for field, value in (("IsAdvancedMate", False), ("FlipDimension", False),
                             ("Angle", math.radians(angle_deg)), ("ReferenceEntity", reference)):
            native_call(STAGE, "AngleMateFeatureData." + field + ".set",
                        lambda: setattr(data, field, value))
        native.require(abs(native.angle_value(data) - angle_deg) <= ANGLE_SOLVE_TOLERANCE_DEG,
                       "staged angle differs", "MateTargetMismatch")
        returned = native.read(data, "ReferenceEntity")
        native.require(returned is not None and native.same(app, returned, reference),
                       "staged angle direction reference differs", "MateTargetMismatch")
    native.require(native.integer(native.read(data, "MateAlignment"), "staged mate alignment") == alignment,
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


def _verify_create(app, before, after, created, kind, indices, distance_mm, angle_deg, reference_index):
    verify_assembly_change(app, before, after)
    native.require(len(after.tree) == len(before.tree) + 1, "MateGroup did not gain exactly one feature", "MateVerificationFailed")
    inserted = native.unique_index(app, created, after.tree, "returned mate feature")
    occupied = {inserted}
    for feature, old in zip(before.tree, before.mates):
        index = native.unique_index(app, feature, after.tree, "prior mate feature")
        row = after.mates[index]
        native.require(index not in occupied and all(row[key] == old[key] for key in ("name", "kind", "alignment", "endpoints")),
                       "an existing mate changed", "MateVerificationFailed")
        if old["kind"] == "distance":
            check_guide(app, after, row, indices)
            native.require(abs(row["distance_mm"]-old["distance_mm"]) <= LINEAR_TOLERANCE_MM and
                           abs(signed_gap(before.census.value["components"], old["endpoints"]) -
                               signed_gap(after.census.value["components"], row["endpoints"])) <= LINEAR_TOLERANCE_MM,
                           "guide creation changed signed distance", "MateVerificationFailed")
        occupied.add(index)
    row = after.mates[inserted]
    endpoints = [(end["component_name"], end["face_index"]) for end in row["endpoints"]]
    native.require(row["kind"] == kind and endpoints == list(zip(
        (component.facts["name"] for component in after.components), indices)),
        "native mate has a different type or endpoint", "MateVerificationFailed")
    if kind == "distance":
        native.require(abs(row["distance_mm"] - distance_mm) <= LINEAR_TOLERANCE_MM,
                       "created distance differs from request", "MateVerificationFailed")
    if kind == "angle":
        native.require(abs(row["angle_deg"] - angle_deg) <= ANGLE_SOLVE_TOLERANCE_DEG
                       and row["direction_reference"]["face_index"] == reference_index,
                       "created angle or fixed direction reference differs from request", "MateVerificationFailed")
    for mate in after.mates:
        _geometry_check(after, mate)
    return row


def create(app, document, before, *, kind, indices, inspect_again, commit, mutation, verify_lease,
           distance_mm=None, angle_deg=None, reference_index=None, alignment="aligned"):
    """The draft is detached; mark possible modification immediately before CreateMate."""
    reverse = alignment == "anti-aligned"
    native.require(alignment == "aligned" or (reverse and kind == "concentric" and not before.mates),
                   "reversed concentric requires an empty MateGroup", "UnsupportedAssemblyMateScope")
    native.require(not before.mates or ([mate["kind"] for mate in before.mates] in (["coincident"], ["distance"])
                   and kind == "concentric"), "this scope permits a first mate or concentric after one coincident or distance",
                   "UnsupportedAssemblyMateScope")
    for mate in before.mates:
        _geometry_check(before, mate)
    _root_health(document)
    native.require(_running_command(app)["ui_active"] is False, "native UI command is active", "CommandInProgress")
    surface = TYPES[kind][1]
    faces = _bindings(before, indices, surface)
    if before.mates and before.mates[0]["kind"] == "distance":
        check_guide(app, before, before.mates[0], indices)
        gap = signed_gap(before.census.value["components"], before.mates[0]["endpoints"])
        native.require(abs(abs(gap)-before.mates[0]["distance_mm"]) <= LINEAR_TOLERANCE_MM,
                       "initial guide distance differs from its signed gap", "MateSolveFailed")
    reference = None
    if kind == "angle":
        reference, = _bindings(before, (reference_index,), "plane")
        native.require(reference_index != indices[0], "angle direction reference must be distinct", "MateTargetMismatch")
        initial_angle, axial = signed_plane_angle(before.census.value["components"], indices, reference_index)
        native.require(axial <= PARALLEL_TOLERANCE and 1 <= initial_angle <= 179,
                       "initial planes do not define the positive side of the fixed direction reference",
                       "MateTargetMismatch")
    if reverse:
        from ..assembly_pose_profiles import rigid
        for item in before.components:
            rigid(item.facts["pose"])
        native.verify_cylinder_source(app, before.components, before.census, indices)
    data = _stage(app, document, kind, faces, distance_mm, angle_deg, reference, int(reverse))
    current = inspect_again()
    if reverse:
        native.verify_cylinder_source(app, current.components, current.census, indices)
        native.require(not current.mates, "reversed draft requires an empty group", "AssemblyMateStale")
    if kind == "concentric":
        native.require(native.integer(native.read(data, "MateAlignment"), "alignment") == int(reverse)
                       and native.read(data, "LockRotation") is False, "concentric draft changed", "AssemblyMateStale")
        verify_staged_entities(app, data, faces)
    if reference is not None:
        current_reference, = _bindings(current, (reference_index,), "plane")
        native.require(native.same(app, reference, current_reference), "staged direction reference changed before commit",
                       "AssemblyMateStale")
    native.require(all(native.same(app, a, b) for a, b in zip(faces, _bindings(current, indices, surface))),
                   "staged face identity changed before commit", "AssemblyMateStale")
    current.verify_context()
    native.require(_running_command(app)["ui_active"] is False, "native UI command is active", "CommandInProgress")
    commit()
    mutation.update(attempted=True, may_have_changed=True)
    created = native.read(document, "CreateMate", data)
    native.require(created is not None, "CreateMate returned no feature", "MateCreationFailed")
    mutation["creation_returned"] = True
    verify_rebuild_target(app, document, current.assembly, verify_lease)
    native.require(native.read(document, "EditRebuild3") is True, "native mate rebuild failed", "MateSolveFailed")
    stamp = native.integer(native.read(document, "GetUpdateStamp"), "post-create stamp")
    after = inspect_again(stamp)
    mate = _verify_create(app, before, after, created, kind, indices, distance_mm, angle_deg, reference_index)
    native.require(mate["alignment"] == alignment, "created mate alignment differs", "MateVerificationFailed")
    _root_health(document)
    return after, mate
