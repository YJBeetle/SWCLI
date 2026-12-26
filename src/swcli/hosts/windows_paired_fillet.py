"""One uniform fillet on two vertical edges of the supported stock."""

import base64

from ..fillet_radius_contract import ROLES, SECOND_ROLES, SOURCE_RADIUS_MM, close, reference_signs, vertical_corner
from .native_trace import native_call
from .windows import _com_value, _error
from .windows_documents import _diagnose_features
from .windows_edge_observation import EdgeBinding, observe_part_edges_with_handles
from .windows_entity_observation import _geometry, _single_body
from .windows_entity_references import capture_verified_reference
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _state
from .windows_fillet_geometry import _plane_role, adjacent_faces, observe_fillet_geometry
from .windows_fillet_radius_edit import (
    FilletEditBinding, _matches, access, definition, diagnose, supported_host,
)
from .windows_fillets import _CHAMFER_BOX_LINES, _chamfer_line, _check, _prepare_fillet, _volume
from .windows_sketch_inspection import _list_features


def _call(name, function):
    return native_call("feature-fillet", name, function)


def _integer(value, expected):
    return type(value) is int and value == expected


def _context(app, document, *, inspect=False):
    state, edit, active = _state(app, document)
    _check(edit is None and _matches(app, document, active)
           and _running_command(app)["ui_active"] is False, "active part outside edit required")
    names = _com_value(document, "GetConfigurationNames")
    read_only = _com_value(document, "IsOpenedReadOnly")
    _check(_integer(_com_value(document, "GetType"), 1)
           and _integer(_com_value(document, "GetConfigurationCount"), 1)
           and isinstance(names, (list, tuple)) and list(names) == [state["configuration"]]
           and (read_only is False or inspect and read_only is True)
           and _com_value(document, "IsOpenedViewOnly") is False,
           "single-configuration part with suitable access required")
    return state


def _stock(app, document, bindings):
    rows, live = observe_part_edges_with_handles(app, document)
    _check(rows["ok"] is True and len(live) == len(rows["edges"]) == rows["edge_count"] == 12,
           "complete box observation required")
    body = _single_body(document)
    ext = _com_value(document, "Extension")
    _check({_chamfer_line(row) for row in rows["edges"]} == _CHAMFER_BOX_LINES, "expected complete box")
    corners = []
    refs = {}
    supports = {}
    for binding, keys in zip(bindings, (ROLES[1:], SECOND_ROLES)):
        indices = [i for i, item in enumerate(live) if _matches(app, item.edge, binding.edge)]
        _check(len(indices) == 1, "edge does not uniquely identify a live stock edge")
        i = indices[0]
        _check(_matches(app, body, binding.body) and _matches(app, body, live[i].body)
               and live[i].reference == binding.reference, "changed stock edge or body")
        corner = vertical_corner(rows["edges"][i])
        _check(corner is not None and corner not in corners, "expected distinct vertical edges")
        corners.append(corner)
        roles = {axis + ("+" if sign == 1 else "-"): key
                 for axis, sign, key in zip("xy", corner, keys[1:])}
        refs[keys[0]] = binding.reference
        for face in adjacent_faces(app, binding.edge, body):
            plane = _geometry(face)
            _check(plane["surface_kind"] == "plane", "expected planar supports")
            role = _plane_role(plane["surface_geometry"])
            key = roles.get(role)
            _check(key is not None and key not in refs, "incorrect or repeated support")
            for prior, (item, _) in supports.items():
                _check(_matches(app, face, item) == (prior == role), "support identity differs")
            if role not in supports:
                supports[role] = (face, capture_verified_reference(app, ext, face))
            refs[key] = supports[role][1]
    signs = tuple(a*b for a, b in zip(*corners))
    _check(reference_signs(refs) == signs, "ambiguous original references")
    return refs, tuple(corners)


def _selected(app, selection, edges):
    for mark in (-1, 1):
        _check(_integer(selection.GetSelectedObjectCount2(mark), len(edges)), "unexpected selection count")
    for i, edge in enumerate(edges, 1):
        _check(_integer(selection.GetSelectedObjectMark(i), 1)
               and _integer(selection.GetSelectedObjectType3(i, -1), 1)
               and _matches(app, selection.GetSelectedObject6(i, 1), edge),
               "marked edge selection differs")


def _readback(app, document, feature, refs, corners, radius_mm, result):
    # Temporary proof only. Never publish an edit ticket from a creation reader.
    proof = FilletEditBinding(
        feature, document, "", "", "", refs["edge"], (refs["support_x"], refs["support_y"]),
        (), consumed=True, reopened=True, second_edge_reference=refs["second_edge"],
        second_support_references=(refs["second_support_x"], refs["second_support_y"]))
    ledger = dict(mutation={}, cleanup_errors=result["cleanup_errors"])
    with access(feature, document, ledger, guard=lambda: _context(app, document)) as data:
        observed, _ = definition(app, document, data, radius_mm, proof, corners)
    _check(ledger["rollback_restored"] is True, "selection access not restored")
    return dict(passed=True, **{key: observed[key] for key in (
        "edge_count", "radius_mm", "profile", "tangent_propagation")})


def create_paired_fillet(*, app, document, binding, second_binding, radius_mm, expected_update_stamp,
                         check_target):
    mutation = dict(attempted=False, creation_returned=False, may_have_changed=False)
    result = dict(ok=False, action="feature.fillet", radius_mm=radius_mm, mutation=mutation, cleanup_errors=[])
    before = feature = None
    owned = ()

    def clear():
        nonlocal owned
        # A failed cleanup must not retry against a potentially different selection.
        expected, owned = owned, ()
        try:
            _check(_matches(app, document, _com_value(app, "ActiveDoc")), "foreground changed before cleanup")
            current = _com_value(document, "SelectionManager")
            count = current.GetSelectedObjectCount2(-1)
            _check(type(count) is int and 0 <= count <= len(expected), "selection changed before cleanup")
            # Creation may consume the selection. Only a proven prefix of our
            # successful Select4 calls can still be ours, never an extra pick.
            _selected(app, current, expected[:count])
            if count:
                _check(_integer(current.GetSelectedObjectCount2(-1), count), "selection changed during cleanup")
                _call("ClearSelection2", lambda: document.ClearSelection2(True))
                _selected(app, current, ())
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage="ClearSelection2", error=str(exc)))
            raise

    try:
        _check(supported_host(app) and type(radius_mm) in (int, float) and radius_mm == SOURCE_RADIUS_MM,
               "paired creation requires native Windows SOLIDWORKS 33.5.0 and 2 mm")
        bindings = (binding, second_binding)
        _check(all(isinstance(b, EdgeBinding) for b in bindings)
               and not _matches(app, binding.edge, second_binding.edge), "distinct edge bindings required")
        before = _context(app, document)
        _check(_integer(expected_update_stamp, before["update_stamp"]), "stale part stamp")
        selection = _com_value(document, "SelectionManager")
        _selected(app, selection, ())
        _check(not any(_com_value(f, "GetTypeName2") == "Fillet" for f in _list_features(app, document)),
               "part already contains a fillet")
        refs, corners = _stock(app, document, bindings)
        result["before_volume_mm3"] = _volume(document)
        _check(close(result["before_volume_mm3"], 12000), "incorrect stock volume")
        data = _com_value(selection, "CreateSelectData")
        data.Mark = 1
        edges = (binding.edge, second_binding.edge)
        check_target()
        _check(_context(app, document) == before, "part changed before selection")
        _selected(app, selection, ())
        for i, edge in enumerate(edges):
            _check(_call("Edge.Select4", lambda: edge.Select4(i != 0, data)) is True, "selection failed")
            owned = edges[:i+1]
            _selected(app, selection, owned)
        create = _prepare_fillet(_com_value(document, "FeatureManager"), radius_mm, _call)
        check_target()
        _check(_context(app, document) == before, "part changed before creation")
        _selected(app, selection, edges)
        mutation.update(attempted=True, may_have_changed=True)
        feature = create()
        mutation["creation_returned"] = feature is not None
        _check(feature is not None, "paired fillet creation returned no feature; do not retry")
        result["feature"] = dict(name=_com_value(feature, "Name"), type=_com_value(feature, "GetTypeName2"))
        _check(result["feature"]["type"] == "Fillet", "created feature is not a fillet")
        clear()
        verification = _readback(app, document, feature, refs, corners, radius_mm, result)
        _selected(app, _com_value(document, "SelectionManager"), ())
        _check(_call("EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True, "rebuild failed")
        result["rebuilt"] = True
        diagnose(app, document)
        result["diagnostics"] = _call("diagnose", lambda: _diagnose_features(document, 200))
        _check(result["diagnostics"]["healthy"] is True and result["diagnostics"]["truncated"] is False,
               "unhealthy or incomplete feature diagnostics")
        final = _context(app, document)
        _check(final["update_stamp"] > expected_update_stamp and final["modified"] is True
               and final["configuration"] == before["configuration"], "unexpected state after creation")
        fillets = [f for f in _list_features(app, document) if _com_value(f, "GetTypeName2") == "Fillet"]
        _check(len(fillets) == 1 and _matches(app, fillets[0], feature), "created fillet identity differs")
        refs["fillet"] = capture_verified_reference(app, _com_value(document, "Extension"), feature)
        geometry = observe_fillet_geometry(app, document, radius_mm, paired=True,
                                            first_corner=corners[0], second_corner=corners[1])
        _check(_context(app, document) == final, "part changed during verification")
        _selected(app, selection, ())
        result.update(bodies=1, verification=verification, after_volume_mm3=geometry["volume_mm3"],
                      references={key: base64.b64encode(refs[key]).decode("ascii") for key in ROLES + SECOND_ROLES})
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if owned:
            try:
                clear()
            except Exception:
                # clear() recorded the cleanup failure; keep the primary error.
                pass
        if before is not None:
            try:
                after = _context(app, document)
                if after != before:
                    mutation["may_have_changed"] = True
                _check(after["configuration"] == before["configuration"], "configuration changed")
            except Exception as exc:
                mutation["may_have_changed"] = True
                result["cleanup_errors"].append(dict(stage="verify-restoration", error=str(exc)))
    if result["cleanup_errors"]:
        result.setdefault("error", dict(type="FilletRestorationFailed", message="fillet cleanup failed"))
    result["ok"] = "error" not in result
    return result, feature
