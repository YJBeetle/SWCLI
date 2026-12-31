"""Bounded multibody reference snapshots, separate from live edit handles."""

from copy import deepcopy
import json

from .entity_contracts import _EDGE, _FACE, _OBSERVATION, _object, validate_entity_semantics
from .topology_references import MAX_TOKEN_CHARS, SCOPE_SCHEMA, _b64, _unb64, document_path

SNAPSHOT = "entity.reference-snapshot"
COMPARE = "entity.reference-compare"
OPERATIONS = (SNAPSHOT, COMPARE)
POLICY = "complete-body-face-edge-bijection"
ADDITIONS = "original-members-plus-additions"
MAX_BODIES = 4
MAX_MEMBERS = 64
TOKEN_SCHEMA = {"type": "string", "minLength": 8, "maxLength": MAX_TOKEN_CHARS,
                "pattern": r"^swref2\.[A-Za-z0-9_-]+$"}


def _unique_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate topology snapshot field")
        out[key] = value
    return out


def _valid_reference(value):
    if not isinstance(value, str) or not 1 <= len(_unb64(value)) <= 65536:
        raise ValueError("invalid native topology reference")
    return value


LARGE_LIMITS = {"faces": 2048, "edges": 6144}
LARGE_TOKEN_CHARS = 8 << 20
READ_TOKEN = {**TOKEN_SCHEMA, "pattern": r"^swref[23]\.[A-Za-z0-9_-]+$", "maxLength": LARGE_TOKEN_CHARS}


def decode_snapshot(token, *, large=False):
    if (not isinstance(token, str) or not token.startswith("swref3." if large else "swref2.")
            or not 8 <= len(token) <= (LARGE_TOKEN_CHARS if large else MAX_TOKEN_CHARS)):
        raise ValueError("unsupported or oversized topology snapshot")
    try:
        payload = json.loads(_unb64(token[7:]).decode("ascii"), object_pairs_hook=_unique_object)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("malformed topology snapshot") from exc
    keys = {"version", "document_path", "configuration", "captured_update_stamp", "bodies"}
    if not isinstance(payload, dict) or set(payload) != keys:
        raise ValueError("unexpected topology snapshot fields")
    if (type(payload["version"]) is not int or payload["version"] != (3 if large else 2)
            or document_path(payload["document_path"]) != payload["document_path"]
            or not isinstance(payload["configuration"], str) or not payload["configuration"].strip()
            or type(payload["captured_update_stamp"]) is not int):
        raise ValueError("invalid topology snapshot scope")
    bodies = payload["bodies"]
    if not isinstance(bodies, list) or not (1 if large else 2) <= len(bodies) <= MAX_BODIES:
        raise ValueError("invalid number of solids in topology snapshot")
    refs = []
    counts = dict(faces=0, edges=0)
    for body in bodies:
        if not isinstance(body, dict) or set(body) != {"body", "faces", "edges"}:
            raise ValueError("invalid topology body census")
        refs.append(_valid_reference(body["body"]))
        for kind in counts:
            entries = body[kind]
            if not isinstance(entries, list) or not 1 <= len(entries) <= (LARGE_LIMITS[kind] if large else MAX_MEMBERS):
                raise ValueError("invalid topology member census")
            counts[kind] += len(entries)
            refs.extend(_valid_reference(entry) for entry in entries)
    if (any(counts[k] > (LARGE_LIMITS[k] if large else MAX_MEMBERS) for k in counts)
            or len(set(refs)) != len(refs)):
        raise ValueError("over-limit or duplicate topology references")
    return payload


def encode_snapshot(payload, *, large=False):
    token = ("swref3." if large else "swref2.") + _b64(json.dumps(payload, ensure_ascii=True, sort_keys=True,
                                       separators=(",", ":")).encode("ascii"))
    decode_snapshot(token, large=large)
    return token


def _array(items, minimum, maximum):
    return {"type": "array", "items": items, "minItems": minimum, "maxItems": maximum}


def _descriptor(schema):
    result = deepcopy(schema)
    for variant in result["oneOf"]:
        del variant["properties"]["entity_id"]
        variant["required"].remove("entity_id")
    return result


def count_fields():
    count = {"type": "integer", "minimum": 0}
    body = _object({"face_count": count, "edge_count": count})
    fields = {
        "bodies": _array(body, 1, MAX_BODIES),
        "body_count": {"type": "integer", "minimum": 1, "maximum": MAX_BODIES},
        "face_count": count, "edge_count": count,
        "count_checks": _object({
            "limit": {"type": "integer", "const": MAX_MEMBERS},
            "list_faces": {"type": "boolean"}, "list_edges": {"type": "boolean"},
            "surfaces": {"type": "boolean"},
        }),
        "observation": _OBSERVATION,
    }
    return fields, ("document", *fields)


def count_summary(bodies):
    faces = sum(row["face_count"] for row in bodies)
    edges = sum(row["edge_count"] for row in bodies)
    return dict(bodies=bodies, body_count=len(bodies), face_count=faces, edge_count=edges,
                count_checks=dict(limit=MAX_MEMBERS,
                                  list_faces=len(bodies) == 1 and 0 < faces <= MAX_MEMBERS,
                                  list_edges=len(bodies) == 1 and 0 < edges <= MAX_MEMBERS,
                                  surfaces=faces <= MAX_MEMBERS and all(row["face_count"] for row in bodies)))


def validate_counts(result):
    if not result["ok"]:
        if any(k in result for k in ("bodies", "body_count", "face_count", "edge_count", "count_checks")):
            raise ValueError("failed count published partial data")
        return
    state = result["observation"]["before"]
    document = result["document"]
    if (state != result["observation"]["after"] or state["editing"] or not state["configuration"].strip()
            or document["type"] != 1 or document["modified"] != state["modified"]
            or document["update_stamp"] != state["update_stamp"]):
        raise ValueError("inconsistent count observation state")
    if any(result[k] != v for k, v in count_summary(result["bodies"]).items()):
        raise ValueError("inconsistent topology counts or limits")


def surface_fields():
    body = _object({"faces": _array(_descriptor(_FACE), 1, MAX_MEMBERS)})
    fields = {
        "bodies": _array(body, 1, MAX_BODIES),
        "body_count": {"type": "integer", "minimum": 1, "maximum": MAX_BODIES},
        "face_count": {"type": "integer", "minimum": 1, "maximum": MAX_MEMBERS},
        "observation": _OBSERVATION,
    }
    return fields, ("document", *fields)


def validate_surfaces(result):
    if not result["ok"]:
        if any(k in result for k in ("bodies", "body_count", "face_count")):
            raise ValueError("failed read exposed partial surfaces")
        return
    bodies = result["bodies"]
    faces = [face for body in bodies for face in body["faces"]]
    if (len(bodies) != result["body_count"] or result["observation"]["after"]["editing"]):
        raise ValueError("invalid solid count or active sketch")
    validate_entity_semantics("entity.list", {
        "ok": True, "document": result["document"], "scope": "single-solid-part-faces",
        "observation": result["observation"], "entities": faces, "face_count": result["face_count"],
    })


def result_fields():
    body = _object({
        "faces": _array(_descriptor(_FACE), 1, LARGE_LIMITS["faces"]),
        "edges": _array(_descriptor(_EDGE), 1, LARGE_LIMITS["edges"]),
    })
    index = {"type": "integer", "minimum": 0}
    mapping = _object({
        "body": {**index, "maximum": MAX_BODIES - 1},
        "faces": _array({**index, "maximum": LARGE_LIMITS["faces"] - 1}, 1, LARGE_LIMITS["faces"]),
        "edges": _array({**index, "maximum": LARGE_LIMITS["edges"] - 1}, 1, LARGE_LIMITS["edges"]),
    })
    count = {"type": "integer", "minimum": 1, "maximum": max(LARGE_LIMITS.values())}
    diagnostic = _object({
        "body_index": {**index, "maximum": MAX_BODIES - 1},
        "kind": {"type": "string", "enum": list(LARGE_LIMITS)},
        "reason": {"type": "string", "enum": ["count_increased", "count_decreased",
                                              "unresolved", "identity_unverified", "many_to_one"]},
        "stored_count": count, "current_count": count, "stored_indices": _array(index, 0, 2),
    })
    added = deepcopy(mapping)
    for kind in ("faces", "edges"):
        added["properties"][kind]["minItems"] = 0
    common = {
        "large_topology": {"const": True},
        "reference_scope": SCOPE_SCHEMA,
        "topology_policy": {"const": POLICY},
        "captured_update_stamp": {"type": "integer"},
        "bodies": _array(body, 1, MAX_BODIES),
        "observation": _OBSERVATION,
        "native_status": {"type": "integer"},
    }
    required = ("document", "reference_scope", "topology_policy",
                "captured_update_stamp", "bodies", "observation")
    return {
        SNAPSHOT: ({**common, "reference": READ_TOKEN}, (*required, "reference")),
        COMPARE: ({**common, "topology_policy": {"type": "string", "enum": [POLICY, ADDITIONS]},
                   "topology_diagnostic": diagnostic,
                   "added_members": _array(added, 1, MAX_BODIES),
                   "correspondence": _array(mapping, 1, MAX_BODIES)},
                  (*required, "correspondence", "native_status")),
    }


def validate_result(name, result):
    if "topology_diagnostic" in result:
        d = result["topology_diagnostic"]
        old, new, indices = d["stored_count"], d["current_count"], d["stored_indices"]
        reason = d["reason"]
        count_only = reason in ("count_increased", "count_decreased")
        observation = result.get("observation", {})
        if (name != COMPARE or result["ok"] or observation.get("unchanged") is not True
                or not observation.get("before") or observation["before"] != observation.get("after")
                or any(type(i) is not int for i in (old, new, d["body_index"], *indices))
                or max(old, new) > LARGE_LIMITS[d["kind"]]
                or len(indices) != (0 if count_only else 2 if reason == "many_to_one" else 1)
                or indices != sorted(set(indices)) or any(i >= old for i in indices)
                or (reason == "count_decreased") != (old > new)
                or (reason == "count_increased" and old >= new)):
            raise ValueError("invalid topology failure diagnostic")
    if not result["ok"]:
        if any(k in result for k in ("reference", "bodies", "correspondence", "added_members")):
            raise ValueError("failed topology observation exposed partial results")
        return
    observation = result["observation"]
    state = observation["after"]
    document = result["document"]
    scope = result["reference_scope"]
    bodies = result["bodies"]
    large = result.get("large_topology") is True
    if not large and len(bodies) < 2:
        raise ValueError("default snapshot requires multiple solids")
    if (state != observation["before"] or document["type"] != 1 or state["editing"]
            or state["update_stamp"] != document["update_stamp"]
            or state["modified"] != document["modified"]
            or scope["configuration"] != state["configuration"]
            or scope["document_path"] != document_path(document["path"])):
        raise ValueError("inconsistent topology scope or observation")
    for kind in ("face", "edge"):
        limit = LARGE_LIMITS[kind + "s"] if large else MAX_MEMBERS
        if sum(len(body[kind + "s"]) for body in bodies) > limit:
            raise ValueError("topology result exceeds the total member bound")
        for body in bodies:
            validate_entity_semantics("entity.list", {
                "ok": True, "document": document, "scope": "single-solid-part-" + kind + "s",
                "observation": observation, "entities": body[kind + "s"],
                kind + "_count": len(body[kind + "s"]),
            })
    if name == SNAPSHOT:
        payload = decode_snapshot(result["reference"], large=large)
        if (any(payload[key] != scope[key] for key in scope)
                or payload["captured_update_stamp"] != state["update_stamp"]
                or result["captured_update_stamp"] != state["update_stamp"]
                or len(payload["bodies"]) != len(bodies)
                or any(len(old[kind]) != len(new[kind])
                       for old, new in zip(payload["bodies"], bodies) for kind in ("faces", "edges"))):
            raise ValueError("snapshot and observed census differ")
    else:
        mapping = result["correspondence"]
        if result["native_status"] != 0 or sorted(row["body"] for row in mapping) != list(range(len(bodies))):
            raise ValueError("body correspondence is not a complete bijection")
        added = result.get("added_members")
        if result["topology_policy"] == ADDITIONS:
            if not large or not added or [r["body"] for r in added] != [r["body"] for r in mapping]:
                raise ValueError("missing or mismatched additions")
        elif added is not None:
            raise ValueError("unexpected additions in strict comparison")
        for i, row in enumerate(mapping):
            for kind in ("faces", "edges"):
                extra = added[i][kind] if added else []
                if extra != sorted(extra) or sorted(row[kind] + extra) != list(range(len(bodies[row["body"]][kind]))):
                    raise ValueError("member correspondence is not a complete bijection")


TIE_MM = 1e-7


def closest_sample_schema(face_limit=MAX_MEMBERS):
    xyz = _array({"type": "number"}, 3, 3)
    return _object({
        "input_mm": _array({"type": "number", "minimum": -1e6, "maximum": 1e6}, 3, 3),
        "point_mm": xyz, "distance_mm": {"type": "number", "minimum": 0},
        "uv_native": _array({"type": "number"}, 2, 2),
        "body_index": {"type": "integer", "minimum": 0, "maximum": MAX_BODIES - 1},
        "face_index": {"type": "integer", "minimum": 0, "maximum": face_limit - 1},
        "tied_faces": {"type": "integer", "minimum": 1, "maximum": MAX_MEMBERS},
    })


def closest_fields():
    xyz = _array({"type": "number"}, 3, 3)
    sample = closest_sample_schema()
    tie = _object({key: sample["properties"][key] for key in
                   ("body_index", "face_index", "point_mm", "distance_mm", "uv_native")})
    sample["properties"]["ties"] = _array(tie, 1, MAX_MEMBERS)
    sample["properties"].update(outward_normal=xyz, normal_projection_mm={"type": "number"})
    fields, _ = surface_fields()
    fields.update(samples=_array(sample, 1, 32), coordinate_system={"const": "part-model"},
                  distance_kind={"const": "unsigned"})
    required = ("document", *fields)
    fields["candidates"] = _array(_object({
        "face_index": {"type": "integer", "minimum": 0, "maximum": MAX_MEMBERS - 1},
        "face_id": {"type": "string", "pattern": "^e-[a-z0-9]{6}$", "maxLength": 8},
    }), 1, MAX_MEMBERS)
    return fields, required


def validate_closest(result):
    import math

    if not result["ok"]:
        if "samples" in result or "candidates" in result:
            raise ValueError("failed query exposed partial samples")
        return
    candidates = result.get("candidates", [])
    indices = {c["face_index"] for c in candidates}
    if candidates and (len(result["bodies"]) != 1 or len(indices) != len(candidates)
                       or len({c["face_id"] for c in candidates}) != len(candidates)
                       or any(type(i) is not int or i >= result["face_count"] for i in indices)):
        raise ValueError("invalid face candidates")
    details = "ties" in result["samples"][0]
    normals = "outward_normal" in result["samples"][0]
    for row in result["samples"]:
        i, j = row["body_index"], row["face_index"]
        if (type(i) is not int or type(j) is not int or i >= len(result["bodies"])
                or j >= len(result["bodies"][i]["faces"]) or row["tied_faces"] > result["face_count"]):
            raise ValueError("invalid closest face reference")
        if not math.isclose(math.dist(row["input_mm"], row["point_mm"]), row["distance_mm"],
                            rel_tol=1e-12, abs_tol=1e-10):
            raise ValueError("inconsistent point distance")
        if candidates and (j not in indices or row["tied_faces"] > len(indices)):
            raise ValueError("closest face outside selection")
        if ("ties" in row) != details:
            raise ValueError("incomplete nearest face details")
        if details:
            ties = row["ties"]
            if len(ties) != row["tied_faces"] or any(row[key] != value for key, value in ties[0].items()):
                raise ValueError("nearest face details disagree with primary result")
            seen = set()
            previous = None
            for tie in ties:
                b, f, d = tie["body_index"], tie["face_index"], tie["distance_mm"]
                order = (d, b, f)
                if (type(b) is not int or type(f) is not int or b >= len(result["bodies"])
                        or f >= len(result["bodies"][b]["faces"]) or (candidates and f not in indices)
                        or (b, f) in seen or (previous is not None and order <= previous)
                        or not all(math.isfinite(x) for x in (d, *tie["point_mm"], *tie["uv_native"]))
                        or d - row["distance_mm"] > TIE_MM
                        or not math.isclose(math.dist(row["input_mm"], tie["point_mm"]), d,
                                            rel_tol=1e-12, abs_tol=1e-10)):
                    raise ValueError("invalid nearest face details")
                seen.add((b, f))
                previous = order
        if ("outward_normal" in row) != normals or ("normal_projection_mm" in row) != normals:
            raise ValueError("incomplete normal results")
        if normals:
            normal = row["outward_normal"]
            projection = math.fsum((x-y)*n for x, y, n in zip(row["input_mm"], row["point_mm"], normal))
            if (abs(math.hypot(*normal)-1) > 1e-9 or
                    not math.isclose(projection, row["normal_projection_mm"], rel_tol=1e-12, abs_tol=1e-10)):
                raise ValueError("invalid face normal or projection")
            geometry = result["bodies"][i]["faces"][j]["surface_geometry"]
            if "plane" in geometry and math.dist(normal, geometry["plane"]["outward_normal"]) > 1e-8:
                raise ValueError("plane normal mismatch")


def validate_reply(name, response, request):
    """Large snapshots are scoped to an explicit, unchanged part."""
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("topology request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"]:
        raise ValueError("snapshot status mismatch")
    params = request["parameters"]
    if not result["ok"]:
        if "topology_diagnostic" in result:
            d = result["topology_diagnostic"]
            rows = decode_snapshot(params["reference"], large=True)["bodies"]
            if (params.get("large_topology") is not True or d["body_index"] >= len(rows)
                    or len(rows[d["body_index"]][d["kind"]]) != d["stored_count"]
                    or (d["current_count"] > d["stored_count"]
                        and (d["reason"] == "count_increased") == bool(params.get("allow_added_members")))
                    or result.get("session_id") != request["session_id"]
                    or result.get("document", {}).get("document_id") != request["document_id"]
                    or result["observation"]["before"]["update_stamp"] != request["expected_update_stamp"]):
                raise ValueError("topology failure diagnostic differs from request")
        return
    doc = result["document"]
    if (result.get("session_id") != request["session_id"]
            or params.get("large_topology") is not True or result.get("large_topology") is not True
            or doc["document_id"] != request["document_id"]
            or doc["update_stamp"] != request["expected_update_stamp"]):
        raise ValueError("large topology scope mismatch")
    if name == COMPARE:
        expected = ADDITIONS if params.get("allow_added_members") else POLICY
        if result["topology_policy"] != expected:
            raise ValueError("unexpected topology comparison policy")
        stored = decode_snapshot(params["reference"], large=True)
        if (any(stored[k] != result["reference_scope"][k] for k in ("document_path", "configuration"))
                or stored["captured_update_stamp"] != result["captured_update_stamp"]
                or len(stored["bodies"]) != len(result["correspondence"])
                or any(len(old[k]) != len(new[k]) for old, new in zip(stored["bodies"], result["correspondence"])
                       for k in ("faces", "edges"))):
            raise ValueError("large topology comparison differs from stored scope or counts")
