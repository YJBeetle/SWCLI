"""Installed CLI, typed SDK and MCP stdio acceptance of one Diameter transition."""
import asyncio
from datetime import timedelta
from importlib.util import module_from_spec, spec_from_file_location
from importlib.metadata import version
import json
import os
from pathlib import Path
from shutil import copyfile
import uuid

from swcli.document_diameter_precision import READ_PROFILE, SET_PRECISION
from swcli.hosts.windows import _com_value
from swcli.hosts.windows_diameter_precision import _context
from swcli.hosts.windows_dimension_discovery import _displays, _profile
from swcli.hosts.windows_dimension_format import _verify
from swcli.hosts.windows_dimensions import _circle_geometry, _descriptor
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_sketch_inspection import _list_features
from swcli.result_schemas import validate_operation_result

spec = spec_from_file_location("diameter_public_read_harness", Path(__file__).with_name("verify-diameter-precision-public.py"))
harness = module_from_spec(spec)
spec.loader.exec_module(harness)
require, digest = harness.require, harness.digest
READ = "document.diameter-precision"
NO_MUTATION = {"attempted": False, "may_have_changed": False}


def witness(path, host, names):
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    app = document = features = sketch = dimension = displays = None
    try:
        app = win32com.client.GetActiveObject("SldWorks.Application")
        require(_com_value(app, "GetProcessID") == host["process_id"] and _com_value(app, "RevisionNumber") == "33.5.0",
                "native observer did not reconnect to the sole owned daemon host")
        document = app.GetOpenDocumentByName(str(path))
        require(document is not None and Path(_com_value(document, "GetPathName")) == path,
                "native observer did not resolve the exact opened copy")
        context = _context(app, document)
        features = tuple(_list_features(app, document))
        result = {}
        for role, name in names.items():
            selected = [feature for feature in features if _com_value(feature, "Name") == name]
            require(len(selected) == 1, role + " exact sketch witness differs")
            feature, sketch = _profile(app, document, selected[0])
            displays = _displays(app, feature)
            require(len(displays) == 1 and _com_value(displays[0], "Type2") == 6, role + " is not a single native Diameter")
            dimension = displays[0].GetDimension2(0)
            require(dimension is not None and _same(app, _com_value(dimension, "GetFeatureOwner"), feature),
                    role + " is not owned by the exact sketch")
            description = _descriptor(document, dimension)
            name_parts = description["native_name"].rsplit("@", 1)
            require(len(name_parts) == 2 and name_parts[0].endswith("@" + name), role + " native name differs")
            description["native_name"] = name_parts[0]
            precision = [_com_value(displays[0], getter) for getter in (
                "GetPrimaryPrecision2", "GetAlternatePrecision2", "GetPrimaryTolPrecision2", "GetAlternateTolPrecision2",
            )]
            require(all(type(value) is int for value in precision), role + " raw override is unreadable")
            result[role] = {"dimension": description, "geometry": list(_circle_geometry(sketch)[1:]), "precision": precision}
        _verify(app, document, *context)
        return result
    finally:
        selected = feature = sketch = dimension = displays = features = document = app = context = None
        pythoncom.CoUninitialize()


class Gate(harness.Gate):
    EXPECTED_TRACES = 26

    def __init__(self, packet, run):
        super().__init__(packet, run)
        self.leases = {}
        self.report["cases"] = []

    def capabilities(self, payload):
        require(payload.get("success") is True, "capability request failed")
        result = payload["result"]
        for op, contract in self.manifest["contracts"].items():
            require(op in result["operations"] and result["operation_schemas"][op] == contract["parameters"]
                    and result["operation_result_schemas"][op] == contract["result"], op + " public discovery differs")

    def open_copy(self, label, path, *, readonly):
        result = self.payload(label, self.sdk(label, self.client.document.open, path=str(path),
                                              read_only=readonly, mode="resolved"), "document.open")
        document, mode = result["document"], result["open_mode"]
        self.owned_documents.add(document["document_id"])
        require(document["type"] == 1 and document["modified"] is False and Path(document["path"]) == path
                and mode["actual"] == "resolved" and mode["actual_read_only"] is readonly
                and mode["view_only"] is False and mode["matches_request"] is True
                and result["api_errors"] == result["api_warnings"] == 0, label + " native open differs")
        return document["document_id"]

    def peer(self, label):
        value = self.payload(label, self.sdk(label, self.client.document.create, type="part"), "document.create")
        doc = value["document"]
        self.owned_documents.add(doc["document_id"])
        require(doc["active"] is True, label + " is not foreground")
        return doc["document_id"]

    def lease(self, label, doc_id):
        result = self.payload(label, self.sdk(label, self.client.document.lease.acquire, document_id=doc_id,
                                              ttl_seconds=300), "document.lease.acquire")
        lease = result["lease"]
        require(lease["document_id"] == doc_id and lease["session_id"] == self.session, label + " lease differs")
        self.leases[doc_id] = lease["lease_id"]
        return lease["lease_id"]

    def close(self, label, client, doc_id):
        discard = label.startswith("cleanup-close-")
        self.owned_documents.remove(doc_id)
        token = self.leases.pop(doc_id, None)
        result = self.payload(label, self.sdk(label, client.document.close, document_id=doc_id, lease_id=token,
                                              discard=discard), "document.close")
        require(result["closed"] is True and result["discard"] is discard
                and result["document"]["document_id"] == doc_id, label + " close differs")

    async def transport(self, label, route, session, operation, doc, parameters=None, *, stamp=None, lease=None):
        arguments = {"document_id": doc}
        if stamp is not None:
            arguments["expected_update_stamp"] = stamp
        if lease is not None:
            arguments["lease_id"] = lease
        parameters = parameters or {}
        if route == "cli":
            argv = ["document", operation.partition(".")[2], "--document", doc, "--json"]
            if stamp is not None:
                argv.extend(["--if-update-stamp", str(stamp)])
            if lease is not None:
                argv.extend(["--lease", lease])
            if parameters:
                argv.extend([str(parameters["value"]), "--if-profile", json.dumps(parameters["expected_profile"])])
            process = self.cli(label, *argv)
            result = json.loads(process.stdout)
            request = result.pop("request_id")
            require(result.pop("replayed", False) is False and process.returncode == (0 if result["ok"] else 1),
                    label + " CLI status differs")
            return request, result
        if route == "sdk":
            method = getattr(self.client.document, operation.partition(".")[2].replace("-", "_"))
            envelope = self.sdk(label, method, **arguments, **parameters)
        else:
            request_id = str(uuid.uuid4())
            envelope = await self.mcp(label, session, "execute",
                {"operation": operation, "parameters": parameters, "request_id": request_id, **arguments})
            require(envelope["request_id"] == request_id, label + " MCP request id differs")
        require(envelope.get("replayed") is not True, label + " request unexpectedly replayed")
        result = envelope.get("result")
        if not isinstance(result, dict):
            result = {"ok": False, "action": operation,
                      "error": {"type": envelope["error"]["code"], "message": envelope["error"]["message"]}}
        require(envelope["success"] is result["ok"], label + " wire and result disagree")
        return envelope["request_id"], result

    def write_trace(self, label, request, count):
        require(type(request) is str and request not in self.request_ids, label + " missing or repeated request id")
        self.request_ids.add(request)
        rows = self.trace_rows(request)
        begin = [r for r in rows if r["phase"] == "begin"]
        end = [r for r in rows if r["phase"] in ("end", "error")]
        key = lambda r: (r["sequence"], r["stage"], r["call"])
        require(rows and rows[0]["sequence"] == rows[-1]["sequence"] == 0
                and rows[0]["phase"] == "begin" and rows[-1]["phase"] in ("end","error")
                and all(r["operation"] == SET_PRECISION for r in rows)
                and sorted(map(key, begin)) == sorted(map(key, end)) and len(begin) == len(set(map(key, begin)))
                and not any(r["phase"] == "error" and r["sequence"] != 0 for r in rows),
                label + " native trace is not bounded")
        workers = {r["worker_pid"] for r in rows}
        require(len(workers) == 1, label + " native worker changed")
        worker = workers.pop()
        require(self.report.setdefault("worker_pid", worker) == worker,
                label + " left the original native worker")
        setters = [key(r)[1:] for r in begin if "SetUserPreference" in r["call"]]
        require(setters == [("document-diameter-precision-set","IModelDocExtension.SetUserPreferenceInteger")] * count
                and sum(r["call"] == "IModelDoc2.SetSaveFlag" for r in begin) == count
                and not any("SaveAs" in r["call"] or "Save3" in r["call"] for r in begin),
                label + " setter/dirty/save trace differs")
        require(sum(r["stage"] == "api-sequence" and r["call"].endswith(".enter") for r in begin) == 1
                and sum(r["stage"] == "api-sequence" and r["call"].endswith(".restore") for r in begin) == 1,
                label + " command scope was not restored")
        self.report["traces"].append({"label":label,"request_id":request,"worker_pid":worker,"setters":count,"dirty_calls":count})

    async def write(self, route, session, label, doc, stamp, lease, profile, value, *, expected_error=None,
                    changed=False, envelope_only=False):
        request, reply = await self.transport(label, route, session, SET_PRECISION, doc,
            {"value":value,"expected_profile":profile}, stamp=stamp, lease=lease)
        validate_operation_result(SET_PRECISION, reply)
        if expected_error:
            require(reply["ok"] is False and reply["error"]["type"] == expected_error,
                    label + " refusal differs: " + str(reply))
            require((envelope_only and "mutation" not in reply) or reply.get("mutation") == NO_MUTATION,
                    label + " returned an unexpected mutation")
        else:
            require(reply["ok"] is True and reply["changed"] is changed and reply["before"] == profile
                    and reply["document"]["active"] is False and reply["document"]["document_id"] == doc
                    and reply["session_id"] == self.session, label + " success receipt differs")
        self.write_trace(label, request, int(changed))
        return reply

    async def profile(self, route, session, label, doc, snapshot):
        _, reply = await self.transport(label, route, session, READ_PROFILE, doc)
        validate_operation_result(READ_PROFILE, reply)
        require(reply["ok"] is True and reply["profile"] == snapshot and reply["session_id"] == self.session
                and reply["document"]["active"] is False and reply["document"]["document_id"] == doc,
                label + " full profile differs")
        return reply["document"]

    async def scalar(self, route, session, label, doc, value):
        _, reply = await self.transport(label, route, session, READ, doc)
        validate_operation_result(READ, reply)
        require(reply["ok"] is True and reply["primary_precision"] == value and reply["session_id"] == self.session
                and reply["document"]["document_id"] == doc, label + " existing scalar read differs")

    def boundary(self, label, request, call):
        rows = self.trace_rows(request)
        actual = [r for r in rows if r["call"] == call]
        require([r["phase"] for r in actual] == ["begin","end"]
                and actual[0]["worker_pid"] == actual[1]["worker_pid"] == self.report["worker_pid"]
                and actual[0]["sequence"] == actual[1]["sequence"], label + " has no complete native " + call + " call")
        return request

    def native_witness(self, label, path, source):
        result = witness(path, self.report["host"], source["sketch_names"])
        self.event(label, result)
        require(result == source["witness"], label + " inherited/local precision or geometry differs")
        return result

    async def case(self, session, route, source, *, control_only=False):
        point = source["precision"]
        prefix = f"{route}-{point}"
        initial = self.state(prefix + "-initial")
        require(initial["documents"] == [], prefix + " registry is not empty")
        baseline = self.packet / source["path"]
        working, saved = (self.run / f"working-{prefix}.SLDPRT", self.run / f"saved-{prefix}.SLDPRT")
        require(not working.exists() and not saved.exists(), prefix + " working or output exists")
        copyfile(baseline, working)
        doc = self.open_copy(prefix + "-open-rw", working, readonly=False)
        peer = self.peer(prefix + "-peer")
        token = self.lease(prefix + "-lease", doc)
        expected = source["profile"]
        before = await self.profile(route, session, prefix + "-profile-before", doc, expected)
        require(type(before["update_stamp"]) is int, prefix + " native stamp unavailable")
        stamp = before["update_stamp"]
        if not control_only:
            if route == "mcp":
                rid, invalid = await self.transport(prefix + "-raw-float", route, session, SET_PRECISION, doc,
                    {"value":7.0,"expected_profile":expected}, stamp=stamp, lease=token)
                require(invalid["ok"] is False and invalid["error"]["type"] == "ValueError"
                        and "integer" in invalid["error"]["message"] and not self.trace_rows(rid),
                        "raw MCP 7.0 reached the native worker or returned a different error")
                self.report["raw_float_refusal"] = rid
            await self.scalar(route, session, prefix + "-legacy-before", doc, 3)
            self.native_witness(prefix + "-native-before", working, source)
            await self.write(route, session, prefix + "-stale", doc, stamp + 1, token,
                                       expected, 7, expected_error="DocumentUpdateConflict", envelope_only=True)
            wrong = {**expected,"values":{**expected["values"],"radius":expected["values"]["radius"]+1}}
            await self.write(route, session, prefix + "-wrong-cas", doc, stamp, token,
                             wrong, 7, expected_error="DiameterPrecisionConflict")
            forged = "l-000000000000"
            require(token != forged, "issued lease collided with negative control")
            await self.write(route, session, prefix + "-wrong-lease", doc, stamp, forged,
                             expected, 7, expected_error="DocumentLeaseConflict", envelope_only=True)
        no_op = await self.write(route, session, prefix + "-same", doc, stamp, token, expected, point)
        require(no_op["document"] == before and no_op["profile"] == expected and digest(working) == source["sha256"],
                prefix + " same-value control changed the copy")
        if control_only:
            self.close(prefix + "-close", self.client, doc)
            self.close(prefix + "-close-peer", self.client, peer)
            require(self.state(prefix + "-done") == initial, prefix + " same-value control left open docs")
            self.report["cases"].append({"frontend":route,"point":point,"same_value_only":True})
            return
        updated = await self.write(route, session, prefix + "-3-to-7", doc, stamp, token, expected, 7, changed=True)
        snapshot = {**expected,"values":{**expected["values"],"diameter":7}}
        require(updated["profile"] == snapshot and type(updated["document"]["update_stamp"]) is int,
                prefix + " guarded setter readback differs")
        updated_stamp = updated["document"]["update_stamp"]
        same = await self.write(route, session, prefix + "-7-to-7", doc, updated_stamp, token, snapshot, 7)
        require(same["document"] == updated["document"] and same["profile"] == snapshot,
                prefix + " target same-value changed native state")
        await self.write(route, session, prefix + "-reverse", doc, updated_stamp, token, snapshot, 3,
                         expected_error="DiameterPrecisionNotCalibrated")
        self.native_witness(prefix + "-native-after", working, source)
        label = prefix + "-save"
        envelope = self.sdk(label, self.client.document.save_as, output=str(saved), document_id=doc,
                            expected_update_stamp=updated_stamp, lease_id=token)
        receipt = self.payload(label, envelope, "document.save-as")
        require(receipt["api_saved"] is True and receipt["save_errors"] == receipt["save_warnings"] == 0
                and receipt["document"]["modified"] is False and Path(receipt["document"]["path"]) == saved
                and saved.is_file(), label + " save differs")
        save_request = self.boundary(label, envelope["request_id"], "IModelDocExtension.SaveAs3")
        saved_sha = digest(saved)
        self.close(prefix + "-close-rw", self.client, doc)
        self.close(prefix + "-close-rw-peer", self.client, peer)
        require(self.state(prefix + "-before-reopen") == initial, prefix + " copy remained cached")
        ro = self.open_copy(prefix + "-reopen", saved, readonly=True)
        ro_peer = self.peer(prefix + "-ro-peer")
        ro_token = self.lease(prefix + "-ro-lease", ro)
        persisted = await self.profile(route, session, prefix + "-reopened-profile", ro, snapshot)
        await self.scalar(route, session, prefix + "-legacy-reopened", ro, 7)
        self.native_witness(prefix + "-native-reopened", saved, source)
        refusal = await self.write(route, session, prefix + "-readonly", ro, persisted["update_stamp"], ro_token,
            snapshot, 3, expected_error="ValueError")
        require(refusal["error"]["message"] == "the selected document is not writable",
                prefix + " readonly guard failed before native writability")
        require(await self.profile(route, session, prefix + "-ro-after-refusal", ro, snapshot) == persisted,
                prefix + " readonly refusal changed the document")
        self.close(prefix + "-close-ro", self.client, ro)
        self.close(prefix + "-close-ro-peer", self.client, ro_peer)
        require(self.state(prefix + "-done") == initial and digest(saved) == saved_sha
                and digest(working) == digest(baseline) == source["sha256"], prefix + " final inventory or file hashes differ")
        self.report["cases"].append({"frontend":route,"point":point,"input_sha256":source["sha256"],
            "saved_path":str(saved),"saved_sha256":saved_sha,"save_request":save_request,
            "save_errors":0,"save_warnings":0,"actual_readonly":True})

    async def business(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        self.capabilities(self.sdk("sdk-capabilities", self.client.daemon.capabilities, include_schemas=True))
        command = self.cli("cli-capabilities", "capabilities", "--full", "--json")
        require(command.returncode == 0, "CLI capability query failed")
        self.capabilities({"success":True,"result":json.loads(command.stdout)})
        arguments = self.prefix[1:] + ["--endpoint", self.endpoint, "--session", self.session,
                                      "--request-timeout", str(harness.TIMEOUT), "mcp", "serve"]
        options = StdioServerParameters(command=os.fspath(self.prefix[0]), args=arguments, env={**os.environ,"PYTHONUTF8":"1"})
        self.event("mcp-stdio", {"command": [self.prefix[0],*arguments],"mcp_version":version("mcp")})
        fixtures = {row["precision"]:row for row in self.manifest["fixtures"]}
        with (self.run/"mcp.stderr.log").open("x",encoding="utf-8") as errors:
            async with stdio_client(options, errlog=errors) as (reader, writer):
                async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=harness.TIMEOUT)) as session:
                    started = await asyncio.wait_for(session.initialize(), timeout=self.remaining(30))
                    tools = await asyncio.wait_for(session.list_tools(), timeout=self.remaining(30))
                    self.event("mcp-initialize", started.model_dump(mode="json"))
                    self.event("mcp-tools", tools.model_dump(mode="json"))
                    require(started.serverInfo.name == "swcli" and {"execute","capabilities"} <= {tool.name for tool in tools.tools},
                            "MCP STDIO endpoint differs")
                    for op, contract in self.manifest["contracts"].items():
                        body = await self.mcp("mcp-capabilities-"+op, session, "capabilities", {"operation":op})
                        require(body["success"] and body["result"]["operations"] == [op]
                                and body["result"]["operation_schemas"][op] == contract["parameters"]
                                and body["result"]["operation_result_schemas"][op] == contract["result"],
                                op + " MCP schema differs")
                    for route in ("cli","sdk","mcp"):
                        await self.case(session, route, fixtures[3])
                    for value in (0,8):
                        await self.case(session, "sdk", fixtures[value], control_only=True)


def main():
    parser = harness.argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    args = parser.parse_args()
    return Gate(args.packet.resolve(), args.run.resolve()).run_once()


if __name__ == "__main__":
    raise SystemExit(main())
