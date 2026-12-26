"""Recover a saved disk pattern from live native ownership, without rollback.

This preflight only derives the edit baseline. The existing one-shot editor
still verifies the complete face census, the definition's seed and axis, and
the exact old instance count before calling the setter.
"""

from types import SimpleNamespace

from ..circle_count import OP
from ..cut_end import THROUGH_ALL
from ..full_circle import coordinate_keys, inspect_disk, project
from .windows import _com_value as get, _dispatch
from .windows_entity_observation import _geometry, _identical, _integer, _sequence, _single_body
from .windows_entity_references import capture_and_resolve
from .windows_feature_depth import _controls
from .windows_feature_inspection import _state, _types
from .windows_feature_selections import _healthy
from .windows_fillets import _check, _supported_chamfer_host, _volume
from .windows_full_circle import _count, _guard, _match
from .windows_part_template import _TEMPLATE, check_controls
from .windows_sketch_inspection import _list_features


def _source(app, document, pattern, configuration):
    tree = [(item, _types(item)[1]) for item in _list_features(app, document)]
    kinds = tuple(kind for _, kind in tree)
    tail = kinds[len(_TEMPLATE):]
    _check(kinds[:len(_TEMPLATE)] == _TEMPLATE
           and tail == ("ProfileFeature", "Extrusion", "ProfileFeature", "Cut", "CirPattern"),
           f"expected only a disk, through cut and circular pattern after the standard template, got {tail[:8]}")
    _match(app, tree[-1][0], pattern, "registered pattern")
    check_controls(app, document, tree, read=get, require=_check, identical=_identical)
    seed = tree[-2][0]
    for item in (tree[-4][0], seed, pattern):
        controls = _controls(app, document, item)
        _check(controls["configurations"] == [configuration] and not controls["equation_count"]
               and not any(controls[k] for k in ("has_design_table", "read_only", "view_only",
                                                  "suppressed", "frozen", "rolled_back"))
               and not controls["command"]["ui_active"], "unsupported disk feature controls")
    cut = get(seed, "GetDefinition")
    _check(_integer(cut.GetEndCondition(True), "cut end condition") == THROUGH_ALL
           and get(cut, "BothDirections") is False, "single-direction through-all Cut required")
    return seed


def _baseline(app, document, seed, count, principal_axis=None):
    body = _dispatch(_single_body(document))
    owned = _sequence(get(seed, "GetFaces"), "Cut.GetFaces")
    _check(_integer(get(seed, "GetFaceCount"), "seed face count") == len(owned) == 1,
           "Cut must own one hole wall")
    wall = _dispatch(owned[0])
    _match(app, get(wall, "GetBody"), body, "seed body")
    faces = _sequence(get(body, "GetFaces"), "body faces")
    _check(_integer(get(body, "GetFaceCount"), "body face count") == len(faces) == count + 3,
           "unexpected face count for the original pattern")

    # Linear ownership pass. The editor repeats the geometry check with its
    # full duplicate and persistent-reference census before selection access.
    rows, cylinders, ends, matches = [], [], [], []
    for raw in faces:
        face = _dispatch(raw)
        _match(app, get(face, "GetBody"), body, "disk face body")
        hit = _identical(app, wall, face)
        _check(hit == _identical(app, face, wall), "asymmetric seed wall identity")
        row = _geometry(face)
        rows.append(row)
        if row["surface_kind"] == "cylinder":
            cylinder = row["surface_geometry"]["cylinder"]
            cylinders.append((face, cylinder))
            if hit:
                matches.append(cylinder)
        else:
            _check(not hit and row["surface_kind"] == "plane", "unexpected disk or seed face")
            ends.append(project(row["surface_geometry"]["plane"]["point_mm"], principal_axis)[2])
    _check(len(matches) == 1 and len(ends) == 2 and len(cylinders) == count + 1,
           "expected one native seed wall and two end faces")
    outer, axis = max(cylinders, key=lambda pair: pair[1]["radius_mm"])
    hole = matches[0]
    geometry = dict(low_mm=min(ends), depth_mm=max(ends)-min(ends), outer_radius_mm=axis["radius_mm"],
                    hole_radius_mm=hole["radius_mm"])
    axis_key, seed_key, _ = coordinate_keys(principal_axis)
    geometry[axis_key] = list(project(axis["axis_point_mm"], principal_axis)[:2])
    geometry[seed_key] = list(project(hole["axis_point_mm"], principal_axis)[:2])
    if principal_axis is not None:
        geometry["principal_axis"] = principal_axis
    inspect_disk(rows, _volume(document, OP), count, before=geometry)
    return outer, geometry


def recover(app, document, pattern, count, stamp, *, principal_axis=None):
    """Bind only a clean, active saved part. Caller owns the file and lease guards."""
    _check(type(count) is int and 2 <= count <= 60 and type(stamp) is int, "invalid count or stamp")
    _check(_supported_chamfer_host(app) and _integer(get(document, "GetType"), "document type") == 1,
           "native 33.5.0 part required")
    state = _state(app, document)[0]
    path = get(document, "GetPathName")
    _check(state["update_stamp"] == stamp and state["modified"] is False and type(path) is str and path,
           "expected clean saved part at requested stamp")

    def guard():
        _check(_guard(app, document, state) == state and get(document, "GetPathName") == path
               and _count(get(document, "SelectionManager")) == 0, "part or selection changed during recovery")

    guard()
    _healthy(document)
    seed = _source(app, document, pattern, state["configuration"])
    outer, geometry = _baseline(app, document, seed, count, principal_axis)
    extension = get(document, "Extension")
    refs = []
    for role, item in (("seed", seed), ("pattern", pattern), ("outer wall", outer)):
        reference, resolved = capture_and_resolve(app, extension, item)
        _match(app, resolved, item, role)
        refs.append(reference)
    _check(len(set(refs)) == 3, "ambiguous disk references")
    guard()
    return SimpleNamespace(seed=seed, pattern=pattern, refs=tuple(refs[:2]), reference=refs[2],
                           geometry=geometry, state=state, count=count)
