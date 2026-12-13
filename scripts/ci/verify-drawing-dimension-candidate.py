"""Installed Windows D9 context/refusal trial. Does not start/stop/attach CAD.

Requires an already-owned hidden daemon and prepared native documents/edge ID.
Exit 0 proves candidate guard consistency only. Native association stays blocked.
"""
import argparse
from hashlib import sha256
from importlib import metadata
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import uuid


def strict_json(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON field: " + key)
            result[key] = value
        return result
    def invalid(value):
        raise ValueError("nonfinite JSON number: " + value)
    return json.loads(text, object_pairs_hook=pairs, parse_constant=invalid)


def load_request(path):
    from swcli import drawing_dimension as d9
    from swcli.operation_schemas import validate_operation_request
    with Path(path).open("rb") as stream:
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ValueError("D9 request exceeds 16 KiB")
    request = strict_json(raw.decode("utf-8"))
    keys = {"session_id", "document_id", "expected_update_stamp", "lease_id", "parameters"}
    if not isinstance(request, dict) or set(request) != keys:
        raise ValueError("D9 request must contain only explicit session/context/parameters")
    if type(request["session_id"]) is not str or not request["session_id"].strip() or "\0" in request["session_id"]:
        raise ValueError("explicit session required")
    context = {key: request[key] for key in ("document_id", "expected_update_stamp", "lease_id")}
    for operation in d9.OPERATIONS:
        validate_operation_request(operation, request["parameters"], **context)
    return request


def cli_arguments(request, operation, endpoint, request_id):
    args = [sys.executable, "-IB", "-X", "utf8", "-m", "swcli", "--endpoint", endpoint, "--session", request["session_id"],
            "--request-id", request_id, "drawing", "dimension", operation.rsplit(".", 1)[1],
            request["parameters"]["source_document_id"], "--document", request["document_id"],
            "--if-update-stamp", str(request["expected_update_stamp"]), "--lease", request["lease_id"], "--json"]
    for key, value in request["parameters"].items():
        if key != "source_document_id":
            args.extend(["--" + key.replace("_", "-"), str(value)])
    return args


def verify_result(operation, result, request):
    from swcli import drawing_dimension as d9
    from swcli.result_schemas import validate_operation_result
    validate_operation_result(operation, result)
    if operation == d9.CREATE:
        if result["ok"] or result["error"]["type"] != d9.GATE_ERROR:
            raise ValueError("uncalibrated creation was not refused")
    else:
        if not result["ok"]:
            raise ValueError("native preflight failed: " + str(result["error"]))
        obs = result["observation"]
        p = request["parameters"]
        if (result["session_id"] != request["session_id"]
                or result["document"]["document_id"] != request["document_id"]
                or obs["update_stamp"] != request["expected_update_stamp"]
                or any(obs[key] != p[key] for key in ("source_document_id", "source_update_stamp", "entity_id", "configuration", "sheet", "view"))
                or obs["insertion_point_sheet_m"] != [p["x_mm"]/1000, p["y_mm"]/1000, 0.]):
            raise ValueError("unbound native preflight receipt")


def run(request, endpoint, output, report):
    from swcli import drawing_dimension as d9
    from swcli.mcp import DaemonBridge
    from swcli.sdk import Client

    context = {key: request[key] for key in ("document_id", "expected_update_stamp", "lease_id")}
    client = Client(endpoint=endpoint, session_id=request["session_id"])
    bridge = DaemonBridge(endpoint=endpoint, session_id=request["session_id"])
    baseline = None
    for route in ("cli", "sdk", "mcp-bridge"):
        # Observe before and after refusal using the same fresh explicit context.
        for phase, operation in (("before", d9.PREFLIGHT), ("create", d9.CREATE), ("after", d9.PREFLIGHT)):
            request_id = "d9-" + str(uuid.uuid4())
            prefix = route + "-" + phase
            if route == "cli":
                try:
                    process = subprocess.run(cli_arguments(request, operation, endpoint, request_id),
                        capture_output=True, timeout=120)
                except subprocess.TimeoutExpired as exc:
                    (output / (prefix + ".stdout.txt")).write_bytes(exc.stdout or b"")
                    (output / (prefix + ".stderr.txt")).write_bytes(exc.stderr or b"")
                    report["outcome_unknown"] = True
                    report["cli_exit_codes"][phase] = None
                    raise  # Preserve partial bytes; do not retry or proceed to another route.
                (output / (prefix + ".stdout.txt")).write_bytes(process.stdout)
                (output / (prefix + ".stderr.txt")).write_bytes(process.stderr)
                report["cli_exit_codes"][phase] = process.returncode
                if process.returncode != (1 if operation == d9.CREATE else 0):
                    raise ValueError("unexpected CLI exit code")
                raw = strict_json(process.stdout.decode("utf-8"))
                if raw.get("request_id") != request_id or raw.get("replayed"):
                    raise ValueError("missing request binding or replayed CLI response")
                result = {key:value for key,value in raw.items() if key != "request_id"}
            else:
                envelope = dict(request, operation=operation, request_id=request_id)
                if route == "sdk":
                    raw = dict(getattr(client.drawing.dimension, operation.rsplit(".",1)[1])(
                        **request["parameters"], **context, request_id=request_id).raw)
                else:
                    raw = bridge.call("execute", envelope)
                (output / (prefix + ".json")).write_text(json.dumps(raw, ensure_ascii=False, indent=2, allow_nan=False)+"\n",encoding="utf-8")
                d9.validate_reply(operation, raw, envelope)
                if raw.get("replayed") or "result" not in raw:
                    raise ValueError("replayed or missing worker receipt")
                result = raw["result"]
            verify_result(operation, result, request)
            if operation == d9.PREFLIGHT:
                if baseline is None:
                    baseline = result["observation"]
                elif baseline != result["observation"]:
                    raise ValueError("native context/file identity changed across public routes")
            report["completed"].append(prefix)
    report["status"] = "candidate-guards-pass/native-association-blocked"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="new evidence directory; parent must exist")
    parser.add_argument("--endpoint", required=True, help="already-running owned hidden daemon; never auto-started")
    parser.add_argument("--product-sha", required=True, help="declared candidate SHA; installation must be independently verified")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        parser.error("Windows-only installed trial; no CAD was started")
    if re.fullmatch(r"[0-9a-f]{40}",args.product_sha) is None:
        parser.error("full product SHA required")
    args.output.mkdir(exist_ok=False)
    report = dict(status="blocked", product_sha_declared=args.product_sha, installation_sha_verified=False,
                  native_verified=False, full_acceptance_eligible=False, completed=[], cli_exit_codes={},
                  os=platform.platform(), python=sys.version, python_architecture=platform.machine(),
                  cad_exit_code=None, cad_forced_exit=None, lifecycle_owner="external-coordinator")
    try:
        import swcli
        report["package_version"] = metadata.version("swcli")
        root = Path(swcli.__file__).parent
        files = ("drawing_dimension.py", "hosts/windows_drawing_dimension.py", "daemon/drawing_dimension_operations.py")
        report["installed_module_sha256"] = {name:sha256((root/name).read_bytes()).hexdigest() for name in files}
        request = load_request(args.request)
        report["request_sha256"] = sha256(args.request.read_bytes()).hexdigest()
        run(request,args.endpoint,args.output,report)
        code = 0
    except Exception as exc:
        report["first_error"] = dict(type=type(exc).__name__,message=str(exc))
        code = 1
    (args.output / "report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
