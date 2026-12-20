"""Narrow A12 contract. Candidate native behavior still requires Windows acceptance."""
import base64
from dataclasses import dataclass, field
import math
from typing import Any

EDIT = "feature.linear-pattern-set-pitch"
INSPECT = "feature.linear-pattern-inspect"
VERIFY = "feature.linear-pattern-verify-axis"
OPERATIONS = (EDIT, INSPECT, VERIFY)
TARGET_PITCHES_MM = (6, 10, 12)
OBSERVABLE_PITCHES_MM = (8, *TARGET_PITCHES_MM)
ROLES = ("pattern", "seed", "direction")
DESCRIPTION = (
    "Edit the generated three-instance LPattern from 8 to 6, 10 or 12 mm. "
    "After explicit save of an edit, supply expected_pitch_mm matching the last verified target. "
    "Requires creation or explicit reopen preparation, matching session, lease and stamp. "
    "No recreation, retry, arbitrary imported patterns or unverified native states. Windows acceptance pending."
)


@dataclass(frozen=True)
class LinearPatternEditBinding:
    feature_id: str
    pattern: Any = field(repr=False)
    seed: Any = field(repr=False)
    direction: Any = field(repr=False)
    session_id: str
    lease_id: str = field(repr=False)
    update_stamp: int
    configuration: str
    source_pitch_mm: float = 8
    references: Any = field(default=None, repr=False)
    saved_file: Any = field(default=None, repr=False)


def obj(properties):
    return dict(type="object", additionalProperties=False, properties=properties, required=list(properties))


NUMBER = {"type": "number"}
BOOL = {"type": "boolean"}
STRING = {"type": "string", "minLength": 1}
INTEGER = {"type": "integer"}
VECTOR = dict(type="array", items=NUMBER, minItems=3, maxItems=3)
REFERENCES = obj({role: dict(type="string", minLength=4, maxLength=87384,
                            pattern="^[A-Za-z0-9+/]+={0,2}$") for role in ROLES})
IDENTITY = obj({role: dict(type="array", items={"type": "integer", "const": 1}, minItems=2, maxItems=2)
                for role in ROLES})
DEFINITION = obj({
    "D1Spacing": NUMBER, "D1EndCondition": {"type": "integer", "const": 0},
    "D1TotalInstances": {"type": "integer", "const": 3}, "D1ReverseDirection": BOOL,
    **{key: {"type": "boolean", "const": False} for key in
       ("BodyPattern", "GeometryPattern", "VarySketch", "InstancesToVary", "IsDirection2Specified")},
    "GetSkippedItemCount": {"type": "integer", "const": 0},
    "GetPatternFeatureCount": {"type": "integer", "const": 1},
})
GEOMETRY = obj({"hole_centers_x_mm": VECTOR, "floor_centers_mm": dict(type="array", items=VECTOR, minItems=3, maxItems=3),
                "volume_mm3": NUMBER, "surface_area_mm2": NUMBER, "centroid_mm": VECTOR,
                "body_count": {"type": "integer", "const": 1}, "face_count": {"type": "integer", "const": 12}})
SNAPSHOT = obj({"configuration": STRING, "update_stamp": INTEGER, "modified": BOOL,
                "pitch_mm": NUMBER, "definition": DEFINITION, "references": REFERENCES,
                "identity": IDENTITY, "geometry": GEOMETRY,
                "tree": dict(type="array", minItems=3, maxItems=200,
                             items=obj({"name": STRING, "native_type": STRING}))})
MUTATION_KEYS = ("setter_attempted", "commit_attempted", "committed", "may_have_changed")
MUTATION = obj({**{k: BOOL for k in MUTATION_KEYS},
                "setter_calls": {"type": "integer", "minimum": 0, "maximum": 1},
                "modify_calls": {"type": "integer", "minimum": 0, "maximum": 1}})
CLEANUP = dict(type="array", items=obj({"stage": STRING, "error": STRING}))


def parameters(operation):
    if operation == VERIFY:
        return {"references": REFERENCES, "prepare_edit_sha256": {
            "type": "string", "pattern": "^[0-9a-f]{64}$", "minLength": 64, "maxLength": 64}}
    values = {"feature_id": dict(type="string", pattern="^f-[a-z0-9]{6}$")}
    if operation == EDIT:
        values["expected_pitch_mm"] = {"type": "number", "enum": list(OBSERVABLE_PITCHES_MM)}
        values["pitch_mm"] = {"type": "number", "enum": list(TARGET_PITCHES_MM)}
    else:
        values["references"] = REFERENCES
    return values


def fields(operation):
    values = dict(feature_id=parameters(EDIT)["feature_id"], cleanup_errors=CLEANUP)
    if operation == EDIT:
        values.update(pitch_mm={"type": "number", "enum": list(TARGET_PITCHES_MM)}, before=SNAPSHOT, after=SNAPSHOT,
                      mutation=MUTATION, rebuilt=BOOL, identity_preserved=BOOL)
    else:
        values.update(snapshot=SNAPSHOT, modification_may_have_happened=BOOL)
    if operation == VERIFY:
        values["axis_access"] = obj({"stamp_before": INTEGER, "stamp_during": INTEGER,
                                     "stamp_after": INTEGER, "released": {"const": True}})
    required = tuple(values)
    if operation == EDIT:
        values["expected_pitch_mm"] = parameters(EDIT)["expected_pitch_mm"]
    if operation == VERIFY:
        values["prepared_edit_sha256"] = parameters(VERIFY)["prepare_edit_sha256"]
    return values, required


def refine_schema(operation, schema):
    schema["required"].append("cleanup_errors")
    schema["then"]["properties"] = {"cleanup_errors": {"maxItems": 0}}
    if operation == EDIT:
        schema["required"].extend(("feature_id", "pitch_mm", "mutation"))
        schema["then"]["properties"].update(
            mutation={"properties": {**{k: {"const": True} for k in MUTATION_KEYS},
                                     "setter_calls": {"const": 1}, "modify_calls": {"const": 1}}},
            rebuilt={"const": True}, identity_preserved={"const": True})
    else:
        schema["required"].append("modification_may_have_happened")
        schema["then"]["properties"]["modification_may_have_happened"] = {"const": operation == VERIFY}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def near(a, b, tolerance=1e-5):
    return type(a) in (float, int) and math.isfinite(a) and math.isclose(a, b, rel_tol=0, abs_tol=tolerance)


def decode_references(values):
    require(type(values) is dict and set(values) == set(ROLES), "expected three original references")
    decoded = {}
    for role, value in values.items():
        require(type(value) is str and 4 <= len(value) <= 87384, "invalid native reference")
        raw = base64.b64decode(value, validate=True)
        require(0 < len(raw) <= 65536 and base64.b64encode(raw).decode("ascii") == value,
                "invalid or noncanonical native reference")
        decoded[role] = raw
    return decoded


def check_snapshot(row, pitch):
    require(near(row["pitch_mm"], pitch, 1e-12) and pitch in OBSERVABLE_PITCHES_MM, "unsupported pitch snapshot")
    require(near(row["definition"]["D1Spacing"], pitch / 1000, 1e-12), "definition/geometry pitch mismatch")
    decode_references(row["references"])
    geometry = row["geometry"]
    centers = (0, pitch, 2*pitch)
    require(all(near(a, b) for a, b in zip(geometry["hole_centers_x_mm"], centers)), "wrong hole positions")
    require(all(all(near(a, b) for a, b in zip(point, (x, 0, 4)))
                for point, x in zip(geometry["floor_centers_mm"], centers)), "wrong blind floors")
    v = 18000 - 48*math.pi
    require(near(geometry["volume_mm3"], v) and near(geometry["surface_area_mm2"], 5400 + 48*math.pi)
            and all(near(a, b) for a, b in zip(geometry["centroid_mm"],
                (-48*math.pi*pitch/v, 0, (90000-96*math.pi)/v))), "wrong independent mass properties")


def validate_result(operation, result):
    if operation == EDIT:
        m = result["mutation"]
        require(m["setter_calls"] == int(m["setter_attempted"])
                and m["modify_calls"] == int(m["commit_attempted"]), "mutation counts disagree")
        require(not m["commit_attempted"] or m["setter_attempted"], "commit without setter")
        require(not m["committed"] or m["commit_attempted"], "unattempted commit")
        require(not m["setter_attempted"] or m["may_have_changed"], "uncertain write hidden")
    if not result["ok"]:
        require("prepared_edit_sha256" not in result, "failed verification cannot grant an edit")
        return
    if "document" in result:
        document = result["document"]
        final = result["after"] if operation == EDIT else result["snapshot"]
        require(document["active"] is True and document["update_stamp"] == final["update_stamp"]
                and document["modified"] == final["modified"], "final document differs from native snapshot")
    if operation == VERIFY:
        proof, row = result["axis_access"], result["snapshot"]
        start = proof["stamp_before"]
        require(start >= 0 and proof["stamp_during"] == start + 1
                and proof["stamp_after"] == row["update_stamp"] == start + 2
                and row["modified"] is False and result["modification_may_have_happened"] is True,
                "axis access stamp or modified state differs")
    if operation in (INSPECT, VERIFY):
        check_snapshot(result["snapshot"], result["snapshot"]["pitch_mm"])
        return
    before, after = result["before"], result["after"]
    source = result.get("expected_pitch_mm", 8)
    require(source != result["pitch_mm"], "pattern pitch must change")
    check_snapshot(before, source)
    check_snapshot(after, result["pitch_mm"])
    require(before["update_stamp"] != after["update_stamp"], "edit did not advance native stamp")
    for key in ("references", "identity", "tree", "configuration"):
        require(before[key] == after[key], "native continuity differs: " + key)
    require(dict(after["definition"], D1Spacing=before["definition"]["D1Spacing"]) == before["definition"],
            "non-spacing setting changed")
