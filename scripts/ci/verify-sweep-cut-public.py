"""S14 Windows public refusal check; never launches/attaches/exits CAD itself.

Default mode reports the local closed native gate, exit 2 (BLOCKED), without any
network or COM. The explicit public-refusal mode uses an already supervised
Windows daemon and an operator-prepared isolated document, one surface per run.
It is NOT a native success/save/reopen verifier and never outputs native PASS.
"""
from __future__ import annotations

import argparse
import json
import math
from copy import deepcopy
from pathlib import Path
import subprocess
import sys

from swcli import sweep_cut
from swcli.hosts.windows_sweep_cuts import require_native_contract
from swcli.result_schemas import validate_operation_result


def local_gate():
    try:
        require_native_contract(None)
    except sweep_cut.SweepCutRejected as exc:
        return dict(status="BLOCKED", native_acceptance_established=False, code=exc.code, reason=str(exc))
    raise RuntimeError("native gate changed; revise this refusal-only verifier before dispatch")


def check_refusal(response):
    if (response.get("success") is not False or not isinstance(response.get("result"), dict)
            or response.get("replayed", False) is not False):
        raise RuntimeError("transport/dispatch error is not the native-contract refusal")
    if (not isinstance(response.get("request_id"), str) or not response["request_id"].strip()
            or not isinstance(response.get("error"), dict)
            or response["error"].get("code") != "SweepCutNativeContractUnverified"):
        raise RuntimeError("missing request ID or inconsistent refusal code")
    result = response["result"]
    validate_operation_result(sweep_cut.OPERATION, result)
    if (result["ok"] is not False or result["error"]["type"] != "SweepCutNativeContractUnverified" or
            any(result["mutation"].values()) or result["cleanup_errors"]):
        raise RuntimeError("expected exact closed-gate refusal without mutation or cleanup")
    return result


def same_snapshot(before, after):
    """Only tolerate near-zero XY noise in a single solid's duplicated centroid."""
    if before == after:
        return True
    left, right = deepcopy(before), deepcopy(after)
    limit = 64 * math.ulp(40.0)  # mm, width of the bounded stock
    for snapshot in (left, right):
        measure = snapshot["measurement"]
        metrics, bodies = measure["metrics"], measure["bodies"]
        if metrics["solid_body_count"] != 1 or len(bodies) != 1:
            return False
        if metrics["centroid_mm"] != bodies[0]["centroid_mm"]:
            return False
    for axis in ("x", "y"):
        values = [snap["measurement"]["metrics"]["centroid_mm"][axis] for snap in (left, right)]
        if (all(type(x) is float and math.isfinite(x) and abs(x) <= limit for x in values)
                and abs(values[0] - values[1]) <= limit):
            for snap in (left, right):
                data = snap["measurement"]
                for owner in (data["metrics"], data["bodies"][0]):
                    owner["centroid_mm"][axis] = 0.0
    return left == right


def public_refusal(args, record):
    if sys.platform != "win32":
        raise RuntimeError("public-refusal requires scheduled native Windows; no remote host fallback")
    local_gate()  # Fail closed if this script no longer matches the product boundary.
    if not all((args.endpoint, args.session, args.document, args.profile, args.path, args.lease)) or args.stamp is None:
        raise ValueError("endpoint, session, document, profile, path, lease and stamp are all required")
    from swcli.sdk import Client
    from swcli.operation_schemas import validate_operation_request
    context = dict(document_id=args.document, expected_update_stamp=args.stamp, lease_id=args.lease)
    parameters = dict(sketch_id=args.profile, path_sketch_id=args.path)
    validate_operation_request(sweep_cut.OPERATION, parameters, **context)
    client = Client(endpoint=args.endpoint, session_id=args.session, timeout_seconds=45)
    capabilities = client.daemon.capabilities(operation=sweep_cut.OPERATION).result
    schema = capabilities["operation_schemas"][sweep_cut.OPERATION]
    if schema.get("description") != sweep_cut.DESCRIPTION:
        raise RuntimeError("running daemon does not advertise this exact gated candidate contract")

    def snapshot():
        inspection = client.document.inspect(document_id=args.document, detail="structure", max_features=500).result
        measurement = client.document.measure(document_id=args.document, expected_update_stamp=args.stamp).result
        if not inspection.get("ok") or not measurement.get("ok"):
            raise RuntimeError("document observation unavailable")
        return dict(inspection=inspection, measurement=measurement)

    record.update(surface=args.surface, operation=sweep_cut.OPERATION, before=snapshot())
    if record["before"]["inspection"]["document"]["update_stamp"] != args.stamp:
        raise RuntimeError("provided stamp is stale; refused before public write")
    if args.surface == "CLI":
        command = [sys.executable, "-B", "-m", "swcli", "--endpoint", args.endpoint, "--session", args.session,
                   "feature", "sweep-cut", args.profile, args.path, "--document", args.document,
                   "--if-update-stamp", str(args.stamp), "--lease", args.lease, "--json"]
        run = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
        record["cli_exit_code"] = run.returncode
        record["cli_stderr"] = run.stderr
        payload = json.loads(run.stdout)
        record["cli_result"] = payload  # Typed CLI prints result, not the transport envelope.
        if run.returncode != 1:
            raise RuntimeError("closed-gate CLI must return exit code 1")
        result = dict(payload)
        rid = result.pop("request_id", None)
        if not isinstance(rid, str) or not rid.strip():
            raise RuntimeError("CLI refusal lacks a request ID")
        response = dict(success=False, request_id=rid, result=result, error=dict(code=result["error"]["type"]))
    elif args.surface == "SDK":
        response = client.feature.sweep_cut(**parameters, **context).raw
    else:
        from swcli.mcp import DaemonBridge
        response = DaemonBridge(endpoint=args.endpoint, session_id=args.session, timeout_seconds=45).call(
            "execute", dict(operation=sweep_cut.OPERATION, parameters=parameters, **context))
    record["response"] = response
    check_refusal(response)
    record["after"] = snapshot()
    if not same_snapshot(record["before"], record["after"]):
        raise RuntimeError("document/structure/measurements changed around closed-gate request")
    record.update(status="REFUSAL_CHECK_PASSED", native_acceptance_established=False,
                  limitation="No created SweepCut, saved-part/new-process proof, native trace or lifecycle claim")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("contract", "public-refusal"), default="contract")
    parser.add_argument("--surface", choices=("CLI", "SDK", "MCP"), default="CLI")
    for name in ("endpoint", "session", "document", "profile", "path", "lease"):
        parser.add_argument("--" + name)
    parser.add_argument("--stamp", type=int)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output is not None and args.output.exists():
        parser.error("refusing to overwrite evidence output")
    record = dict(native_acceptance_established=False, cleanup_errors=[], mode=args.mode)
    code = 2
    try:
        if args.mode == "contract":
            record.update(local_gate())
        else:
            raise RuntimeError("refusal-only dispatch retired because this operation can now write")
    except Exception as exc:
        record.update(status="FAIL", first_error=dict(type=type(exc).__name__, message=str(exc)))
        code = 1
    text = json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.output is not None:
        # Exclusive creation preserves prior evidence, including a failed run.
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
    print(text, end="")
    return code


if __name__ == "__main__":
    sys.exit(main())
