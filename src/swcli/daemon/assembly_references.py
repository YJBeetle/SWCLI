"""Two-instance assembly references on the owning resident worker."""

from ..assembly_reference_contracts import COMPARE, decode_snapshot, encode_snapshot
from ..hosts.windows import _error
from ..hosts.windows_assembly_references import capture, compare, confirm_census, observe_census
from ..hosts.windows_nested_assembly_references import (
    capture_nested, confirm_nested_census, observe_nested_census,
)


def assembly_reference_operation(context, values, *, with_document):
    result = {"ok": False, "action": context.operation}
    document, app = context.entry.document, context.app
    try:
        stored = decode_snapshot(values["reference"]) if context.operation == COMPARE else None
        expected = stored["scope"] if stored is not None else None
        nested = ("parent_reference" in stored) if stored is not None else values.get("nested", False)
        if nested:
            hierarchy, census = observe_nested_census(app, document, stored)
        else:
            census = observe_census(app, document, expected_scope=expected)
        stamp = census.state["update_stamp"]
        if stored is None:
            captured = stamp
            references = (capture_nested(app, document, hierarchy, census) if nested
                          else {"instances": capture(app, document, census)})
            evidence = {"reference": encode_snapshot({
                "scope": census.scope, "captured_update_stamp": captured, **references,
            })}
        else:
            captured = stored["captured_update_stamp"]
            evidence = {"correspondence": compare(app, document, census, stored["instances"])}
        observation = {"assembly_update_stamp": stamp,
                       "source_update_stamp": census.inputs[0]["state"]["update_stamp"],
                       "actual_read_only": True, "unchanged": True}
        if nested:
            confirm_nested_census(app, document, hierarchy, census)
            observation["subassembly_update_stamp"] = hierarchy.subassembly_state["update_stamp"]
        else:
            confirm_census(app, document, census)
        result.update(ok=True, reference_scope=census.scope, captured_update_stamp=captured,
                      instances=[{"name": item["name"], "transform": item["transform"],
                                  "face_count": len(members["faces"]), "edge_count": len(members["edges"])}
                                 for item, members in zip(census.inputs, census.members)],
                      observation=observation,
                      **evidence)
    except Exception as exc:
        result["error"] = _error(exc)
    try:
        return with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as exc:
        if result["ok"]:
            raise
        result.setdefault("warnings", []).append({
            "code": "assembly-reference-document-description-failed", "message": str(exc)})
        result["session_id"] = context.session_id
        return result
