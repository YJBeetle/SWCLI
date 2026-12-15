"""Windows B10 public-surface guard verification; NEVER a native creation pass.

Run only on a separately scheduled isolated Windows host with an existing fixed
B10 fixture opened by a different session. Abort before create on an armed ticket. This script neither starts/attaches CAD nor creates/saves/closes a
model. It obtains a lease, exercises CLI/SDK/MCP and preserves a JSON record.
No workflow is added. Exit 0 = guard verified, NOT full acceptance; exit 3 =
wrong platform/host or native creation requested before calibration.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import uuid

from swcli import boolean_subtract as b10
from swcli.daemon.client import call_daemon
from swcli.mcp import DaemonBridge
from swcli.sdk import Client


def require(value, message):
    if not value:
        raise RuntimeError(message)


def check_refusal(result):
    from swcli.result_schemas import validate_operation_result
    validate_operation_result(b10.CREATE, result)
    require(result["ok"] is False and result["error"]["type"] == "SubtractNativeCalibrationRequired",
            "expected explicit unqualified source rejection")
    require(result["mutation"] == b10.mutation() and not result["cleanup_errors"],
            "rejection did not prove the zero-attempt product boundary")
    require("volume_accounting" not in result and "feature" not in result,
            "refusal published an apparent created feature")


def run(args, record):
    require(sys.platform == "win32", "this live guard script is Windows-only")
    # No remote host, SSH, daemon launch or native dispatch from this script.
    require(args.endpoint.startswith("tcp://127.0.0.1:"), "use an explicit local resident endpoint")
    session = "b10-guard-" + uuid.uuid4().hex
    client = Client(endpoint=args.endpoint, session_id=session)
    health = call_daemon("daemon.health", {}, endpoint=args.endpoint, session_id=session)
    require(health.get("success") is True, "resident host unavailable")
    host = health["result"]["host"]
    require(host.get("owned_by_daemon") is True and host.get("shared_interactive") is False
            and host.get("visible") is False, "isolated hidden daemon-owned host required")
    record["host"] = host
    fixture = Path(args.fixture).resolve(strict=True)
    before_hash = hashlib.sha256(fixture.read_bytes()).hexdigest()
    inspected = client.document.inspect(document_id=args.document_id).require_result()
    before = inspected["document"]
    require(before["active"] is True and before["type"] == 1 and
            Path(before["path"]).resolve(strict=True) == fixture, "registered fixture path/active scope differs")
    stamp = before["update_stamp"]
    lease_reply = call_daemon("document.lease.acquire", {"ttl_seconds": 300}, endpoint=args.endpoint,
                              session_id=session, document_id=args.document_id)
    require(lease_reply.get("success") is True, "exclusive lease unavailable")
    lease = lease_reply["result"]["lease"]["lease_id"]
    record["before"] = dict(document=before, sha256=before_hash)
    context = dict(document_id=args.document_id, expected_update_stamp=stamp, lease_id=lease)
    roles = dict(main_feature_id=args.main_feature_id, tool_feature_id=args.tool_feature_id)
    bridge = DaemonBridge(endpoint=args.endpoint, session_id=session)
    first_error = None
    try:
        for surface in ("cli", "sdk", "mcp"):
            prepared = client.feature.subtract_prepare(**roles, **context).require_result()
            require(prepared["native_write_enabled"] is False, "this script only certifies the closed gate")
            values = dict(roles, ticket_id=prepared["ticket_id"])
            if surface == "sdk":
                reply = client.feature.subtract(**values, **context)
                result = reply.result
            elif surface == "mcp":
                reply = bridge.call("execute", dict(operation=b10.CREATE, parameters=values, **context))
                require(reply.get("success") is False and "result" in reply, "MCP transport/protocol failure")
                result = reply["result"]
            else:
                command = [sys.executable, "-B", "-m", "swcli", "--endpoint", args.endpoint, "--session", session,
                    "feature", "subtract", "--document", args.document_id, "--if-update-stamp", str(stamp),
                    "--lease", lease, "--main-feature-id", args.main_feature_id,
                    "--tool-feature-id", args.tool_feature_id, "--ticket-id", values["ticket_id"], "--json"]
                process = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=90)
                record.setdefault("cli", {}).update(returncode=process.returncode, stderr=process.stderr)
                require(process.returncode == 1, "CLI must report an expected action refusal")
                result = json.loads(process.stdout)
                # CLI appends request_id outside the operation result schema.
                result.pop("request_id", None)
            check_refusal(result)
            after = client.document.inspect(document_id=args.document_id).require_result()["document"]
            require(all(after[k] == before[k] for k in ("document_id", "path", "update_stamp", "modified", "active"))
                    and hashlib.sha256(fixture.read_bytes()).hexdigest() == before_hash,
                    "closed-gate test changed document state or saved bytes")
            record.setdefault("surfaces", {})[surface] = dict(prepared=prepared, refused=result, after=after)
    except Exception as error:
        first_error = error
        record["error"] = dict(type=type(error).__name__, message=str(error))
    finally:
        try:
            reply = call_daemon("document.lease.release", {}, lease_id=lease, endpoint=args.endpoint, session_id=session)
            require(reply.get("success") is True, "lease release failed")
        except Exception as error:
            record["cleanup_errors"].append(dict(type=type(error).__name__, message=str(error)))
    if first_error is not None:
        raise first_error
    require(not record["cleanup_errors"], "lease cleanup failed")
    record["guard_verified"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--document-id", required=True)
    parser.add_argument("--main-feature-id", required=True)
    parser.add_argument("--tool-feature-id", required=True)
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    record = dict(scope=b10.SCOPE, native_creation_verified=False, full_acceptance_eligible=False,
                  guard_verified=False, cleanup_errors=[], cad_started=False,
                  note="Requires independent native trace review; no save/reopen or geometry acceptance claimed")
    # Reserve first, never overwrite earlier evidence.
    with args.output.open("x", encoding="utf-8") as output:
        code = 0
        try:
            run(args, record)
        except Exception as error:
            record.setdefault("error", dict(type=type(error).__name__, message=str(error)))
            code = 3 if sys.platform != "win32" else 1
        json.dump(record, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
