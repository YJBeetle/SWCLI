"""Private read-only pose preview for the generated fixed/floating pair.

Use on the owning STA. The only transforms we construct belong to MathUtility.
Neither the detached result nor the reopen witness can authorize a move.
"""
import hashlib
import math
from pathlib import Path
from typing import NamedTuple

from swcli.hosts import windows_assembly_mates as mates
from swcli.hosts.native_trace import native_call
from swcli.hosts.windows_assembly_target_observation import (
    _resolve, integer, require, require_active_assembly, require_clean_readonly, sequence, text,
)
from swcli.hosts.windows_dimensions import _variant
from swcli.hosts.windows_entity_geometry import _numbers
from swcli.hosts.windows_entity_references import _reference_bytes

from .concentric_mate_inventory import _instances, _sha


class Witness(NamedTuple):
    key: tuple
    references: tuple
    poses: tuple


def _request(translation_mm, rotation_z_deg):
    x, y, z = _numbers(translation_mm, 3, "root translation (mm)")
    angle, = _numbers([rotation_z_deg], 1, "root rotation (deg)")
    require(max(abs(x), abs(y), abs(z)) <= 100 and abs(angle) <= 180,
            "preview exceeds 100 mm per axis or 180 degrees")
    require(any((x, y, z, angle)), "empty motion")
    return (x, y, z), angle


def _propose(pose, delta, angle):
    # Row-vector convention in windows_assembly_mate_geometry. Postmultiply
    # the basis only: rotating the origin would orbit the assembly origin.
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    result = []
    for i in (0, 3, 6):
        x, y, z = pose[i:i+3]
        result.extend((c*x - s*y, s*x + c*y, z))
    result.extend(pose[9+i] + mm / 1000 for i, mm in enumerate(delta))
    require(all(math.isfinite(v) for v in result) and result != pose[:12], "unrepresentable motion")
    return result + [1., 0., 0., 0.]


def _points(utility, transform, expected):
    values = _numbers(mates.read(transform, "ArrayData"), 16, "math transform")
    require(all(abs(a-b) <= 1e-12 for a, b in zip(values[:13], expected[:13])),
            "native transform differs from plan")
    witnesses = []
    # Four affinely independent points catch translation, sign and transpose errors.
    for i in (-1, 0, 1, 2):
        local = tuple(.01 if j == i else 0. for j in range(3))
        point = mates.read(utility, "CreatePoint", _variant("double-array", local))
        transformed = mates.read(point, "MultiplyTransform", transform)
        actual = _numbers(mates.read(transformed, "ArrayData"), 3, "transformed point")
        target = [expected[9+j] + (.01 * expected[3*i+j] if i >= 0 else 0.) for j in range(3)]
        require(all(abs(a-b) <= 1e-10 for a, b in zip(actual, target)), "native basis point differs")
        witnesses.append(actual)
    return witnesses


def _preview(app, moving, candidate):
    utility = mates.read(app, "GetMathUtility")
    utility._FlagAsMethod("CreatePoint")
    utility._FlagAsMethod("CreateTransform")
    before = _points(utility, mates.read(moving.native, "Transform2"), moving.facts["pose"])
    detached = mates.read(utility, "CreateTransform", _variant("double-array", tuple(candidate)))
    return dict(current_points_m=before, proposed_points_m=_points(utility, detached, candidate))


def _free_pair(app, document, names, target, source, source_document, source_configuration, active):
    active()
    mates._require_idle_edit(app, document)
    pair = _instances(app, document, names, source)
    require(target == pair[1].facts["name"], "fixed target")
    require(mates.same(app, source_document, pair[0].source), "unexpected loaded part")
    require(pair[0].facts["state"] == pair[1].facts["state"]
            and pair[0].facts["state"]["configuration"] == text(source_configuration, "source configuration"),
            "unexpected source configuration or state")
    require(all(mates.read(c.native, "IsSpeedPak") is False for c in pair), "SpeedPak unsupported")
    features, _ = mates._mate_features(app, document, active)
    require(not features, "mated assembly")
    for item in pair:
        active()
        require(not sequence(mates.read(item.native, "GetMates"), "component mates", 32),
                "component has mates")
    active()
    return pair


def _references(app, document, pair, previous_refs, active):
    interfaces = mates.OfficialInterfaces(app)
    interfaces.check_resolver()
    extension = interfaces.bind(mates.read(document, "Extension"), "IModelDocExtension")
    refs = []
    for i, item in enumerate(pair):
        active()
        refs.append(_reference_bytes(mates.read(extension, "GetPersistReference3", item.native)))
        # Compare native objects, never reference bytes across save/reopen.
        for raw in ([refs[i]] if previous_refs is None else [refs[i], previous_refs[i]]):
            instance = _resolve(extension, _reference_bytes(raw), stage="component-transform")
            require(mates.unique_index(app, instance, [p.native for p in pair], "instance reference") == i,
                    "wrong persistent instance")
    require(refs[0] != refs[1], "duplicate instance references")
    return tuple(refs)


def observe(app, document, *, assembly_path, source_path, expected_stamp, configuration,
            source_document, source_configuration, component_names, target, translation_mm, rotation_z_deg,
            previous=None):
    delta, angle = _request(translation_mm, rotation_z_deg)
    integer(expected_stamp, "expected stamp")
    assembly, source = Path(assembly_path), Path(source_path)
    require(assembly.is_absolute() and assembly.suffix.lower() == ".sldasm" and assembly.is_file()
            and source.is_absolute() and source.suffix.lower() == ".sldprt" and source.is_file(),
            "expected absolute fixture paths")
    require(isinstance(component_names, (list, tuple)) and len(component_names) == 2
            and all(type(n) is str and n.strip() for n in component_names)
            and component_names[0].casefold() != component_names[1].casefold(), "ambiguous instance names")
    names = tuple(component_names)
    require(text(target, "target") in names, "unknown target instance")
    require_active_assembly(app, document)
    state = require_clean_readonly(document)
    require(state["update_stamp"] == expected_stamp, "stale update stamp", "DocumentUpdateConflict")
    require(Path(state["path"]) == assembly and state["configuration"] == text(configuration, "configuration")
            and mates.read(app, "RevisionNumber") == "33.5.0", "unexpected assembly or revision")
    hashes = _sha(assembly), _sha(source)
    key = (assembly, source, hashes, configuration, source_configuration, names, target, delta, angle)
    if previous is not None:
        require(isinstance(previous, Witness) and previous.key == key and len(previous.references) == 2,
                "reopen request or fixture changed")

    def active():
        require_active_assembly(app, document)
        require(require_clean_readonly(document) == state, "assembly state changed")

    def inventory():
        return _free_pair(app, document, names, target, source, source_document, source_configuration, active)

    pair = inventory()
    poses = tuple(tuple(c.facts["pose"]) for c in pair)
    if previous is not None:
        require(previous.poses == poses, "reopened pose changed")
    refs = _references(app, document, pair, previous.references if previous is not None else None, active)
    active()
    candidate = _propose(pair[1].facts["pose"], delta, angle)
    evidence = native_call("component-transform", "detached-preview",
                           lambda: _preview(app, pair[1], candidate))
    for old, current in zip(pair, inventory()):
        require(old.facts == current.facts and mates.same(app, old.native, current.native)
                and mates.same(app, old.source, current.source), "instance changed during preview")
    active()
    require((_sha(assembly), _sha(source)) == hashes, "fixture bytes changed")
    result = dict(assembly=state, assembly_sha256=hashes[0], source_sha256=hashes[1],
                  components=[c.facts for c in pair], target=target,
                  reference_sha256=[hashlib.sha256(ref).hexdigest() for ref in refs],
                  prior_references_checked=previous is not None, mates=0,
                  root_translation_mm=delta, root_z_deg_about_instance_origin=angle,
                  proposed_transform=candidate, write_authorized=False, public_acceptance=False, **evidence)
    return result, Witness(key, tuple(refs), poses)
