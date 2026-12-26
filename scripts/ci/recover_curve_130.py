"""Recover only reader metadata from the original failed SDK writer log.

Run from the repository root with python -m scripts.ci.recover_curve_130.
The archive is opened read-only. Neither the CAD file nor lock files are extracted.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path, PureWindowsPath
from zipfile import ZipFile

from swcli.operation_schemas import validate_operation_request
from swcli.parametric_chamfer_replies import validate_reply
from swcli.parametric_edits import CURVE
from swcli.result_schemas import validate_operation_result
from .verify_curve_130 import INITIAL, UPDATED, check, compare_geometry, geometry, require, saved_stamp


def replay(rows):
    """Accept only the three ordered edits and single save of the free-curve writer."""
    methods = ("list", "open", "diagnose", "acquire", "set_curve", "set_curve", "set_curve", "save")
    require([r["method"] for r in rows if "method" in r] == list(methods)
            and sum("sdk" in r for r in rows) == len(methods), "unexpected request sequence")
    calls = iter(r for r in rows if "method" in r or "sdk" in r)
    session = None
    seen = set()

    def take(method, action):
        nonlocal session
        request, reply = next(calls), next(calls)["sdk"]
        result = reply["result"]
        if session is None:
            session = result["session_id"]
        require(request["method"] == method and request["request_id"] == reply["request_id"]
                and reply["request_id"] not in seen and not reply.get("replayed") and reply["success"] is True
                and result["ok"] is True and result["action"] == action and result["session_id"] == session,
                "request or session mismatch")
        seen.add(reply["request_id"])
        validate_operation_result(action, result)
        return request["parameters"], result, reply

    require(take("list", "document.list")[1]["count"] == 0, "non-empty host")
    params, opened, _ = take("open", "document.open")
    doc, flags = opened["document"], opened["open_mode"]
    path = PureWindowsPath(doc["path"])
    require(path.is_absolute() and path.name == "curve.SLDPRT" and params == dict(
        path=doc["path"], mode="resolved", read_only=False) and opened["api_errors"] == opened["api_warnings"] == 0
        and flags["actual"] == "resolved" and not flags["actual_read_only"] and not flags["view_only"]
        and doc["active"] and doc["type"] == 1 and not doc["modified"], "unexpected writer input")
    ctx = dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"])
    params, result, _ = take("diagnose", "document.diagnose")
    frame = result["parametric"]
    require(params == dict(parametric=True, **ctx) and result["document"] == doc
            and frame["update_stamp"] == doc["update_stamp"] and result["needs_rebuild"] == 0
            and result["diagnostics"]["healthy"] and not result["diagnostics"]["truncated"],
            "unhealthy or unrelated initial frame")
    state = (INITIAL, [0, 1], [False, False])
    name, ids = check(frame, False, *state)
    params, result, _ = take("acquire", "document.lease.acquire")
    require(params["document_id"] == result["lease"]["document_id"] == ctx["document_id"], "lease mismatch")
    ctx["lease_id"] = result["lease"]["lease_id"]
    for domain, locks in (([0, 1], [False, False]), ([-.01, 1], [False, False]), ([-.01, 1], [True, False])):
        params, result, reply = take("set_curve", CURVE)
        plan = dict(sketch=name, segment_id=ids, configuration=frame["configuration"], expected_xyz=state[0],
                    expected_range=state[1], expected_locked=state[2], xyz=UPDATED, parameter_range=domain, locked=locks)
        require(params == dict(plan, **ctx), "edit plan or document binding changed")
        validate_operation_request(CURVE, plan, **ctx)
        validate_reply(CURVE, reply, dict(parameters=plan, session_id=session, request_id=reply["request_id"], **ctx))
        previous, frame = frame, result["parametric"]
        state = (UPDATED, domain, locks)
        require(result["document"]["path"] == doc["path"] and check(frame, False, *state) == (name, ids)
                and frame["equations"] == previous["equations"], "curve or equation mismatch")
        if locks[0]:
            compare_geometry(geometry(previous, name), geometry(frame, name))
        ctx["expected_update_stamp"] = frame["update_stamp"]
        last = result["document"]
    params, saved, _ = take("save", "document.save")
    require(params == ctx and saved["document"] == last, "wrong saved document")
    saved_stamp(saved, ctx, path)
    return dict(identity=[name, ids, frame["configuration"]], dual=False, geometry=geometry(frame, name))


def recover(archive, expected_sha, output):
    raw = archive.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected_sha, "writer archive digest mismatch")
    with ZipFile(io.BytesIO(raw)) as z:
        require(z.testzip() is None and len(z.namelist()) == len(set(z.namelist())), "invalid writer archive")
        status, = [key for key in z.namelist() if key.endswith("/status.jsonl")]
        rows = [json.loads(line) for line in z.read(status).splitlines()]
        require(rows[1]["entry"] == "verify_curve_130" and rows[1]["stage"] == "write"
                and "KeyError: 'document_id'" in rows[-1]["error"]
                and 'after["document_id"]' in rows[-1]["error"], "unexpected writer failure")
        receipt = replay(rows)
        digest = hashlib.sha256(z.read(status.rsplit("/", 1)[0] + "/specimen/curve.SLDPRT")).hexdigest()
        require(digest != rows[1]["imports"]["curve.SLDPRT"][2], "unchanged writer input")
    receipt.update(sha256=digest, archive_sha256=expected_sha, writer_passed=False)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(receipt, handle, ensure_ascii=False, allow_nan=False)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("expected_sha")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(recover(args.archive, args.expected_sha, args.output))
