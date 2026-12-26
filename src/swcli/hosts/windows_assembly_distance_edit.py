"""Distance-only candidate: consume before setter; one ModifyDefinition, no repair/save.

Uses the existing complete SP5 census and exact native identity checks. Native
marshalling, DOF and independent persistence acceptance still require Windows.
"""

from .. import assembly_distance_edit_contracts as contract
from ..assembly_mechanism import check_values
from . import windows_assembly_mate_create as common
from . import windows_assembly_mate_mutation as mutation_helpers
from . import windows_assembly_mates as native
from .windows_assembly_guide import check_guide, signed_gap
from .native_trace import native_call
from .windows_entity_references import _reference_bytes
from .windows_feature_selections import _null_dispatch

STAGE = "assembly-distance-edit"


def _profile(app, inventory, mate_id, expected, guide_id=None):
    native.require(len(inventory.mates) == len(inventory.tree) == (2 if guide_id else 1),
                   "distance edit requires the exact declared mate set", "UnsupportedAssemblyMateScope")
    index, feature = mutation_helpers._target(inventory, mate_id)
    row = inventory.mates[index]
    native.require(row["kind"] == "distance" and row["alignment"] == "aligned"
                   and all(contract.close(row[key], expected) for key in ("distance_mm", "solved_distance_mm")),
                   "expected distance or alignment differs", "UnsupportedAssemblyMateScope")
    fixed, floating = inventory.components
    native.require(native.same(app, fixed.source, floating.source)
                   and fixed.facts["state"] == floating.facts["state"],
                   "distance edit requires the same source part and configuration", "UnsupportedAssemblyMateScope")
    indices = tuple(end["face_index"] for end in row["endpoints"])
    offset = len(inventory.census.value["components"][0]["faces"])
    native.require(native.same(app, inventory.census.bindings[indices[0]].source,
                               inventory.census.bindings[offset + indices[1]].source),
                   "distance endpoints must use the same source plane", "UnsupportedAssemblyMateScope")
    if guide_id:
        guide = inventory.mates[1-index]
        native.require(guide["mate_id"] == guide_id and guide["kind"] == "concentric"
                       and guide["alignment"] == "aligned", "wrong guide mate", "MateTargetMismatch")
        check_guide(app, inventory, row, tuple(e["face_index"] for e in guide["endpoints"]))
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


def _targets(inventory, feature, indices):
    targets = (feature, *(component.native for component in inventory.components),
               *common._bindings(inventory, indices, "plane"))
    if len(inventory.mates) == 2:
        i, = [i for i, m in enumerate(inventory.mates) if m["kind"] == "concentric"]
        cylinders = tuple(e["face_index"] for e in inventory.mates[i]["endpoints"])
        targets += (inventory.tree[i], *common._bindings(inventory, cylinders, "cylinder"))
    return targets


def _anchors(app, document, inventory, feature, indices):
    interfaces = native.OfficialInterfaces(app)
    interfaces.check_resolver()
    extension = interfaces.bind(native.read(document, "Extension"), "IModelDocExtension")
    targets = _targets(inventory, feature, indices)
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


def edit(app, document, before, *, mate_id, distance_mm, inspect_again, commit, mutation, verify_lease,
         expected_distance_mm=None, guide_mate_id=None, snapshot_id=None):
    if expected_distance_mm is None:
        native.require(type(distance_mm) in (int, float) and distance_mm == contract.AFTER_MM
                       and guide_mate_id is None, "legacy distance must be 10 mm", "UnsupportedAssemblyMateScope")
        start = contract.BEFORE_MM
    else:
        check_values(expected_distance_mm, distance_mm)
        start = expected_distance_mm
    feature, prior, indices, before_gap = _profile(app, before, mate_id, start, guide_mate_id)
    _health(document, before)
    mutation_helpers._idle(app)
    # Reading definitions and capturing original references must not write anything.
    _definition(app, feature, before, prior, indices, start)
    extension, refs = _anchors(app, document, before, feature, indices)
    current, index, target = mutation_helpers._current(app, before, feature, mate_id, inspect_again)
    _, current_row, current_indices, gap = _profile(app, current, mate_id, start, guide_mate_id)
    native.require(current_row == prior and current_indices == indices and contract.close(gap, before_gap),
                   "distance profile changed during staging", "AssemblyMateStale")
    data, ordered_faces = _definition(app, target, current, current_row, indices, start)
    _resolve_anchors(app, extension, refs, _targets(current, target, indices))
    no_component = _null_dispatch()
    _health(document, current)
    current.verify_context()
    mutation_helpers._idle(app)
    commit()
    # A property setter on an existing definition may itself mutate: consume and mark FIRST.
    mutation.update(attempted=True, may_have_changed=True)
    native_call(STAGE, "DistanceMateFeatureData.Distance.set", lambda: setattr(data, "Distance", distance_mm / 1000))
    staged = _check_definition(app, data, current, indices, distance_mm)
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
    common.verify_rebuild_target(app, document, current.assembly, verify_lease)
    native.require(native.read(document, "EditRebuild3") is True, "distance rebuild failed", "MateSolveFailed")
    stamp = native.integer(native.read(document, "GetUpdateStamp"), "distance post-edit stamp")
    after = inspect_again(stamp)
    common.verify_assembly_change(app, current, after)
    mutation_helpers._all_features(app, current, after, None)
    native.require(len(after.tree) == len(after.mates) == len(current.tree)
                   and native.same(app, target, after.tree[index]),
                   "distance mate feature was replaced", "MateVerificationFailed")
    new = after.mates[index]
    guide = None
    if guide_mate_id:
        prior_guide, guide = current.mates[1-index], after.mates[1-index]
        native.require(native.same(app, current.tree[1-index], after.tree[1-index])
                       and mutation_helpers._meaning(prior_guide) == mutation_helpers._meaning(guide),
                       "concentric guide changed", "MateVerificationFailed")
    _, _, new_indices, after_gap = _profile(app, after, new["mate_id"], distance_mm,
                                            guide["mate_id"] if guide else None)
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
    for axis in range(3):
        expected_pose[9+axis] += world_normal[axis] * (after_gap - before_gap) / 1000
    native.require(all(abs(a-b) <= 1e-10 for a, b in
                       zip(expected_pose, after.census.value["components"][1]["transform"])),
                   "distance edit changed orientation or drifted outside its normal translation", "MateVerificationFailed")
    _definition(app, after.tree[index], after, new, indices, distance_mm)
    _resolve_anchors(app, extension, refs, _targets(after, after.tree[index], indices))
    _health(document, after)
    proof = contract.evidence(before_gap, after_gap)
    if expected_distance_mm is None:
        return after, new, proof, None
    solved = after.census.value["components"][1]["transform"]
    drive = dict(snapshot_id=snapshot_id, expected_distance_mm=start, distance_mm=distance_mm,
                 root_normal=world_normal,
                 translation_mm=[(solved[i]-floating["transform"][i])*1000 for i in range(9, 12)])
    if guide:
        drive.update(previous_guide=prior_guide, guide=guide)
    return after, new, proof, drive
