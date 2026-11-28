"""Read-only assembly mate inventory contract."""
from .entity_contracts import _object

OPERATION = "assembly.mates.list"
SCOPE = "active-assembly-readonly-mates-v1"
MAX_MATES = 16
_KINDS = {"coincident": "plane", "concentric": "cylinder"}
_TEXT = {"type": "string", "minLength": 1, "pattern": r"\S"}
_STAMP = {"type": "integer", "minimum": 0}
_STATE = _object({
    "path": _TEXT, "configuration": _TEXT, "update_stamp": _STAMP,
    "readonly": {"const": True}, "modified": {"const": False}, "view_only": {"const": False},
})
_ENDPOINT = _object({
    "component_name": _TEXT,
    "face_index": {"type": "integer", "minimum": 0, "maximum": 63},
    "surface_kind": {"enum": list(_KINDS.values())},
})
_MATE = _object({
    "mate_id": {"type": "string", "pattern": "^am-[a-f0-9]{64}$"},
    "name": _TEXT,
    "kind": {"enum": list(_KINDS)},
    "alignment": {"const": "aligned"},
    "endpoints": {"type": "array", "items": _ENDPOINT, "minItems": 2, "maxItems": 2},
})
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
    return _FIELDS, ("document", "session_id", *_FIELDS)


def validate_result(result):
    if not result["ok"]:
        if _FIELDS.keys() & result.keys():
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
    identities = set()
    relationships = set()
    for mate in result["mates"]:
        ends = mate["endpoints"]
        if ({end["component_name"] for end in ends} != components or len(components) != 2
                or any(end["surface_kind"] != _KINDS[mate["kind"]] for end in ends)):
            raise ValueError("mate endpoint instances or surfaces differ")
        key = (mate["kind"], tuple(sorted((end["component_name"], end["face_index"]) for end in ends)))
        if mate["mate_id"] in identities or key in relationships:
            raise ValueError("mate inventory contains an ambiguous identity or relationship")
        identities.add(mate["mate_id"])
        relationships.add(key)
