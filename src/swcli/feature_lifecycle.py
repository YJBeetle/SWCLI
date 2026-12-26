"""Explicit, non-cascading edits of a registered part feature."""

OP = "feature.lifecycle"
OPERATIONS = (OP,)
DESCRIPTION = ("Suppress, unsuppress or delete one registered leaf in the active writable single-configuration "
               "part. Supply name and native_type from feature.list. Delete also requires confirm_delete=true "
               "and no absorbed features. Rediscover IDs after any attempted write. Save separately.")
ACTIONS = ("suppress", "unsuppress", "delete")
TYPES = ("Boss", "Extrusion", "BaseBody", "Cut", "Revolution", "Chamfer", "Fillet", "CirPattern")
PARAMS = {
    "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"},
    "change": {"type": "string", "enum": list(ACTIONS)},
    "expected_name": {"type": "string", "minLength": 1, "maxLength": 256},
    "expected_type": {"type": "string", "enum": list(TYPES)},
}
CONFIRM = {"type": "boolean"}
FLAGS = ("attempted", "native_succeeded", "rebuilt", "may_have_changed", "ids_retired")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate(params):
    require(params["change"] in ACTIONS and params["expected_type"] in TYPES, "unsupported change or feature")
    require(params["expected_name"].strip() and "\0" not in params["expected_name"], "invalid feature name")
    require(params.get("confirm_delete", False) is (params["change"] == "delete"),
            "confirm_delete must be true only for delete")


def require_part_update(document, previous_stamp):
    require(type(document.get("type")) is int and document["type"] == 1, "part update required")
    stamp = document.get("update_stamp")
    require(document.get("modified") is True and document.get("active") is True
            and type(previous_stamp) is int and type(stamp) is int and stamp > previous_stamp >= 0,
            "active modified part and strictly advancing update stamp required")


def validate_result(result):
    validate(result)
    mutation = result["mutation"]
    require(mutation["attempted"] == mutation["may_have_changed"]
            and mutation["rebuilt"] <= mutation["native_succeeded"] <= mutation["attempted"]
            and mutation["ids_retired"] <= mutation["attempted"], "inconsistent feature mutation")
    if result["ok"]:
        require_part_update(result.get("document", {}), 0)
        require(all(mutation.values()) and not result["cleanup_errors"], "incomplete feature mutation")
        require(result["before_state"] == ("suppressed" if result["change"] == "unsuppress" else "active")
                and result["after_state"] == dict(delete="deleted", suppress="suppressed",
                                                  unsuppress="active")[result["change"]]
                and not result["dependent_names"], "unexpected feature state")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    require(response["request_id"] == request["request_id"], "feature lifecycle request mismatch")
    if "result" not in response:
        require(not response["success"], "missing lifecycle result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    require(result["ok"] is response["success"], "feature lifecycle status mismatch")
    for key in (*PARAMS, "confirm_delete"):
        require(request["parameters"].get(key) == result.get(key), f"feature lifecycle {key} mismatch")
    if result["ok"] or "document" in result or "session_id" in result:
        require(result.get("session_id") == request["session_id"] and
                result.get("document", {}).get("document_id") == request["document_id"],
                "feature lifecycle context mismatch")
    if result["ok"]:
        require_part_update(result["document"], request["expected_update_stamp"])
