"""One-shot edit of an existing full-turn pattern in the creation lease or a verified reopened part."""

from .full_circle import _check, _plan, _verify, axis_of, coordinate_keys

DIGEST = {"type": "string", "pattern": "^[0-9a-f]{64}$", "maxLength": 64}
OP = "feature.set-circle-count"
OPERATIONS = (OP,)
DESCRIPTION = ("Change the total instance count of a saved full-circle-pattern once in its creation "
               "session and lease or supply reopen_sha256 after reopening. Use the pattern feature ID, not the seed. Both counts include the "
               "seed (2-60). Repeat principal_axis x or y for YZ or ZX disks. Omit for Z. Requires an unchanged, clean active part. Save separately.")
MUTATION = ("selection_access_attempted", "setter_attempted", "commit_attempted", "committed", "may_have_changed")


def counts(params):
    axis_of(params)
    if "reopen_sha256" in params:
        digest = params["reopen_sha256"]
        _check(type(digest) is str and len(digest) == 64
               and all(c in "0123456789abcdef" for c in digest), "invalid saved part SHA-256")
    old, new = params["expected_instances"], params["total_instances"]
    _check(all(type(n) is int and 2 <= n <= 60 for n in (old, new)) and old != new,
           "expected two different integer counts in 2-60")
    return old, new


def validate_result(result):
    old, new = counts(result)
    mutation = result["mutation"]
    flags = [mutation[k] for k in MUTATION[:4]]
    _check(flags == sorted(flags, reverse=True) and
           (mutation["may_have_changed"] or not (flags[0] or result["cleanup_errors"])),
           "inconsistent circle edit mutation")
    if result["ok"]:
        proof = result["verification"]
        axis = axis_of(result)
        _check(axis_of(proof) == axis, "circle edit verification axis mismatch")
        centers = proof[coordinate_keys(axis)[2]]
        _check(type(proof["total_instances"]) is int and proof["total_instances"] == new
               and len(centers) == new, "wrong final instance count")
        _verify(proof, old, _plan(proof, old), result["before_volume_mm3"])
        _verify(proof, new, centers, result["after_volume_mm3"])


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    _check(response["request_id"] == request["request_id"], "circle edit request mismatch")
    if "result" not in response:
        _check(not response["success"], "missing circle edit result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    _check(result["ok"] is response["success"], "circle edit status mismatch")
    for key in ("feature_id", "expected_instances", "total_instances"):
        _check(request["parameters"][key] == result[key], f"circle edit {key} mismatch")
    _check(axis_of(request["parameters"]) == axis_of(result), "circle edit principal_axis mismatch")
    _check(request["parameters"].get("reopen_sha256") == result.get("reopen_sha256"),
           "circle edit file digest mismatch")
    if result["ok"] or "document" in result or "session_id" in result:
        _check(result.get("session_id") == request["session_id"] and
               result.get("document", {}).get("document_id") == request["document_id"],
               "circle edit context mismatch")
    if result["ok"]:
        _check(result["document"]["update_stamp"] != request["expected_update_stamp"],
               "unchanged circle edit stamp")
