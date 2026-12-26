"""Sheet metadata, exact no-ops and file-bound blank sheet edits."""
from copy import deepcopy
import re
import unicodedata
from typing import Any, Mapping

from .entity_contracts import _object

INSPECT = "drawing.sheet.edit-inspect"
RENAME = "drawing.sheet.rename"
REORDER = "drawing.sheet.reorder"
WRITES = (RENAME, REORDER)
OPERATIONS = (INSPECT, *WRITES)
SCOPE = "sheet-metadata-candidate-v1"
ID = dict(type="integer", minimum=0)
NAME = dict(type="string", minLength=1, maxLength=256)
SHEETS = dict(type="array", minItems=1, maxItems=256,
              items=_object(dict(id=ID, name=NAME)))
ORDER = dict(type="array", minItems=1, maxItems=256, uniqueItems=True, items=ID)
COPY_SCOPE = "active-blank-template-copy-v1"
_BLANK_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,30}")
REORDER_SCOPE = "blank-sheet-reorder-copy-v1"
REORDER_SUFFIX = ".reorder.copy.slddrw"
DIGEST = dict(type="string", minLength=64, maxLength=64, pattern="^[0-9a-f]{64}$")
MAX_BLANK_SHEETS = 16
BLOCKERS = ("outside the bound blank copy scope", "changes require a verified independent copy",
            "complete multi-sheet view identity and ownership", "save and independent-process reopen")


# Exact empty drawings made in SOLIDWORKS 33.5.0. The digest establishes
# content provenance, not a live document or sheet identity. Require both.
BLANK_TEMPLATES = {
    "fdccf0b4daeca9ec8186e6984c7803ca073a4d4899fb96902c76d7a2207c0b8f":
        (26553, ("Sheet1", "E22-Blank-2"), 1),
    "b7b600cb0461edba2240bc0bb33fe1d2cb8ff389bfc0de2c92dbb9e7ccde9e44":
        (26896, ("Alpha", "Beta"), 0),
}


def blank_request(values):
    """Narrow shape of the blank copy change. The host separately checks provenance."""
    if set(values) != {"expected_sheets", "expected_current_sheet_id", "sheet_id", "expected_name", "new_name"}:
        return False
    try:
        validate_request(RENAME, values)
    except ValueError:
        return False
    rows = values["expected_sheets"]
    return (len(rows) == 2 and values["sheet_id"] == values["expected_current_sheet_id"]
            and values["new_name"] != values["expected_name"]
            and all(row["id"] > 0 and _BLANK_NAME.fullmatch(row["name"]) for row in rows)
            and _BLANK_NAME.fullmatch(values["new_name"]) is not None)


class DrawingSheetNativeUnverified(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ValueError(message)


def name_key(name):
    return unicodedata.normalize("NFC", name).casefold()


def check_name(name):
    require(type(name) is str and 0 < len(name) <= 256 and name == name.strip()
            and not any(unicodedata.category(c).startswith("C") for c in name), "invalid sheet name")


def check_sheets(sheets):
    require(type(sheets) is list and 1 <= len(sheets) <= 256, "invalid sheet inventory")
    ids, names = [], []
    for row in sheets:
        require(type(row) is dict and set(row) == {"id", "name"}, "invalid sheet record")
        require(type(row["id"]) is int and row["id"] >= 0, "invalid sheet ID")
        check_name(row["name"])
        ids.append(row["id"])
        names.append(name_key(row["name"]))
    require(len(set(ids)) == len(ids) and len(set(names)) == len(names), "ambiguous sheet identity/name")
    return ids


def parse_inventory(text):
    """CLI JSON input must not silently replace duplicate keys or accept NaN."""
    import json

    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "duplicate inventory JSON key")
            result[key] = value
        return result

    def invalid(value):
        raise ValueError("non-finite inventory JSON")

    rows = json.loads(text, object_pairs_hook=unique, parse_constant=invalid)
    check_sheets(rows)
    return rows


def parameters(operation):
    if operation == INSPECT:
        return dict(allow_modified_read_only={"type": "boolean"})
    common = dict(expected_sheets=SHEETS, expected_current_sheet_id=ID)
    if operation == RENAME:
        return dict(common, sheet_id=ID, expected_name=NAME, new_name=NAME)
    return dict(common, order=ORDER, source_sha256=DIGEST, rebuild_sheets={"type": "boolean"})


def validate_request(operation, values):
    if operation == INSPECT:
        return
    ids = check_sheets(values["expected_sheets"])
    require(type(values["expected_current_sheet_id"]) is int
            and values["expected_current_sheet_id"] in ids, "invalid expected current sheet")
    if operation == REORDER:
        if "source_sha256" in values:
            digest = values["source_sha256"]
            require(type(digest) is str and re.fullmatch("[0-9a-f]{64}", digest), "invalid source SHA-256")
            require(2 <= len(ids) <= MAX_BLANK_SHEETS and min(ids) > 0, "unsupported blank sheet inventory")
        order = values["order"]
        if values.get("rebuild_sheets"):
            require("source_sha256" in values and order != ids, "rebuild requires a changing, bound reorder")
        require(type(order) is list and all(type(i) is int for i in order)
                and len(order) == len(ids) and set(order) == set(ids), "order must be a complete unique permutation")
    else:
        check_name(values["expected_name"])
        check_name(values["new_name"])
        require(type(values["sheet_id"]) is int and values["sheet_id"] in ids, "unknown target sheet ID")
        target = next(s for s in values["expected_sheets"] if s["id"] == values["sheet_id"])
        require(target["name"] == values["expected_name"], "target ID/old name mismatch")
        key = name_key(values["new_name"])
        require(not any(s["id"] != target["id"] and name_key(s["name"]) == key
                        for s in values["expected_sheets"]), "duplicate sheet name")
        require(values["new_name"] == target["name"] or key != name_key(target["name"]),
                "case-only or Unicode-equivalent self rename is uncalibrated")


def rebuild_order(ids, active):
    """Finish with the original page active, whether or not its index changed."""
    return [sid for sid in ids if sid != active] + [active]


def result_fields():
    common = dict(scope={"const": SCOPE}, sheets=SHEETS, current_sheet_id=ID,
                  update_stamp=ID, read_only={"type": "boolean"},
                  native_write_available={"const": False}, persistence_verified={"const": False})
    writes = dict(common, previous_sheets=SHEETS, changed={"const": False},
                  mutation=_object({k: {"type": "boolean"} for k in ("attempted", "may_have_changed")}),
                  cleanup_errors={"type": "array", "items": _object(dict(type={"type": "string"}, message={"type": "string"}))})
    return {INSPECT: (common, ("document", "session_id", *common)),
            RENAME: (dict(writes, scope={"enum": [SCOPE, COPY_SCOPE]},
                          source_template_sha256={"type": "string", "pattern": "^[0-9a-f]{64}$"},
                          changed={"type": "boolean"}, native_write_available={"type": "boolean"}),
                     ("document", "session_id", *writes)),
            REORDER: (dict(writes, scope={"enum": [SCOPE, REORDER_SCOPE]},
                           source_sha256=DIGEST, rebuilt_sheet_ids=dict(ORDER, minItems=0, maxItems=MAX_BLANK_SHEETS),
                           api_reordered={"type": "boolean"}, changed={"type": "boolean"},
                           native_write_available={"type": "boolean"}),
                      ("document", "session_id", *writes))}


def validate_result(operation, result):
    if operation in WRITES:
        m = result["mutation"]
        require(m["attempted"] == m["may_have_changed"], "contradictory mutation boundary")
        if operation == REORDER:
            require("api_reordered" not in result or m["attempted"], "unexpected native reorder result")
            if "rebuilt_sheet_ids" in result:
                require(result.get("api_reordered") is True, "rebuild without a native reorder")
                if result["ok"]:
                    require(result["rebuilt_sheet_ids"] == rebuild_order(
                        check_sheets(result["sheets"]), result["current_sheet_id"]), "incomplete sheet rebuild")
            if result["ok"] and result["changed"]:
                require(result.get("api_reordered") is True, "missing native reorder confirmation")
        if result["ok"]:
            require(m["attempted"] is result["changed"] and not result["cleanup_errors"], "invalid edit outcome")
        else:
            require(not any(k in result for k in ("sheets", "previous_sheets", "current_sheet_id", "changed", "update_stamp")),
                    "failure published a verified snapshot")
    if not result["ok"]:
        require(not any(k in result for k in ("sheets", "previous_sheets", "current_sheet_id", "changed", "update_stamp",
                                              "native_write_available", "persistence_verified", "source_template_sha256", "source_sha256")),
                "failure published verified metadata")
        return
    ids = check_sheets(result["sheets"])
    doc = result["document"]
    require(type(result["current_sheet_id"]) is int and result["current_sheet_id"] in ids
            and doc["type"] == 3 and bool(doc["path"]) and doc.get("active") is True
            and doc.get("document_id") and type(result["update_stamp"]) is int
            and doc["update_stamp"] == result["update_stamp"], "inconsistent sheet/document receipt")
    if operation in WRITES:
        previous = result["previous_sheets"]
        old_ids = check_sheets(previous)
        require(set(old_ids) == set(ids) and not result["read_only"]
                and result["changed"] is (previous != result["sheets"])
                and doc["modified"] is result["changed"], "inconsistent edit delta")
        old, new = ({s["id"]: s["name"] for s in rows} for rows in (previous, result["sheets"]))
        if operation == RENAME:
            require(result["native_write_available"] is result["changed"]
                    and result["scope"] == (COPY_SCOPE if result["changed"] else SCOPE),
                    "invalid blank copy rename scope")
            require(("source_template_sha256" in result) is result["changed"], "wrong source template receipt")
            if result["changed"]:
                digest = result["source_template_sha256"]
                require(digest in BLANK_TEMPLATES and doc["path"].lower().endswith(".copy.slddrw"),
                        "unknown template or invalid work copy")
                _, names, index = BLANK_TEMPLATES[digest]
                require(tuple(row["name"] for row in previous) == names
                        and previous[index]["id"] == result["current_sheet_id"], "template inventory differs")
                active = result["current_sheet_id"]
                request = dict(expected_sheets=previous, expected_current_sheet_id=active,
                               sheet_id=active, expected_name=old[active], new_name=new[active])
                require(doc.get("current") is True and blank_request(request)
                        and result["sheets"] == desired(RENAME, request),
                        "invalid blank active sheet rename")
        else:
            require(old == new, "reorder renamed a sheet")
            changed = result["changed"]
            require(result["native_write_available"] is changed
                    and result["scope"] == (REORDER_SCOPE if changed else SCOPE)
                    and ("source_sha256" in result) is changed, "invalid reorder scope")
            if changed:
                require(doc.get("current") is True and doc["path"].lower().endswith(REORDER_SUFFIX),
                        "reorder requires the active work copy")
                validate_request(REORDER, dict(expected_sheets=previous, order=ids,
                                               expected_current_sheet_id=result["current_sheet_id"],
                                               source_sha256=result["source_sha256"]))
    else:
        require(doc["modified"] is False or result["read_only"] is True,
                "modified drawing inspection requires read-only access")


def validate_reply(operation: str, response: Mapping[str, Any], request: Mapping[str, Any]) -> None:
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    require(response["request_id"] == request["request_id"], "sheet request ID mismatch")
    if "result" not in response:
        require(not response["success"], "missing sheet result")
        return
    result = response["result"]
    validate_operation_result(operation, result)
    require(result["ok"] is response["success"], "sheet envelope status mismatch")
    if operation == REORDER:
        p = request["parameters"]
        done = result.get("rebuilt_sheet_ids")
        if done is not None:
            order = rebuild_order(p["order"], p["expected_current_sheet_id"])
            require(p.get("rebuild_sheets") is True and done == order[:len(done)], "unexpected rebuilt sheets")
        if result["ok"]:
            require(("rebuilt_sheet_ids" in result) == bool(p.get("rebuild_sheets")), "rebuild receipt mismatch")
    if not result["ok"]:
        error = result["error"].get("worker_error", result["error"])
        require(error["type"] == response["error"]["code"] and error["message"] == response["error"]["message"],
                "sheet envelope error mismatch")
        return
    require(result["session_id"] == request["session_id"]
            and result["document"]["document_id"] == request["document_id"], "sheet document/session mismatch")
    require(result["update_stamp"] == request["expected_update_stamp"], "unexpected sheet stamp")
    if operation == INSPECT and result["document"]["modified"]:
        require(request["parameters"].get("allow_modified_read_only") is True,
                "modified drawing observation not requested")
    if operation in WRITES:
        p = request["parameters"]
        if operation == REORDER and result["changed"]:
            require(result["source_sha256"] == p.get("source_sha256"), "reorder source digest mismatch")
        require(result["previous_sheets"] == p["expected_sheets"]
                and result["current_sheet_id"] == p["expected_current_sheet_id"], "sheet compare-and-set mismatch")
        require(result["sheets"] == desired(operation, p), "wrong requested sheet delta")


def desired(operation, values):
    rows = deepcopy(values["expected_sheets"])
    if operation == RENAME:
        next(s for s in rows if s["id"] == values["sheet_id"])["name"] = values["new_name"]
        return rows
    by_id = {s["id"]: s for s in rows}
    return [by_id[i] for i in values["order"]]


def failure(operation, error, mutation=None, cleanup_errors=None):
    result = dict(ok=False, action=operation, error=dict(type=type(error).__name__,
                  message=str(error).encode("utf-8", "replace").decode("utf-8")))
    if operation in WRITES:
        result.update(mutation=mutation or dict(attempted=False, may_have_changed=False),
                      cleanup_errors=cleanup_errors or [])
    return result


def run_edit(backend, operation, values, check_lease):
    """Apply one CAS edit; never save, switch documents or retry a failed call.

    Only the Windows blank sheet backend can authorize one bound change.
    """
    mutation = dict(attempted=False, may_have_changed=False)
    native = {}
    cleanup = []
    try:
        validate_request(operation, values)
        before = deepcopy(backend.observe())
        ids = check_sheets(before["sheets"])
        require(type(before["current_sheet_id"]) is int and before["current_sheet_id"] in ids
                and type(before["update_stamp"]) is int and before["update_stamp"] >= 0
                and type(before["read_only"]) is bool
                and (before["modified"] is False or (before["modified"] is True and before["read_only"]
                     and operation == INSPECT and values.get("allow_modified_read_only") is True)),
                "invalid or dirty sheet preflight")
        if operation in WRITES:
            require(before["read_only"] is False, "read-only drawing cannot be edited")
            require(before["sheets"] == values["expected_sheets"], "stale sheet inventory/order")
            require(before["current_sheet_id"] == values["expected_current_sheet_id"], "current sheet changed")
        backend.recheck_identity()
        require(backend.observe() == before, "sheet state changed during preflight")
        target = desired(operation, values) if operation in WRITES else before["sheets"]
        changed = target != before["sheets"]
        if operation in WRITES:
            check_lease()
        after = before
        if changed:
            backend.authorize_change()
            require(type(before.get("invariants")) is dict and bool(before["invariants"]),
                    "complete native view/source invariants unavailable")
            backend.recheck_identity()
            require(backend.observe() == before, "sheet state changed immediately before call")
            check_lease()
            mutation = dict(attempted=True, may_have_changed=True)
            returned = backend.apply(operation, values)
            if operation == REORDER:
                if type(returned) is bool:
                    native["api_reordered"] = returned
                require(returned is True, "ReorderSheets did not return bool true")
            after = deepcopy(backend.observe_after())
            expected = dict(before, sheets=target, update_stamp=after["update_stamp"], modified=True)
            if ((operation == RENAME and blank_request(values))
                    or (operation == REORDER and "source_sha256" in values)):
                require(after["update_stamp"] == before["update_stamp"], "unexpected blank edit stamp")
            require(type(after["update_stamp"]) is int and after["update_stamp"] >= 0
                    and after == expected, "unexpected sheet/view/source change after edit")
            if operation == REORDER and values.get("rebuild_sheets") is True:
                native["rebuilt_sheet_ids"] = []
                backend.rebuild_sheets(expected, check_lease, native["rebuilt_sheet_ids"], cleanup)
                after = deepcopy(backend.observe_after())
                require(after == expected, "unexpected state after rebuilding reordered sheets")
            backend.recheck_identity()
            check_lease()
        blank_copy = operation == RENAME and changed and blank_request(values)
        reorder = operation == REORDER and changed and "source_sha256" in values
        scope = REORDER_SCOPE if reorder else COPY_SCOPE if blank_copy else SCOPE
        result = dict(ok=True, action=operation, scope=scope,
                      native_write_available=blank_copy or reorder, persistence_verified=False, **native,
                      **{k: after[k] for k in ("sheets", "current_sheet_id", "update_stamp", "read_only")})
        if reorder:
            result["source_sha256"] = backend.template_digest
        if blank_copy:
            result["source_template_sha256"] = backend.template_digest
        if operation in WRITES:
            result.update(previous_sheets=before["sheets"], changed=changed,
                          mutation=mutation, cleanup_errors=[])
        return result
    except Exception as exc:
        return dict(failure(operation, exc, mutation, cleanup), **native)


def preserve_failure(operation, result, error):
    """Worker/describe failure keeps first error and mutation, not a stale snapshot."""
    if type(result) is not dict or result.get("action") != operation:
        return None
    mutation = result.get("mutation")
    if (type(mutation) is not dict or set(mutation) != {"attempted", "may_have_changed"}
            or any(type(v) is not bool for v in mutation.values())
            or mutation["attempted"] != mutation["may_have_changed"]):
        return None
    cleanup = result.get("cleanup_errors", [])
    if type(cleanup) is not list or any(type(row) is not dict or set(row) != {"type", "message"}
                                      or any(type(value) is not str for value in row.values()) for row in cleanup):
        cleanup = [dict(type="InvalidCleanupReceipt", message="malformed cleanup receipt retained as unavailable")]
    else:
        cleanup = [{key: value.encode("utf-8", "replace").decode("utf-8") for key, value in row.items()} for row in cleanup]
    receipt = failure(operation, error, deepcopy(mutation), cleanup)
    if operation == REORDER and mutation["attempted"] and type(result.get("api_reordered")) is bool:
        receipt["api_reordered"] = result["api_reordered"]
        done = result.get("rebuilt_sheet_ids")
        if (result["api_reordered"] and type(done) is list and len(done) <= MAX_BLANK_SHEETS
                and all(type(sid) is int and sid > 0 for sid in done) and len(done) == len(set(done))):
            receipt["rebuilt_sheet_ids"] = list(done)
    previous = result.get("error")
    if result.get("ok") is False and type(previous) is dict and all(type(previous.get(k)) is str for k in ("type", "message")):
        receipt["error"] = dict({k: previous[k].encode("utf-8", "replace").decode("utf-8") for k in ("type", "message")},
                                worker_error=receipt["error"])
    return receipt
