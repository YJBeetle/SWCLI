"""Offline negative control for S14 with no CAD instance.

Exit 2 confirms that a missing host is blocked. The former live refusal
mode is retired because a matching worker can now write a swept cut.
"""
from __future__ import annotations

import argparse
import json
import math
from copy import deepcopy
from pathlib import Path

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
    raise SystemExit(main())
