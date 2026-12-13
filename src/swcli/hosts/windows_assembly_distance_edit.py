"""Distance-only candidate: consume before setter; one ModifyDefinition, no repair/save.

Uses the existing complete SP5 census and exact native identity checks. Native
marshalling, DOF and independent persistence acceptance still require Windows.
"""
import math

from .. import assembly_distance_edit_contracts as contract
from . import windows_assembly_mate_create as common
from . import windows_assembly_mate_mutation as mutation_helpers
from . import windows_assembly_mates as native
from .native_trace import native_call
from .windows_entity_references import _reference_bytes
from .windows_feature_selections import _null_dispatch

STAGE = "assembly-distance-edit"


def signed_gap(components, endpoints):
    """Rooted signed gap using unit outward normals; anti-parallel is not aligned."""
    planes = []
    native.require(len(components) == len(endpoints) == 2, "exactly two planar endpoints required")
    for component, end in zip(components, endpoints):
        native.require(component["name"] == end["component_name"], "endpoint owner order changed")
        plane = component["faces"][end["face_index"]]["geometry"]["surface_geometry"]["plane"]
        pose = component["transform"]
        normal, point = plane["outward_normal"], plane["point_mm"]
        native.require(len(normal) == len(point) == 3 and all(type(x) in (int, float) and math.isfinite(x)
                       for x in (*normal, *point)), "plane observation is unavailable")
        native.require(abs(sum(x*x for x in normal) - 1) <= 1e-8, "outward normal is not unit")
        rotate = lambda v: [sum(v[j] * pose[j*3+i] for j in range(3)) for i in range(3)]
        planes.append(([x + pose[9+i]*1000 for i, x in enumerate(rotate(point))], rotate(normal)))
    (point, normal), (other, other_normal) = planes
    native.require(abs(sum(a*b for a, b in zip(normal, other_normal)) - 1) <= 1e-8,
                   "distance edit requires co-oriented outward normals", "UnsupportedAssemblyMateScope")
    gap = sum((b-a)*n for a, b, n in zip(point, other, normal))
    native.require(math.isfinite(gap), "signed plane separation is unavailable")
    return gap


def _profile(app, inventory, mate_id, expected):
    native.require(len(inventory.mates) == len(inventory.tree) == 1,
                   "distance edit requires a single mate", "UnsupportedAssemblyMateScope")
    index, feature = mutation_helpers._target(inventory, mate_id)
    row = inventory.mates[index]
    native.require(row["kind"] == "distance" and row["alignment"] == "aligned"
                   and all(contract.close(row[key], expected) for key in ("distance_mm", "solved_distance_mm")),
                   "only the 7.5 to 10 mm distance profile is supported", "UnsupportedAssemblyMateScope")
    fixed, floating = inventory.components
    native.require(native.same(app, fixed.source, floating.source)
                   and fixed.facts["state"] == floating.facts["state"],
                   "distance edit requires the same source part and configuration", "UnsupportedAssemblyMateScope")
    indices = tuple(end["face_index"] for end in row["endpoints"])
    offset = len(inventory.census.value["components"][0]["faces"])
    native.require(native.same(app, inventory.census.bindings[indices[0]].source,
                               inventory.census.bindings[offset + indices[1]].source),
                   "distance endpoints must use the same source plane", "UnsupportedAssemblyMateScope")
    gap = signed_gap(inventory.census.value["components"], row["endpoints"])
    native.require(contract.close(abs(gap), expected), "signed gap differs from definition", "MateSolveFailed")
    return feature, row, indices, gap


def _definition(app, feature, inventory, row, indices, expected):
    data = native.read(feature, "GetDefinition")
    native.require(data is not None, "distance definition unavailable", "MateEditFailed")
    data = native.OfficialInterfaces(app).bind_dispatch(data, "IDistanceMateFeatureData")
    faces = _check_definition(app, data, inventory, indices, expected)
    return data, faces


def _check_definition(app, data, inventory, indices, expected):
    native.require(native.integer(native.read(data, "MateAlignment"), "distance alignment") == 0
                   and contract.close(native.distance_value(data), expected),
                   "distance definition differs from the bounded profile", "MateTargetMismatch")
    refs = native.sequence(native.read(data, "EntitiesToMate"), "distance definition endpoints", 2)
    native.require(len(refs) == 2, "distance definition needs exactly two entities", "MateTargetMismatch")
    faces = common._bindings(inventory, indices, "plane")
    owners = [component.native for component in inventory.components]
    seen = set()
    interfaces = native.OfficialInterfaces(app)
    for ref in refs:
        index = native.unique_index(app, ref, faces, "distance definition face")
        native.require(index not in seen, "distance definition aliases its two endpoints", "MateTargetMismatch")
        seen.add(index)
        owner = native.read(interfaces.bind(ref, "IEntity"), "GetComponent")
        native.require(owner is not None and native.unique_index(app, owner, owners, "distance face owner") == index,
                       "distance definition face owner differs", "MateTargetMismatch")
    return refs


def _anchors(app, document, inventory, feature, indices):
    interfaces = native.OfficialInterfaces(app)
    interfaces.check_resolver()
    extension = interfaces.bind(native.read(document, "Extension"), "IModelDocExtension")
    targets = (feature, *(component.native for component in inventory.components),
               *common._bindings(inventory, indices, "plane"))
    refs = tuple(_reference_bytes(native.read(extension, "GetPersistReference3", obj)) for obj in targets)
    native.require(len(set(refs)) == len(refs), "distance anchors alias", "AssemblyMateStale")
    _resolve_anchors(app, extension, refs, targets)
    return extension, refs


def _resolve_anchors(app, extension, refs, targets):
    for index, ref in enumerate(refs):
        obj = native._resolve(extension, ref, stage=STAGE)
        native.require(native.unique_index(app, obj, targets, "original distance anchor") == index,
                       "original distance anchor identity changed", "AssemblyMateStale")


def _health(document, inventory):
    import pythoncom
    from win32com.client import VARIANT

    common._root_health(document)
    # Do not coerce bool/float error codes or trust an unwritten warning output.
    for _, feature in inventory.features:
        warning = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, True)
        code = native.read(feature, "GetErrorCode2", warning)
        native.require(type(code) is int and code == 0 and warning.value is False,
                       "complete feature health is not strict native zero/false", "MateSolveFailed")


def edit(app, document, before, *, mate_id, distance_mm, inspect_again, commit, mutation, verify_lease):
    native.require(type(distance_mm) in (int, float) and distance_mm == contract.AFTER_MM,
                   "only distance_mm=10 is supported", "UnsupportedAssemblyMateScope")
    feature, prior, indices, before_gap = _profile(app, before, mate_id, contract.BEFORE_MM)
    _health(document, before)
    mutation_helpers._idle(app)
    # Reading definitions and capturing original references must not write anything.
    _definition(app, feature, before, prior, indices, contract.BEFORE_MM)
    extension, refs = _anchors(app, document, before, feature, indices)
    current, _, target = mutation_helpers._current(app, before, feature, mate_id, inspect_again)
    _, current_row, current_indices, gap = _profile(app, current, mate_id, contract.BEFORE_MM)
    native.require(current_row == prior and current_indices == indices and contract.close(gap, before_gap),
                   "distance profile changed during staging", "AssemblyMateStale")
    data, ordered_faces = _definition(app, target, current, current_row, indices, contract.BEFORE_MM)
    _resolve_anchors(app, extension, refs, (target, *(c.native for c in current.components),
                                         *common._bindings(current, indices, "plane")))
    no_component = _null_dispatch()
    _health(document, current)
    current.verify_context()
    mutation_helpers._idle(app)
    commit()
    # A property setter on an existing definition may itself mutate: consume and mark FIRST.
    mutation.update(attempted=True, may_have_changed=True)
    native_call(STAGE, "DistanceMateFeatureData.Distance.set", lambda: setattr(data, "Distance", distance_mm / 1000))
    staged = _check_definition(app, data, current, indices, contract.AFTER_MM)
    native.require(all(native.same(app, a, b) for a, b in zip(ordered_faces, staged)),
                   "distance setter changed endpoint order or identity", "MateVerificationFailed")
    # If the supposedly staged setter changes live state or loses the lease,
    # stop with a possible-write receipt rather than issuing a second write.
    current.verify_context()
    mutation_helpers._idle(app)
    verify_lease()
    returned = native_call(STAGE, "IFeature.ModifyDefinition", lambda: target.ModifyDefinition(data, document, no_component))
    native.require(returned is True, "ModifyDefinition did not return true", "MateEditFailed")
    mutation["native_succeeded"] = True
    native.require(native.read(document, "EditRebuild3") is True, "distance rebuild failed", "MateSolveFailed")
    stamp = native.integer(native.read(document, "GetUpdateStamp"), "distance post-edit stamp")
    after = inspect_again(stamp)
    common.verify_assembly_change(app, current, after)
    mutation_helpers._all_features(app, current, after, None)
    native.require(len(after.tree) == len(after.mates) == 1 and native.same(app, target, after.tree[0]),
                   "distance mate feature was replaced", "MateVerificationFailed")
    new = after.mates[0]
    _, _, new_indices, after_gap = _profile(app, after, new["mate_id"], contract.AFTER_MM)
    native.require(mutation_helpers._meaning(prior) == mutation_helpers._meaning(new)
                   and new_indices == indices and before_gap * after_gap > 0,
                   "distance edit changed endpoints or flipped the signed side", "MateVerificationFailed")
    # A value-only edit must not silently drift in the remaining free directions.
    # This observes one solved pose, NOT a measurement of the assembly's DOF.
    fixed, floating = current.census.value["components"]
    normal = fixed["faces"][indices[0]]["geometry"]["surface_geometry"]["plane"]["outward_normal"]
    pose = fixed["transform"]
    world_normal = [sum(normal[j] * pose[j*3+i] for j in range(3)) for i in range(3)]
    expected_pose = list(floating["transform"])
    for index in range(3):
        expected_pose[9+index] += world_normal[index] * (after_gap - before_gap) / 1000
    native.require(all(abs(a-b) <= 1e-10 for a, b in
                       zip(expected_pose, after.census.value["components"][1]["transform"])),
                   "distance edit changed orientation or drifted outside its normal translation", "MateVerificationFailed")
    _definition(app, after.tree[0], after, new, indices, contract.AFTER_MM)
    _resolve_anchors(app, extension, refs, (after.tree[0], *(c.native for c in after.components),
                                         *common._bindings(after, indices, "plane")))
    _health(document, after)
    return after, new, contract.evidence(before_gap, after_gap)
