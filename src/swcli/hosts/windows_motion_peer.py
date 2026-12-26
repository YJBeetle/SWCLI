"""Explicit top-level instance observation for detached pair motion scans."""
from pathlib import Path

from ..scan_preflight import MAX_COMPONENTS
from . import windows_assembly_pose as pose
from .windows_assembly_target_observation import integer, require, sequence, text


def selected(app, document, fixed_source, moving_source, names, states, *, snapshot_pose=False, instance_configurations=None):
    """Resolve two exact names without opening other components or enumerating their faces."""
    mates = pose.mates
    require(len(names) == 2 and all(type(n) is str and n.strip() for n in names)
            and names[0].casefold() != names[1].casefold(), "two distinct component names required")
    count = integer(mates.read(document, "GetComponentCount", True), "component count")
    require(2 <= count <= MAX_COMPONENTS, f"expected 2 to {MAX_COMPONENTS} top-level components")
    native = sequence(mates.read(document, "GetComponents", True), "top-level components", MAX_COMPONENTS)
    require(len(native) == count, "incomplete top-level component inventory")
    labels = [text(mates.read(c, "Name2"), "component name") for c in native]
    require(len(set(n.casefold() for n in labels)) == count and all(n in labels for n in names),
            "component names missing or ambiguous")
    if not snapshot_pose:
        features, _ = mates._mate_features(app, document, lambda: pose.require_active_assembly(app, document))
        require(not features, "assembly has mates")
    ordered = []
    for role, name in enumerate(names):
        index = labels.index(name)
        instance = native[index]
        require(all(not mates.same(app, instance, other) for j, other in enumerate(native) if j != index),
                "selected component identity is ambiguous")
        options = {"snapshot_pose": True} if snapshot_pose else {}
        if instance_configurations is not None:
            options["instance_configuration"] = instance_configurations[role]
        item = mates._component(instance, **options)
        require(item.facts["name"] == name, "selected component changed name")
        ordered.append(item)
    _validate(app, ordered, fixed_source, moving_source, states, snapshot_pose=snapshot_pose)
    return ordered


def _validate(app, ordered, fixed_source, moving_source, states, *, snapshot_pose=False):
    mates = pose.mates
    for i, item in enumerate(ordered):
        require(all(not mates.same(app, item.native, other.native) for other in ordered[:i]),
                "component identities overlap")
        expected = fixed_source if i == 0 else moving_source
        expected_state = states[1] if i == 0 else states[2]
        facts = item.facts
        require(facts["fixed"] is (i == 0) and mates.same(app, item.source, expected)
                and facts["state"] == expected_state
                and Path(facts["path"]) == Path(expected_state["path"])
                and mates.read(item.native, "IsSpeedPak") is False, "component binding differs")
        if not snapshot_pose:
            require(not sequence(mates.read(item.native, "GetMates"), "component mates", 32),
                    "component has mates")
        pose.pose.profiles.rigid(facts["pose"])


def observe(app, document, fixed_source, moving_source, names, states, max_faces):
    require(len(names) == 3 and all(type(n) is str and n.strip() for n in names)
            and len({n.casefold() for n in names}) == 3, "three distinct component names required")
    mates = pose.mates
    native = sequence(mates.read(document, "GetComponents", True), "top-level components", 3)
    require(len(native) == integer(mates.read(document, "GetComponentCount", True), "component count") == 3,
            "exactly three complete top-level parts required")
    features, _ = mates._mate_features(app, document, lambda: pose.require_active_assembly(app, document))
    require(not features, "assembly has mates")
    components = [mates._component(c) for c in native]
    by_name = {c.facts["name"]: c for c in components}
    require(len(by_name) == 3 and set(by_name) == set(names), "component names differ or duplicate")
    ordered = [by_name[name] for name in names]
    _validate(app, ordered, fixed_source, moving_source, states)
    # The caller enumerates both measured bodies for its census. Only the
    # excluded instance needs an additional assembly-body check here.
    third = ordered[2]
    inputs = pose._component_inputs(app, third.native, third.facts["name"], max_faces)
    require(inputs["state"] == states[2] and mates.same(app, inputs["source"], moving_source),
            "peer body source differs")
    return ordered


def placement(item):
    return dict(name=item.facts["name"], configuration=item.facts.get("instance_configuration", item.facts["state"]["configuration"]),
                transform=list(item.facts["pose"]), reference_sha256=item.facts["reference_sha256"])
