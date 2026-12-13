"""One native right view of the generated 40 x 30 x 8 mm drilled plate."""
from typing import Any, Mapping

from .entity_contracts import _object

INSERT = "drawing.view.insert"
POSITION = "drawing.view.position"
MOVE = "drawing.view.move"
SCALE = "drawing.view.scale"
EDITS = (MOVE, SCALE)
WRITES = (INSERT, *EDITS)
OPERATIONS = (*WRITES, POSITION)
SCOPE = "single-right-drilled-plate-v1"
TICKET = {"type": "string", "pattern": "^dv-[0-9a-f]{64}$", "minLength": 67, "maxLength": 67}
SOURCE = {"type": "string", "pattern": "^d-[a-z0-9]{6}$", "minLength": 8, "maxLength": 8}


def result_fields():
    def vector(n):
        return dict(type="array", items={"type": "number"}, minItems=n, maxItems=n)

    label = dict(type="string", minLength=1, maxLength=256)
    common = dict(scope={"const": SCOPE}, source_document_id=SOURCE, sheet=label, view=label, configuration=label,
                  position_m=vector(2), outline_m=vector(4), transform=vector(16), scale_ratio=vector(2),
                  use_sheet_scale={"const": True}, use_parent_scale={"const": False},
                  read_only={"type": "boolean"}, update_stamp={"type": "integer", "minimum": 0})
    write = dict(common, mutation=_object({key: {"type": "boolean"} for key in
                                         ("attempted", "may_have_changed", "native_succeeded")}),
                 cleanup_errors={"type": "array", "items": _object({"type": {"type": "string"},
                                                                    "message": {"type": "string"}})})
    return {POSITION: (dict(common, snapshot_id=TICKET, use_sheet_scale={"type": "boolean"}), ("document", "session_id", *common)),
            INSERT: (write, ("document", "session_id", *write)),
            MOVE: (dict(write, snapshot_id=TICKET), ("document", "session_id", *write, "snapshot_id")),
            SCALE: (dict(write, snapshot_id=TICKET, use_sheet_scale={"const": False}),
                    ("document", "session_id", *write, "snapshot_id"))}


def near(actual, expected):
    return len(actual) == len(expected) and all(type(a) in (int, float) and abs(a-b) <= 1e-8
                                                for a, b in zip(actual, expected))


def check_geometry(position, outline, transform, ratio, moved, *, scaled=False):
    if scaled:
        if not (not moved and near(position, [.1485, .125])
                and near(outline, [.1403, .1058, .1567, .1442])
                and near(transform, [0,0,1,0,1,0,-1,0,0,.1525,.125,0,1,0,0,0])
                and near(ratio, [1, 1])):
            raise ValueError("unexpected geometry for independent 1:1 right view")
        return
    dx = .001 if moved else 0.
    if not (near(position, [.1485+dx, .125]) and near(outline, [.1363+dx, .0908, .1607+dx, .1592])
            and near(transform, [0,0,1,0,1,0,-1,0,0,.1565+dx,.125,0,2,0,0,0]) and near(ratio, [2, 1])):
        raise ValueError("unexpected right view position, outline, transform or scale")


def validate(name, result):
    if name in WRITES:
        m = result["mutation"]
        if (m["attempted"] != m["may_have_changed"] or m["native_succeeded"] and not m["attempted"]
                or result["ok"] and (not all(m.values()) or result["cleanup_errors"])):
            raise ValueError("invalid view mutation boundary")
    if not result["ok"]:
        if any(k in result for k in ("snapshot_id", "position_m", "outline_m", "transform", "scale_ratio",
                                     "use_sheet_scale", "use_parent_scale", "update_stamp")):
            raise ValueError("failed operation published a verified view")
        return
    doc = result["document"]
    readonly = result["read_only"]
    if (doc["type"] != 3 or not doc.get("active") or not doc.get("document_id")
            or doc["document_id"] == result["source_document_id"] or doc["modified"] is not (name in WRITES)
            or bool(doc["path"]) != (name != INSERT) or doc["update_stamp"] != result["update_stamp"]
            or type(result["update_stamp"]) is not int or (readonly and name != POSITION)
            or ("snapshot_id" in result) != (name in EDITS or name == POSITION and not readonly)
            or any(not result[k].strip() or "\0" in result[k] for k in ("view", "sheet", "configuration"))):
        raise ValueError("inconsistent view receipt")
    moved = name == MOVE or readonly and near(result["position_m"], [.1495, .125])
    scaled = name == SCALE or readonly and near(result["scale_ratio"], [1, 1])
    if result["use_sheet_scale"] is scaled or result["use_parent_scale"] is not False:
        raise ValueError("unexpected right view scale inheritance")
    check_geometry(result["position_m"], result["outline_m"], result["transform"], result["scale_ratio"],
                   moved, scaled=scaled)


def validate_reply(name: str, response: Mapping[str, Any], request: Mapping[str, Any]) -> None:
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("view request ID mismatch")
    if "result" not in response:
        if response["success"]:
            raise ValueError("missing view result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"]:
        raise ValueError("view result status mismatch")
    if not result["ok"]:
        error = result["error"].get("worker_error", result["error"])
        if error["type"] != response["error"]["code"] or error["message"] != response["error"]["message"]:
            raise ValueError("inconsistent view failure")
        return
    p = request["parameters"]
    if (result["session_id"] != request["session_id"] or result["document"]["document_id"] != request["document_id"]
            or result["source_document_id"] != p["source_document_id"]
            or name == POSITION and result["update_stamp"] != request["expected_update_stamp"]
            or name in EDITS and any(result[k] != p[k] for k in ("sheet", "view", "snapshot_id"))):
        raise ValueError("view request or document binding mismatch")
