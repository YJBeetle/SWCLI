"""Strict three-instance observation for detached pair motion scans."""
from pathlib import Path

from . import windows_assembly_pose as pose
from .windows_assembly_target_observation import integer, require, sequence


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
        require(not sequence(mates.read(item.native, "GetMates"), "component mates", 32),
                "component has mates")
        pose.pose.profiles.rigid(facts["pose"])
    # The caller enumerates both measured bodies for its census. Only the
    # excluded instance needs an additional assembly-body check here.
    third = ordered[2]
    inputs = pose._component_inputs(app, third.native, third.facts["name"], max_faces)
    require(inputs["state"] == states[2] and mates.same(app, inputs["source"], moving_source),
            "peer body source differs")
    return ordered


def placement(item):
    return dict(name=item.facts["name"], configuration=item.facts["state"]["configuration"],
                transform=list(item.facts["pose"]), reference_sha256=item.facts["reference_sha256"])
