"""One ordered native loft. No automatic body selection, repair or save."""
import math

from .multibody_reference_contracts import MAX_MEMBERS
from .parametric_edits import FIELDS as EDIT_FIELDS, LOFT_SCOPE, TEXT, loft_reference_digest, loft_target
from .topology_references import document_path

MAX_GUIDES = 4
OP = "feature.guided-loft"
OPERATIONS = (OP,)
FIELDS = {
    "configuration": TEXT,
    "kind": {"type": "string", "enum": ["boss", "cut"]},
    "profiles": {"type": "array", "uniqueItems": True, "minItems": 2, "maxItems": 8, "items": TEXT},
    "guides": {"type": "array", "uniqueItems": True, "minItems": 1, "maxItems": MAX_GUIDES, "items": TEXT},
    **{k: EDIT_FIELDS[LOFT_SCOPE][k] for k in ("target_reference", "target_body_index")},
}
REQUIRED = ("configuration", "kind", "profiles", "guides")
CONDITIONS = [{"if": {"properties": {"kind": {"const": "cut"}}},
               "then": {"required": ["target_body_index"],
                        "if": {"not": {"required": ["target_reference"]}},
                        "then": {"properties": {"target_body_index": {"const": 0}}}},
               "else": {"not": {"anyOf": [{"required": [key]} for key in ("target_reference", "target_body_index")]}}}]
DESCRIPTION = ("Create a first solid boss or cut one explicit body. Ordered unabsorbed sketch names "
               "from document.diagnose (parametric), 2–8 parallel Top convex line loops or circles, "
               f"1–{MAX_GUIDES} ordered 3D equation guides with distinct intersections in consistent cyclic order. "
               "Cut requires target_body_index=0 for a sole solid or target_reference and zero-based index "
               "from a current entity.reference-snapshot. Active writable single-configuration part. No save.")


def require(test, reason):
    if not test:
        raise ValueError(reason)


def validate(plan, stamp):
    require(1 <= len(plan["guides"]) <= MAX_GUIDES, "unexpected guide count")
    names = plan["profiles"] + plan["guides"]
    require(all(name.strip() == name and name and "\0" not in name for name in names + [plan["configuration"]])
            and len(set(names)) == len(names), "invalid or duplicate loft source")
    if plan["kind"] == "cut" and "target_reference" not in plan:
        require(type(plan.get("target_body_index")) is int and plan["target_body_index"] == 0,
                "sole-solid cut requires explicit target_body_index=0")
        return None
    snapshot = loft_target(plan, stamp)
    require((snapshot is not None) == (plan["kind"] == "cut"), "only cuts require one explicit target")
    return snapshot


def _identity_schema():
    def array(lower, upper, minimum=0, maximum=3):
        return dict(type="array", minItems=minimum, maxItems=maximum,
                    items=dict(type="integer", minimum=lower, maximum=upper))

    properties = dict(phase={"type": "string", "enum": ["rebuilt", "released"]},
                      direct=array(-1, 3, 1, 4), order=array(0, 3, 1, 4),
                      cut_faces=dict(type="integer", minimum=1),
                      control_faces=array(1, MAX_MEMBERS), control_edges=array(1, MAX_MEMBERS))
    return dict(type="array", minItems=1, maxItems=2,
                items=dict(type="object", properties=properties, required=list(properties),
                           additionalProperties=False))


def result_fields():
    boolean = {"type": "boolean"}
    volume = {"type": "number", "minimum": 0}
    fields = {
        **{k: FIELDS[k] for k in (*REQUIRED, "target_body_index")},
        "target_identity": _identity_schema(),
        "target_reference_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "stamp_before": {"type": "integer"}, "stamp_after": {"type": "integer"},
        "stage": TEXT, "feature_name": TEXT, "feature_type": {"enum": ["Blend", "BlendCut"], "type": "string"},
        "attempted": boolean, "creation_returned": boolean, "may_have_changed": boolean,
        "released": boolean, "definition_verified": boolean, "rebuilt": boolean,
        "cleanup_errors": {"type": "array", "items": TEXT},
        "volume_before_mm3": volume, "volume_after_mm3": volume,
        "controls_verified": {"type": "integer", "minimum": 0, "maximum": 3},
    }
    return fields, ("document", *(k for k in fields if not k.startswith("target_")))


BASE = (*REQUIRED, "stage", "attempted", "creation_returned", "may_have_changed",
        "stamp_before", "cleanup_errors", "released", "definition_verified", "rebuilt")


def check_result(result):
    cut = result["kind"] == "cut"
    require(all(type(result[k]) is int for k in ("stamp_before", "stamp_after",
                "controls_verified", "target_body_index") if k in result), "invalid integer evidence")
    require(("target_body_index" in result) == cut
            and (cut or "target_reference_sha256" not in result), "invalid target evidence")
    if cut and "target_reference_sha256" not in result:
        require(result["target_body_index"] == 0 and not result.get("controls_verified"),
                "invalid sole-solid proof")
    evidence = result.get("target_identity", [])
    require(not evidence or (cut and result["rebuilt"]), "unexpected body proof")
    if result["ok"] and cut:
        require(len(evidence) == 2, "missing body proof")
    for step, row in enumerate(evidence):
        direct, order = row["direct"], row["order"]
        n = len(order)
        require(row["phase"] == ("rebuilt", "released")[step] and len(direct) == n
                and all(type(x) is int for x in direct + order + row["control_faces"] + row["control_edges"]
                        + [row["cut_faces"]]) and sorted(order) == list(range(n))
                and result["target_body_index"] < n
                and (n > 1) == ("target_reference_sha256" in result)
                and all(a == b or (n > 1 and a == -1) for a, b in zip(direct, order))
                and len(row["control_faces"]) == len(row["control_edges"]) == n - 1
                and all(row[k] == evidence[0][k] for k in ("control_faces", "control_edges", "cut_faces"))
                and (not result["ok"] or result["controls_verified"] == n-1), "invalid loft body proof")
    require(not set(result["profiles"]).intersection(result["guides"]), "duplicate loft sources")
    chain = [result[k] for k in ("may_have_changed", "attempted", "creation_returned", "rebuilt",
                                 "released", "definition_verified")]
    require(chain == sorted(chain, reverse=True), "inconsistent loft write phases")
    if result["ok"]:
        doc = result["document"]
        require(all(chain) and result["stage"] == "complete" and not result["cleanup_errors"]
                and doc["type"] == 1 and doc["modified"] is True and doc["active"] is True
                and doc["update_stamp"] == result["stamp_after"] > result["stamp_before"]
                and result["feature_type"] == ("BlendCut" if cut else "Blend"), "unverified guided loft")
        a, b = result["volume_before_mm3"], result["volume_after_mm3"]
        require(math.isfinite(a) and math.isfinite(b) and b > 0
                and (a > b if cut else a == 0 and result["controls_verified"] == 0),
                "unexpected target volume")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    require(request["request_id"] == response["request_id"], "wrong guided loft request")
    if "result" not in response:
        return
    result, plan = response["result"], request["parameters"]
    validate_operation_result(name, result)
    require(result["ok"] is response["success"] and result.get("session_id") == request["session_id"]
            and all(result[k] == plan[k] for k in REQUIRED)
            and result["stamp_before"] == request["expected_update_stamp"], "wrong loft plan or session")
    doc = result.get("document")
    if doc is not None:
        require(doc["document_id"] == request["document_id"], "wrong loft document")
    snapshot = validate(plan, result["stamp_before"])
    require(result.get("target_body_index") == plan.get("target_body_index") and
            ("target_reference_sha256" in result) == (snapshot is not None), "wrong loft target")
    if snapshot is not None:
        require(result["target_reference_sha256"] == loft_reference_digest(plan["target_reference"]),
                "wrong loft target")
        controls = [r for i, r in enumerate(snapshot["bodies"]) if i != plan["target_body_index"]]
        for row in result.get("target_identity", []):
            require(all(row["control_" + k] == [len(r[k]) for r in controls] for k in ("faces", "edges")),
                    "wrong loft control topology")
        if result["ok"]:
            require(document_path(doc["path"]) == snapshot["document_path"]
                    and result["controls_verified"] == len(snapshot["bodies"]) - 1, "wrong loft body scope")
