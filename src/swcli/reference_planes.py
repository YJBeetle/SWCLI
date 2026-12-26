"""P7 bounded plane contract; tokens identify a saved snapshot, not edit authority."""
from __future__ import annotations

import json
import math
import re
from typing import Any, Mapping

from . import datum_planes
from .topology_references import _b64, _unb64, document_path

OFFSET = "plane.offset"
INSPECT = "plane.inspect"
CAPTURE = "plane.reference-create"
RESOLVE = "plane.reference-resolve"
CIRCLE = "sketch.circle-on-plane"
SUPPORT = "sketch.plane-inspect"
WRITES = (OFFSET, CIRCLE) + datum_planes.WRITES
LEGACY = (OFFSET, INSPECT, CAPTURE, RESOLVE, CIRCLE, SUPPORT)
OPERATIONS = LEGACY + datum_planes.OPERATIONS
SCOPE = "top-positive-y-30mm-v1"
PLANE_FRAME = [1, 0, 0, 0, 0, -1, 0, 1, 0, 0, 0.03, 0, 1, 0, 0, 0]
SKETCH_FRAME = [1, 0, 0, 0, 0, 1, 0, -1, 0, 0, 0, -0.03, 1, 0, 0, 0]
TOKEN = {"type": "string", "minLength": 9, "maxLength": 240000,
         "pattern": r"^swplane1\.[A-Za-z0-9_-]+$"}
FEATURE_ID = {"type": "string", "pattern": r"^f-[a-z0-9]{6}$"}
SKETCH_ID = {"type": "string", "pattern": r"^s-[a-z0-9]{6}$"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def near(actual, expected, tolerance=1e-12):
    require(isinstance(actual, (list, tuple)) and len(actual) == len(expected)
            and all(type(a) in (int, float) and math.isfinite(a)
                    and abs(a - b) <= tolerance for a, b in zip(actual, expected)),
            "unverified P7 frame/geometry; no name or coordinate identity fallback")


def decode_reference(value):
    require(type(value) is str and 9 <= len(value) <= TOKEN["maxLength"]
            and value.startswith("swplane1."), "unsupported plane reference")

    def pairs(items):
        result = {}
        for key, item in items:
            require(key not in result, "duplicate plane reference field")
            result[key] = item
        return result

    def constant(value):
        raise ValueError("nonfinite plane reference value")

    try:
        payload = json.loads(_unb64(value[9:]).decode("ascii"), object_pairs_hook=pairs,
                             parse_constant=constant)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("malformed plane reference") from exc
    require(type(payload) is dict and set(payload) == {
        "version", "scope", "document_path", "file_sha256", "configuration", "base", "plane"
    }, "unexpected plane reference fields")
    require(type(payload["version"]) is int and payload["version"] == 1
            and payload["scope"] == SCOPE, "unknown plane reference version/scope")
    require(document_path(payload["document_path"]) == payload["document_path"],
            "noncanonical plane reference path")
    require(type(payload["file_sha256"]) is str and
            re.fullmatch(r"[0-9a-f]{64}", payload["file_sha256"]), "invalid saved file digest")
    require(type(payload["configuration"]) is str and payload["configuration"].strip(),
            "invalid plane reference configuration")
    for key in ("base", "plane"):
        require(type(payload[key]) is str and 1 <= len(_unb64(payload[key])) <= 65536,
                "invalid native plane reference bytes")
    require(payload["base"] != payload["plane"], "base and offset references must differ")
    return payload


def encode_reference(payload):
    token = "swplane1." + _b64(json.dumps(payload, ensure_ascii=True, sort_keys=True,
                                       separators=(",", ":"), allow_nan=False).encode("ascii"))
    decode_reference(token)
    return token


def parameters():
    return {
        OFFSET: {"base_plane": {"type": "string", "enum": ["top"]},
                 "distance_mm": {"type": "number", "enum": [30]}},
        INSPECT: {"feature_id": FEATURE_ID},
        CAPTURE: {"feature_id": FEATURE_ID},
        RESOLVE: {"reference": TOKEN},
        CIRCLE: {"feature_id": FEATURE_ID, "radius_mm": {"type": "number", "enum": [5]}},
        SUPPORT: {"feature_id": FEATURE_ID, "sketch_id": SKETCH_ID},
    }


def catalog(operation):
    entries = {name: operation(
        name, fields, required=tuple(fields), document_id="required",
        expected_update_stamp="required", lease_id="required" if name in WRITES else "optional",
        description=("P7 product candidate, native acceptance pending. Only SOLIDWORKS 2025 SP5, "
                     "Top +Y 30 mm and origin-centered radius 5 mm circles. Exact native identity; "
                     "saved-snapshot references require unchanged file bytes and configuration. "
                     "Unknown native behavior is refused; no automatic save, retry or rollback."),
    ) for name, fields in parameters().items()}
    entries.update(datum_planes.catalog(operation))
    return entries


def validate_request(name, values, document_id, stamp, lease_id):
    require(type(document_id) is str and re.fullmatch(r"d-[a-z0-9]{6}", document_id),
            "plane operations require an explicit document_id")
    require(type(stamp) is int and stamp >= 0, "expected_update_stamp must be a nonnegative integer")
    if name in WRITES:
        require(type(lease_id) is str and re.fullmatch(r"l-[a-z0-9]{12}", lease_id),
                "plane writes require an exact lease_id")
    if name == RESOLVE:
        decode_reference(values["reference"])
    if name in datum_planes.OPERATIONS:
        datum_planes.validate_request(name, values)


def obj(fields):
    return {"type": "object", "additionalProperties": False, "properties": fields,
            "required": list(fields)}


def result_fields():
    number = {"type": "number"}
    true = {"const": True}
    frame = {"type": "array", "items": number, "minItems": 16, "maxItems": 16}
    plane = obj({"type": {"const": "RefPlane"}, "name": {"type": "string", "minLength": 1},
                 "feature_id": FEATURE_ID, "plane_to_model": frame,
                 "definition": obj({"constraints": {"const": [8, 0, 0]},
                                    "angle_or_distance_m": {"type": "number"},
                                    "reversed_reference_direction": {"const": False}}),
                 "base_identity_verified": true, "document_membership_verified": true,
                 "signed_offset_mm": {"const": 30}, "normal": {"const": [0, 1, 0]}})
    mutation = obj({key: {"type": "boolean"} for key in
                    ("attempted", "creation_returned", "may_have_changed")})
    fields = {"scope": {"const": SCOPE}, "plane": plane,
              "configuration": {"type": "string", "minLength": 1},
              "update_stamp": {"type": "integer"}, "read_only": {"type": "boolean"},
              "mutation": mutation, "partial_feature_id": FEATURE_ID,
              "cleanup_errors": {"type": "array", "items": obj({
                  "stage": {"type": "string"}, "error": {"type": "string"}})}}
    common = ("document", "session_id", "scope", "plane", "configuration", "update_stamp", "read_only",
              "mutation", "cleanup_errors")
    result = datum_planes.result_fields()
    for name in LEGACY:
        extra, required = {}, common
        if name in (CAPTURE, RESOLVE):
            extra = {"reference": TOKEN, "file_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                     "native_status": {"type": "integer", "enum": [0]},
                     "identity_policy": {"const": "saved-file-feature-roundtrip-bidirectional"}}
            required += tuple(extra)
        if name in (CIRCLE, SUPPORT):
            extra = {"sketch_id": SKETCH_ID, "support_verified": true,
                     "model_to_sketch": frame, "radius_mm": {"const": 5}}
            required += tuple(extra)
        result[name] = ({**fields, **extra}, required)
    return result


def validate_result(name, result):
    if name in datum_planes.OPERATIONS:
        return datum_planes.validate_result(name, result)
    mutation = result["mutation"]
    require(not mutation["creation_returned"] or mutation["attempted"], "creation without attempt")
    require(not mutation["attempted"] or mutation["may_have_changed"], "write must retain mutation uncertainty")
    if name not in WRITES:
        require(not mutation["attempted"] and not mutation["creation_returned"], "read operation attempted a native mutation")
    if not result["ok"]:
        return
    require(not result["cleanup_errors"] and not result.get("warnings"), "cleanup/warnings cannot report success")
    require(all(mutation.values()) if name in WRITES else not any(mutation.values()),
            "inconsistent plane mutation receipt")
    near(result["plane"]["plane_to_model"], PLANE_FRAME)
    definition = result["plane"]["definition"]
    require(all(type(value) is int for value in definition["constraints"]) and
            definition["constraints"] == [8, 0, 0], "unverified constraint mask")
    near([definition["angle_or_distance_m"]], [0.03])
    document = result["document"]
    require(document["type"] == 1 and document.get("active") is True and
            document["update_stamp"] == result["update_stamp"], "inconsistent plane document result")
    if name in WRITES:
        require(result["read_only"] is False and document["modified"] is True,
                "plane write must leave a writable dirty part")
    if name in (CIRCLE, SUPPORT):
        near(result["model_to_sketch"], SKETCH_FRAME)
    if name in (CAPTURE, RESOLVE):
        payload = decode_reference(result["reference"])
        require(payload["configuration"] == result["configuration"] and
                payload["document_path"] == document_path(document["path"]) and
                payload["file_sha256"] == result["file_sha256"] and document["modified"] is False,
                "plane reference scope differs from saved part")
        if name == RESOLVE:
            require(result["read_only"] is True, "reference resolution is read-only in P7")


def validate_reply(name: str, response: Mapping[str, Any], request: Mapping[str, Any]) -> None:
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8")
    Draft202012Validator(load_schema("response")).validate(response)
    require(response["request_id"] == request["request_id"], "plane response request ID mismatch")
    if "result" not in response:
        require(response["success"] is False, "missing plane result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    require(result["ok"] is response["success"], "inconsistent plane response status")
    if not result["ok"]:
        return
    require(result["document"]["document_id"] == request["document_id"]
            and result["session_id"] == request["session_id"], "plane document/session binding mismatch")
    if name not in WRITES:
        require(result["update_stamp"] == request["expected_update_stamp"], "plane read changed update stamp")
    params = request["parameters"]
    if name in datum_planes.OPERATIONS:
        return datum_planes.correlate(name, result, params, request["expected_update_stamp"])
    if "feature_id" in params:
        require(result["plane"]["feature_id"] == params["feature_id"], "plane feature binding mismatch")
    if "sketch_id" in params:
        require(result["sketch_id"] == params["sketch_id"], "sketch binding mismatch")
    if name == RESOLVE:
        require(result["reference"] == params["reference"], "original plane reference was replaced")


def configure_parser(subcommands, sketch_commands, add_document, add_lease):
    plane = subcommands.add_parser("plane", help="List, create and edit reference planes")
    actions = plane.add_subparsers(dest="plane_command", required=True)
    datum_planes.configure(actions, add_document, add_lease)
    for name, fields in parameters().items():
        group = actions if name.startswith("plane.") else sketch_commands
        parser = group.add_parser(name.split(".")[1], help="P7 candidate; native acceptance pending")
        parser.set_defaults(p7_operation=name)
        for field in fields:
            if field in ("feature_id", "sketch_id", "reference"):
                parser.add_argument(field)
            else:
                parser.add_argument("--" + field.replace("_", "-"), required=True,
                                    type=float if field.endswith("_mm") else str)
        add_document(parser, require_stamp=True, require_id=True)
        add_lease(parser, required=name in WRITES)
        parser.add_argument("--json", action="store_true", dest="as_json")


def typed_operation(args):
    name = args.p7_operation
    fields = datum_planes.FIELDS[name] if name in datum_planes.OPERATIONS else parameters()[name]
    return (name, {key: getattr(args, key) for key in fields if getattr(args, key) is not None}, args.as_json,
            args.document_id, args.expected_update_stamp, args.lease_id)
