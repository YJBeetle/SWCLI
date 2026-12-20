"""Private STA observation of one unlocked mate on two copies of one cylinder.

The caller opens approved files read-only and owns the close/reopen lifecycle.
Never return a COM proxy, a public handle or a write-capable inventory.
"""
import hashlib
from pathlib import Path
from typing import NamedTuple

from swcli.hosts import windows_assembly_mates as mates
from swcli.hosts.windows_assembly_mate_geometry import (
    LINEAR_TOLERANCE_MM, PARALLEL_TOLERANCE, separation,
)
from swcli.hosts.windows_assembly_target_observation import (
    _resolve, integer, observe_readonly_active_targets, require, require_active_assembly,
    require_clean_readonly, sequence, text,
)
from swcli.hosts.windows_entity_references import _reference_bytes


class Witness(NamedTuple):
    """Only detached bytes and a fixture key, scoped to a single experiment."""
    key: tuple
    feature: bytes
    faces: tuple


def _sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _instances(app, document, names, source):
    planned = sorted((mates._component(item) for item in mates._catalog(document)),
                     key=lambda item: not item.facts["fixed"])
    require(tuple(item.facts["name"] for item in planned) == names
            and [item.facts["fixed"] for item in planned] == [True, False],
            "expected fixed and floating instances in that order")
    left, right = planned
    require(not mates.same(app, left.native, right.native)
            and mates.same(app, left.source, right.source)
            and all(Path(item.facts["path"]) == source for item in planned),
            "expected two distinct instances of the approved source")
    return planned


def _axes(components, endpoints, alignment):
    axes = []
    for component, end in zip(components, endpoints):
        face = component["faces"][end["face_index"]]
        require(face["exact_native_owner"] is True
                and face["geometry"]["surface_kind"] == "cylinder", "unverified cylinder")
        local = face["geometry"]["surface_geometry"]["cylinder"]["axis_direction"]
        pose = component["transform"]
        axes.append([sum(local[j] * pose[3*j+i] for j in range(3)) for i in range(3)])
    dot = sum(a*b for a, b in zip(*axes))
    offset, residual = separation(components, endpoints, "cylinder")
    # An unsigned parallel residual alone would also pass a reversed axis.
    require(offset <= LINEAR_TOLERANCE_MM and residual <= PARALLEL_TOLERANCE
            and abs(dot - (1 if alignment == 0 else -1)) <= PARALLEL_TOLERANCE,
            "cylinder axes disagree with the native alignment or are offset", "MateSolveFailed")
    return dict(assembly_axes=axes, signed_dot=dot, offset_mm=offset)


def observe(app, document, *, assembly_path, source_path, expected_stamp, configuration,
            component_names, expected_alignment, previous=None):
    """Observe one active model. Use a previous Witness after independent reopen."""
    assembly, source = Path(assembly_path), Path(source_path)
    require(assembly.is_absolute() and source.is_absolute()
            and assembly.suffix.lower() == ".sldasm" and source.suffix.lower() == ".sldprt"
            and assembly.is_file() and source.is_file(), "expected absolute saved fixture paths")
    require(isinstance(component_names, (tuple, list)) and len(component_names) == 2
            and all(type(n) is str and n.strip() for n in component_names)
            and component_names[0].casefold() != component_names[1].casefold(),
            "expected two unambiguous component names")
    names = tuple(component_names)
    integer(expected_stamp, "expected stamp")
    text(configuration, "expected configuration")
    require(expected_alignment in ("aligned", "anti-aligned"), "expected alignment required")
    require_active_assembly(app, document)
    state = require_clean_readonly(document)
    require(state["update_stamp"] == expected_stamp, "stale update stamp", "DocumentUpdateConflict")
    require(Path(state["path"]) == assembly and state["configuration"] == configuration
            and mates.read(app, "RevisionNumber") == "33.5.0", "unexpected fixture or revision")
    hashes = (_sha(assembly), _sha(source))
    key = (assembly, source, hashes, configuration, names, expected_alignment)
    if previous is not None:
        require(isinstance(previous, Witness) and previous.key == key and len(previous.faces) == 2,
                "reopen fixture differs")

    def active():
        require_active_assembly(app, document)
        require(require_clean_readonly(document) == state, "assembly state changed")

    mates._require_idle_edit(app, document)
    planned = _instances(app, document, names, source)
    anchors = [item.native for item in planned]
    features, _ = mates._mate_features(app, document, active)
    require(len(features) == 1 and features[0][0] == "MateConcentric",
            "exactly one concentric mate required")
    native_feature = features[0][1]
    active()
    census = observe_readonly_active_targets(app=app, document=document, components=names)
    components = census.value["components"]
    require(census.value["assembly"] == state, "assembly changed during face census")
    faces = []
    for owner, (item, current) in enumerate(zip(planned, components)):
        require(item.facts["state"] == current["source_state"]
                and item.facts["pose"] == current["transform"], "source or transform changed")
        require(sum(face["geometry"]["surface_kind"] == "cylinder" for face in current["faces"]) == 1,
                "fixture must have one unambiguous source cylinder")
        for face in current["faces"]:
            binding = census.bindings[len(faces)]
            require(mates.same(app, binding.component, item.native), "census owner changed")
            faces.append((owner, face["index"], face["geometry"]["surface_kind"], binding.resolved))
    require(len(faces) == len(census.bindings), "incomplete face inventory")
    interfaces = mates.OfficialInterfaces(app)
    interfaces.check_resolver()
    extension = interfaces.bind(mates.read(document, "Extension"), "IModelDocExtension")
    feature = interfaces.bind(native_feature, "IFeature")
    require(mates.same(app, feature, native_feature), "typed feature changed")
    mates._healthy_feature(feature, "concentric", interfaces, native_feature=native_feature)
    mate_name = text(mates.read(feature, "Name"), "mate name")
    ref = _reference_bytes(mates.read(extension, "GetPersistReference3", feature))
    require(mates.same(app, feature, interfaces.bind(_resolve(extension, ref), "IFeature")),
            "mate feature identity changed")

    def relation(mate, check_owner):
        require(integer(mates.read(mate, "Type"), "mate type") == 1, "wrong native mate type")
        return mates._endpoints(app, mate, anchors, faces, "cylinder", interfaces, active,
                                check_returned_owner=check_owner, allow_anti_aligned=True)

    specific = mates.read(feature, "GetSpecificFeature2")
    require(specific is not None, "missing native mate")
    tree = interfaces.bind(specific, "IMate2")
    ends, alignment = relation(tree, False)
    require(alignment == int(expected_alignment == "anti-aligned"), "unexpected native alignment")
    for item in planned:
        active()
        rows = sequence(mates.read(item.native, "GetMates"), "component mate inventory", 1)
        require(len(rows) == 1 and relation(mates._component_mate(rows[0], interfaces), True)
                == (ends, alignment), "component relationship differs from MateGroup")

    # Axis signs are compared only for copies of the same local cylinder.
    require(ends[0][1] == ends[1][1], "expected the same source cylinder on each instance")
    endpoints = [dict(component_name=names[owner], face_index=index) for owner, index, _ in ends]
    bindings = [binding for face, binding in zip(faces, census.bindings) if face[:3] in ends]
    require(len(bindings) == 2 and mates.same(app, bindings[0].source, bindings[1].source),
            "instances do not reference the same source cylinder")
    evidence = _axes(components, endpoints, alignment)
    cylinder = components[0]["faces"][ends[0][1]]["geometry"]["surface_geometry"]["cylinder"]
    if previous is not None:
        # Persistent bytes need not be byte-stable. Resolve them afresh against
        # the reopened document and compare against this census's native objects.
        active()
        require(mates.same(app, feature, interfaces.bind(_resolve(extension, _reference_bytes(previous.feature)), "IFeature")),
                "reopened mate identity differs")
        for i, (old, binding) in enumerate(zip(previous.faces, bindings)):
            resolved = _resolve(extension, _reference_bytes(old))
            require(mates.same(app, resolved, binding.resolved)
                    and not mates.same(app, resolved, bindings[1-i].resolved), "reopened cylinder identity differs")
    active()
    mates._require_idle_edit(app, document)
    for old, new in zip(planned, _instances(app, document, names, source)):
        require(old.facts == new.facts and mates.same(app, old.native, new.native)
                and mates.same(app, old.source, new.source), "component changed during observation")
    active()
    require((_sha(assembly), _sha(source)) == hashes, "fixture bytes changed")
    result = dict(assembly=state, assembly_sha256=hashes[0], source_sha256=hashes[1],
                  source_configuration=planned[0].facts["state"]["configuration"],
                  endpoints=endpoints, alignment=expected_alignment, native_alignment=alignment, mate_name=mate_name,
                  transforms=[item.facts["pose"] for item in planned],
                  prior_references_checked=previous is not None, source_cylinder=cylinder,
                  write_authorized=False,
                  public_acceptance=False, **evidence)
    return result, Witness(key, ref, tuple(binding.reference for binding in bindings))


def compare_controls(aligned, anti):
    """Compare the two post-reopen observations. Lifecycle proof stays external."""
    for result, label, alignment in ((aligned, "aligned", 0), (anti, "anti-aligned", 1)):
        require(result["prior_references_checked"] is True and result["write_authorized"] is False
                and result["alignment"] == label and type(result["native_alignment"]) is int
                and result["native_alignment"] == alignment
                and abs(result["signed_dot"] - (1 if alignment == 0 else -1)) <= PARALLEL_TOLERANCE
                and 0 <= result["offset_mm"] <= LINEAR_TOLERANCE_MM,
                "expected both private observations with checked prior references")
    require(aligned["assembly_sha256"] != anti["assembly_sha256"]
            and aligned["assembly"]["configuration"] == anti["assembly"]["configuration"]
            and aligned["source_sha256"] == anti["source_sha256"]
            and aligned["source_configuration"] == anti["source_configuration"]
            and aligned["source_cylinder"] == anti["source_cylinder"],
            "controls require distinct assemblies and matching configurations and source cylinders")
    return {"signed_dots": [aligned["signed_dot"], anti["signed_dot"]],
            "write_authorized": False, "public_acceptance": False}
