"""Bounded STA observation and one attempt. No activation, selection or save."""
import hashlib
import math
from pathlib import Path

from .. import assembly_pose as pose
from . import windows_assembly_mates as mates
from .native_trace import native_call
from .windows_assembly_target_observation import (
    _component_inputs, _resolve, integer, require, require_active_assembly, require_writable_assembly, sequence, transform,
)
from .windows_dimensions import _variant
from .windows_entity_observation import _geometry
from .windows_entity_geometry import _numbers
from .windows_entity_references import _reference_bytes

_IDENTITY = (1., 0., 0., 0., 1., 0., 0., 0., 1., 0., 0.)
_ANCHOR = _IDENTITY + (-.005, 1., 0., 0., 0.)
_START = _IDENTITY + (.025, 1., 0., 0., 0.)


def _match(actual, expected):
    require(len(actual) == len(expected) and all(abs(a-b) <= 1e-10 for a, b in zip(actual, expected)),
            "unexpected component pose")


def _cylinder(app, instance, name):
    inputs = _component_inputs(app, instance, name, 3)
    faces = [_geometry(face) for face in inputs["source_faces"]]
    planes = [face["surface_geometry"]["plane"] for face in faces if face["surface_kind"] == "plane"]
    walls = [face["surface_geometry"]["cylinder"] for face in faces if face["surface_kind"] == "cylinder"]
    require(len(planes) == 2 and len(walls) == 1, "expected one generated cylinder")
    wall, = walls
    _match([*wall["axis_point_mm"][:2], abs(wall["axis_direction"][2]), wall["radius_mm"]], [0, 0, 1, 4])
    for sign, plane in zip((-1, 1), sorted(planes, key=lambda p: p["point_mm"][2])):
        _match([*plane["outward_normal"], plane["point_mm"][2]], [0, 0, sign, 5*(1+sign)])
    for face in faces:
        expected = math.pi * (16 if face["surface_kind"] == "plane" else 80)
        require(math.isclose(face["area_mm2"], expected, rel_tol=1e-5), "unexpected face area")


def _named_pair(app, document, part, source, part_stamp, names, *, moving_source=None):
    pair = sorted((mates._component(c) for c in mates._catalog(document)), key=lambda c: not c.facts["fixed"])
    require(len(pair) == 2 and not mates.same(app, pair[0].native, pair[1].native), "expected two instances")
    for index, item in enumerate(pair):
        facts = item.facts
        if index == 1 and moving_source is not None:
            part, source, part_stamp = moving_source
        require(facts["fixed"] is (index == 0) and facts["name"] == names[index]
                and mates.same(app, item.source, part) and Path(facts["path"]) == source
                and facts["state"]["update_stamp"] == part_stamp
                and mates.read(item.native, "IsSpeedPak") is False, "instance identity or state changed")
        require(not sequence(mates.read(item.native, "GetMates"), "component mates", 32), "component has mates")
        pose.profiles.rigid(facts["pose"])
    return pair


def _pair(app, document, part, source, part_stamp, names, moved, motion=pose.profiles.LEGACY):
    pair = _named_pair(app, document, part, source, part_stamp, names)
    for index, item in enumerate(pair):
        _match(item.facts["pose"], _ANCHOR if index == 0 else motion.final if moved else _START)
    return pair


def _check_refs(app, document, pair, previous=None):
    interfaces = mates.OfficialInterfaces(app)
    interfaces.check_resolver()
    extension = interfaces.bind(mates.read(document, "Extension"), "IModelDocExtension")
    refs = []
    for index, item in enumerate(pair):
        raw = _reference_bytes(mates.read(extension, "GetPersistReference3", item.native))
        item.facts["reference_sha256"] = hashlib.sha256(raw).hexdigest()
        refs.append(raw)
        for old, ref in enumerate([raw] if previous is None else [raw, previous[index]]):
            resolved = _resolve(extension, ref, stage="component-pose-prior" if old else "component-pose")
            require(mates.unique_index(app, resolved, [c.native for c in pair], "instance reference") == index,
                    "wrong resolved instance")
    return tuple(refs)


def observe(app, document, part, path, source, part_stamp, names, *, stamp, moved=False, capture=None,
            baseline=None, references=None, motion=pose.profiles.LEGACY):
    configuration = None

    def active():
        nonlocal configuration
        require_active_assembly(app, document)
        state = require_writable_assembly(document, allow_modified=moved)
        if configuration is None:
            configuration = state["configuration"]
        require(state["configuration"] == configuration and Path(state["path"]) == path
                and state["modified"] is moved and state["update_stamp"] == stamp,
                "assembly pose observation drift")
    active()
    mates._require_idle_edit(app, document)
    pair = _pair(app, document, part, source, part_stamp, names, moved, motion)
    for item in pair:
        _cylinder(app, item.native, item.facts["name"])
    if baseline is not None:
        require(configuration == baseline["configuration"] and
                [item.facts["state"]["configuration"] for item in pair] == baseline["sources"],
                "reopened configuration changed")
    prior = None if baseline is None else baseline["references"]
    _check_refs(app, document, pair, prior)
    features, _ = mates._mate_features(app, document, active)
    require(not features, "mated assembly")
    late = _pair(app, document, part, source, part_stamp, names, moved, motion)
    raw = _check_refs(app, document, late, prior)
    if references is not None:
        references.extend(raw)
    for old, current in zip(pair, late):
        require(old.facts == current.facts and mates.same(app, old.native, current.native), "instance drift")
    active()
    if capture is not None:
        capture.extend(late)
    return dict(configuration=configuration, components=[item.facts for item in late])


def _basis(utility, detached, motion=pose.profiles.LEGACY):
    for point, expected in motion.points_m():
        local = mates.read(utility, "CreatePoint", _variant("double-array", point))
        mapped = mates.read(local, "MultiplyTransform", detached)
        _match(_numbers(mates.read(mapped, "ArrayData"), 3, "basis point"), expected)


def candidate(app, *, motion=pose.profiles.LEGACY):
    pose.profiles.rigid(motion.final)  # before factory: never accept native repair
    utility = mates.read(app, "GetMathUtility")
    utility._FlagAsMethod("CreateTransform")
    utility._FlagAsMethod("CreatePoint")
    detached = mates.read(utility, "CreateTransform", _variant("double-array", motion.final))
    verify_candidate(detached, motion=motion)
    _basis(utility, detached, motion)
    return detached


def verify_candidate(detached, *, motion=pose.profiles.LEGACY):
    actual = _numbers(mates.read(detached, "ArrayData"), 16, "detached transform")
    pose.profiles.rigid(actual)
    _match(actual, motion.final)


def apply(params, detached, before, mutation, pair, *, motion=pose.profiles.LEGACY):
    app, document, *_ = params
    mutation.update(attempted=True, may_have_changed=True)
    native_call("component-pose", "IComponent2.Transform2.set",
                lambda: setattr(pair[1].native, "Transform2", detached))
    actual = transform(pair[1].native)
    pose.profiles.rigid(actual)
    _match(actual, motion.final)
    if motion is pose.profiles.ECCENTRIC:
        utility = mates.read(app, "GetMathUtility")
        utility._FlagAsMethod("CreatePoint")
        _basis(utility, mates.read(pair[1].native, "Transform2"), motion)
    require(mates.read(document, "EditRebuild3") is True, "pose rebuild failed")
    stamp = integer(mates.read(document, "GetUpdateStamp"), "rebuilt stamp")
    require(stamp > before["stamp"], "assembly stamp did not advance")
    current = []
    final = observe(*params, stamp=stamp, moved=True, capture=current, motion=motion)
    require(final["configuration"] == before["facts"]["configuration"], "assembly configuration changed")
    components = final["components"]
    for index, (old, new) in enumerate(zip(pair, current)):
        require(mates.same(app, old.native, new.native) and
                dict(before["facts"]["components"][index], pose=components[index]["pose"] if index else old.facts["pose"])
                == components[index],
                "unrelated assembly change")
    utility = mates.read(app, "GetMathUtility")
    utility._FlagAsMethod("CreatePoint")
    _basis(utility, mates.read(current[1].native, "Transform2"), motion)
    mutation["native_succeeded"] = True
    return components[1]["pose"], stamp
