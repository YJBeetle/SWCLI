"""Read-only witness traces. The portable envelope grants no editing authority."""

import json

from .entity_contracts import _OBSERVATION
from .topology_face_relations import FaceScope, PlanarFace, prove_face_merge, prove_face_rebind
from .topology_references import MAX_TOKEN_CHARS, _b64, _unb64, document_path

OP = "entity.face-trace"
OPERATIONS = (OP,)
REQUIRED = ("witness_mm",)
_PREFIX = "swface1."


def _array(items, low, high):
    return dict(type="array", items=items, minItems=low, maxItems=high)


PARAMETERS = {
    "witness_mm": _array(_array({"type": "number"}, 3, 3), 2, 2),
    "reference": {"type": "string", "maxLength": MAX_TOKEN_CHARS, "pattern": r"^swface1\.[A-Za-z0-9_-]+$"},
}


def result_fields():
    fields = dict(
        observation=_OBSERVATION, reference=PARAMETERS["reference"],
        relation={"type": "string", "enum": ["capture", "split", "merge"]},
        face_indices=_array(dict(type="integer", minimum=0, maximum=1), 2, 2),
        native_status=_array(dict(type="integer", minimum=0), 0, 2),
        native_matches=_array(dict(type="integer", minimum=-1, maximum=1), 0, 2),
    )
    return fields, ("document", *fields)


def _grid(points):
    if (type(points) is not list or len(points) != 2
            or any(type(p) is not list or len(p) != 3 for p in points)
            or any(type(x) not in (float, int) or not -1e6 <= x <= 1e6
                   or abs(x * 1000 - round(x * 1000)) > 1e-6 for p in points for x in p)):
        raise ValueError("two model witness points on the micrometre grid required")
    result = [tuple(round(x * 1000) for x in p) for p in points]
    if result[0] == result[1]:
        raise ValueError("distinct witness points required")
    return result


def encode(payload):
    return _PREFIX + _b64(json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def decode(token):
    try:
        if type(token) is not str or len(token) > MAX_TOKEN_CHARS or not token.startswith(_PREFIX):
            raise ValueError
        data = json.loads(_unb64(token[len(_PREFIX):]))
        if type(data) is not dict or encode(data) != token or set(data) != {
            "path", "configuration", "stamp", "body", "faces", "bounds", "plane", "witness_mm", "indices"
        }:
            raise ValueError
        axis, _, sign = data["plane"]
        faces, bounds, indices = data["faces"], data["bounds"], data["indices"]
        if (document_path(data["path"]) != data["path"] or not isinstance(data["configuration"], str)
                or not data["configuration"].strip() or type(data["stamp"]) is not int or data["stamp"] < 0
                or type(faces) is not list or type(bounds) is not list or len(faces) != len(bounds)
                or type(data["plane"]) is not list or axis not in range(3) or sign not in (-1, 1)
                or any(type(x) is not int for x in data["plane"] + indices)
                or indices not in ([0, 0], [0, 1]) or len(faces) != 1 + indices[1]
                or len(set(faces)) != len(faces)
                or any(type(r) is not str or not 1 <= len(_unb64(r)) <= 65536 for r in [data["body"], *faces])):
            raise ValueError
        for i, p in zip(indices, _project(data)):
            rect = bounds[i]
            a, b, c, d = rect
            if (type(rect) is not list or any(type(x) is not int for x in rect)
                    or not (a < p[0] < c and b < p[1] < d)):
                raise ValueError
        return data
    except (TypeError, ValueError, IndexError, RecursionError, AttributeError) as exc:
        raise ValueError("invalid witness trace reference") from exc


def _project(data):
    axis, coordinate, _ = data["plane"]
    for p in _grid(data["witness_mm"]):
        if p[axis] != coordinate:
            raise ValueError("witness outside trace plane")
        yield p[:axis] + p[axis+1:]


def validate_request(parameters):
    _grid(parameters["witness_mm"])
    if "reference" in parameters and decode(parameters["reference"])["witness_mm"] != parameters["witness_mm"]:
        raise ValueError("witness points differ from capture")


def _gap(parts):
    for i, j in ((0, 1), (1, 0)):
        a, b = sorted((p.bounds for p in parts), key=lambda r: r[i])
        if a[j] == b[j] and a[j+2] == b[j+2] and a[i+2] < b[i]:
            rect = list(a)
            rect[i], rect[i+2] = a[i+2], b[i]
            return tuple(rect)
    return None


def prove(previous, current):
    """The host separately checks native body identity before normalizing scope."""
    scope = FaceScope(current["path"], current["configuration"], current["body"])

    def group(data):
        axis, coord, sign = data["plane"]
        return tuple(PlanarFace(ref, scope, ("xyz"[axis], coord, sign), tuple(rect))
                     for ref, rect in zip(data["faces"], data["bounds"]))

    new = group(current)
    if previous is None:
        return "capture", (), new
    if any(previous[key] != current[key] for key in ("path", "configuration", "plane", "witness_mm")):
        raise ValueError("face trace scope differs")
    old = group(previous)
    if len(old) == len(new):
        raise ValueError("expected a split or merge")
    for point in _project(current):
        if len(old) == 1:
            prove_face_rebind(old[0], new, point, removed_bounds=_gap(new))
        else:
            prove_face_merge(old, new[0], point, restored_bounds=_gap(old))
    return ("split" if len(old) == 1 else "merge"), old, new


def validate_result(result):
    if not result["ok"]:
        if set(result).intersection(set(result_fields()[0]) - {"observation"}):
            raise ValueError("partial face trace")
        return
    data = decode(result["reference"])
    obs, doc = result["observation"], result["document"]
    state = obs["before"]
    ns, nm = result["native_status"], result["native_matches"]
    count = {"capture": 0, "split": 1, "merge": 2}[result["relation"]]
    if (not obs["unchanged"] or state != obs["after"] or state["modified"] or state["editing"]
            or document_path(doc["path"]) != data["path"]
            or doc["modified"] or doc["type"] != 1 or data["configuration"] != state["configuration"]
            or data["stamp"] != state["update_stamp"] or data["stamp"] != doc["update_stamp"]
            or data["indices"] != result["face_indices"] or len(ns) != count or len(nm) != count
            or any(type(n) is not int for n in ns + nm + result["face_indices"])
            or any(m >= len(data["faces"]) or (s and m != -1) for s, m in zip(ns, nm))
            or (count and len(data["faces"]) + count != 3)):
        raise ValueError("inconsistent face trace")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("trace request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"]:
        raise ValueError("trace status mismatch")
    if result["ok"]:
        params = request["parameters"]
        current = decode(result["reference"])
        prior = decode(params["reference"]) if "reference" in params else None
        if (result.get("session_id") != request["session_id"]
                or result["document"]["document_id"] != request["document_id"]
                or current["stamp"] != request["expected_update_stamp"]
                or current["witness_mm"] != params["witness_mm"]
                or prove(prior, current)[0] != result["relation"]):
            raise ValueError("trace reply differs from request")
