"""Y25 targeted Windows candidate gate. Never dispatched automatically; Codex owns native admission.

Requires an installed wheel, native AMD64 Windows/SOLIDWORKS 33.5.0 and a fresh
RUNNER_TEMP child. Reuses the existing owned-host lifecycle, not a user CAD.
A PASS is targeted evidence, NOT independent-process reopen or full acceptance.
"""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.assembly_target_public_plan import durable, require


def verify_trace(path, request_id, *, setters):
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict) and value.get("event") == "swcli.native-call" and value.get("request_id") == request_id:
            records.append(value)
    require(records and records[0].get("stage") == records[-1].get("stage") == "operation"
            and records[0].get("phase") == "begin" and records[-1].get("phase") == "end",
            "missing completed request trace; absence of trace is not zero writes")
    pairs = {}
    for record in records:
        sequence = record.get("sequence")
        require(type(sequence) is int and sequence >= 0, "missing native trace sequence")
        pairs.setdefault(sequence, []).append(record)
    require(sorted(pairs) == list(range(max(pairs) + 1)), "native trace sequence has gaps")
    for pair in pairs.values():
        require(len(pair) == 2 and [r.get("phase") for r in pair] == ["begin", "end"]
                and pair[0].get("call") == pair[1].get("call")
                and pair[0].get("stage") == pair[1].get("stage"), "incomplete native call pair")
    for getter in ("ICustomPropertyManager.Get6", "ICustomPropertyManager.GetType2"):
        require(any(r.get("call") == getter and r.get("phase") == "end" for r in records),
                "missing native getter trace")
    writes = [r["call"] for r in records if r.get("phase") == "begin" and r.get("call") in (
        "ICustomPropertyManager.Set2", "ICustomPropertyManager.Add3", "ICustomPropertyManager.Delete2", "IModelDoc2.SetSaveFlag")]
    require(writes.count("ICustomPropertyManager.Set2") == setters
            and not any(name in writes for name in ("ICustomPropertyManager.Add3", "ICustomPropertyManager.Delete2"))
            and (setters != 0 or not writes), "unexpected setter/dirty-marker trace")
    return dict(request_id=request_id, setter_count=setters, trace_records=len(records))


def verify_installed_wheel(wheel):
    import swcli
    installed = Path(swcli.__file__).resolve().parent
    checked = 0
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if name.startswith("swcli/") and name.endswith(".py"):
                relative = Path(name).relative_to("swcli")
                require(".." not in relative.parts, "invalid wheel path")
                require((installed / relative).read_bytes() == archive.read(name), "installed product differs: " + name)
                checked += 1
    require(checked > 0, "wheel has no product modules")
    return dict(wheel_sha256=hashlib.sha256(wheel.read_bytes()).hexdigest(), compared_modules=checked,
                installed=str(installed))


def scenario(root, endpoint, session, cli):
    from swcli.sdk import Client
    from swcli.mcp import DaemonBridge

    part = root / "y25.SLDPRT"
    require(cli("initial", "document", "list")["count"] == 0, "nonempty owned document catalog")
    doc = cli("create", "document", "create", "--type", "part")["document"]["document_id"]
    target = ["--document", doc]
    cli("fixture", "document", "save-as", str(part), *target)
    lease = cli("lease", "document", "lease", "acquire", *target, "--ttl-seconds", "600")["lease"]["lease_id"]

    def stamp():
        return cli("state-" + str(len(list(root.glob("state-*.json")))), "document", "inspect", *target)["document"]["update_stamp"]

    cli("seed-integer", "document", "property-add", "Y25_Number", "1", "--type", "integer", *target, "--lease", lease)
    cli("seed-text", "document", "property-add", "Y25_Text", "old", *target, "--lease", lease)
    bad = [dict(operation="document.property-add", parameters=dict(name="Y25_Source", value="2")),
           dict(operation="document.property-set", parameters=dict(name="Y25_Number", expected_value="1",
                value={"$ref": dict(step=1, field="property.evaluated_value")})), dict(operation="document.save")]
    durable(root / "negative-plan.json", bad)
    checked = cli("typed-plan", "batch-check", str(root / "negative-plan.json"), "--include-types")
    require(checked["steps"][1]["bindings"][0]["value_type"] == "text" and checked["live_state_checked"] is False,
            "static type report differs")
    negative = cli("negative-batch", "batch", str(root / "negative-plan.json"), *target, "--lease", lease,
                   "--if-update-stamp", str(stamp()), expected=1)
    receipts = negative["receipts"]
    require([r["status"] for r in receipts] == ["succeeded", "failed", "not_executed"], "negative batch did not stop")
    refusal = receipts[1]["response"]["result"]
    require(refusal["before"]["type_code"] == 3 and refusal["before"]["raw_value"] == "1"
            and refusal["mutation"] == dict(attempted=False, may_have_changed=False), "not a pre-write type refusal")
    trace = root / "daemon.stderr"
    traces = [verify_trace(trace, receipts[1]["request_id"], setters=0)]
    address = "%s:%s" % endpoint
    client = Client(endpoint=address, session_id=session)
    bridge = DaemonBridge(endpoint=address, session_id=session)
    for route in ("sdk", "mcp"):
        params = dict(name="Y25_Number", value="2", expected_value="1", expected_type="text")
        context = dict(document_id=doc, lease_id=lease, expected_update_stamp=stamp())
        reply = (client.document.property_set(**params, **context).raw if route == "sdk" else
                 bridge.call("execute", dict(operation="document.property-set", parameters=params, **context)))
        durable(root / (route + "-refusal.json"), reply)
        require(reply["success"] is False and reply["result"]["mutation"] == dict(attempted=False, may_have_changed=False),
                route + " did not refuse nontext")
        traces.append(verify_trace(trace, reply["request_id"], setters=0))
    good = [dict(operation="document.property-add", parameters=dict(name="Y25_GoodSource", value="new")),
            dict(operation="document.property-set", parameters=dict(name="Y25_Text", expected_value="old",
                 value={"$ref": dict(step=1, field="property.evaluated_value")})), dict(operation="document.save")]
    durable(root / "positive-plan.json", good)
    positive = cli("positive-batch", "batch", str(root / "positive-plan.json"), *target, "--lease", lease,
                   "--if-update-stamp", str(stamp()))
    require([r["status"] for r in positive["receipts"]] == ["succeeded"] * 3, "positive chain failed")
    traces.append(verify_trace(trace, positive["receipts"][1]["request_id"], setters=1))
    require(cli("close", "document", "close", *target, "--lease", lease)["closed"], "close failed")
    digest = hashlib.sha256(part.read_bytes()).hexdigest()
    reopened = cli("reopen", "document", "open", str(part), "--read-only", "--mode", "resolved")
    fresh = reopened["document"]["document_id"]
    require(fresh != doc and reopened["open_mode"]["actual_read_only"] is True, "read-only reopen failed")
    for name, code, value in (("Y25_Number", 3, "1"), ("Y25_Text", 30, "new"), ("Y25_Source", 30, "2")):
        props = cli("read-" + name, "document", "properties", "--document", fresh, "--name", name)["properties"]
        require(len(props) == 1 and props[0]["type_code"] == code and props[0]["raw_value"] == value,
                "saved property differs; prior source write must remain, not roll back")
    require(cli("finish", "document", "close", "--document", fresh)["closed"], "reader close failed")
    require(cli("final", "document", "list")["count"] == 0 and hashlib.sha256(part.read_bytes()).hexdigest() == digest,
            "reader changed the file or left a document open")
    return dict(traces=traces, part_sha256=digest, same_host_readonly_reopen=True,
                independent_process_reopen="NOT_RUN", full_acceptance_eligible=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--product-sha", required=True)
    parser.add_argument("--allow-native-write", action="store_true")
    args = parser.parse_args()
    require(args.allow_native_write and sys.platform == "win32" and sys.flags.isolated,
            "requires explicit native-write admission on Windows with python -I")
    require(re.fullmatch("[0-9a-f]{40}", args.product_sha), "expected complete candidate SHA")
    require(not args.output.exists() and args.output.resolve().parent == Path(os.environ["RUNNER_TEMP"]).resolve(),
            "output must be a fresh direct RUNNER_TEMP child")
    evidence = verify_installed_wheel(args.wheel)
    evidence.update(product_sha_supplied=args.product_sha, harness_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    spec = importlib.util.spec_from_file_location("y25_owned_host", Path(__file__).with_name("verify-cli-batch.py"))
    owned = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(owned)

    def admitted(root, endpoint, session, cli):
        durable(root / "product-evidence.json", evidence)
        return scenario(root, endpoint, session, cli)

    return owned.run_host(args.output, admitted, "y25", cleanup_batch=True)


if __name__ == "__main__":
    raise SystemExit(main())
