"""Re-identify a registered sole distance, write it once, verify the entire free sketch."""
from types import SimpleNamespace

from ..point_distance import OP, TOL, plan, require, verify_motion
from .native_trace import native_call
from .windows import _com_value as read, _dispatch
from .windows_circle_positions import _length
from .windows_dimensions import _configuration, _CURRENT_CONFIGURATION, _integer, _same_dimension, _variant
from .windows_document_detailing import _native_windows
from .windows_entity_observation import _sequence
from .windows_feature_depth import _running_command
from .windows_link_selection import _both, empty
from .windows_linked_diameter import _health
from .windows_segment_edit import _live
from .windows_sketch_rebuild import force_verified_edit
from .windows_sketch_constraints import Profile, _graph, _resolve


def preflight(owner, roles, graph, mode, readonly, axis):
    require(not readonly and len(graph) == int(mode == "verify")
            and not _sequence(read(owner.feature, "GetChildren"), "sketch children"),
            "binding requires only one driving dimension and no child feature")
    require(all(index == 0 and role == "center" for index, (_, role) in roles), "circle centers required")
    keys = [role[0] for _, role in roles]
    plan(owner.rows, keys, axis, 0.)
    return keys


def _driver(owner, doc, config, relation, axis, expected, original=None):
    display = _dispatch(read(relation, "GetDisplayDimension"))
    facts, dimension = _length(owner.app, doc, owner.feature, display,
                               "center_x" if axis == 0 else "center_y", config, False)
    first = read(owner.feature, "GetFirstDisplayDimension")
    require(first is not None and owner.feature.GetNextDisplayDimension(first) is None
            and abs(facts["value"]-expected) <= TOL, "unexpected driver count or distance")
    targets = [first.GetDimension2(0)]
    if original is not None:
        targets.append(original)
    for other in targets:
        require(other is not None and _same_dimension(owner.app, dimension, other)
                and _same_dimension(owner.app, other, dimension), "distance identity changed")
    return dimension


def capture(owner, doc, config, stamp, roles, key, handles, values):
    axis = key[2]-11
    require(len(handles) == 1 and key in handles, "expected sole bound distance")
    dim = _driver(owner, doc, config, handles[key], axis, values["distance_mm"])
    refs = {}
    _live(owner.app, read(doc, "Extension"), owner.sketch, owner.rows, refs)
    return SimpleNamespace(axis=axis, roles=roles, key=key, config=config, stamp=stamp, feature=owner.feature,
                           dimension=dim, sketch=owner.sketch, snapshot=owner.fingerprint(), refs=refs,
                           old=values["distance_mm"], relation=values["relation"], consumed=False)


def _check(app, doc, binding, guard, stamp):
    guard()
    require(_native_windows() and read(app, "RevisionNumber") == "33.5.0"
            and read(app, "Visible") is False and _integer(app, "GetDocumentCount") == 1
            and _both(app, read(app, "ActiveDoc"), doc) and _integer(doc, "GetType") == 1
            and _integer(doc, "GetConfigurationCount") == 1 and _configuration(doc) == binding.config
            and read(doc, "IsOpenedReadOnly") is False and read(doc, "IsOpenedViewOnly") is False
            and read(read(doc, "SketchManager"), "ActiveSketch") is None
            and not _running_command(app)["ui_active"], "expected idle active isolated single-configuration part")
    empty(read(doc, "SelectionManager"))
    if stamp is not None:
        require(_integer(doc, "GetUpdateStamp") == stamp, "stale point distance")


def _observe(app, doc, binding, scope, expected):
    owner = Profile(app, doc, binding.feature, scope, False)
    require(_both(app, owner.sketch, binding.sketch) and set(owner.rows) == set(binding.refs),
            "registered sketch or segment census changed")
    _live(app, read(doc, "Extension"), owner.sketch, owner.rows, binding.refs)
    key, _, _ = _resolve([owner], binding.roles, dict(relation=binding.relation, distance_mm=expected))
    graph, handles = _graph([owner], doc, binding.config, False)
    keys = preflight(owner, binding.roles, graph, "verify", False, binding.axis)
    require(key == binding.key and key in graph, "wrong driving relation")
    dim = _driver(owner, doc, binding.config, handles[key], binding.axis, expected, binding.dimension)
    return owner, keys, dim, graph[key]


def verify_others(previous, current, keys):
    require(previous.frame == current.frame and previous.membership == current.membership
            and previous.rows.keys() == current.rows.keys(), "topology or sketch frame changed")
    for k, old in previous.rows.items():
        new = current.rows[k]
        require(old["construction"] is new["construction"], "construction changed")
        if k in keys:
            require(old["geometry"]["radius_mm"] == new["geometry"]["radius_mm"],
                    "target hole radius changed")
        else:
            require(old["geometry"] == new["geometry"] and old.get("length_mm") == new.get("length_mm"),
                    "non-target segment changed")


def edit(app, doc, binding, scope, new, guard, result):
    proof = result["point_distance"]
    old, axis = binding.old, binding.axis
    _check(app, doc, binding, guard, binding.stamp)
    _health(doc, tree_end=True)
    owner, keys, dim, (name, _) = _observe(app, doc, binding, scope, old)
    require(owner.fingerprint() == binding.snapshot, "profile changed since driver registration")
    before, radii = plan(owner.rows, keys, axis, new-old)
    proof.update(before_mm=before, radii_mm=radii, axis="xy"[axis], driver_name=name)
    arg = _variant("empty", None)
    _check(app, doc, binding, guard, binding.stamp)
    proof.update(attempted=True, may_have_changed=True)
    code = native_call(OP, "SetSystemValue3.center-distance",
                       lambda: dim.SetSystemValue3(new/1000, _CURRENT_CONFIGURATION, arg))
    require(type(code) is int, "invalid setter status")
    result["native_status"] = code
    require(code == 0, "driver setter failed")
    _check(app, doc, binding, guard, None)
    result["rebuilt"] = native_call(OP, "EditRebuild3", lambda: read(doc, "EditRebuild3")) is True
    require(result["rebuilt"], "distance rebuild failed")

    def verify():
        stamp = _integer(doc, "GetUpdateStamp")
        _check(app, doc, binding, guard, stamp)
        require(stamp >= binding.stamp, "regressed update stamp")
        result["needs_rebuild"] = _integer(read(doc, "Extension"), "NeedsRebuild2")
        require(result["needs_rebuild"] == 0, "rebuild still required")
        _health(doc, tree_end=True)
        final, final_keys, _, (current_name, actual) = _observe(app, doc, binding, (*scope[:-1], stamp), new)
        require(name == current_name and final_keys == keys, "driver or center identity changed")
        verify_others(owner, final, keys)
        after, _ = plan(final.rows, keys, axis, 0.)
        verify_motion(before, after, axis, old, new)
        _check(app, doc, binding, guard, stamp)
        return stamp, after, actual

    stamp, after, actual = verify()
    if stamp == binding.stamp:
        def check_force_target():
            _check(app, doc, binding, guard, None)
            require(_both(app, read(binding.feature, "GetSpecificFeature2"), binding.sketch),
                    "changed dimension owner before or after forced rebuild")

        evidence = dict(rebuilt=result["rebuilt"], may_have_changed=proof["may_have_changed"], cleanup_errors=[])
        try:
            force_verified_edit(app, doc, stamp=stamp, operation=OP, result=evidence,
                                check=check_force_target)
        finally:
            for key in ("ordinary_update_stamp", "force_rebuild_attempted", "force_rebuilt"):
                if key in evidence:
                    proof[key] = evidence[key]
        stamp, after, actual = verify()
        require(stamp > binding.stamp, f"distance verified but stamp {stamp} unchanged after ForceRebuild3")
    proof.update(after_mm=after, actual_mm=actual, verified_others=len(owner.rows)-2)
    return stamp
