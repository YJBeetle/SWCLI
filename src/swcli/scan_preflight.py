"""Read-only scan diagnostics. Source and instance counts do not prove mapped topology."""
from .entity_contracts import _object

OP = "assembly.scan-preflight"
OPERATIONS = (OP,)
MAX_COMPONENTS = 64
MAX_FACES = 2048
_COUNT = {"type": "integer", "minimum": 0}
_BOOL = {"type": "boolean"}
_NAME = {"type": "string", "minLength": 1}
_STATE = _object(dict(configuration=_NAME, update_stamp=_COUNT, modified=_BOOL,
                      readonly=_BOOL, view_only=_BOOL))
_COMPONENT = {
    "name": _NAME, "suppression": _COUNT,
    "status": {"enum": ["unresolved", "unloaded", "not_part", "configuration_mismatch",
                        "unsupported_bodies", "within_limit", "over_limit"], "type": "string"},
    "referenced_configuration": _NAME, "source": _STATE,
    "solid_count": _COUNT, "sheet_count": _COUNT,
    "component_solid_count": _COUNT, "component_body_info": {"type": "integer"},
    "component_status": {"type": "string", "enum": ["unsupported_bodies", "within_limit", "over_limit"]},
    "component_face_count": {"type": "integer", "minimum": 1},
    "source_face_count": {"type": "integer", "minimum": 1},
}
FIELDS = {
    "assembly": _STATE, "selection_count": _COUNT, "needs_rebuild": _COUNT,
    "face_limit": {"type": "integer", "const": MAX_FACES},
    "component_count": _COUNT,
    "components": {"type": "array", "maxItems": MAX_COMPONENTS, "items": {
        "type": "object", "properties": _COMPONENT, "additionalProperties": False,
        "required": ["name", "suppression", "status"]}},
}


def validate(result):
    if not result["ok"]:
        if FIELDS.keys() & result.keys():
            raise ValueError("partial scan preflight")
        return
    doc, state = result["document"], result["assembly"]
    rows = result["components"]
    if (doc["type"] != 2 or doc.get("active") is not True
            or any(doc[k] != state[k] for k in ("modified", "update_stamp"))
            or len(rows) != result["component_count"]
            or len({r["name"].casefold() for r in rows}) != len(rows)):
        raise ValueError("inconsistent assembly or component inventory")
    for row in rows:
        expected = {"name", "suppression", "status"}
        status = row["status"]
        if (status == "unresolved") != (row["suppression"] not in (2, 3)):
            raise ValueError("inconsistent suppression status")
        if status not in ("unresolved", "unloaded", "not_part"):
            expected.update(("source", "referenced_configuration"))
            mismatch = row["source"]["configuration"] != row["referenced_configuration"]
            if mismatch != (status == "configuration_mismatch"):
                raise ValueError("inconsistent referenced configuration")
            expected.update(("component_solid_count", "component_status"))
            if row["component_solid_count"] == 1:
                expected.add("component_body_info")
                if type(row.get("component_body_info")) is not int:
                    raise ValueError("missing or invalid component body info")
            if row["component_solid_count"] == 1 and row["component_body_info"] in (0, 1):
                expected.add("component_face_count")
                limit_status = "over_limit" if row["component_face_count"] > MAX_FACES else "within_limit"
                if row["component_status"] != limit_status:
                    raise ValueError("inconsistent component face evidence")
            elif row["component_status"] != "unsupported_bodies":
                raise ValueError("inconsistent component body scope")
            if not mismatch:
                expected.update(("solid_count", "sheet_count"))
                supported = row["solid_count"] == 1 and not row["sheet_count"]
                if supported:
                    expected.add("source_face_count")
                    if status != ("over_limit" if row["source_face_count"] > MAX_FACES else "within_limit"):
                        raise ValueError("inconsistent source face limit")
                elif status != "unsupported_bodies":
                    raise ValueError("inconsistent body scope")
        if set(row) != expected:
            raise ValueError("unexpected component evidence")


def validate_reply(name, response, request):
    """Bind an assembly inventory to the observed document on every transport."""
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("preflight request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"] or result.get("session_id") != request["session_id"]:
        raise ValueError("preflight status or session mismatch")
    if not result["ok"]:
        error = result["error"]
        if error["type"] != response["error"]["code"] or error["message"] != response["error"]["message"]:
            raise ValueError("preflight failure differs from envelope")
        return
    doc = result["document"]
    if doc["document_id"] != request["document_id"] or doc["update_stamp"] != request["expected_update_stamp"]:
        raise ValueError("preflight document or stamp mismatch")
