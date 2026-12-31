"""Read-only witness traces. The portable envelope grants no editing authority."""

import json
import math

from .entity_contracts import _OBSERVATION, _object
from .topology_face_relations import FaceScope, PlanarFace, prove_face_merge, prove_face_rebind
from .topology_references import MAX_TOKEN_CHARS, _b64, _unb64, document_path

CURVATURE = "principal_curvatures_per_mm"
SURFACE_TYPES = "native_surface_types"
# swSurfaceTypes_e excluding planes, cylinders and cones.
CURVED_TYPES = (4004, 4005, 4006, 4007, 4008, 4009, 4010)
MIN_CURVATURE = 1e-8
HIT_MM = 1e-5
MAX_PROJECTION_MM = 0.001
NORMAL_DELTA = 1e-4
RELATIVE_CURVATURE_DELTA = 1e-3
REBIND = "sampled-rebind"
CLEAR_MM = 1e-3
OP = "entity.face-trace"
OPERATIONS = (OP,)
REQUIRED = ("witness_mm",)
_PREFIX = "swface1."


def _array(items, low, high):
    return dict(type="array", items=items, minItems=low, maxItems=high)


PARAMETERS = {
    "witness_mm": _array(_array({"type": "number"}, 3, 3), 2, 2),
    "projection_limit_mm": dict(type="number", exclusiveMinimum=HIT_MM, maximum=MAX_PROJECTION_MM),
    "allow_deformation": {"type": "boolean"},
    "require_double_curvature": {"type": "boolean"},
    "bridge_mm": _array({"type": "number"}, 3, 3),
    "reference": {"type": "string", "maxLength": MAX_TOKEN_CHARS, "pattern": r"^swface1\.[A-Za-z0-9_-]+$"},
}


def result_fields():
    fields = dict(
        observation=_OBSERVATION, reference=PARAMETERS["reference"],
        relation={"type": "string", "enum": ["capture", "split", "merge", "sampled-split", "sampled-merge", REBIND]},
        face_indices=_array(dict(type="integer", minimum=0, maximum=1), 2, 2),
        native_status=_array(dict(type="integer", minimum=0), 0, 2),
        native_matches=_array(dict(type="integer", minimum=-1, maximum=1), 0, 2),
    )
    required = ("document", *fields)
    fields["surface_evidence"] = _object(dict(
        normals=_array(_array({"type": "number"}, 3, 3), 2, 2),
        areas_mm2=_array({"type": "number"}, 1, 2),
        bridge_distance_mm={"type": "number"},
    ))
    fields["surface_evidence"]["properties"][CURVATURE] = _array(_array({"type": "number"}, 2, 2), 2, 2)
    fields["surface_evidence"]["properties"][SURFACE_TYPES] = _array(
        {"type": "integer", "enum": list(CURVED_TYPES)}, 2, 2)
    fields["deformation"] = _object(dict(
        distances_mm=_array(dict(type="number", minimum=0, maximum=MAX_PROJECTION_MM), 3, 3),
        normal_deltas=_array(dict(type="number", minimum=0, maximum=NORMAL_DELTA), 2, 2),
        relative_curvature_deltas=_array(_array(
            dict(type="number", minimum=0, maximum=RELATIVE_CURVATURE_DELTA), 2, 2), 2, 2),
    ))
    fields["deformation"]["properties"]["projected_mm"] = _array(_array({"type": "number"}, 3, 3), 3, 3)
    return fields, required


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
        shape = {"bridge_mm", "surface_evidence"} if "bridge_mm" in data else {"plane", "bounds"}
        if "bridge_mm" in data and "projection_limit_mm" in data:
            shape.update(("projection_limit_mm", "projected_mm"))
        if type(data) is not dict or encode(data) != token or set(data) != shape | {
            "path", "configuration", "stamp", "body", "faces", "witness_mm", "indices"
        }:
            raise ValueError
        faces, indices = data["faces"], data["indices"]
        if (document_path(data["path"]) != data["path"] or not isinstance(data["configuration"], str)
                or not data["configuration"].strip() or type(data["stamp"]) is not int or data["stamp"] < 0
                or type(faces) is not list
                or type(indices) is not list or any(type(x) is not int for x in indices)
                or indices not in ([0, 0], [0, 1]) or len(faces) != 1 + indices[1]
                or len(set(faces)) != len(faces)
                or any(type(r) is not str or not 1 <= len(_unb64(r)) <= 65536 for r in [data["body"], *faces])):
            raise ValueError
        if "bridge_mm" in data:
            _check_surface(data)
            return data
        axis, _, sign = data["plane"]
        bounds = data["bounds"]
        if (type(bounds) is not list or len(bounds) != len(faces)
                or type(data["plane"]) is not list or axis not in range(3) or sign not in (-1, 1)
                or any(type(x) is not int for x in data["plane"])):
            raise ValueError
        for i, p in zip(indices, _project(data)):
            rect = bounds[i]
            a, b, c, d = rect
            if (type(rect) is not list or any(type(x) is not int for x in rect)
                    or not (a < p[0] < c and b < p[1] < d)):
                raise ValueError
        return data
    except (TypeError, ValueError, IndexError, RecursionError, AttributeError, OverflowError) as exc:
        raise ValueError("invalid witness trace reference") from exc


def _project(data):
    axis, coordinate, _ = data["plane"]
    for p in _grid(data["witness_mm"]):
        if p[axis] != coordinate:
            raise ValueError("witness outside trace plane")
        yield p[:axis] + p[axis+1:]


def _check_points(params):
    points = params["witness_mm"]
    _grid(points)
    if "bridge_mm" in params:
        for point in points:
            _grid([point, params["bridge_mm"]])


def _limit(values):
    if "projection_limit_mm" not in values:
        return HIT_MM
    distance = values["projection_limit_mm"]
    if type(distance) not in (int, float) or not HIT_MM < distance <= MAX_PROJECTION_MM:
        raise ValueError("projection limit must exceed 0.00001 and not exceed 0.001 mm")
    return distance


def _check_projection(data, distances=None):
    limit = _limit(data)
    if limit == HIT_MM:
        return
    points = data["projected_mm"]
    if (data["indices"] != [0, 0] or CURVATURE not in data["surface_evidence"]
            or type(points) is not list or len(points) != 3
            or any(type(p) is not list or len(p) != 3 or any(
                type(v) not in (int, float) or not math.isfinite(v) for v in p) for p in points)
            or len(set(map(tuple, points))) != 3):
        raise ValueError("three distinct native projections required on one doubly curved face")
    for i, (xyz, hit) in enumerate(zip([*data["witness_mm"], data["bridge_mm"]], points)):
        distance = math.dist(xyz, hit)
        if (distance > limit or distances is not None and abs(distance-distances[i]) > 1e-12
                or i == 2 and abs(distance-data["surface_evidence"]["bridge_distance_mm"]) > 1e-12):
            raise ValueError("projected point distance differs from bounded native hit")


def _check_surface(data):
    _check_points(data)
    ev = data["surface_evidence"]
    if type(ev) is not dict or set(ev) - {CURVATURE, SURFACE_TYPES} != {"areas_mm2", "normals", "bridge_distance_mm"}:
        raise ValueError("missing surface evidence")
    areas, normals, gap = ev["areas_mm2"], ev["normals"], ev["bridge_distance_mm"]
    def finite(x):
        return type(x) in (float, int) and math.isfinite(x)
    if (SURFACE_TYPES in ev) != (CURVATURE in ev):
        raise ValueError("principal curvatures require native surface types")
    if CURVATURE in ev:
        kinds = ev[SURFACE_TYPES]
        if (type(kinds) is not list or len(kinds) != 2
                or any(type(k) is not int or k not in CURVED_TYPES for k in kinds)
                or (len(data["faces"]) == 1 and kinds[0] != kinds[1])):
            raise ValueError("invalid native surface types")
        pairs = ev[CURVATURE]
        if (type(pairs) is not list or len(pairs) != 2
                or any(type(pair) is not list or len(pair) != 2
                       or not all(finite(k) and abs(k) > MIN_CURVATURE for k in pair)
                       or pair[0] > pair[1] for pair in pairs)):
            raise ValueError("invalid principal curvatures")
    if (type(areas) is not list or len(areas) != len(data["faces"])
            or any(not finite(a) or a <= 0 for a in areas)
            or type(normals) is not list or len(normals) != 2
            or any(type(v) is not list or len(v) != 3 or not all(map(finite, v))
                   or abs(math.hypot(*v) - 1) > 1e-6 for v in normals)
            or not finite(gap) or gap < 0 or (gap > _limit(data) if len(areas) == 1 else gap < CLEAR_MM)):
        raise ValueError("invalid sampled surface trace")
    _check_projection(data)


def _require_mode(parameters, data):
    if parameters.get("require_double_curvature", False) != (CURVATURE in data.get("surface_evidence", {})):
        raise ValueError("curvature mode differs from capture")


def validate_request(parameters):
    mode = parameters.get("require_double_curvature", False)
    if type(mode) is not bool or (mode and "bridge_mm" not in parameters):
        raise ValueError("double curvature requires a bridge point")
    deform = parameters.get("allow_deformation", False)
    if type(deform) is not bool or deform and (not mode or "reference" not in parameters):
        raise ValueError("allow_deformation requires a double-curvature capture and bridge")
    if _limit(parameters) > HIT_MM and not deform:
        raise ValueError("projection requires explicit deformation mode")
    _check_points(parameters)
    if "reference" in parameters:
        prior = decode(parameters["reference"])
        _require_mode(parameters, prior)
        if "projection_limit_mm" in prior and "projection_limit_mm" not in parameters:
            raise ValueError("projected reference requires explicit projection mode")
        if deform and prior["indices"] != [0, 0]:
            raise ValueError("deformation requires a single captured face")
        if any(prior.get(k) != parameters.get(k) for k in ("witness_mm", "bridge_mm")):
            raise ValueError("witness points differ from capture")


def deformation_errors(previous, current, distances):
    """Local evidence only. The worker also requires unique native resolution."""
    _check_surface(current)
    if (not previous or previous["indices"] != [0, 0] or current["indices"] != [0, 0]
            or any(previous.get(k) != current[k] for k in ("path", "configuration", "witness_mm", "bridge_mm"))):
        raise ValueError("deformation requires the same scope and one face")
    old, new = previous["surface_evidence"], current["surface_evidence"]
    if CURVATURE not in old or old.get(SURFACE_TYPES) != new.get(SURFACE_TYPES):
        raise ValueError("deformation requires identical native curved surface types")
    if (len(distances) != 3 or distances[-1] != new["bridge_distance_mm"]
            or any(type(d) not in (float, int) or not 0 <= d <= _limit(current) for d in distances)):
        raise ValueError("deformation distance exceeds limit")
    normals = [math.dist(a, b) for a, b in zip(old["normals"], new["normals"])]
    relative = [[abs(a-b)/abs(a) for a, b in zip(x, y)] for x, y in zip(old[CURVATURE], new[CURVATURE])]
    if max(normals) > NORMAL_DELTA or any(max(pair) > RELATIVE_CURVATURE_DELTA for pair in relative):
        raise ValueError("deformation normal or principal curvature exceeds limit")
    _check_projection(current, distances)
    return dict(distances_mm=distances, normal_deltas=normals, relative_curvature_deltas=relative,
                **({"projected_mm": current["projected_mm"]} if "projection_limit_mm" in current else {}))


def _sampled_relation(previous, current):
    _check_surface(current)
    if previous is None:
        return "capture"
    if any(previous.get(k) != current[k] for k in ("path", "configuration", "witness_mm", "bridge_mm")):
        raise ValueError("sampled surface scope differs")
    a, b = previous["surface_evidence"], current["surface_evidence"]
    if a.keys() != b.keys():
        raise ValueError("curvature mode differs from capture")
    if a.get(SURFACE_TYPES) != b.get(SURFACE_TYPES):
        raise ValueError("witness native surface type changed")
    if CURVATURE in a:
        for i, (old, new) in enumerate(zip(a[CURVATURE], b[CURVATURE])):
            if any(not math.isclose(k, other, rel_tol=1e-5, abs_tol=1e-9)
                   for k, other in zip(old, new)):
                raise ValueError(f"witness principal curvature changed: witness_index={i} "
                                 f"before_per_mm={old} after_per_mm={new}")
    for i, (old, new) in enumerate(zip(a["normals"], b["normals"])):
        if math.dist(old, new) > 1e-5:
            raise ValueError(f"witness surface normals changed: witness_index={i} "
                             f"before={old} after={new}")
    if len(a["areas_mm2"]) == len(b["areas_mm2"]):
        raise ValueError("expected a sampled split or merge")
    split = len(a["areas_mm2"]) == 1
    whole, parts = (a, b) if split else (b, a)
    if sum(parts["areas_mm2"]) >= whole["areas_mm2"][0]:
        raise ValueError("expected a removed surface region")
    return "sampled-split" if split else "sampled-merge"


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
    if "bridge_mm" in current:
        return _sampled_relation(previous, current), (), ()
    if previous and "bridge_mm" in previous:
        raise ValueError("surface trace mode differs")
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
    rebind = result["relation"] == REBIND
    if rebind != ("deformation" in result):
        raise ValueError("inconsistent deformation mode")
    if not rebind and "projection_limit_mm" in data:
        raise ValueError("unexpected projected reference")
    if rebind:
        errors = result["deformation"]
        _check_projection(data, errors["distances_mm"])
        if (errors.get("projected_mm") != data.get("projected_mm")
                or any(d > _limit(data) for d in errors["distances_mm"])):
            raise ValueError("inconsistent projection proof")
        if (ns != [0] or nm != [0] or data["indices"] != [0, 0]
                or CURVATURE not in data.get("surface_evidence", {})
                or errors["distances_mm"][-1] != data["surface_evidence"]["bridge_distance_mm"]
                or any(not math.isfinite(d) for d in [*errors["distances_mm"], *errors["normal_deltas"],
                                                     *sum(errors["relative_curvature_deltas"], [])])):
            raise ValueError("invalid native deformation proof")
    count = {REBIND: 1, "capture": 0, "split": 1, "merge": 2, "sampled-split": 1, "sampled-merge": 2}[result["relation"]]
    if (result.get("surface_evidence") != data.get("surface_evidence")
            or (count and result["relation"].startswith("sampled-") != ("bridge_mm" in data))
            or not obs["unchanged"] or state != obs["after"] or state["modified"] or state["editing"]
            or document_path(doc["path"]) != data["path"]
            or doc["modified"] or doc["type"] != 1 or data["configuration"] != state["configuration"]
            or data["stamp"] != state["update_stamp"] or data["stamp"] != doc["update_stamp"]
            or data["indices"] != result["face_indices"] or len(ns) != count or len(nm) != count
            or any(type(n) is not int for n in ns + nm + result["face_indices"])
            or any(m >= len(data["faces"]) or (s and m != -1) for s, m in zip(ns, nm))
            or (count and not rebind and len(data["faces"]) + count != 3)):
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
        _require_mode(params, current)
        if current.get("projection_limit_mm") != params.get("projection_limit_mm"):
            raise ValueError("projection mode differs from request")
        prior = decode(params["reference"]) if "reference" in params else None
        if params.get("allow_deformation"):
            if (result["relation"] != REBIND or result["deformation"] != deformation_errors(
                    prior, current, result["deformation"]["distances_mm"])):
                raise ValueError("deformation evidence differs from capture")
        elif prove(prior, current)[0] != result["relation"]:
            raise ValueError("trace relation differs from request")
        if (result.get("session_id") != request["session_id"]
                or result["document"]["document_id"] != request["document_id"]
                or current["stamp"] != request["expected_update_stamp"]
                or current["witness_mm"] != params["witness_mm"]
                or current.get("bridge_mm") != params.get("bridge_mm")):
            raise ValueError("trace reply differs from request")
