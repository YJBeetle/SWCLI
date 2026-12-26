"""Read-only scan diagnostics. Source and instance counts do not prove mapped topology."""
from .entity_contracts import _object

OP = "assembly.scan-preflight"
MAX_COMPONENTS = 64
MAX_FACES = 2048
_COUNT = {"type": "integer", "minimum": 0}
_BOOL = {"type": "boolean"}
_NAME = {"type": "string", "minLength": 1}
_STATE = _object(dict(configuration=_NAME, update_stamp=_COUNT, modified=_BOOL,
                      readonly=_BOOL, view_only=_BOOL))
_COMPONENT = {
    "name": _NAME, "suppression": _COUNT,
    "status": {"enum": ["unresolved", "unloaded", "not_part", "configuration_mismatch",
                        "unsupported_bodies", "within_limit", "over_limit"], "type": "string"},
    "referenced_configuration": _NAME, "source": _STATE,
    "solid_count": _COUNT, "sheet_count": _COUNT,
    "component_solid_count": _COUNT,
    "component_status": {"type": "string", "enum": ["unsupported_bodies", "within_limit", "over_limit"]},
    "component_face_count": {"type": "integer", "minimum": 1},
    "source_face_count": {"type": "integer", "minimum": 1},
}
FIELDS = {
    "assembly": _STATE, "selection_count": _COUNT, "needs_rebuild": _COUNT,
    "face_limit": {"type": "integer", "const": MAX_FACES},
    "component_count": _COUNT,
    "components": {"type": "array", "maxItems": MAX_COMPONENTS, "items": {
        "type": "object", "properties": _COMPONENT, "additionalProperties": False,
        "required": ["name", "suppression", "status"]}},
}


def validate(result):
    if not result["ok"]:
        if FIELDS.keys() & result.keys():
            raise ValueError("partial scan preflight")
        return
    doc, state = result["document"], result["assembly"]
    rows = result["components"]
    if (doc["type"] != 2 or doc.get("active") is not True
            or any(doc[k] != state[k] for k in ("modified", "update_stamp"))
            or len(rows) != result["component_count"]
            or len({r["name"].casefold() for r in rows}) != len(rows)):
        raise ValueError("inconsistent assembly or component inventory")
    for row in rows:
        expected = {"name", "suppression", "status"}
        status = row["status"]
        if (status == "unresolved") != (row["suppression"] not in (2, 3)):
            raise ValueError("inconsistent suppression status")
        if status not in ("unresolved", "unloaded", "not_part"):
            expected.update(("source", "referenced_configuration"))
            mismatch = row["source"]["configuration"] != row["referenced_configuration"]
            if mismatch != (status == "configuration_mismatch"):
                raise ValueError("inconsistent referenced configuration")
            if not mismatch:
                expected.update(("solid_count", "sheet_count"))
                supported = row["solid_count"] == 1 and not row["sheet_count"]
                if supported:
                    expected.update(("source_face_count", "component_solid_count", "component_status"))
                    if row["component_status"] != "unsupported_bodies":
                        expected.add("component_face_count")
                        limit_status = "over_limit" if row["component_face_count"] > MAX_FACES else "within_limit"
                        if row["component_solid_count"] != 1 or row["component_status"] != limit_status:
                            raise ValueError("inconsistent component face evidence")
                    if status != ("over_limit" if row["source_face_count"] > MAX_FACES else "within_limit"):
                        raise ValueError("inconsistent source face limit")
                elif status != "unsupported_bodies":
                    raise ValueError("inconsistent body scope")
        if set(row) != expected:
            raise ValueError("unexpected component evidence")
