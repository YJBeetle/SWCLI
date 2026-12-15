"""T18 candidate contracts; readback evidence never grants editing authority."""

import base64
import binascii
import json
import math

EDIT = "feature.set-shell-thickness"
INSPECT = "feature.inspect-shell"
VERIFY = "feature.verify-shell-opening"
DESCRIPTION = (
    "Candidate: one 2 to 3 mm inward shell edit, only immediately after this session's "
    "feature.shell creation on the fixed 40 x 30 x 10 mm box. Native Windows "
    "SOLIDWORKS 2025 SP5.0 only; no retry, rearming or reopened/foreign model editing. "
    "Windows acceptance pending."
)
MUTATION = ("scope_attempted", "staging_attempted", "commit_attempted", "committed", "may_have_changed")
AFTER_FACES = (
    (0, -1, -20, 300), (0, 1, 20, 300),
    (1, -1, -15, 400), (1, 1, 15, 400), (2, -1, 0, 1200),
    (0, 1, -17, 168), (0, -1, 17, 168),
    (1, 1, -12, 238), (1, -1, 12, 238),
    (2, 1, 3, 816), (2, 1, 10, 384),
)


def target(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value != 3:
        raise ValueError("only a single 2 to 3 mm shell transition is supported")
    return 3.0


def encode_readback(feature_reference, opening_reference, configuration):
    payload = {"version": 1, "configuration": configuration,
               "feature": base64.b64encode(feature_reference).decode("ascii"),
               "opening": base64.b64encode(opening_reference).decode("ascii")}
    value = base64.urlsafe_b64encode(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).decode("ascii")
    token = "shell-read-v1." + value
    decode_readback(token)
    return token


def decode_readback(token):
    """Bounded, canonical, unsigned read-only evidence, not a write ticket."""
    try:
        if type(token) is not str or not token.startswith("shell-read-v1.") or len(token) > 240000:
            raise ValueError("invalid shell readback reference")
        text = token[len("shell-read-v1."):]
        raw = base64.b64decode(text, altchars=b"-_", validate=True)
        payload = json.loads(raw)
        if (type(payload) is not dict or set(payload) != {"version", "configuration", "feature", "opening"}
                or type(payload["version"]) is not int or payload["version"] != 1
                or type(payload["configuration"]) is not str or not payload["configuration"].strip()
                or len(payload["configuration"]) > 1024
                or json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() != raw
                or base64.urlsafe_b64encode(raw).decode("ascii") != text):
            raise ValueError("noncanonical shell readback reference")
        refs = []
        for key in ("feature", "opening"):
            encoded = payload[key]
            if type(encoded) is not str:
                raise ValueError("invalid native reference encoding")
            ref = base64.b64decode(encoded, validate=True)
            if not 0 < len(ref) <= 65536 or base64.b64encode(ref).decode("ascii") != encoded:
                raise ValueError("invalid native reference size or encoding")
            refs.append(ref)
        return (*refs, payload["configuration"])
    except (ValueError, TypeError, KeyError, UnicodeError, binascii.Error, RecursionError) as exc:
        raise ValueError("invalid shell readback reference") from exc


def fields():
    def obj(properties):
        return {"type": "object", "additionalProperties": False,
                "properties": properties, "required": list(properties)}
    boolean = {"type": "boolean"}
    number = {"type": "number"}
    definition = obj({"thickness_mm": {"const": 3}, "direction": {"const": "inward"},
                      "removed_faces": {"const": 1}, "multiple_thickness_faces": {"const": 0},
                      "opening_identity_verified": {"const": True}, "feature_identity_verified": {"const": True}})
    geometry = obj({"volume_mm3": number, "face_count": {"const": 11}, "rim_loop_count": {"const": 2},
                    "wall_distances_mm": {"type": "array", "items": number, "minItems": 5, "maxItems": 5},
                    "body_check_faults": {"const": 0}})
    return {
        "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"},
        "thickness_mm": {"const": 3},
        "mutation": obj({key: boolean for key in MUTATION}),
        "cleanup_errors": {"type": "array", "items": obj({"stage": {"type": "string"}, "error": {"type": "string"}})},
        "definition": definition, "geometry": geometry,
        "readback_reference": {"type": "string", "pattern": "^shell-read-v1\\.", "maxLength": 240000},
        "before_volume_mm3": number,
        "native_acceptance": {"const": "pending"},
    }


def verify_fields():
    stamp = {"type": "integer", "minimum": 0}
    return {
        "initial_stamp": stamp, "access_stamp": stamp, "final_stamp": stamp,
        "release_completed": {"const": True}, "read_only": {"const": True},
        "model_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
    }


def constrain_result(name, schema):
    schema["required"].extend(("mutation", "cleanup_errors", "native_acceptance"))
    if name == INSPECT:
        schema["properties"]["ok"] = {"const": False}
    if name == VERIFY:
        schema["then"]["required"].append("document")
    changed = {"scope_attempted", "may_have_changed"} if name == VERIFY else set()
    schema["then"]["properties"] = {
        "cleanup_errors": {"maxItems": 0},
        "mutation": {"properties": {key: {"const": (name == EDIT or key in changed)} for key in MUTATION}},
    }


def validate_result(name, result):
    if result.get("ok"):
        if (not math.isclose(result["geometry"]["volume_mm3"], 6288, rel_tol=0, abs_tol=1e-5)
                or any(not math.isclose(v, 3, rel_tol=0, abs_tol=2e-5) for v in result["geometry"]["wall_distances_mm"])
                or (name == EDIT and not math.isclose(result["before_volume_mm3"], 4512, rel_tol=0, abs_tol=1e-5))):
            raise ValueError("shell edit geometry does not prove 2 to 3 mm")
        decode_readback(result["readback_reference"])
    m = result["mutation"]
    if ((m["staging_attempted"] and not m["scope_attempted"])
            or (m["commit_attempted"] and not m["staging_attempted"])
            or (m["committed"] and not m["commit_attempted"])
            or (m["staging_attempted"] and not m["may_have_changed"])):
        raise ValueError("inconsistent shell mutation boundary")
    if name == INSPECT and (result.get("ok") or any(m.values())):
        raise ValueError("passive Shell inspection cannot establish the removed opening or acquire selection access")
    if name == VERIFY:
        if m["scope_attempted"] and not m["may_have_changed"]:
            raise ValueError("selection access may change the stamp")
        if result.get("ok"):
            first, scoped, final = (result[k] for k in ("initial_stamp", "access_stamp", "final_stamp"))
            doc = result.get("document", {})
            if (not all(type(n) is int for n in (first, scoped, final, doc.get("update_stamp")))
                    or scoped != first + 1 or final != scoped + 1 or doc["update_stamp"] != final
                    or doc.get("modified") is not False or doc.get("active") is not True):
                raise ValueError("Shell selection access must advance by exactly one stamp per boundary")
    if name in (VERIFY, INSPECT) and any(m[k] for k in ("staging_attempted", "commit_attempted", "committed")):
        raise ValueError("shell inspection cannot stage or commit")
