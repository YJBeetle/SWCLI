"""Hosted Windows x64. Run once with the installed wheel and a fresh RUNNER_TEMP child."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support import batch_model_references, unit_owned_native as owned
from gate_support.assembly_target_public_evidence import WireProxy
from gate_support.assembly_target_public_plan import digest, durable, require
from gate_support.step_periodic_launch import worker_python

NAME = "SWCLI_CLI_Batch"
PLAN = [
    {"operation": "document.property-add", "parameters": {"name": NAME, "value": "persisted"}},
    {"operation": "document.save"},
    {"operation": "document.property-set",
     "parameters": {"name": NAME, "value": "refused", "expected_value": "wrong"}},
    {"operation": "document.property-set", "parameters": {"name": NAME, "value": "must not run"}},
]


def verify_batch(reply, requests, responses, context, initial_stamp):
    items = reply["receipts"]
    require(reply["ok"] is False and reply["error"]["step"] == 3 and
            [i["status"] for i in items] == ["succeeded", "succeeded", "failed", "not_executed"],
            "expected the first refusal at step 3")
    ids = [i["request_id"] for i in items]
    require(len(set(ids)) == 4 and [r["request_id"] for r in requests] == ids[:3]
            and len(responses) == 3 and "response" not in items[-1]
            and [i["operation"] for i in items] == [step["operation"] for step in PLAN],
            "batch request order, count or skipped step differs")
    stamp = initial_stamp
    for index, (request, response) in enumerate(zip(requests, responses)):
        step = PLAN[index]
        require(request["operation"] == step["operation"] and request["parameters"] == step.get("parameters", {})
                and all(request[k] == v for k, v in context.items())
                and type(stamp) is int and request["expected_update_stamp"] == stamp
                and items[index]["response"] == response and response["request_id"] == ids[index]
                and response["success"] is (index < 2) and not response.get("replayed"),
                "wire request or response differs at step " + str(index + 1))
        result = response["result"]
        require(result["document"]["document_id"] == context["document_id"]
                and result["ok"] is (index < 2), "unexpected document or result")
        stamp = result["document"]["update_stamp"]
    added, saved, refused = [r["result"] for r in responses]
    require(added["changed"] is True and added["property"]["raw_value"] == "persisted"
            and saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
            and saved["document_after"]["modified"] is False, "property add or save failed")
    require(refused["mutation"] == {"attempted": False, "may_have_changed": False}
            and refused["before"]["raw_value"] == "persisted"
            and "no longer matches the expected value" in responses[2]["error"]["message"],
            "third step did not refuse the stale property value before writing")


COPY = NAME + "_Copy"
REFERENCE_PLAN = [
    PLAN[0],
    {"operation": "document.property-add", "parameters": {
        "name": COPY, "value": {"$ref": {"step": 1, "field": "property.evaluated_value"}}}},
    PLAN[1],
]
REFERENCE_WIRE = [
    PLAN[0],
    {"operation": "document.property-add", "parameters": {"name": COPY, "value": "persisted"}},
    PLAN[1],
]


def verify_references(reply, requests, responses, context, initial_stamp):
    items = reply["receipts"]
    require(reply["ok"] is True and len(items) == len(requests) == len(responses) == 3
            and len({r["request_id"] for r in requests}) == 3, "reference batch incomplete")
    stamp = initial_stamp
    for index, (step, item, request, response) in enumerate(zip(REFERENCE_WIRE, items, requests, responses)):
        result = response["result"]
        doc = result["document"]
        require(item["status"] == "succeeded" and item["response"] == response
                and response["request_id"] == item["request_id"] == request["request_id"]
                and item["operation"] == request["operation"] == result["action"] == step["operation"]
                and request["parameters"] == step.get("parameters", {})
                and all(request[k] == v for k, v in context.items())
                and type(stamp) is int and type(request["expected_update_stamp"]) is int
                and request["expected_update_stamp"] == stamp and doc["document_id"] == context["document_id"]
                and response["success"] is True and not response.get("replayed") and result["ok"] is True,
                "reference batch wire mismatch at step " + str(index + 1))
        stamp = doc["update_stamp"]
        if index < 2:
            prop = result["property"]
            require(result["session_id"] == context["session_id"] and result["changed"] is True
                    and result["scope"] == "document" and result["before"] is None
                    and result["name"] == prop["name"] == step["parameters"]["name"]
                    and prop["type"] == "text" and prop["type_code"] == 30 and prop["linked"] is False
                    and prop["was_resolved"] is True and prop["resolution"] == "resolved"
                    and prop["raw_value"] == prop["evaluated_value"] == "persisted",
                    "source or copied property differs")
        else:
            # The native post-save snapshot may lack the daemon catalog ID.
            after = result["document_after"]
            require(result["api_saved"] is True and result["save_errors"] == result["save_warnings"] == 0
                    and after.get("document_id", doc["document_id"]) == context["document_id"]
                    and doc["path"] and doc["title"] and doc["type"] == 1
                    and all(after[key] == doc[key] for key in ("path", "title", "type"))
                    and after["modified"] is False, "reference batch save failed")


def drive_references(root, endpoint, session, cli):
    return drive(root, endpoint, session, cli, references=True)


def drive_model_references(root, endpoint, session, cli):
    return drive(root, endpoint, session, cli, model=True)


def drive_feature_references(root, endpoint, session, cli):
    return drive(root, endpoint, session, cli, model=True, inspect_feature=True)


def drive_polygon_references(root, endpoint, session, cli):
    return drive(root, endpoint, session, cli, model=True, polygon=True)


def drive(root, endpoint, session, cli, *, references=False, model=False, inspect_feature=False,
          polygon=False, profile_gate=None):
    if model:
        batch_model_references._plan(inspect_feature, polygon, profile_gate)
    part = root / "batch.SLDPRT"
    require(cli("initial", "document", "list")["count"] == 0, "initial catalog not empty")
    created = cli("create", "document", "create", "--type", "part")["document"]
    require(created["type"] == 1 and not created["path"], "expected a new part")
    doc = created["document_id"]
    target = ["--document", doc]
    cli("fixture", "document", "save-as", str(part), *target)
    observed = cli("inspect", "document", "inspect", *target)["document"]
    require(observed["document_id"] == doc and os.path.samefile(part, observed["path"])
            and observed["modified"] is False, "unexpected saved fixture")
    stamp = observed["update_stamp"]
    lease = cli("lease", "document", "lease", "acquire", *target, "--ttl-seconds", "600")["lease"]
    require(lease["document_id"] == doc and lease["session_id"] == session, "lease holder differs")
    token = lease["lease_id"]
    context = dict(document_id=doc, lease_id=token, session_id=session)
    if model:
        return batch_model_references.drive(root, endpoint, cli, part, context, stamp,
                                            inspect_feature=inspect_feature, polygon=polygon,
                                            profile_gate=profile_gate)
    wire_plan = REFERENCE_WIRE if references else PLAN
    durable(root / "plan.json", REFERENCE_PLAN if references else PLAN)
    requests = []

    def authorize(request):
        index = len(requests)
        require(index < 3 and request["operation"] == wire_plan[index]["operation"]
                and request["parameters"] == wire_plan[index].get("parameters", {})
                and all(request[k] == v for k, v in context.items()), "unplanned batch request")
        requests.append(request)

    proxy = WireProxy(endpoint, root / "wire", authorize=authorize)
    proxy.start()
    try:
        reply = cli("batch", "batch", str(root / "plan.json"), *target, "--lease", token,
                    "--if-update-stamp", str(stamp), address=proxy.endpoint, expected=0 if references else 1)
    finally:
        proxy.close()
        durable(root / "wire.json", dict(records=proxy.records, errors=proxy.errors))
    require(not proxy.errors and len(proxy.records) == 3, "unexpected batch traffic")
    responses = [json.loads((proxy.directory / r["request_id"] / "response.bin").read_bytes())
                 for r in requests]
    verifier = verify_references if references else verify_batch
    verifier(reply, requests, responses, context, stamp)
    if references:
        require(os.path.samefile(part, responses[-1]["result"]["document_after"]["path"]),
                "save returned a different part")
    require(cli("close", "document", "close", *target, "--lease", token)["closed"], "close failed")
    require(cli("closed", "document", "list")["count"] == 0, "fixture still open")
    saved_hash = digest(part)
    reopened = cli("reopen", "document", "open", str(part), "--read-only", "--mode", "resolved")
    mode, fresh = reopened["open_mode"], reopened["document"]
    require(mode["actual_read_only"] is True and mode["actual"] == "resolved" and
            mode["matches_request"] is True and mode["view_only"] is False and reopened["api_errors"] == 0
            and fresh["modified"] is False and fresh["document_id"] != doc and os.path.samefile(part, fresh["path"]),
            "independent read-only reopen differs")
    props = cli("properties", "document", "properties", "--document", fresh["document_id"], "--name", NAME)
    require(len(props["properties"]) == 1 and props["properties"][0]["name"] == NAME
            and props["properties"][0]["raw_value"] == "persisted", "saved property differs")
    if references:
        copied = cli("copied", "document", "properties", "--document", fresh["document_id"], "--name", COPY)
        require(len(copied["properties"]) == 1 and copied["properties"][0]["name"] == COPY
                and copied["properties"][0]["raw_value"] == "persisted", "saved copy differs")
    require(cli("finish", "document", "close", "--document", fresh["document_id"])["closed"], "reader not closed")
    require(cli("final", "document", "list")["count"] == 0 and digest(part) == saved_hash,
            "reader changed part or left documents open")
    if references:
        return dict(part_sha256=saved_hash, sent=[r["request_id"] for r in requests],
                    persisted=True, copied=True)
    return dict(part_sha256=saved_hash, sent=[r["request_id"] for r in requests],
                skipped=reply["receipts"][-1]["request_id"], persisted=True)


def native_x64(handle):
    import ctypes
    from ctypes import wintypes

    query = ctypes.WinDLL("kernel32", use_last_error=True).IsWow64Process2
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.WORD)]
    query.restype = wintypes.BOOL
    process, native = wintypes.WORD(), wintypes.WORD()
    if not query(int(handle), ctypes.byref(process), ctypes.byref(native)):
        raise ctypes.WinError(ctypes.get_last_error())
    require((process.value, native.value) == (0, 0x8664), "native AMD64 required")
    return dict(process_machine=process.value, native_machine=native.value)


def run_host(root, scenario, prefix, *, cleanup_batch=False, hosted_length_head=None):
    import win32api
    import win32event
    import win32process
    import swcli
    from swcli.host_processes import solidworks_process_ids

    root = root.resolve()
    require(root.parent == Path(os.environ["RUNNER_TEMP"]).resolve() and sys.flags.isolated,
            "use python -I and a new directory directly under RUNNER_TEMP")
    root.mkdir()
    session = prefix + "-" + uuid.uuid4().hex
    report = dict(session=session, version=swcli.__version__, installed=swcli.__file__,
                  cli_sha256=digest(Path(swcli.__file__).with_name("cli.py")), cleanup_errors=[],
                  forced_cad=False, forced_daemon=False, success=False)
    executable, env = worker_python()
    env = {k: v for k, v in env.items() if not k.upper().startswith("SWCLI_")}
    base = [executable, "-I", "-u", "-m", "swcli"]
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        endpoint = reservation.getsockname()
    address = "%s:%d" % endpoint
    daemon = handle = None
    ready = False

    def cli(label, *argv, address=address, expected=0):
        require(daemon.poll() is None and not owned.exited(handle), "owned host no longer running")
        cmd = [*base, "--endpoint", address, "--session", session, "--request-timeout", "120", *argv, "--json"]
        durable(root / (label + ".intent.json"), cmd)
        path = root / (label + ".json")
        with path.open("xb") as out, (root / (label + ".stderr")).open("xb") as err:
            batch_timeout = 530 if scenario is drive_feature_references else 410
            code = subprocess.run(cmd, env=env, stdout=out, stderr=err,
                                  timeout=batch_timeout if label == "batch" else 140).returncode
        durable(root / (label + ".exit.json"), code)
        value = json.loads(path.read_bytes())
        require((code == expected or (expected is None and code == 1))
                and value.get("ok", value.get("success")) is (code == 0),
                f"{label} exit {code}: {value.get('error')}")
        return value

    try:
        report["python_machine"] = native_x64(win32api.GetCurrentProcess())
        require(solidworks_process_ids() == [], "CAD already running")
        require(Path(owned.EXPECTED_CI_IMAGE).is_file(), "missing hosted CAD executable")
        daemon_base = base
        if hosted_length_head is not None:
            # Only the disposable length gate wraps the worker's STA context.
            entry = Path(__file__).with_name("verify-public-line-length.py")
            daemon_base = [executable, "-I", "-B", "-u", str(entry),
                           "--prompt-daemon", hosted_length_head, str(root)]
            env = dict(env, SWCLI_NATIVE_PROFILE=os.environ["SWCLI_NATIVE_PROFILE"])
        cmd = [*daemon_base, "daemon", "serve", "--host", endpoint[0], "--port", str(endpoint[1]), "--tray", "off"]
        durable(root / "daemon.intent.json", cmd)
        path = root / "daemon.stdout"
        with path.open("xb") as out, (root / "daemon.stderr").open("xb") as err:
            launched = time.time()
            daemon = subprocess.Popen(cmd, env={**env, "SWCLI_TRACE_NATIVE_CALLS": "1"}, stdout=out, stderr=err)
        report.update(daemon_pid=daemon.pid, endpoint=address)
        deadline = time.monotonic() + 165
        while not ready:
            require(daemon.poll() is None and time.monotonic() < deadline, "owned startup failed or timed out")
            for line in path.read_bytes().split(b"\n")[:-1]:
                event = json.loads(line)
                host = event.get("host", {})
                if event.get("phase") == "host-acquired" and handle is None:
                    require(host["owned_by_daemon"] is True, "refusing shared CAD")
                    handle, identity = owned.capture(host["process_id"], launched,
                        observe=lambda data: durable(root / "cad-os-identity.json", data))
                    report["cad_identity"] = identity
                    report["cad_machine"] = native_x64(handle)
                if event.get("action") == "daemon.serve":
                    require(handle is not None and event["ok"] and event["endpoint"] == address
                            and host["owned_by_daemon"] is True and host["visible"] is False
                            and host["shared_interactive"] is False and host["platform"] == "windows"
                            and host["revision"] == "33.5.0" and host["process_id"] == identity["pid"]
                            and solidworks_process_ids() == [identity["pid"]], "owned hidden host differs")
                    ready = True
            time.sleep(.1)
        health = cli("health", "daemon", "status")["result"]
        require(health["host"] == host and health["host_connected"] is True, "live daemon host differs")
        durable(root / "admitted.json", report)
        report["business"] = scenario(root, endpoint, session, cli)
    except Exception as exc:
        report["first_error"] = f"{type(exc).__name__}: {exc}"
    finally:
        errors = report["cleanup_errors"]
        if ready:
            # On a failed verification discard only our own known document.
            if "first_error" in report and (cleanup_batch or scenario in (
                    drive, drive_references, drive_model_references, drive_feature_references, drive_polygon_references)):
                try:
                    for opened, closed in (("create", "close"), ("reopen", "finish")):
                        receipt = root / (opened + ".json")
                        if receipt.exists() and not (root / (closed + ".intent.json")).exists():
                            doc = json.loads(receipt.read_bytes())["document"]["document_id"]
                            args = ["document", "close", "--document", doc, "--discard"]
                            if opened == "create" and (root / "lease.json").exists():
                                token = json.loads((root / "lease.json").read_bytes())["lease"]["lease_id"]
                                args.extend(["--lease", token])
                            cli("cleanup-" + opened, *args)
                except Exception as exc:
                    errors.append(str(exc))
            try:
                require(cli("stop", "daemon", "stop")["result"]["stopping"] is True, "stop not acknowledged")
            except Exception as exc:
                errors.append(str(exc))
        if daemon is not None:
            try:
                try:
                    report["daemon_exit"] = daemon.wait(timeout=45)
                except subprocess.TimeoutExpired:
                    report["forced_daemon"] = True
                    daemon.kill()
                    report["daemon_exit"] = daemon.wait(timeout=10)
            except Exception as exc:
                errors.append(str(exc))
        if handle is not None:
            try:
                if win32event.WaitForSingleObject(handle, 30000) != win32event.WAIT_OBJECT_0:
                    report["forced_cad"] = True
                    owned.terminate(handle, identity)
                    require(win32event.WaitForSingleObject(handle, 10000) == win32event.WAIT_OBJECT_0,
                            "held CAD exit unknown")
                report["cad_exit"] = win32process.GetExitCodeProcess(handle)
            except Exception as exc:
                errors.append(str(exc))
            finally:
                handle.Close()
        try:
            report["native_after"] = solidworks_process_ids()
        except Exception as exc:
            errors.append(str(exc))
        report["success"] = ("business" in report and not errors and report.get("native_after") == []
                             and not report["forced_cad"] and not report["forced_daemon"]
                             and report.get("cad_exit") == report.get("daemon_exit") == 0)
        durable(root / "report.json", report)
        print(json.dumps(report), flush=True)
    return 0 if report["success"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    cases = parser.add_mutually_exclusive_group()
    cases.add_argument("--model-references", action="store_true", help="verify rectangle ID binding and persisted boss")
    cases.add_argument("--references", action="store_true", help="verify text property references and save/reopen")
    args = parser.parse_args()
    if args.model_references:
        return run_host(args.output, drive_model_references, "batch")
    return run_host(args.output, drive_references if args.references else drive, "batch")


if __name__ == "__main__":
    sys.exit(main())
