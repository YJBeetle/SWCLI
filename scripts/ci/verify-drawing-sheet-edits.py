"""E22 Windows public refusal/no-op smoke; does not start/stop CAD or enable edits.

Run only in a coordinator-owned isolated daemon with an already-open clean drawing.
Exit 0 means the refusal smoke passed, NEVER rename/reorder native acceptance.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import sys


def arguments(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--endpoint", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--document", required=True)
    p.add_argument("--stamp", type=int, required=True)
    p.add_argument("--lease", required=True)
    p.add_argument("--drawing", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, required=True, help="new directory; existing outputs are never overwritten")
    p.add_argument("--coordinator-owned-daemon", action="store_true", required=True,
                   help="operator confirms exclusive coordinator-owned daemon; not permission to write")
    return p.parse_args(argv)


def run(args, report):
    from swcli import drawing_sheet_edits as edit
    from swcli.mcp import DaemonBridge
    from swcli.sdk import Client

    path = args.drawing.resolve(strict=True)
    before_hash = sha256(path.read_bytes()).hexdigest()
    report["before_sha256"] = before_hash
    context = dict(document_id=args.document, expected_update_stamp=args.stamp)
    client = Client(endpoint=args.endpoint, session_id=args.session)
    bridge = DaemonBridge(endpoint=args.endpoint, session_id=args.session)
    records = report["records"]

    def invoke(frontend, op, parameters):
        ctx = dict(context, **({"lease_id": args.lease} if op in edit.WRITES else {}))
        if frontend == "sdk":
            method = getattr(client.drawing.sheet, op.rsplit(".", 1)[1].replace("-", "_"))
            response = dict(method(**parameters, **ctx).raw)
        elif frontend == "mcp":
            response = bridge.call("execute", dict(operation=op, parameters=parameters, **ctx))
        else:
            command = [sys.executable, "-I", "-X", "utf8", "-m", "swcli", "--endpoint", args.endpoint,
                       "--session", args.session, "drawing", "sheet", op.rsplit(".", 1)[1],
                       "--document", args.document, "--if-update-stamp", str(args.stamp), "--json"]
            if op in edit.WRITES:
                command += ["--lease", args.lease, "--expected-sheets", json.dumps(parameters["expected_sheets"], ensure_ascii=True),
                            "--if-current-sheet-id", str(parameters["expected_current_sheet_id"])]
                if op == edit.RENAME:
                    command += ["--sheet-id", str(parameters["sheet_id"]), "--expected-name", parameters["expected_name"],
                                "--new-name", parameters["new_name"]]
                else:
                    command += ["--order", *map(str, parameters["order"])]
            completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=90)
            records.append(dict(frontend=frontend, operation=op, returncode=completed.returncode,
                                stdout=completed.stdout, stderr=completed.stderr))
            # Never retry on malformed output or switch to another transport.
            result = json.loads(completed.stdout)
            if completed.returncode != (0 if result.get("ok") else 1):
                raise RuntimeError("unexpected CLI exit code")
            return result
        records.append(dict(frontend=frontend, operation=op, response=response))
        if "result" not in response:
            raise RuntimeError("missing public result; retain records and stop")
        return response["result"]

    def observe(frontend):
        result = invoke(frontend, edit.INSPECT, {})
        if not result["ok"] or result["read_only"] or Path(result["document"]["path"]).resolve() != path:
            raise RuntimeError("expected the explicitly selected clean writable drawing")
        return result

    initial = observe("sdk")
    rows = initial["sheets"]
    if len(rows) < 2:
        raise RuntimeError("refusal smoke needs at least two sheet objects")
    current = initial["current_sheet_id"]
    target = next(s for s in rows if s["id"] != current)
    names = {edit.name_key(row["name"]) for row in rows}
    new_name = "E22-Refusal-Only"
    if edit.name_key(new_name) in names:
        raise RuntimeError("reserved refusal-test name already exists")
    base = dict(expected_sheets=rows, expected_current_sheet_id=current)
    rename = dict(base, sheet_id=target["id"], expected_name=target["name"], new_name=new_name)
    order = [s["id"] for s in rows]
    for frontend in ("cli", "sdk", "mcp"):
        for op, parameters, expected_error in (
                (edit.RENAME, rename, "DrawingSheetNativeUnverified"),
                (edit.REORDER, dict(base, order=order[::-1]), "DrawingSheetNativeUnverified"),
                (edit.RENAME, dict(rename, expected_current_sheet_id=target["id"]), "ValueError"),
                (edit.REORDER, dict(base, expected_sheets=rows[::-1], order=order), "ValueError"),
                (edit.RENAME, dict(rename, new_name=target["name"]), None),
                (edit.REORDER, dict(base, order=order), None)):
            result = invoke(frontend, op, parameters)
            if result.get("mutation") != dict(attempted=False, may_have_changed=False):
                raise RuntimeError("unexpected or missing mutation boundary; do not retry")
            if expected_error is None:
                if not result["ok"] or result["changed"] or result["persistence_verified"]:
                    raise RuntimeError("no-op did not preserve the candidate boundary")
            elif result["ok"] or result["error"]["type"] != expected_error:
                raise RuntimeError("unverified or stale native edit was not explicitly blocked")
            after = observe(frontend)
            if any(after[k] != initial[k] for k in ("sheets", "current_sheet_id", "update_stamp", "document")):
                raise RuntimeError("state changed during refusal/no-op")
            if sha256(path.read_bytes()).hexdigest() != before_hash:
                raise RuntimeError("drawing bytes changed during refusal/no-op")
    report.update(after_sha256=sha256(path.read_bytes()).hexdigest(), refusal_smoke_pass=True)


def main(argv=None):
    args = arguments(argv)
    if sys.platform != "win32":
        raise SystemExit("Windows only; this script never starts CAD or substitutes a synthetic backend")
    args.output_dir.mkdir(parents=False, exist_ok=False)
    report = dict(schema="e22-public-refusal-smoke/1", refusal_smoke_pass=False,
                  native_edit_acceptance=False, persistence_verified=False,
                  requires_native_trace_review=True, process_exit_supervision="coordinator-owned",
                  platform=platform.platform(), python=sys.version, records=[])
    code = 1
    try:
        run(args, report)
        code = 0
    except Exception as exc:
        report["first_error"] = dict(type=type(exc).__name__, message=str(exc))
    finally:
        # No save, rollback, activation, document close, daemon stop or process kill.
        (args.output_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
