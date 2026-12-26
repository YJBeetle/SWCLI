"""Assembly mate inventory and bounded mate creation contracts."""
from copy import deepcopy
import math

from . import assembly_mechanism, concentric_reference
from . import assembly_distance_edit_contracts as distance_edit
from .assembly_target_contracts import CENSUS
from .entity_contracts import _object

OPERATION = "assembly.mates.list"
CONFIGURATIONS = "assembly.mates.configurations"
CONFIGURATION_SCOPE = "active-assembly-readonly-parallel-mate-configurations-v1"
SUPPRESSION_TARGETS = "assembly.mates.suppression-targets"
SUPPRESS = "assembly.mates.suppress"
SUPPRESSION_SCOPE = "active-assembly-parallel-mate-peer-suppression-v1"
TARGETS = "assembly.mates.targets"
CREATE = "assembly.mates.create"
EDIT = "assembly.mates.edit"
DELETE = "assembly.mates.delete"
MUTATIONS = (CREATE, EDIT, DELETE, SUPPRESS)
OPERATIONS = (OPERATION, CONFIGURATIONS, TARGETS, SUPPRESSION_TARGETS, *MUTATIONS)
EDIT_SCOPE = "active-assembly-standard-mate-edit-delete-v1"
EDIT_MATE_ID = {"type": "string", "pattern": r"^am-[0-9a-f]{64}$(?![\s\S])",
                "minLength": 67, "maxLength": 67}
SCOPE = "active-assembly-readonly-mates-v1"
CREATE_SCOPE = "active-assembly-standard-mate-create-v1"
CREATE_SNAPSHOT = {"type": "string", "pattern": r"^mc-[0-9a-f]{64}$(?![\s\S])",
                   "minLength": 67, "maxLength": 67}
MAX_MATES = 16
DISTANCE_MIN_MM = 0.1
DISTANCE_MAX_MM = 100
DISTANCE_SOLVE_TOLERANCE_MM = 1e-5
DISTANCE_MM = {"type": "number", "minimum": DISTANCE_MIN_MM, "maximum": DISTANCE_MAX_MM}
ANGLE_MIN_DEG = 5
ANGLE_MAX_DEG = 85
ANGLE_SOLVE_TOLERANCE_DEG = 1e-5
ANGLE_DEG = {"type": "number", "minimum": ANGLE_MIN_DEG, "maximum": ANGLE_MAX_DEG}
_KINDS = {"coincident": "plane", "concentric": "cylinder", "distance": "plane", "angle": "plane", "parallel": "plane"}
_TEXT = {"type": "string", "minLength": 1, "pattern": r"\S"}
_STAMP = {"type": "integer", "minimum": 0}
_STATE = _object({
    "path": _TEXT, "configuration": _TEXT, "update_stamp": _STAMP,
    "readonly": {"const": True}, "modified": {"const": False}, "view_only": {"const": False},
})
_ENDPOINT = _object({
    "component_name": _TEXT,
    "face_index": {"type": "integer", "minimum": 0, "maximum": 63},
    "surface_kind": {"enum": list(dict.fromkeys(_KINDS.values()))},
})
_MATE = _object({
    "mate_id": {"type": "string", "pattern": "^am-[a-f0-9]{64}$"},
    "name": _TEXT,
    "kind": {"enum": list(_KINDS)},
    "alignment": {"const": "aligned"},
    "endpoints": {"type": "array", "items": _ENDPOINT, "minItems": 2, "maxItems": 2},
})
_MATE["properties"].update(
    distance_mm=DISTANCE_MM, solved_distance_mm={"type": "number", "minimum": 0},
    angle_deg=ANGLE_DEG, solved_angle_deg={"type": "number", "exclusiveMinimum": 0, "maximum": 180},
    direction_reference=_ENDPOINT,
)
_MATE["allOf"] = [{
    "if": {"properties": {"kind": {"const": kind}}},
    "then": {"required": fields},
    "else": {"not": {"anyOf": [{"required": [field]} for field in fields]}},
} for kind, fields in (("distance", ["distance_mm", "solved_distance_mm"]),
                       ("angle", ["angle_deg", "solved_angle_deg", "direction_reference"]))]
_FIELDS = {
    "scope": {"const": SCOPE},
    "configuration": _TEXT,
    "update_stamp": _STAMP,
    "mates": {"type": "array", "items": _MATE, "maxItems": MAX_MATES},
    "read_gate": _object({
        "identity": {"const": "assembly-mate-group"},
        "component_relationships_verified": {"const": True},
        "write_authorized": {"const": False},
        "assembly": _STATE,
        "sources": {"type": "array", "minItems": 1, "maxItems": 2, "items": _object({
            "component_name": _TEXT, "document": _STATE,
        })},
    }),
}


def result_fields():
    mate = deepcopy(_MATE)
    mate["properties"]["alignment"] = {"enum": ["aligned", "anti-aligned"]}
    mate["allOf"].append({
        "if": {"properties": {"alignment": {"const": "anti-aligned"}}},
        "then": {"properties": {"kind": {"enum": ["coincident", "concentric"]}}},
    })
    mates = dict(_FIELDS["mates"], items=mate)
    mates["allOf"] = [{
        "if": {"contains": {"properties": {"alignment": {"const": "anti-aligned"}}}},
        "then": {"maxItems": 1},
    }]
    fields = dict(_FIELDS, mates=mates)
    return dict(fields, concentric_reference=concentric_reference.REFERENCE), ("document", "session_id", *fields)


def configuration_result_fields():
    fields = dict(_FIELDS, scope={"const": CONFIGURATION_SCOPE}, configurations={
        "type": "array", "minItems": 2, "maxItems": 2, "items": _object({
            "name": _TEXT, "configuration_id": _STAMP, "suppressed": {"type": "boolean"},
        }),
    })
    return fields, ("document", "session_id", *fields)


def validate_configuration_result(result):
    validate_result(result)
    if not result["ok"]:
        if "configurations" in result:
            raise ValueError("failed observation published a suppression matrix")
        return
    rows = result["configurations"]
    active = result["configuration"]
    if (len({row["name"] for row in rows}) != 2 or len({row["configuration_id"] for row in rows}) != 2
            or [row["suppressed"] for row in rows if row["name"] == active] != [False]
            or [mate["kind"] for mate in result["mates"]] != ["parallel"]
            or len(result["read_gate"]["sources"]) != 2):
        raise ValueError("parallel mate or its configuration suppression inventory differs")


def suppression_result_fields():
    observed, _ = configuration_result_fields()
    shared = dict(scope={"const": SUPPRESSION_SCOPE}, configuration=_TEXT, update_stamp=_STAMP,
                  configurations=observed["configurations"], mate=_MATE)
    targets = dict(shared, snapshot_id=CREATE_SNAPSHOT)
    applied = dict(shared, changed={"type": "boolean"}, target=_object({
        "name": _TEXT, "configuration_id": _STAMP,
    }), mutation=_object({name: {"type": "boolean"} for name in (
        "attempted", "native_succeeded", "may_have_changed",
    )}), cleanup_errors={"type": "array", "maxItems": 0, "items": {"type": "object"}})
    return {SUPPRESSION_TARGETS: (targets, ("document", "session_id", *targets)),
            SUPPRESS: (applied, ("document", "session_id", *applied))}


def validate_suppression_result(operation, result):
    if operation == SUPPRESS:
        flags = result["mutation"]
        if flags["attempted"] is not flags["may_have_changed"] or flags["native_succeeded"] and not flags["attempted"]:
            raise ValueError("inconsistent suppression mutation flags")
        if not result["ok"]:
            if {"scope", "snapshot_id", "configurations", "mate", "changed", "target", "update_stamp"} & result.keys():
                raise ValueError("failed suppression published a verified result")
            return
        if any(value is not result["changed"] for value in flags.values()):
            raise ValueError("suppression change does not match mutation flags")
        target = result["target"]
        if target["name"] == result["configuration"] or not any(
            row == dict(target, suppressed=True) for row in result["configurations"]
        ):
            raise ValueError("suppression target is not a suppressed peer")
    elif not result["ok"]:
        return
    document = result["document"]
    rows = result["configurations"]
    if (document["type"] != 2 or document["active"] is not True or document["update_stamp"] != result["update_stamp"]
            or document["modified"] is not result.get("changed", False)
            or len({row["name"] for row in rows}) != 2 or len({row["configuration_id"] for row in rows}) != 2
            or [row["suppressed"] for row in rows if row["name"] == result["configuration"]] != [False]
            or result["mate"]["kind"] != "parallel"):
        raise ValueError("invalid configuration suppression observation")


def creation_result_fields():
    assembly = deepcopy(CENSUS["properties"]["assembly"])
    assembly["properties"]["readonly"] = {"const": False}
    writable_census = dict(CENSUS, properties=dict(CENSUS["properties"], assembly=assembly))
    fields = {"scope": {"const": CREATE_SCOPE}, "census": writable_census,
              "snapshot_id": CREATE_SNAPSHOT, "mates": _FIELDS["mates"]}
    created_mate = deepcopy(_MATE)
    created_mate["properties"]["alignment"] = {"enum": ["aligned", "anti-aligned"]}
    created_mate["allOf"].append({
        "if": {"properties": {"alignment": {"const": "anti-aligned"}}},
        "then": {"properties": {"kind": {"const": "concentric"}}},
    })
    creation = {"scope": {"const": CREATE_SCOPE}, "update_stamp": _STAMP, "mate": created_mate,
                "mutation": _object({name: {"type": "boolean"}
                                     for name in ("attempted", "creation_returned", "may_have_changed")})}
    return {TARGETS: (fields, ("document", "session_id", *fields)),
            CREATE: (dict(creation, concentric_reference=concentric_reference.REFERENCE),
                     ("document", "session_id", *creation))}


def edit_delete_result_fields():
    common = {"scope": {"const": EDIT_SCOPE}, "update_stamp": _STAMP, "previous_mate": _MATE,
              "mutation": _object({name: {"type": "boolean"}
                                   for name in ("attempted", "native_succeeded", "may_have_changed")}),
              "cleanup_errors": {"type": "array", "items": _object({"type": _TEXT, "message": {"type": "string"}})}}
    edit = {**common, "mate": _MATE, "scope": {"enum": [EDIT_SCOPE, distance_edit.SCOPE, assembly_mechanism.SCOPE]},
            "distance_edit": distance_edit.EVIDENCE, "drive": assembly_mechanism.schema(_MATE)}
    edit_required = ("document", "session_id", *(key for key in edit if key not in ("distance_edit", "drive")))
    delete = {**common, "deleted": {"const": True}}
    return {EDIT: (edit, edit_required),
            DELETE: (delete, ("document", "session_id", *delete))}


def validate_edit_delete_result(operation, result):
    mutation = result["mutation"]
    if (mutation["attempted"] is not mutation["may_have_changed"]
            or mutation["native_succeeded"] and not mutation["attempted"]):
        raise ValueError("inconsistent mate mutation boundary")
    if not result["ok"]:
        if {"previous_mate", "mate", "deleted", "update_stamp", "distance_edit", "drive", "scope"} & result.keys():
            raise ValueError("failed mate mutation published a verified result")
        return
    document = result["document"]
    if (not mutation["native_succeeded"] or result["cleanup_errors"] or document["type"] != 2
            or document["active"] is not True or document["modified"] is not True
            or result["update_stamp"] != document["update_stamp"]):
        raise ValueError("verified mate mutation requires an active dirty assembly and matching stamp")
    if operation == EDIT:
        old, new = result["previous_mate"], result["mate"]
        if old["kind"] == "distance" or new["kind"] == "distance":
            _validate_dimension(old)
            _validate_dimension(new)
            distance_edit.validate_result(result)
            return
        if "distance_edit" in result or "drive" in result or result["scope"] != EDIT_SCOPE:
            raise ValueError("non-distance edits cannot publish distance evidence")
        if (old["kind"] not in ("coincident", "concentric")
                or any(old[key] != new[key] for key in ("kind", "alignment", "name"))
                or old["endpoints"] == new["endpoints"]
                or any((a["component_name"], a["surface_kind"]) != (b["component_name"], b["surface_kind"])
                       for a, b in zip(old["endpoints"], new["endpoints"]))):
            raise ValueError("mate edit may change only the face indices")


def _validate_dimension(mate):
    if mate["kind"] == "distance":
        distance, measured = mate["distance_mm"], mate["solved_distance_mm"]
        if (not math.isfinite(distance) or not math.isfinite(measured)
                or abs(distance - measured) > DISTANCE_SOLVE_TOLERANCE_MM):
            raise ValueError("native and solved mate distances differ")
    if mate["kind"] == "angle":
        angle, measured = mate["angle_deg"], mate["solved_angle_deg"]
        if (not math.isfinite(angle) or not math.isfinite(measured)
                or abs(angle - measured) > ANGLE_SOLVE_TOLERANCE_DEG):
            raise ValueError("native and signed solved mate angles differ")
        fixed = mate["endpoints"][0]
        reference = mate["direction_reference"]
        if (reference["surface_kind"] != "plane" or reference["component_name"] != fixed["component_name"]
                or reference["face_index"] == fixed["face_index"]):
            raise ValueError("angle direction reference must be a distinct fixed-instance plane")


def validate_creation_result(operation, result):
    if operation == CREATE:
        mutation = result["mutation"]
        if (mutation["attempted"] is not mutation["may_have_changed"]
                or mutation["creation_returned"] and not mutation["attempted"]):
            raise ValueError("inconsistent mate mutation boundary")
        if result["ok"] and (not mutation["creation_returned"]
                or result["document"]["modified"] is not True
                or result["update_stamp"] != result["document"]["update_stamp"]):
            raise ValueError("verified mate creation requires a dirty assembly and matching post-create stamp")
        if result["ok"]:
            _validate_dimension(result["mate"])
            if (result["mate"]["alignment"] == "anti-aligned") != ("concentric_reference" in result):
                raise ValueError("only reversed concentric creation requires original references")
            if "concentric_reference" in result:
                concentric_reference.validate_witness(result, result["mate"])
        if not result["ok"] and any(key in result for key in ("mate", "update_stamp", "concentric_reference")):
            raise ValueError("failed mate creation cannot publish a verified mate")
    elif result["ok"]:
        for mate in result["mates"]:
            _validate_dimension(mate)
        census = result["census"]
        if ([row["fixed"] for row in census["components"]] != [True, False]
                or len({row["name"] for row in census["components"]}) != 2
                or census["assembly"]["update_stamp"] != result["document"]["update_stamp"]
                or census["assembly"]["path"] != result["document"]["path"]
                or result["document"]["modified"] is not False):
            raise ValueError("mate target census differs from its fixed/floating assembly")
    if result["ok"] and (result["document"]["type"] != 2 or result["document"]["active"] is not True):
        raise ValueError("mate creation requires an active assembly")


def validate_result(result):
    if not result["ok"]:
        if _FIELDS.keys() & result.keys() or "concentric_reference" in result:
            raise ValueError("failed mate observation published partial results")
        return
    doc = result["document"]
    state = result["read_gate"]["assembly"]
    if (doc["type"] != 2 or doc["active"] is not True or doc["modified"] is not False
            or doc["update_stamp"] != result["update_stamp"] or doc["path"] != state["path"]
            or (state["configuration"], state["update_stamp"]) != (result["configuration"], result["update_stamp"])):
        raise ValueError("mate inventory differs from its active assembly")
    sources = result["read_gate"]["sources"]
    components = {row["component_name"] for row in sources}
    if len(components) != len(sources):
        raise ValueError("mate source instance names are ambiguous")
    if "concentric_reference" in result:
        if len(result["mates"]) != 1 or len(sources) != 2:
            raise ValueError("concentric reference requires one mate and two instances")
        concentric_reference.validate_witness(result, result["mates"][0])
    identities = set()
    relationships = set()
    for mate in result["mates"]:
        _validate_dimension(mate)
        ends = mate["endpoints"]
        if ({end["component_name"] for end in ends} != components or len(components) != 2
                or any(end["surface_kind"] != _KINDS[mate["kind"]] for end in ends)):
            raise ValueError("mate endpoint instances or surfaces differ")
        if mate["alignment"] == "anti-aligned" and mate["kind"] == "concentric":
            if (sources[0]["document"] != sources[1]["document"]
                    or ends[0]["face_index"] != ends[1]["face_index"]
                    or [end["component_name"] for end in ends] != [s["component_name"] for s in sources]):
                raise ValueError("anti-aligned concentric requires the same source cylinder in fixed/floating order")
        key = (mate["kind"], tuple(sorted((end["component_name"], end["face_index"]) for end in ends)))
        if mate["mate_id"] in identities or key in relationships:
            raise ValueError("mate inventory contains an ambiguous identity or relationship")
        identities.add(mate["mate_id"])
        relationships.add(key)
