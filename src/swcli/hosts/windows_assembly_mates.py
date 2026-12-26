"""Complete read-only mate inventory for the bounded SOLIDWORKS 2025 SP5 scope."""
from collections import Counter
from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
from typing import Callable, Optional

from ..assembly_mate_contracts import (
    ANGLE_MAX_DEG, ANGLE_MIN_DEG, ANGLE_SOLVE_TOLERANCE_DEG, DISTANCE_MAX_MM, DISTANCE_MIN_MM, MAX_MATES,
)
from .native_trace import native_call
from .windows import _com_value
from .windows_assembly_mate_geometry import (
    LINEAR_TOLERANCE_MM, PARALLEL_TOLERANCE, opposite_plane_residual, separation, signed_cylinder_dot,
    signed_plane_angle,
)
from .windows_assembly_target_observation import (
    AssemblyTargetCensus, MAX_FACES, OfficialInterfaces, _observe_active_targets, _resolve, document_state, integer, observe_readonly_active_targets,
    observe_writable_active_targets, require as native_require, require_active_assembly, require_clean_readonly,
    require_writable_assembly, require_snapshot_document, instance_identity, sequence, text, transform,
)
from .windows_entity_references import _reference_bytes

STAGE = "assembly-mates"
KINDS = {"MateCoincident": (0, "coincident", "plane"), "MateConcentric": (1, "concentric", "cylinder"),
         "MateDistanceDim": (5, "distance", "plane"), "MatePlanarAngleDim": (6, "angle", "plane"),
         "MateParallel": (3, "parallel", "plane")}
MAX_FEATURES = 128


def require(condition, message, code="MateTreeIncomplete"):
    native_require(condition, message, code)


def read(obj, name, *args):
    return native_call(STAGE, name, lambda: getattr(obj, name)(*args) if args else _com_value(obj, name))


def same(app, left, right):
    forward = native_call(STAGE, "IsSame", lambda: app.IsSame(left, right))
    require(type(forward) is int and forward in (0, 1), "mate identity is unavailable")
    reverse = native_call(STAGE, "IsSame", lambda: app.IsSame(right, left))
    require(type(reverse) is int and reverse == forward, "mate identity comparison is asymmetric")
    return forward == 1


def unique_index(app, native, anchors, label):
    matches = [index for index, anchor in enumerate(anchors) if same(app, native, anchor)]
    require(len(matches) == 1, label + " has no unique native identity")
    return matches[0]


def _mate_features(app, document, check_active):
    manager = read(document, "FeatureManager")
    require(manager is not None, "assembly FeatureManager is unavailable")

    def inventory(top_only):
        check_active()
        count = integer(read(manager, "GetFeatureCount", top_only), "feature count")
        features = sequence(read(manager, "GetFeatures", top_only), "feature inventory", MAX_FEATURES)
        require(0 < count == len(features), "feature inventory count differs")
        rows = []
        for feature in features:
            check_active()
            kind = text(read(feature, "GetTypeName2"), "feature type")
            if kind.startswith("Mate") and kind != "MateGroup":
                require(not top_only, "mate feature outside the top-level MateGroup")
                require(kind in KINDS, "unsupported mate feature type: " + kind)
            rows.append((kind, feature))
        return rows

    top, all_features = inventory(True), inventory(False)
    groups = [item for kind, item in top if kind == "MateGroup"]
    all_groups = [item for kind, item in all_features if kind == "MateGroup"]
    require(len(groups) == len(all_groups) == 1 and same(app, groups[0], all_groups[0]),
            "one consistent native MateGroup is required")
    expected = [(kind, item) for kind, item in all_features if kind.startswith("Mate") and kind != "MateGroup"]
    require(len(expected) <= MAX_MATES, "mate inventory exceeds the public limit")
    rows, seen = [], set()
    current = read(groups[0], "GetFirstSubFeature")
    while current is not None:
        check_active()
        index = unique_index(app, current, [item for _, item in expected], "MateGroup member")
        require(index not in seen, "MateGroup repeats a native feature")
        seen.add(index)
        kind = text(read(current, "GetTypeName2"), "mate feature type")
        require(kind == expected[index][0], "MateGroup member type differs from the feature inventory")
        rows.append((kind, current))
        current = read(current, "GetNextSubFeature")
    require(len(rows) == len(expected), "MateGroup omits a feature")
    return rows, all_features


def _healthy_feature(feature, kind, interfaces, *, native_feature):
    import pythoncom
    from win32com.client import VARIANT

    suppressed = sequence(read(feature, "IsSuppressed2", 1, VARIANT(pythoncom.VT_EMPTY, None)),
                          "mate suppression", 1)
    require(suppressed == (False,) and suppressed[0] is False, "mate feature is suppressed or unknown")
    # The original tree dispatch accepts the by-reference warning VARIANT.
    # The explicitly typed IFeature wrapper rejects that VARIANT.
    warning = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, True)
    require(integer(read(native_feature, "GetErrorCode2", warning), "mate feature error code") == 0,
            "mate feature has a native error or warning")
    if kind == "concentric":
        definition = read(feature, "GetDefinition")
        require(definition is not None, "concentric definition is unavailable")
        options = interfaces.bind(definition, "IConcentricMateFeatureData")
        require(read(options, "LockRotation") is False, "only unlocked concentric mates are supported")

    if kind == "distance":
        definition = read(feature, "GetDefinition")
        require(definition is not None, "distance definition is unavailable")
        return {"distance_mm": distance_value(interfaces.bind_dispatch(definition, "IDistanceMateFeatureData"))}
    if kind == "angle":
        definition = read(feature, "GetDefinition")
        require(definition is not None, "angle definition is unavailable")
        options = interfaces.bind_dispatch(definition, "IAngleMateFeatureData")
        return {"angle_deg": angle_value(options), "angle_definition": options}
    return {}


def distance_value(data):
    require(read(data, "IsAdvancedMate") is False and read(data, "FlipDimension") is False,
            "only fixed, non-flipped distance mates are supported", "UnsupportedAssemblyMateScope")
    meters = read(data, "Distance")
    require(type(meters) in (int, float) and math.isfinite(meters), "native distance is unavailable")
    distance = meters * 1000
    require(DISTANCE_MIN_MM <= distance <= DISTANCE_MAX_MM, "native distance is outside the supported interval",
            "UnsupportedAssemblyMateScope")
    return distance


def angle_value(data):
    require(read(data, "IsAdvancedMate") is False and read(data, "FlipDimension") is False
            and integer(read(data, "MateAlignment"), "angle definition alignment") == 0,
            "only fixed aligned unflipped angle definitions are supported", "UnsupportedAssemblyMateScope")
    radians = read(data, "Angle")
    require(type(radians) in (int, float) and math.isfinite(radians), "native angle is unavailable")
    angle = math.degrees(radians)
    require(ANGLE_MIN_DEG <= angle <= ANGLE_MAX_DEG, "native angle is outside the supported interval",
            "UnsupportedAssemblyMateScope")
    return angle


def _angle_plane(app, reference, faces, components, interfaces, check_active, label):
    require(reference is not None, label + " is missing")
    index = unique_index(app, reference, [face[3] for face in faces], label)
    owner, face, surface, _ = faces[index]
    require(surface == "plane", label + " is not a plane")
    check_active()
    component = read(interfaces.bind(reference, "IEntity"), "GetComponent")
    require(component is not None and unique_index(app, component, components, label + " owner") == owner,
            label + " lacks the exact assembly-context owner")
    return owner, face, surface


def _angle_definition_faces(app, definition, faces, components, interfaces, check_active):
    refs = sequence(read(definition, "EntitiesToMate"), "angle definition EntitiesToMate", 2)
    require(len(refs) == 2, "angle definition must have two EntitiesToMate")
    endpoints = tuple(sorted(
        _angle_plane(app, ref, faces, components, interfaces, check_active, "angle definition endpoint")
        for ref in refs
    ))
    require(tuple(end[0] for end in endpoints) == (0, 1),
            "angle definition endpoints must each belong to a different planned instance")
    check_active()
    direction = _angle_plane(app, read(definition, "ReferenceEntity"), faces, components, interfaces,
                             check_active, "angle definition direction")
    require(direction[0] == 0 and direction != endpoints[0],
            "angle direction reference is not a distinct plane on the fixed instance")
    check_active()
    return endpoints, direction


def _angle_mate_faces(app, mate, roles, faces, components, interfaces, check_active):
    require(integer(read(mate, "Alignment"), "mate alignment") == 0, "only aligned mates are supported")
    count = integer(read(mate, "GetMateEntityCount"), "angle IMate2 entity count")
    require(count == 3, f"angle IMate2 must have three entities, native count was {count}")
    observed = set()
    for index in range(count):
        check_active()
        native = read(mate, "MateEntity", index)
        require(native is not None, "angle IMate2 entity is missing")
        entity = interfaces.bind(native, "IMateEntity2")
        component = read(entity, "ReferenceComponent")
        require(component is not None, "angle IMate2 entity has no reference component")
        owner = unique_index(app, component, components, "angle IMate2 reference component")
        plane = _angle_plane(app, read(entity, "Reference"), faces, components, interfaces, check_active,
                             "angle IMate2 plane")
        require(plane[0] == owner, "angle IMate2 reference component disagrees with its face owner")
        require(plane not in observed, "angle IMate2 repeats an entity")
        observed.add(plane)
    endpoints, direction = roles
    expected = {*endpoints, direction}
    require(observed == expected,
            f"angle IMate2 entities differ from the typed endpoints and direction: "
            f"observed {sorted(observed)}, expected {sorted(expected)}")
    check_active()


def _component_mate(obj, interfaces):
    import pythoncom
    import pywintypes

    info = interfaces.info("IMateInPlace")
    try:
        native_call(STAGE, "GetMates.QueryInterface.IMateInPlace",
                    lambda: obj._oleobj_.QueryInterface(info.GetTypeAttr().iid, pythoncom.IID_IDispatch))
    except pywintypes.com_error as error:
        if error.hresult != -2147467262:  # E_NOINTERFACE
            raise
    else:
        require(False, "in-place mates are unsupported")
    return interfaces.bind(obj, "IMate2")


def _endpoints(app, mate, components, faces, surface, interfaces, check_active, *,
               check_returned_owner, allow_anti_aligned=False):
    alignment = integer(read(mate, "Alignment"), "mate alignment")
    require(alignment == 0 or (alignment == 1 and allow_anti_aligned),
            "only aligned mates are supported in this inventory")
    count = integer(read(mate, "GetMateEntityCount"), "mate endpoint count")
    require(count == 2, f"mate must have exactly two endpoints, native count was {count}")
    ends = []
    for index in range(2):
        check_active()
        native = read(mate, "MateEntity", index)
        require(native is not None, "mate endpoint is missing")
        entity = interfaces.bind(native, "IMateEntity2")
        component = read(entity, "ReferenceComponent")
        require(component is not None, "mate endpoint has no reference component")
        owner_index = unique_index(app, component, components, "mate reference component")
        reference = read(entity, "Reference")
        require(reference is not None, "mate endpoint has no reference")
        face = faces[unique_index(app, reference, [item[3] for item in faces], "mate face")]
        require(face[0] == owner_index and face[2] == surface, "mate reference has a different owner or surface")
        if check_returned_owner:
            check_active()
            owner = read(interfaces.bind(reference, "IEntity"), "GetComponent")
            require(owner is not None and unique_index(app, owner, components, "mate endpoint owner") == owner_index,
                    "mate endpoint lacks the exact assembly-context owner")
        ends.append((owner_index, face[1], face[2]))
    require({end[0] for end in ends} == {0, 1}, "mate does not join both planned instances")
    check_active()
    return tuple(sorted(ends)), alignment


@dataclass(frozen=True)
class Component:
    native: object
    source: object
    facts: dict


def _component(component, *, snapshot_pose=False, instance_configuration=None):
    require(instance_configuration is None or snapshot_pose is True, "instance configuration requires a snapshot")
    source = read(component, "GetModelDoc2")
    require(source is not None and read(source, "GetType") == 1, "resolved top-level part required")
    state = require_snapshot_document(source) if snapshot_pose else require_clean_readonly(source)
    path = text(read(component, "GetPathName"), "component path")
    require(Path(path).suffix.casefold() == ".sldprt" and Path(path).is_file()
            and path.casefold() == state["path"].casefold(), "saved external part required")
    name = text(read(component, "Name2"), "component name")
    suppression = integer(read(component, "GetSuppression2"), "component suppression")
    fixed, virtual = read(component, "IsFixed"), read(component, "IsVirtual")
    require(suppression in (2, 3) and type(fixed) is bool and virtual is False,
            "resolved nonvirtual component required")
    evidence = {}
    if instance_configuration is None:
        referenced = text(read(component, "ReferencedConfiguration"), "referenced configuration")
        require(referenced == state["configuration"],
                f"component configuration differs (component={name}, referenced={referenced}, active={state['configuration']})")
    else:
        evidence.update(instance_configuration=instance_configuration,
                        instance_configuration_id=instance_identity(source, state, component, instance_configuration))
    return Component(component, source, dict(name=name, state=state, pose=transform(component),
                                             suppression=suppression, fixed=fixed, path=path, **evidence))


def _catalog(document):
    components = sequence(read(document, "GetComponents", True), "top-level components", 2)
    require(1 <= len(components) == integer(read(document, "GetComponentCount", True), "component count") <= 2,
            "one or two complete top-level parts required")
    return components


def _require_idle_edit(app, document, *, selection_guard=None):
    require(same(app, read(document, "GetEditTarget"), document), "assembly is not its edit target")
    edit = read(document, "GetEditTargetComponent")
    require(edit is None or read(edit, "IsRoot") is True, "component editing is in progress")
    selection, extension = read(document, "SelectionManager"), read(document, "Extension")
    require(selection is not None and extension is not None, "assembly edit state is unavailable")
    selected = integer(read(selection, "GetSelectedObjectCount2", -1), "selection count")
    rebuild = integer(read(extension, "NeedsRebuild2"), "needs rebuild")
    if rebuild or (selected and selection_guard is None):
        problems = []
        if selected and selection_guard is None:
            problems.append("empty selection required")
        if rebuild:
            problems.append("fully rebuilt assembly required")
        require(False, ", ".join(problems) + f" (selection_count={selected}, needs_rebuild={rebuild})")
    if selection_guard is not None:
        selection_guard(selection, selected)


@dataclass(frozen=True)
class Inventory:
    assembly: dict
    sources: list
    mates: list
    verify_context: Callable[[], None]
    census: Optional[AssemblyTargetCensus]
    components: tuple
    tree: tuple
    features: tuple


def verify_cylinder_source(app, planned, census, indices):
    """A cylinder's parametrization has no common sign across unrelated faces."""
    fixed, moving = planned
    components = census.value["components"]
    require(same(app, fixed.source, moving.source) and fixed.facts["state"] == moving.facts["state"],
            "anti-aligned concentric requires two instances of one source part", "UnsupportedAssemblyMateScope")
    require(indices[0] == indices[1] and all(
        [f["index"] for f in c["faces"] if f["geometry"]["surface_kind"] == "cylinder"] == [index]
        for c, index in zip(components, indices)
    ), "anti-aligned concentric requires one unambiguous source cylinder", "UnsupportedAssemblyMateScope")
    left = census.bindings[indices[0]]
    right = census.bindings[len(components[0]["faces"]) + indices[1]]
    require(same(app, left.source, right.source)
            and components[0]["faces"][indices[0]]["geometry"] == components[1]["faces"][indices[1]]["geometry"],
            "anti-aligned endpoints differ from the same native source cylinder", "MateTargetMismatch")
    require(all(c["transform"] == item.facts["pose"] for c, item in zip(components, planned)),
            "component pose changed during cylinder census", "AssemblyMateStale")


def _verify_reversed_cylinders(app, planned, census, endpoints):
    components = census.value["components"]
    indices = [end["face_index"] for end in endpoints]
    verify_cylinder_source(app, planned, census, indices)
    offset, _ = separation(components, endpoints, "cylinder")
    dot = signed_cylinder_dot(components, indices)
    require(offset <= LINEAR_TOLERANCE_MM and abs(1 + dot) <= PARALLEL_TOLERANCE,
            "anti-aligned cylinder axes are offset or not opposing", "MateSolveFailed")


def observe(app, document, *, document_id, expected_update_stamp, writable=False, allow_modified=False,
            configuration_state=None, reversed_postflight=False):
    require_active_assembly(app, document, stage=STAGE)
    require(read(app, "RevisionNumber") == "33.5.0", "only SOLIDWORKS 2025 SP5 is supported",
            "UnsupportedAssemblyMateScope")
    state_reader = document_state
    if configuration_state is not None:
        active, ids = configuration_state

        def configuration_reader(current):
            require(read_configurations(current) == (active, ids), "assembly configurations changed", "AssemblyMateStale")
            return active

        def state_reader(current):
            return document_state(current, configuration_reader=configuration_reader)

        def assembly_guard(current):
            if writable:
                return require_writable_assembly(current, allow_modified=allow_modified,
                                                 configuration_reader=configuration_reader)
            return require_clean_readonly(current, configuration_reader=configuration_reader)

        state = assembly_guard(document)
    else:
        state = (require_writable_assembly(document, allow_modified=allow_modified)
                 if writable else require_clean_readonly(document))
    require(state["update_stamp"] == expected_update_stamp,
            "assembly update stamp changed before enumeration", "DocumentUpdateConflict")
    path = Path(state["path"])
    require(path.suffix.casefold() == ".sldasm" and path.is_file(), "saved assembly required")

    def check_active():
        require_active_assembly(app, document, stage=STAGE)
        require(state_reader(document) == state, "assembly state changed during mate enumeration", "AssemblyMateStale")

    _require_idle_edit(app, document)
    planned = sorted((_component(item) for item in _catalog(document)),
                     key=lambda item: (not item.facts["fixed"], item.facts["name"]))
    require(len({item.facts["name"] for item in planned}) == len(planned), "component names are ambiguous")
    if len(planned) == 2:
        require(not same(app, planned[0].native, planned[1].native)
                and [item.facts["fixed"] for item in planned] == [True, False],
                "a distinct fixed and floating pair is required")
    require(not writable or len(planned) == 2, "mate creation requires two resolved parts", "UnsupportedAssemblyMateScope")

    def check_context():
        check_active()
        _require_idle_edit(app, document)
        require(read(read(document, "SketchManager"), "ActiveSketch") is None, "assembly sketch editing is in progress")
        current = _catalog(document)
        require(len(current) == len(planned), "top-level assembly catalog changed", "AssemblyMateStale")
        for item in planned:
            observed = _component(current[unique_index(app, item.native, current, "top-level component")])
            require(same(app, item.source, observed.source) and observed.facts == item.facts,
                    "component or source state changed during mate enumeration", "AssemblyMateStale")
        check_active()

    features, all_features = _mate_features(app, document, check_active)
    if configuration_state is not None:
        require(len(features) == 1 and features[0][0] == "MateParallel" and len(planned) == 2,
                "configured mate observation requires one planar parallel mate and two instances",
                "UnsupportedAssemblyMateScope")
    rows, expected = [], Counter()
    by_type = {native: (kind, surface) for native, kind, surface in KINDS.values()}
    angle_roles = None
    anti_aligned_read = not writable and configuration_state is None and len(features) == 1
    reversed_solve = (reversed_postflight and writable and allow_modified and configuration_state is None
                      and len(features) == 1 and features[0][0] == "MateConcentric")
    anchors = [item.native for item in planned]
    faces = []
    interfaces = None
    census = None
    if features or writable:
        require(len(planned) == 2, "one-part fixtures must have an empty MateGroup")
        names = [item.facts["name"] for item in planned]
        if configuration_state is not None:
            census = _observe_active_targets(
                app, document, names, MAX_FACES,
                assembly_guard,
                state_reader=state_reader,
            )
        else:
            census = (observe_writable_active_targets(app=app, document=document, components=names,
                                                      allow_modified=allow_modified) if writable else
                      observe_readonly_active_targets(app=app, document=document, components=names))
        offset = 0
        require(census.value["assembly"] == state, "face census assembly changed", "AssemblyMateStale")
        for index, (item, component) in enumerate(zip(planned, census.value["components"])):
            require(component["name"] == item.facts["name"] and component["source_state"] == item.facts["state"],
                    "face census component or source changed", "AssemblyMateStale")
            for face in component["faces"]:
                binding = census.bindings[offset]
                require(same(app, binding.component, item.native), "face census component identity changed", "AssemblyMateStale")
                faces.append((index, face["index"], face["geometry"]["surface_kind"], binding.resolved))
                offset += 1
        require(offset == len(census.bindings), "face binding inventory differs")
        check_context()
    if features:
        paired = sorted(KINDS[name][1] for name, _ in features) == ["concentric", "distance"]
        require(len(features) == 1 or paired or
                all(KINDS[name][1] in ("coincident", "concentric") for name, _ in features),
                "only an unlocked concentric guide may accompany a distance mate", "UnsupportedAssemblyMateScope")
        interfaces = OfficialInterfaces(app)
        interfaces.check_resolver()
        extension = interfaces.bind(read(document, "Extension"), "IModelDocExtension")
        tree = [interfaces.bind(feature, "IFeature") for _, feature in features]
        identities = set()
        for index, feature in enumerate(tree):
            check_active()
            feature_type, native_feature = features[index]
            require(same(app, native_feature, feature), "official binding changed the authoritative feature identity")
            native_type, kind, surface = KINDS[feature_type]
            definition = _healthy_feature(feature, kind, interfaces, native_feature=native_feature)
            ref = _reference_bytes(read(extension, "GetPersistReference3", feature))
            resolved = interfaces.bind(_resolve(extension, ref, stage=STAGE), "IFeature")
            require(unique_index(app, resolved, tree, "same-document mate feature readback") == index,
                    "same-document reference returned a different MateGroup feature")
            identity = "am-" + hashlib.sha256(
                f"{document_id}\0{state['configuration']}\0{expected_update_stamp}\0".encode() + ref).hexdigest()
            require(identity not in identities, "mate feature IDs collide")
            identities.add(identity)
            specific = read(feature, "GetSpecificFeature2")
            require(specific is not None, "mate feature has no native definition")
            mate = interfaces.bind(specific, "IMate2")
            require(integer(read(mate, "Type"), "tree mate type") == native_type, "tree mate type differs from feature")
            alignment = 0
            if kind == "angle":
                options = definition.pop("angle_definition")
                angle_roles = native_call(STAGE, "AngleMateFeatureData.EntityRoles", lambda: _angle_definition_faces(
                    app, options, faces, anchors, interfaces, check_active))
                native_call(STAGE, "Angle.IMate2.EntityRoles", lambda: _angle_mate_faces(
                    app, mate, angle_roles, faces, anchors, interfaces, check_active))
                endpoints, _ = angle_roles
            else:
                endpoints, alignment = _endpoints(
                    app, mate, anchors, faces, surface, interfaces, check_active, check_returned_owner=False,
                    allow_anti_aligned=(anti_aligned_read and kind in ("coincident", "concentric"))
                    or (reversed_solve and kind == "concentric"))
            relation = (native_type, alignment, endpoints)
            require(expected[relation] == 0, "authoritative mates have a repeated endpoint relationship")
            expected[relation] += 1
            row = dict(mate_id=identity, name=text(read(feature, "Name"), "mate name"), kind=kind,
                       alignment="anti-aligned" if alignment == 1 else "aligned", endpoints=[
                           dict(component_name=names[owner], face_index=face, surface_kind=geometry)
                           for owner, face, geometry in endpoints], **definition)
            if alignment == 1 and kind == "concentric":
                _verify_reversed_cylinders(app, planned, census, row["endpoints"])
            elif alignment == 1:
                components = census.value["components"]
                gap, _ = separation(components, row["endpoints"], "plane")
                residual = opposite_plane_residual(components, tuple(end[1] for end in endpoints))
                require(gap <= LINEAR_TOLERANCE_MM and residual <= PARALLEL_TOLERANCE,
                        "anti-aligned coincident planes are not solved with opposing outward normals", "MateSolveFailed")
            if kind == "parallel":
                _, residual = separation(census.value["components"], row["endpoints"], surface)
                require(residual <= PARALLEL_TOLERANCE, "mate planes are not parallel", "MateSolveFailed")
            if kind == "distance":
                gap, parallel = separation(census.value["components"], row["endpoints"], surface)
                require(abs(gap - row["distance_mm"]) <= LINEAR_TOLERANCE_MM and parallel <= PARALLEL_TOLERANCE,
                        "solved plane separation differs from native distance", "MateSolveFailed")
                row["solved_distance_mm"] = gap
            if paired and kind == "concentric":
                offset, parallel = separation(census.value["components"], row["endpoints"], "cylinder")
                require(offset <= LINEAR_TOLERANCE_MM and parallel <= PARALLEL_TOLERANCE,
                        "guide axes do not coincide", "MateSolveFailed")
            rows.append(row)

    for item in planned:
        check_context()
        refs = sequence(read(item.native, "GetMates"), "component mates", MAX_MATES)
        require(len(refs) == len(rows), "component mate count differs from MateGroup")
        actual = Counter()
        for obj in refs:
            check_active()
            require(interfaces is not None, "component mate lacks an authoritative feature")
            mate = _component_mate(obj, interfaces)
            native_type = integer(read(mate, "Type"), "component mate type")
            require(native_type in by_type, "unsupported component mate type")
            kind, surface = by_type[native_type]
            alignment = 0
            if kind == "angle":
                require(angle_roles is not None, "component angle has no authoritative angle definition")
                native_call(STAGE, "Angle.IMate2.EntityRoles", lambda: _angle_mate_faces(
                    app, mate, angle_roles, faces, anchors, interfaces, check_active))
                endpoints, _ = angle_roles
            else:
                endpoints, alignment = _endpoints(
                    app, mate, anchors, faces, surface, interfaces, check_active, check_returned_owner=True,
                    allow_anti_aligned=(anti_aligned_read and kind in ("coincident", "concentric"))
                    or (reversed_solve and kind == "concentric"))
            relation = (native_type, alignment, endpoints)
            actual[relation] += 1
            require(actual[relation] <= expected[relation], "component mate relationship is unexpected or repeated")
        require(actual == expected, "component mate relationships differ from MateGroup")
        check_context()
    if angle_roles is not None:
        endpoints, direction = angle_roles
        reference_index = direction[1]
        row, = rows
        angle, axial = signed_plane_angle(census.value["components"], tuple(end[1] for end in endpoints),
                                          reference_index)
        require(axial <= PARALLEL_TOLERANCE and abs(angle - row["angle_deg"]) <= ANGLE_SOLVE_TOLERANCE_DEG,
                f"solved signed plane angle {angle:.9g}° differs from native {row['angle_deg']:.9g}°"
                f" or the direction is not perpendicular (residual {axial:.9g})", "MateSolveFailed")
        row.update(solved_angle_deg=angle, direction_reference=dict(
            component_name=names[0], face_index=reference_index, surface_kind="plane"))
    sources = [dict(component_name=item.facts["name"], document=item.facts["state"]) for item in planned]
    return Inventory(state, sources, rows, check_context, census, tuple(planned),
                     tuple(feature for _, feature in features), tuple(all_features))



def read_configurations(document):
    names = sequence(read(document, "GetConfigurationNames"), "configuration names", 2)
    require(len(names) == integer(read(document, "GetConfigurationCount"), "configuration count") == 2
            and len(set(names)) == 2, "two distinct configurations required", "UnsupportedAssemblyMateScope")
    active = read(read(document, "ConfigurationManager"), "ActiveConfiguration")
    active_name = text(read(active, "Name"), "active configuration")
    ids = {}
    for name in names:
        text(name, "configuration name")
        configuration = read(document, "GetConfigurationByName", name)
        require(configuration is not None and read(configuration, "Name") == name
                and read(configuration, "GetParent") is None, "independent named configuration required",
                "UnsupportedAssemblyMateScope")
        ids[name] = integer(read(configuration, "GetID"), "configuration ID")
    require(active_name in ids and ids[active_name] == integer(read(active, "GetID"), "active configuration ID")
            and len(set(ids.values())) == 2 and all(value >= 0 for value in ids.values()),
            "configuration IDs differ or collide", "AssemblyMateStale")
    return active_name, ids


def observe_configurations(app, document, *, document_id, expected_update_stamp, writable=False, allow_modified=False):
    import pythoncom
    from win32com.client import VARIANT

    require_active_assembly(app, document, stage=STAGE)
    active, ids = read_configurations(document)
    inventory = observe(app, document, document_id=document_id, expected_update_stamp=expected_update_stamp,
                        configuration_state=(active, ids), writable=writable, allow_modified=allow_modified)
    feature, = inventory.tree
    configurations = []
    for name, identifier in sorted(ids.items(), key=lambda item: item[1]):
        inventory.verify_context()
        names = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, (name,))
        result = sequence(read(feature, "IsSuppressed2", 3, names), "named mate suppression", 1)
        inventory.verify_context()
        require(len(result) == 1 and type(result[0]) is bool, "named mate suppression is unavailable")
        suppressed, = result
        require(name != active or suppressed is False, "named active suppression differs")
        configurations.append(dict(name=name, configuration_id=identifier, suppressed=suppressed))
    return inventory, configurations
