"""M15 native candidate: exact MirrorPattern dependency plus seed-only depth edit.

No mirror setter, creation, retry, undo or save. Unknown native shapes fail closed.
AccessSelections is an owned transient mutation, including when it raises/returns false.
"""

from ..mirror_seed_depth import OPERATION, near, require, verify_geometry
from .native_trace import native_call
from .windows import _com_value as get, _error
from .windows_feature_depth import _running_command
from .windows_feature_depth_edits import set_extrusion_depth_windows
from .windows_feature_depth_profiles import prepare_profiled_extrusion_depth_edit_windows_with_definition
from .windows_feature_inspection import _state, _same, _types
from .windows_feature_selections import _healthy, _measurement, _same_geometry
from .windows_fillets import _chamfer_line, _null_dispatch, _supported_chamfer_host
from .windows_part_template import _TEMPLATE, check_controls
from .windows_mirrors import _feature_tree, _identity, _matches_datum
from .windows_linear_patterns import _BOX_LINES
from .windows_sketches import _standard_plane
from .windows_sketch_inspection import _list_features
from .windows_edge_observation import observe_part_edges_with_handles
from .windows_entity_observation import observe_part_faces_with_handles


# Non-model folders are named by native type, never by localized display names.
_FOLDERS = frozenset(("HistoryFolder", "SensorFolder", "DetailCabinet", "MaterialFolder",
                      "NotesAreaFtrFolder", "SolidBodyFolder", "SurfaceBodyFolder", "CommentsFolder"))


def call(name, function):
    return native_call("mirror-seed-depth", name, function)


def _tree_unchanged(app, document, original):
    current = _feature_tree(document)
    require(len(current) == len(original) and all(
        a[1:] == b[1:] and _identity(app, a[0], b[0]) for a, b in zip(original, current)),
        "mirror edit changed feature tree identity/order")


# FirstFeature/GetNextFeature supplies only roots. The shared template also
# contains annotation, lighting and configuration children in depth-first order.
_TEMPLATE_ROOTS = (
    "FavoriteFolder", "HistoryFolder", "SelectionSetFolder", "SensorFolder",
    "DocsFolder", "DetailCabinet", "InkMarkupFolder", "EnvFolder",
    "SolidBodyFolder", "SurfaceBodyFolder", "CommentsFolder", "EqnFolder",
    "MaterialFolder", "RefPlane", "RefPlane", "RefPlane", "OriginProfileFeature",
    "ConfigTableFolder",
)


def _check_template_tree(app, document, roots, tail):
    require(tail in (
        ("ProfileFeature", "Extrusion", "ProfileFeature", "Cut", "MirrorPattern"),
        ("ProfileFeature", "Boss", "ProfileFeature", "Cut", "MirrorPattern"),
    ), "unknown modeling tail outside M15 fixture")
    expanded = [(f, _types(f)[1]) for f in _list_features(app, document)]
    require(tuple(kind for _, kind in expanded) == _TEMPLATE + tail,
            "unexpected M15 template subfeatures")
    # A matching type cannot substitute another root of the same kind.
    root_index = 0
    for feature, kind in expanded:
        if root_index < len(roots) and roots[root_index][2] == kind:
            require(_identity(app, feature, roots[root_index][0]), "M15 root identity mismatch")
            root_index += 1
    require(root_index == len(roots), "M15 template root missing")
    check_controls(app, document, expanded, read=get, require=require, identical=_identity)


def targets(app, document, seed, mirror):
    tree = _feature_tree(document)
    kinds = [kind for _, _, kind in tree]
    if tuple(kinds[:len(_TEMPLATE_ROOTS)]) == _TEMPLATE_ROOTS:
        _check_template_tree(app, document, tree, tuple(kinds[len(_TEMPLATE_ROOTS):]))
    else:
        require(len(tree) <= 100 and all(kind in _FOLDERS or kind in (
            "RefPlane", "OriginProfileFeature", "ProfileFeature", "Boss", "Extrusion", "Cut", "MirrorPattern")
            for kind in kinds), "unknown feature tree outside M15 fixture")
    require(kinds.count("RefPlane") == 3 and kinds.count("OriginProfileFeature") == 1
            and kinds.count("Cut") == kinds.count("MirrorPattern") == 1
            and kinds.count("Boss") + kinds.count("Extrusion") == 1
            and kinds.count("ProfileFeature") <= 2, "M15 requires one boss, one Cut and one MirrorPattern")
    require(_identity(app, next(f for f, _, k in tree if k == "Cut"), seed)
            and _identity(app, next(f for f, _, k in tree if k == "MirrorPattern"), mirror)
            and not _identity(app, seed, mirror), "exact seed and mirror objects required")
    origin = kinds.index("OriginProfileFeature")
    require(all(i < origin for i, kind in enumerate(kinds) if kind == "RefPlane")
            and max(i for i, kind in enumerate(kinds) if kind in ("Boss", "Extrusion")) < kinds.index("Cut")
            < kinds.index("MirrorPattern"), "standard plane prelude/feature order differs")
    for feature, _, kind in tree:
        if kind == "ProfileFeature":
            owner = get(feature, "GetOwnerFeature")
            require(any(_identity(app, owner, f) for f, _, k in tree if k in ("Boss", "Extrusion", "Cut")),
                    "unowned extra sketch outside M15 fixture")
    datum = _standard_plane(document, "right", primary_only=True)
    require(datum is not None, "standard right datum unavailable")
    return tree, datum


def geometry(app, document, depth):
    faces, _ = observe_part_faces_with_handles(app, document)
    edges, _ = observe_part_edges_with_handles(app, document)
    require(faces["ok"] is True and faces["body_count"] == 1 and edges["ok"] is True,
            "complete native geometry unavailable")
    require(_BOX_LINES <= {_chamfer_line(row) for row in edges["edges"]}, "outer block edges differ")
    metrics = _measurement(document)
    verify_geometry(faces["faces"], metrics, depth)
    _healthy(document)
    return metrics


def observe_mirror(*, app, document, seed, mirror, depth, original, datum, read_only=False):
    """Explicit owned access, also usable by a separately authorized reader probe.

    This is NOT a public pure-read operation. Returned records contain no COM handles.
    A failure preserves its first error and every release/restoration error.
    """
    life = dict.fromkeys(("attempted", "acquired", "release_attempted", "released", "state_restored"), False)
    result = dict(ok=False, selection_access=life, cleanup_errors=[])
    definition = before = measured = None
    try:
        require(_supported_chamfer_host(app), "M15 requires native Windows SOLIDWORKS 33.5.0")
        require(get(document, "GetType") == 1 and get(document, "IsOpenedReadOnly") is read_only
                and get(document, "IsOpenedViewOnly") is False
                and get(document, "GetConfigurationCount") == 1, "M15 document mode/configuration differs")
        before, edit, foreground = _state(app, document)
        result["before"] = before
        selection = get(document, "SelectionManager")
        require(not before["editing"] and _same(app, foreground, document)
                and _running_command(app)["ui_active"] is False
                and selection.GetSelectedObjectCount2(-1) == 0, "active idle part with empty selection required")
        require(all(get(mirror, key) is False for key in ("IsFrozen", "IsRolledBack")),
                "protected mirror is unsupported")
        _tree_unchanged(app, document, original)
        require(_identity(app, _standard_plane(document, "right", primary_only=True), datum), "datum identity changed")
        measured = geometry(app, document, depth)
        definition = call("MirrorPattern.GetDefinition", lambda: get(mirror, "GetDefinition"))
        require(definition is not None, "MirrorPattern definition unavailable")
        ready, ready_edit, ready_foreground = _state(app, document)
        require(ready == before and _same(app, edit, ready_edit) and _same(app, foreground, ready_foreground),
                "native state changed before mirror access")
        life["attempted"] = True
        acquired = call("MirrorPattern.AccessSelections", lambda: definition.AccessSelections(document, _null_dispatch()))
        life["acquired"] = acquired is True
        require(acquired is True, "MirrorPattern access did not return true")
        plane_type = get(definition, "GetMirrorPlaneType")
        seeds = get(definition, "PatternFeatureArray")
        face_count = get(definition, "GetMirrorFaceCount")
        faces = get(definition, "MirrorFaceArray")
        require(type(plane_type) is int and plane_type == 1, "mirror plane type is not datum")
        require(isinstance(seeds, (tuple, list)) and len(seeds) == 1 and _identity(app, seeds[0], seed),
                "mirror seed identity/count differs")
        require(_matches_datum(app, get(definition, "Plane"), datum), "mirror plane identity differs")
        require(type(face_count) is int and face_count == 0
                and (faces is None or isinstance(faces, (tuple, list)) and len(faces) == 0),
                "face mirror or unknown face collection is unsupported")
        require(get(definition, "GeometryPattern") is False, "geometry-only mirror is unsupported")
        result["definition"] = dict(plane_type=plane_type, plane_matches=True, seed_matches=True,
                                    seed_count=len(seeds), face_count=face_count, geometry_pattern=False)
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if life["attempted"]:
            life["release_attempted"] = True
            try:
                call("MirrorPattern.ReleaseSelectionAccess", lambda: get(definition, "ReleaseSelectionAccess"))
                life["released"] = True
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="ReleaseSelectionAccess", error=str(exc)))
        if life["attempted"] and before is not None:
            try:
                after, after_edit, after_foreground = _state(app, document)
                result["after"] = after
                require(after["update_stamp"] - before["update_stamp"] in (0, 2),
                        "unrecognized update-stamp change during mirror access")
                require(all(before[k] == after[k] for k in ("configuration", "modified", "editing", "foreground_present"))
                        and _same(app, edit, after_edit) and _same(app, foreground, after_foreground)
                        and selection.GetSelectedObjectCount2(-1) == 0, "mirror access state was not restored")
                _tree_unchanged(app, document, original)
                require(_identity(app, _standard_plane(document, "right", primary_only=True), datum), "datum changed on release")
                repeated = geometry(app, document, depth)
                require(_same_geometry(measured, repeated), "mirror access changed geometry")
                final, final_edit, final_foreground = _state(app, document)
                require(final == after and _same(app, after_edit, final_edit)
                        and _same(app, after_foreground, final_foreground), "state drift after mirror release")
                result.update(depth_mm=depth, metrics=repeated, tree_preserved=True)
                life["state_restored"] = life["released"]
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="verify-restoration", error=str(exc)))
    if result["cleanup_errors"]:
        result.setdefault("error", dict(type="MirrorRestorationFailed", message="mirror observation cleanup failed"))
    result["ok"] = "error" not in result and all(life.values())
    return result


def set_mirror_seed_depth(*, app, document, seed, mirror, depth_mm, check_target):
    result = dict(ok=False, action=OPERATION,
                  mutation=dict.fromkeys(("staging_attempted", "configuration_scope_applied", "commit_attempted", "committed"), False),
                  observation_may_have_changed=False)
    checks = {}
    try:
        require(type(depth_mm) in (int, float) and depth_mm in (4, 6), "only target 4 or 6 mm is supported")
        result["requested_depth_mm"] = depth_mm
        require(_supported_chamfer_host(app), "M15 requires native Windows SOLIDWORKS 33.5.0")
        check_target(_state(app, document)[0]["update_stamp"], initial=True)
        original, datum = targets(app, document, seed, mirror)
        preliminary, _ = prepare_profiled_extrusion_depth_edit_windows_with_definition(
            app=app, document=document, feature=seed)
        require(preliminary["ok"], "seed preliminary controls/profile unavailable: " + str(preliminary.get("error", "")))
        old_depth = preliminary["definition"]["depth_mm"]
        require((old_depth, depth_mm) in ((4, 6), (6, 4)), "only 4 to 6 or 6 to 4 mm changes are supported")
        profile = preliminary["profile"]["geometry"]
        require(profile["kind"] == "circle" and near(profile["radius_mm"], 2)
                and all(near(profile["center_mm"][a], v) for a, v in zip("xyz", (10, 0, 0))),
                "exact offset circular seed profile required")

        def observe(phase, depth):
            row = observe_mirror(app=app, document=document, seed=seed, mirror=mirror,
                                 depth=depth, original=original, datum=datum)
            checks[phase] = row
            if not row["ok"]:
                raise RuntimeError(row.get("error", {}).get("message", "mirror observation failed"))

        observe("before", old_depth)

        def before_commit(state):
            check_target(state["update_stamp"], initial=False)
            _tree_unchanged(app, document, original)
            require(_identity(app, _standard_plane(document, "right", primary_only=True), datum), "datum changed before seed write")
            geometry(app, document, old_depth)

        native = set_extrusion_depth_windows(app=app, document=document, feature=seed, depth_mm=depth_mm,
                                             before_commit=before_commit,
                                             after_rebuild=lambda: observe("after", depth_mm))
        result.update(native)
        if result["ok"]:
            require("after" in checks and near(result["before_depth_mm"], old_depth)
                    and result["depth_changed"] is True, "seed changed outside the M15 edit lifecycle")
    except Exception as exc:
        result.setdefault("error", _error(exc))
        result["ok"] = False
    result["action"] = OPERATION
    if checks:
        result["mirror_checks"] = checks
    # Separate from the generic staging flag: transient observation can advance
    # a stamp or leave an uncertain rollback even before SetDepth is attempted.
    result["observation_may_have_changed"] = any(r["selection_access"]["attempted"] for r in checks.values())
    return result
