"""V21 candidate: one existing named front -> one natively aligned top.

This contract reports observed relations, not native acceptance or persistence.
No independent-view, alignment repair, movement, save or retry is implied.
"""
from math import isfinite

from .entity_contracts import _object
from .drawing_view import SOURCE

INSPECT = "drawing.projected-view.inspect"
CREATE = "drawing.projected-view.create"
OPERATIONS = (INSPECT, CREATE)
WRITES = (CREATE,)
SCOPE = "existing-front-aligned-top-v1"
TICKET = {"type": "string", "pattern": "^pv-[0-9a-f]{64}$", "minLength": 67, "maxLength": 67}
LABEL = {"type": "string", "minLength": 1, "maxLength": 256}
FRONT = [1, 0, 0, 0, 1, 0, 0, 0, 1]
TOP = [1, 0, 0, 0, 0, 1, 0, -1, 0]
OFFSET_M = .05


def vector(n):
    return dict(type="array", items={"type": "number"}, minItems=n, maxItems=n)


def result_fields():
    row = _object(dict(name=LABEL, role={"enum": ["front", "top"]},
        type={"type": "integer", "enum": [7, 4]}, configuration=LABEL,
        position_m=vector(2), outline_m=vector(4), transform=vector(16), scale_ratio=vector(2),
        alignment={"type": "integer", "enum": [0, 1, 2]},
        dependent_count={"type": "integer", "minimum": 0, "maximum": 1},
        base_same={"type": "array", "items": {"type": "integer", "const": 1}, "minItems": 0, "maxItems": 2},
        source_same={"type": "array", "items": {"type": "integer", "const": 1}, "minItems": 2, "maxItems": 2},
        use_sheet_scale={"type": "boolean"}, use_parent_scale={"type": "boolean"}))
    common = dict(scope={"const": SCOPE}, native_verified={"const": False},
        source_document_id=SOURCE, sheet=LABEL, parent_view=LABEL, configuration=LABEL,
        projection={"enum": ["first-angle", "third-angle"]}, sheet_properties=vector(8),
        state={"enum": ["front-only", "projected"]}, target_position_m=vector(2),
        views={"type": "array", "items": row, "minItems": 1, "maxItems": 2},
        read_only={"type": "boolean"}, update_stamp={"type": "integer", "minimum": 0})
    write = dict(common, snapshot_id=TICKET,
        mutation=_object({key: {"type": "boolean"} for key in
                          ("attempted", "may_have_changed", "native_succeeded")}),
        selection_attempted={"type": "boolean"},
        cleanup_errors={"type": "array", "items": _object(dict(type=LABEL, message={"type": "string"}))})
    return {INSPECT: (dict(common, snapshot_id=TICKET), ("document", "session_id", *common)),
            CREATE: (write, ("document", "session_id", *write))}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def near(actual, expected, tolerance=1e-9):
    return (isinstance(actual, (list, tuple)) and len(actual) == len(expected)
            and all(type(a) in (int, float) and isfinite(a) and abs(a-b) <= tolerance
                    for a, b in zip(actual, expected)))


def check_frame(frame):
    """Also used on decoded receipts. Identity enums must be ints, never bools."""
    props = frame["sheet_properties"]
    first = frame["projection"] == "first-angle"
    need(frame["projection"] in ("first-angle", "third-angle") and
         near(props, [6, 13, 2, 1, int(first), .297, .210, props[7]]) and props[7] in (0, 1),
         "expected blank landscape A4, 2:1, explicit projection")
    views = frame["views"]
    need(frame["state"] in ("front-only", "projected") and
         len(views) == (1 if frame["state"] == "front-only" else 2), "unexpected model views")
    need(len({row["name"].casefold() for row in views}) == len(views), "ambiguous view names")
    parent = views[0]
    for i, row in enumerate(views):
        for label in (row["name"], row["configuration"], frame["sheet"]):
            need(type(label) is str and label.strip() and len(label) <= 256 and "\0" not in label,
                 "invalid view identity label")
        need(row["role"] == ("front" if i == 0 else "top") and
             type(row["type"]) is int and row["type"] == (7 if i == 0 else 4),
             "expected named front or projected top; independent same-shape top is not accepted")
        for field, expected in (("alignment", (0 if len(views) == 1 else 1) if i == 0 else 2),
                                ("dependent_count", len(views)-1 if i == 0 else 0)):
            need(type(row[field]) is int and row[field] == expected, "unexpected " + field)
        for field, expected in (("base_same", [] if i == 0 else [1, 1]), ("source_same", [1, 1])):
            need(row[field] == expected and all(type(v) is int for v in row[field]), "unknown native " + field)
        need(row["configuration"] == frame["configuration"] and
             row["use_sheet_scale"] is (i == 0) and row["use_parent_scale"] is (i == 1),
             "unexpected source configuration or scale inheritance")
        for field, size in (("position_m", 2), ("outline_m", 4), ("transform", 16), ("scale_ratio", 2)):
            values = row[field]
            need(isinstance(values, (list, tuple)) and len(values) == size and
                 all(type(x) in (int, float) and isfinite(x) for x in values), "invalid " + field)
        transform = row["transform"]
        need(near(transform[:9], FRONT if i == 0 else TOP) and near(transform[12:], [2, 0, 0, 0])
             and near(row["scale_ratio"], [2, 1]), "unexpected orientation or scale")
        x, y = row["position_m"]
        left, bottom, right, top = row["outline_m"]
        need(.01 < left < right < .287 and .01 < bottom < top < .200 and
             left <= x <= right and bottom <= y <= top, "outline outside supported sheet margins")
    need(parent["name"] == frame["parent_view"], "parent name does not bind the observed front")
    x, y = parent["position_m"]
    target = [x, y + (-OFFSET_M if first else OFFSET_M)]
    need(near(frame["target_position_m"], target) and .01 < target[0] < .287 and .01 < target[1] < .200,
         "unsupported projected center")
    if len(views) == 2:
        child = views[1]
        need(near(child["position_m"], target, 1e-6), "unexpected projected position or projection side")
        a, b = parent["outline_m"], child["outline_m"]
        need(a[3] < b[1] if not first else b[3] < a[1], "projected view overlaps front")


def validate(name, result):
    if name == CREATE:
        m = result["mutation"]
        need(m["attempted"] is m["may_have_changed"] and
             (not m["native_succeeded"] or m["attempted"]) and
             (not m["attempted"] or result["selection_attempted"]), "invalid projected mutation boundary")
    if not result["ok"]:
        need(not any(key in result for key in ("snapshot_id", "views", "state", "update_stamp",
                                               "target_position_m", "native_verified")),
             "failed operation published verified projected views")
        return
    check_frame(result)
    doc = result["document"]
    need(doc["type"] == 3 and doc.get("active") is True and doc.get("document_id") and
         doc["document_id"] != result["source_document_id"] and doc["path"] and
         doc["update_stamp"] == result["update_stamp"], "invalid drawing receipt identity")
    if name == CREATE:
        need(result["state"] == "projected" and result["read_only"] is False and doc["modified"] is True and
             all(result["mutation"].values()) and result["selection_attempted"] is True and
             not result["cleanup_errors"], "incomplete projected creation")
    else:
        need(doc["modified"] is False and (("snapshot_id" in result) is
             (not result["read_only"] and result["state"] == "front-only")), "invalid projected inspection ticket")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    need(response["request_id"] == request["request_id"], "projected request ID mismatch")
    if "result" not in response:
        need(not response["success"], "missing projected result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    need(result["ok"] is response["success"], "projected result status mismatch")
    if not result["ok"]:
        error = result["error"].get("worker_error", result["error"])
        need(error["type"] == response["error"]["code"] and error["message"] == response["error"]["message"],
             "inconsistent projected failure")
        return
    p = request["parameters"]
    need(result["session_id"] == request["session_id"] and
         result["document"]["document_id"] == request["document_id"] and
         result["source_document_id"] == p["source_document_id"], "projected request binding mismatch")
    if name == INSPECT:
        need(result["update_stamp"] == request["expected_update_stamp"], "projected inspection stamp drift")
    else:
        need(all(result[k] == p[k] for k in ("sheet", "parent_view", "snapshot_id")),
             "projected ticket binding mismatch")
