"""B10 two-solid subtraction contract; no serialized reference grants a write."""
from dataclasses import dataclass
import math
import secrets
import time
from typing import Any, Mapping

PREPARE = "feature.subtract-prepare"
CREATE = "feature.subtract"
OPERATIONS = (PREPARE, CREATE)
SCOPE = "b10-two-box-subtract-v1"
DESCRIPTION = ("B10 candidate: explicit main/tool source feature roles, exactly two fixed boxes. "
               "Creation requires an exclusive hidden native x64 33.5.0 worker and resolved clean writable B10 part "
               "SHA256 0bab7da39e2ea3c3ae061dba6710b60acf02f42639d7dc5d025e0145d76b6090; no implicit save. "
               "prepare is not write authorization. No saved/reopened editing support.")
FEATURE_ID = {"type": "string", "pattern": r"^f-[0-9a-z]{6}$"}
TICKET_SCHEMA = {"type": "string", "pattern": r"^bs-[0-9a-f]{64}$", "maxLength": 67}
MAIN_BOUNDS = (0., 0., 0., 40., 30., 10.)
TOOL_BOUNDS = (12., 8., -2., 20., 14., 12.)
MAIN_VOLUME = 12000.
TOOL_VOLUME = 672.
REMOVED_VOLUME = 480.
RESULT_VOLUME = 11520.
TOTAL_DROP = 1152.


class SubtractError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def require(condition, message, code="SubtractScopeUnsupported"):
    if not condition:
        raise SubtractError(code, message)


def close(actual, expected, tolerance=1e-5):
    return type(actual) in (int, float) and math.isfinite(actual) and abs(actual - expected) <= tolerance


def box_faces(bounds):
    lo, hi = bounds[:3], bounds[3:]
    return tuple((axis, sign, (lo if sign < 0 else hi)[axis],
                  math.prod(hi[i] - lo[i] for i in range(3) if i != axis))
                 for axis in range(3) for sign in (-1, 1))


RESULT_FACES = tuple((axis, sign, position, area - 48 if axis == 2 else area)
                     for axis, sign, position, area in box_faces(MAIN_BOUNDS)) + (
    (0, 1, 12, 60), (0, -1, 20, 60), (1, 1, 8, 80), (1, -1, 14, 80),
)


def box_edges(bounds):
    from itertools import product
    lo, hi = bounds[:3], bounds[3:]
    edges = []
    for axis in range(3):
        others = [i for i in range(3) if i != axis]
        for bits in product((0, 1), repeat=2):
            start, end = list(lo), list(lo)
            end[axis] = hi[axis]
            for i, bit in zip(others, bits):
                start[i] = end[i] = (lo, hi)[bit][i]
            edges.append((tuple(start), tuple(end)))
    return tuple(edges)


RESULT_EDGES = box_edges(MAIN_BOUNDS) + box_edges((12., 8., 0., 20., 14., 10.))


@dataclass
class SubtractTicket:
    token: str
    context: tuple
    operands: object
    expires: float
    source: object = None  # worker-only provenance, pinned at prepare
    consumed: bool = False
    returned_feature: object = None  # private exact object retained even after postflight failure

    @classmethod
    def issue(cls, context, operands):
        return cls("bs-" + secrets.token_hex(32), context, operands, time.monotonic() + 60)

    def check(self, token, context):
        require(not self.consumed and time.monotonic() < self.expires and token == self.token
                and context == self.context, "subtract ticket expired, consumed or belongs to another context",
                "SubtractTicketStale")


def mutation():
    return dict(attempted=False, may_have_changed=False, creation_returned=False)


def _object(fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def result_fields():
    common = dict(scope={"const": SCOPE}, main_feature_id=FEATURE_ID, tool_feature_id=FEATURE_ID,
                  native_verified={"const": False}, full_acceptance_eligible={"const": False})
    prepared = dict(common, ticket_id=TICKET_SCHEMA, expires_in_seconds={"const": 60},
                    native_write_enabled={"type": "boolean"}, update_stamp={"type": "integer", "minimum": 0})
    created = dict(common, mutation=_object({k: {"type": "boolean"} for k in mutation()}),
                   cleanup_errors={"type": "array", "items": _object({"type": {"type": "string"},
                                                                      "message": {"type": "string"}})},
                   feature=_object({"feature_id": FEATURE_ID, "name": {"type": "string", "minLength": 1},
                                    "type": {"const": "CombineBodies"}}),
                   update_stamp={"type": "integer", "minimum": 0},
                   volume_accounting=_object({"main_before_mm3": {"const": MAIN_VOLUME},
                       "tool_before_mm3": {"const": TOOL_VOLUME}, "main_removed_mm3": {"const": REMOVED_VOLUME},
                       "result_mm3": {"const": RESULT_VOLUME}, "all_solids_drop_mm3": {"const": TOTAL_DROP}}))
    return {PREPARE: (prepared, ("document", "session_id", *prepared)),
            CREATE: (created, ("document", "session_id", *created))}


def extend_result_schema(name, schema):
    if name == CREATE:
        schema["required"].extend(("mutation", "cleanup_errors"))
        schema["then"]["properties"] = {"cleanup_errors": {"maxItems": 0}, "mutation": {
            "properties": {k: {"const": True} for k in mutation()}}}
    forbidden = ("ticket_id", "expires_in_seconds", "update_stamp", "volume_accounting")
    if name == CREATE:
        forbidden += ("feature",)
    schema["else"]["not"] = {"anyOf": [{"required": [k]} for k in forbidden]}


def validate_result(name, result):
    if name == CREATE:
        m = result["mutation"]
        require(m["attempted"] == m["may_have_changed"] and
                (not m["creation_returned"] or m["attempted"]), "inconsistent mutation boundary")
    if result["ok"]:
        doc = result["document"]
        require(doc["type"] == 1 and doc.get("active") is True and
                doc.get("update_stamp") == result["update_stamp"], "subtract document scope mismatch")
        require(result["main_feature_id"] != result["tool_feature_id"], "roles must be distinct")
        if name == PREPARE and result["native_write_enabled"]:
            require(doc.get("modified") is False and doc.get("path"), "not a clean saved source")
        if name == CREATE:
            require(doc.get("modified") is True and doc.get("path") and result["feature"]["feature_id"]
                    not in (result["main_feature_id"], result["tool_feature_id"]), "ambiguous combine result")


def validate_reply(name: str, response: Mapping[str, Any], request: Mapping[str, Any]) -> None:
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result
    Draft202012Validator(load_schema("response")).validate(response)
    require(response["request_id"] == request["request_id"], "subtract reply request mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    require(result["ok"] is response["success"], "subtract reply status mismatch")
    for key in ("main_feature_id", "tool_feature_id"):
        if key in result:
            require(result[key] == request["parameters"][key], "subtract reply roles mismatch")
    if "document" in result:
        require(result["document"]["document_id"] == request.get("document_id") and
                result.get("session_id") == request["session_id"], "subtract reply context mismatch")
    if not result["ok"]:
        error = result["error"].get("worker_error", result["error"])
        require(error["type"] == response["error"]["code"] and error["message"] == response["error"]["message"],
                "subtract failure differs from envelope")
    elif name == PREPARE:
        require(result["update_stamp"] == request["expected_update_stamp"], "prepare changed stamp")
    else:
        require(result["update_stamp"] == request["expected_update_stamp"] + 7, "subtract stamp differs")


def preserve_worker_receipt(response, operation, result, error):
    """Never turn a known one-shot attempt into a result-less worker exception."""
    if operation != CREATE or not isinstance(result, dict):
        return
    boundary = result.get("mutation")
    if not isinstance(boundary, dict) or set(boundary) != set(mutation()) or any(type(v) is not bool for v in boundary.values()):
        return
    first = dict(result.get("error") or dict(type=type(error).__name__, message=str(error)))
    first["worker_error"] = dict(type=type(error).__name__, message=str(error))
    response["result"] = dict(ok=False, action=CREATE, mutation=dict(boundary), error=first,
                              cleanup_errors=result.get("cleanup_errors", []))


def add_cli_parsers(commands, document_selector, lease_token):
    for name in ("subtract-prepare", "subtract"):
        parser = commands.add_parser(name, help=DESCRIPTION)
        parser.add_argument("--main-feature-id", required=True)
        parser.add_argument("--tool-feature-id", required=True)
        if name == "subtract":
            parser.add_argument("--ticket-id", required=True)
        document_selector(parser, require_stamp=True)
        lease_token(parser, required=True)
        parser.add_argument("--json", action="store_true", dest="as_json")


def cli_request(args):
    values = dict(main_feature_id=args.main_feature_id, tool_feature_id=args.tool_feature_id)
    if args.feature_command == "subtract":
        values["ticket_id"] = args.ticket_id
    return ("feature." + args.feature_command, values, args.as_json, args.document_id,
            args.expected_update_stamp, args.lease_id)
