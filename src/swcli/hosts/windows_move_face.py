"""Create, update and independently verify one explicit, terminal Move Face."""
import base64
from contextlib import contextmanager
import math
import sys

from .. import move_face as contract
from .native_trace import native_call
from .windows import _com_value as read
from .windows_entity_observation import _single_body
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth import _controls, _running_command
from .windows_feature_inspection import _integer, _state, _types
from .windows_feature_selections import _healthy, _null_dispatch
from .windows_fillets import _supported_chamfer_host
from .windows_move_face_geometry import difference, equal, require, same, source, supports, volume
from .windows_sketch_inspection import _list_features


def call(name, fn):
    return native_call("move-face", name, fn)


def count(manager):
    return _integer(manager.GetSelectedObjectCount2(-1), "selection count")


def selected(app, manager, owned):
    require(count(manager) == len(owned), "unexpected selection count")
    for i, (obj, kind, mark) in enumerate(owned, 1):
        require(_integer(manager.GetSelectedObjectMark(i), "mark") == mark
                and _integer(manager.GetSelectedObjectType3(i, -1), "kind") == kind
                and same(app, manager.GetSelectedObject6(i, -1), obj), "selected role changed")


def clear(app, doc, owned, feature, result):
    try:
        require(same(app, read(app, "ActiveDoc"), doc), "foreground changed")
        manager = read(doc, "SelectionManager")
        n = count(manager)
        if not n:
            return
        if feature is not None and n == 1 and manager.GetSelectedObjectType3(1, -1) == 22:
            selected(app, manager, [(feature, 22, 0)])
        else:
            selected(app, manager, owned)
        call("ClearSelection2", lambda: doc.ClearSelection2(True))
        selected(app, manager, [])
    except Exception as exc:
        result["cleanup_errors"].append(dict(stage="selection", error=str(exc)))
        raise


def create(app, doc, face, edge, result, guard):
    p, m = result["inputs"], result["mutation"]
    manager = read(doc, "SelectionManager")
    mode = p["move_type"]
    roles = [(face, 2, 1)]
    if mode != "offset":
        roles.append((edge, 1, 2 if mode == "translate" else 4))
    owned, feature = [], None
    try:
        for entity, kind, mark in roles:
            data = read(manager, "CreateSelectData")
            data.Mark = mark
            guard()
            selected(app, manager, owned)
            m.update(selection_attempted=True, may_have_changed=True)
            require(call("Select4", lambda: entity.Select4(True, data)) is True, "move selection failed")
            owned.append((entity, kind, mark))
            selected(app, manager, owned)
        angle = math.radians(p["amount"]) if mode == "rotate" else 0.
        distance = 0. if mode == "rotate" else p["amount"]/1000
        args = contract.MODES.index(mode), p["reverse"], angle, distance, _null_dispatch(), _null_dispatch(), 0, 0.
        fm = read(doc, "FeatureManager")
        guard()
        selected(app, manager, roles)
        m["creation_attempted"] = True
        feature = call("InsertMoveFace3", lambda: fm.InsertMoveFace3(*args))
        m["creation_returned"] = feature is not None
        require(feature is not None, "InsertMoveFace3 returned no feature")
        return feature
    finally:
        primary = sys.exc_info()[1]
        if m["selection_attempted"]:
            try:
                clear(app, doc, owned, feature, result)
            except Exception:
                if primary is None:
                    raise


@contextmanager
def access(feature, doc, result, *, writing=False):
    m = result["mutation"]
    data = read(feature, "GetDefinition")
    require(data is not None, "missing Move Face definition")
    result["selection_released"] = False
    m.update(access_attempted=True, may_have_changed=True)
    require(call("AccessSelections", lambda: data.AccessSelections(doc, _null_dispatch())) is True,
            "cannot access Move Face selections")
    try:
        yield data
    finally:
        if writing and m["commit_attempted"]:
            # Never release or re-submit after an uncertain ModifyDefinition.
            result["selection_released"] = m["committed"]
        else:
            primary = sys.exc_info()[1]
            try:
                read(data, "ReleaseSelectionAccess")
                result["selection_released"] = True
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="release", error=str(exc)))
                if primary is None:
                    raise


def direction(data):
    import pythoncom
    from win32com.client import VARIANT
    kind = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -1)
    item = call("GetDirectionReference", lambda: data.GetDirectionReference(kind))
    require(_integer(kind.value, "direction type") == 1, "direction is not an edge")
    return item


def _accessors(app, data, key):
    """Use the owning SW installation's interface, never a cached Python attribute."""
    import pythoncom
    from .windows_assembly_target_observation import OfficialInterfaces
    info = OfficialInterfaces(app).info("IMoveFaceFeatureData")
    dispatch = data._oleobj_.QueryInterface(info.GetTypeAttr().iid, pythoncom.IID_IDispatch)
    member = _integer(dispatch.GetIDsOfNames(key), key)
    require(member >= 0 and info.GetDocumentation(member)[0] == key,
            "unexpected Move Face property dispatch")

    def get():
        return dispatch.InvokeTypes(member, 0, pythoncom.DISPATCH_PROPERTYGET, (pythoncom.VT_R8, 0), ())

    def put(value):
        return dispatch.InvokeTypes(member, 0, pythoncom.DISPATCH_PROPERTYPUT, (pythoncom.VT_VOID, 0),
                                    ((pythoncom.VT_R8, 1),), value)
    return get, put


def _amount(mode, value, expected, stage):
    unit = "rad" if mode == "rotate" else "m"
    actual = repr(value) if type(value) in (int, float) else type(value).__name__
    target = math.radians(expected) if mode == "rotate" else expected / 1000
    require(type(value) in (float, int) and math.isfinite(value)
            and abs((math.degrees(value) if mode == "rotate" else value*1000)-expected) < 1e-7,
            f"Move Face amount differs at {stage}: expected_{unit}={target}, actual_{unit}={actual}")


def definition(app, doc, data, p, raw, amount, stage="definition"):
    mode = p["move_type"]
    require(_integer(read(data, "MoveType"), "move type") == contract.MODES.index(mode)
            and read(data, "ReverseDirection") is p["reverse"]
            and _integer(read(data, "GetFacesCount"), "face count") == 1, "move mode, reversal or count differs")
    if mode == "translate":
        require(_integer(read(data, "EndCondition"), "end condition") == 0, "blind translation required")
    value = read(data, "Angle" if mode == "rotate" else "Distance")
    _amount(mode, value, amount, stage)
    ext = read(doc, "Extension")
    faces = read(data, "Faces")
    face = resolve_verified_reference(ext, raw["face"])
    require(isinstance(faces, (tuple, list)) and len(faces) == 1 and same(app, faces[0], face),
            "Move Face selection changed")
    edge = None
    if mode != "offset":
        edge = resolve_verified_reference(ext, raw["direction"])
        require(same(app, edge, direction(data)), "Move Face direction changed")
    return source(app, doc, face, edge, mode)


def check_controls(app, doc, feature, writing):
    ctrl = _controls(app, doc, feature)
    require(ctrl["configurations"] == [ctrl["configuration"]] and not ctrl["equation_count"]
            and not ctrl["command"]["ui_active"] and not (writing and ctrl["read_only"])
            and not any(ctrl[k] for k in ("has_design_table", "view_only", "suppressed", "frozen", "rolled_back")),
            "unsupported document controls or protected feature")


def apply(app, doc, result, bindings, check):
    op, p, m = result["action"], result["inputs"], result["mutation"]
    mode, amount = p["move_type"], p["amount"]
    require(_supported_chamfer_host(app) and _integer(read(doc, "GetType"), "type") == 1,
            "native SOLIDWORKS 33.5.0 part required")
    initial = _state(app, doc)[0]
    path, readonly = read(doc, "GetPathName"), read(doc, "IsOpenedReadOnly")
    require(not initial["editing"] and initial["update_stamp"] == result["initial_update_stamp"]
            and (readonly is False or (op == contract.VERIFY and readonly is True)), "inactive or stale move target")
    ext = read(doc, "Extension")

    def guard(expected, selecting=False):
        state, _, active = _state(app, doc)
        require(state == expected and same(app, active, doc) and read(doc, "GetPathName") == path
                and read(doc, "IsOpenedReadOnly") is readonly and not _running_command(app)["ui_active"]
                and (selecting or count(read(doc, "SelectionManager")) == 0), "move state or selection changed")
        check(state["update_stamp"])

    def terminal():
        last = list(_list_features(app, doc))[-1]
        kind = _types(last)[1]
        require(kind == "MoveFace", f"expected terminal MoveFace, got {kind}")
        require(same(app, last, feature)
                and same(app, last, resolve_verified_reference(ext, raw["feature"])), "wrong final Move Face")
        check_controls(app, doc, last, op != contract.VERIFY)

    guard(initial)
    _healthy(doc)
    before = supports(app, doc) if op != contract.CREATE else None
    before_volume = volume(doc)
    old_delta = None
    stage = "created" if op == contract.CREATE else "verify"
    if op == contract.CREATE:
        check_controls(app, doc, list(_list_features(app, doc))[-1], True)
        raw = {key: binding.reference for key, binding in bindings.items()}
        face = bindings["face"].face
        edge = None if mode == "offset" else bindings["direction"].edge
        for key, binding in bindings.items():
            require(same(app, binding.body, _single_body(doc))
                    and same(app, resolve_verified_reference(ext, raw[key]), face if key == "face" else edge),
                    "stale source reference")
        stock = source(app, doc, face, edge, mode)
        guard(initial)
        feature = create(app, doc, face, edge, result, lambda: guard(initial, True))
        raw["feature"] = capture_verified_reference(app, ext, feature)
    else:
        raw = contract.decode(p["references"], mode)
        feature = list(_list_features(app, doc))[-1]
        terminal()
        guard(initial)
        if op == contract.EDIT:
            live = dict(initial, update_stamp=initial["update_stamp"]+1)
            with access(feature, doc, result, writing=True) as data:
                guard(live)
                stock = definition(app, doc, data, p, raw, p["expected_amount"], "before-edit")
                old_delta = difference(before, stock, mode, p["expected_amount"])
                guard(live)
                key, value = ("Angle", math.radians(amount)) if mode == "rotate" else ("Distance", amount/1000)
                get, put = call(key+".QI", lambda: _accessors(app, data, key))
                previous = call(key+".before-set", get)
                _amount(mode, previous, p["expected_amount"], "typed preflight")
                guard(live)
                m["setter_attempted"] = True
                require(call(key+".set", lambda: put(value)) is None, "unexpected Move Face PUT result")
                staged = call(key+".after-set", get)
                # The detached definition may still report its source value. Never
                # use that provisional value as the final definition or geometric proof.
                require(type(staged) is float and staged in (previous, value),
                        f"unexpected staged {key} value: {staged!r}")
                stage = f"fresh after rebuild ({key} before={previous}, staged={staged})"
                guard(live)
                m["commit_attempted"] = True
                m["committed"] = call("ModifyDefinition", lambda: feature.ModifyDefinition(
                    data, doc, _null_dispatch())) is True
                require(m["committed"], "Move Face commit uncertain, do not retry")
            clear(app, doc, [], feature, result)
    rebuilt = initial
    if op != contract.VERIFY:
        stamp = _state(app, doc)[0]["update_stamp"]
        require(stamp > initial["update_stamp"], "stamp did not advance")
        guard(dict(initial, modified=True, update_stamp=stamp))
        result["rebuilt"] = call("EditRebuild3", lambda: read(doc, "EditRebuild3")) is True
        require(result["rebuilt"], "Move Face rebuild failed")
        rebuilt = _state(app, doc)[0]
        require(rebuilt == dict(initial, modified=True, update_stamp=rebuilt["update_stamp"])
                and rebuilt["update_stamp"] >= stamp, "unexpected rebuild state")
    guard(rebuilt)
    terminal()
    _healthy(doc)
    guard(rebuilt)
    with access(feature, doc, result) as data:
        live = dict(rebuilt, update_stamp=rebuilt["update_stamp"]+1)
        guard(live)
        measured = definition(app, doc, data, p, raw, amount, stage)
        guard(live)
    final = dict(rebuilt, update_stamp=rebuilt["update_stamp"]+2)
    guard(final)
    _healthy(doc)
    terminal()
    if op != contract.VERIFY:
        require(equal(measured[0], stock[0]) and measured[1] == stock[1]
                and len(measured[2]) == len(stock[2])
                and all(sum(equal(old, new) for new in measured[2]) == 1 for old in stock[2]),
                "source plane, direction or neighboring support changed")
    planes = supports(app, doc)
    delta = difference(planes, measured, mode, amount)
    if old_delta is not None:
        require(old_delta*delta > 0, "edit reversed physical direction")
    if op == contract.VERIFY:
        require(abs(difference(before, measured, mode, amount)-delta) < 1e-5, "selection access changed geometry")
    refs = {k: base64.b64encode(v).decode("ascii") for k, v in raw.items()}
    contract.decode(refs, mode)
    name = read(feature, "Name")
    require(isinstance(name, str) and name.strip(), "unnamed move")
    observed_volume = volume(doc)
    if op == contract.VERIFY:
        require(math.isclose(before_volume, observed_volume, rel_tol=1e-9, abs_tol=1e-6),
                "volume changed during verification")
    guard(final)
    result.update(ok=True, feature_name=name, identity_verified=True, measured_amount=abs(delta),
                  unit="deg" if mode == "rotate" else "mm", volume_mm3=observed_volume,
                  face_count=len(planes), references=refs, final_update_stamp=final["update_stamp"])
