"""Bind document metadata write receipts to the original caller and requested fields."""

OPERATIONS = (
    "document.property-add", "document.property-set", "document.property-delete",
    "document.summary-set", "document.units-set", "document.unit-profile-set",
)


def _require(condition, message):
    if not condition:
        raise ValueError("document metadata reply: " + message)


def _property(name, params, result):
    from .hosts.windows_custom_properties import WRITABLE_PROPERTY_TYPES, _PROPERTY_TYPES
    from .property_write_guard import require_text_write

    before, after = result["before"], result["property"]
    for row in (before, after):
        if row is not None:
            _require(type(row["type_code"]) is int and
                     row["type"] == _PROPERTY_TYPES.get(row["type_code"], "unknown"), "property type")
    if name == "document.property-add":
        _require(before is None, "existing property on add")
        code = WRITABLE_PROPERTY_TYPES[params.get("type", "text")]
    else:
        _require(before is not None and not before["linked"], "missing or linked property")
        _require(params.get("expected_value", before["raw_value"]) == before["raw_value"], "prior property value")
        if name == "document.property-delete":
            _require(after is None, "property still present after deletion")
            return True
        require_text_write(params, before)
        code = before["type_code"]
    _require(after is not None and after["raw_value"] == params["value"] and
             after["type_code"] == code, "property type or raw value")
    changed = before is None or before["raw_value"] != params["value"]
    _require(changed or after == before, "property changed on no-op")
    return changed


def _units(params, result):
    from .hosts.windows_document_units import LENGTH_UNITS

    before, after = result["before"], result["units"]
    for snapshot in (before, after):
        native = snapshot["native_units"]
        _require(all(type(v) is int for v in native.values()) and
                 snapshot["length_unit"] in LENGTH_UNITS and
                 native["length_unit"] == LENGTH_UNITS[snapshot["length_unit"]] and
                 type(snapshot["decimal_places"]) is int and
                 native["significant_digits"] == snapshot["decimal_places"], "inconsistent native units")
    for key in ("length_unit", "decimal_places"):
        _require(before[key] == params.get("expected_" + key, before[key]) and
                 after[key] == params.get(key, before[key]), "unexpected " + key)
    for key in ("fraction_base", "fraction_value", "round_to_fraction"):
        _require(after["native_units"][key] == before["native_units"][key], "changed " + key)
    return before != after


def _change(name, params, result):
    if name.startswith("document.property-"):
        return _property(name, params, result)
    if name == "document.units-set":
        return _units(params, result)
    field = params["field"]
    if name == "document.summary-set":
        from .hosts.windows_document_summary import _summary_text
        before = result["before_value"]
        _require(before == _summary_text(field, params.get("expected_value", before)) and
                 result["value"] == _summary_text(field, params["value"]), "summary value")
        return before != result["value"]

    from .document_unit_profile import target, typed_key
    before, after = result["before"], result["unit_profile"]
    _require(typed_key(before) == typed_key(params["expected_snapshot"]), "unit profile snapshot")
    _require(after["values"][field]["native_value"] == target(field, params["value"]), "unit profile target")
    if "observed" in result:
        _require(typed_key(result["observed"]) == typed_key(after), "unit profile readback")
    return typed_key(before) != typed_key(after)


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    _require(response["request_id"] == request["request_id"], "request ID")
    if "result" not in response:
        _require(not response["success"], "missing result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    _require(result["ok"] is response["success"], "status")
    params = request["parameters"]
    if "session_id" in result:
        _require(result["session_id"] == request["session_id"], "session")
    if "document" in result:
        doc, selector = result["document"], request.get("document_id")
        if selector not in (None, "active", "current"):
            _require(doc.get("document_id") == selector, "document ID")
        elif result["ok"]:
            _require(doc.get(selector or "current") is True and doc.get("document_id"), "document selector")
    if "field" in result:
        _require(result["field"] == params["field"], "field")
    if name.startswith("document.property-"):
        if "name" in result:
            _require(result["name"] == params["name"], "property name")
        if "scope" in result or "configuration" in result:
            scope = "configuration" if "configuration" in params else "document"
            _require(result.get("scope") == scope and result.get("configuration") == params.get("configuration"),
                     "property scope")
        for key in ("before", "property"):
            if result.get(key) is not None:
                _require(result[key]["name"] == params["name"], "property identity")

    # Conflicts can legitimately report a different prevalue or a partial write.
    if not result["ok"]:
        return
    kind = result["document"]["type"]
    _require(type(kind) is int and kind in (1, 2, 3) and
             not (kind == 3 and "configuration" in params), "document type")
    changed = _change(name, params, result)
    _require(result["changed"] is changed and
             result["mutation"] == dict(attempted=changed, may_have_changed=changed), "mutation")
    if changed:
        _require(result["document"]["modified"] is True, "missing modified flag")
    elif request.get("expected_update_stamp") is not None:
        _require(result["document"]["update_stamp"] == request["expected_update_stamp"], "no-op stamp")
