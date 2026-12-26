"""Capture or rebind the original mate and both assembly-context cylinders."""
import base64
import math

from ..concentric_reference import ROLES, decode
from . import windows_assembly_mates as native
from .windows_assembly_target_observation import _resolve
from .windows_entity_references import _reference_bytes


def verify(app, document, inventory, original=None):
    inventory.verify_context()
    native.require(len(inventory.mates) == len(inventory.tree) == 1
                   and inventory.mates[0]["kind"] == "concentric"
                   and inventory.mates[0]["alignment"] == "anti-aligned",
                   "expected the sole reversed concentric", "MateTargetMismatch")
    mate = inventory.mates[0]
    source = inventory.sources[0]["document"]
    frame = dict(assembly_path=inventory.assembly["path"], configuration=inventory.assembly["configuration"],
                 source_path=source["path"], source_configuration=source["configuration"],
                 mate_name=mate["name"], components=[e["component_name"] for e in mate["endpoints"]])
    poses = [c["transform"] for c in inventory.census.value["components"]]
    if original is not None:
        native.require(all(original[k] == v for k, v in frame.items())
                       and all(math.isclose(a, b, rel_tol=0, abs_tol=1e-10)
                               for old, pose in zip(original["transforms"], poses)
                               for a, b in zip(old, pose)),
                       "reopened mate context or component pose changed", "AssemblyMateStale")
    interfaces = native.OfficialInterfaces(app)
    interfaces.check_resolver()
    extension = interfaces.bind(native.read(document, "Extension"), "IModelDocExtension")
    feature = interfaces.bind(inventory.tree[0], "IFeature")
    native.require(native.same(app, feature, inventory.tree[0]), "mate binding differs")
    bindings = inventory.census.bindings
    start = len(inventory.census.value["components"][0]["faces"])
    left, right = mate["endpoints"]
    indices = [left["face_index"], start + right["face_index"]]
    if original is None:
        refs = [_reference_bytes(native.read(extension, "GetPersistReference3", feature))]
        refs.extend(bindings[i].reference for i in indices)
        frame.update(transforms=poses, references={role: base64.b64encode(raw).decode("ascii")
                                                  for role, raw in zip(ROLES, refs)})
        original = frame
    saved, fixed, floating = decode(original)
    resolved = interfaces.bind(_resolve(extension, saved, stage=native.STAGE), "IFeature")
    native.require(native.same(app, resolved, feature), "original mate feature differs", "MateTargetMismatch")
    faces = [binding.resolved for binding in bindings]
    for ref, index in zip((fixed, floating), indices):
        face = _resolve(extension, ref, stage=native.STAGE)
        native.require(native.unique_index(app, face, faces, "original cylinder face") == index,
                       "original cylinder endpoint differs", "MateTargetMismatch")
    inventory.verify_context()
    return original
