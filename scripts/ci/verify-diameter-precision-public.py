"""Run the installed public Diameter read through CLI, typed SDK and MCP stdio."""
import argparse
from hashlib import sha256
import asyncio
import ctypes
from ctypes import wintypes
from datetime import timedelta
from importlib.metadata import version
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import traceback
import uuid

import swcli
from swcli.host_processes import solidworks_process_ids
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client

READ = "document.diameter-precision"
FORMAT = "document.dimension-format"
GET_INTEGER = "IModelDocExtension.GetUserPreferenceInteger"
GET_TOGGLE = "IModelDocExtension.GetUserPreferenceToggle"
COMMAND_STATE = ("read", "CommandInProgress")
COMMAND_ENTER = ("api-sequence", "SldWorks.CommandInProgress.enter")
COMMAND_RESTORE = ("api-sequence", "SldWorks.CommandInProgress.restore")
METADATA_READS = frozenset(("ActiveConfiguration", "ActiveDoc", "ActiveSketch", "ConfigurationManager",
                            "Extension", "GetDocuments", "GetPathName", "GetSaveFlag", "GetTitle", "GetType",
                            "GetUpdateStamp", "Name", "RevisionNumber", "SketchManager"))
TIMEOUT = 90


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class Gate:
    EXPECTED_TRACES = 18

    def __init__(self, packet, run):
        self.packet, self.run = packet, run
        self.manifest = json.loads((packet / "packet.json").read_bytes())
        self.trace = run / "daemon.stderr.log"
        self.session = "diameter-public-" + uuid.uuid4().hex
        self.deadline = time.monotonic() + 1500
        self.report = {"success": False, "first_error": None, "cleanup_errors": [],
                       "candidate": self.manifest["candidate"], "session_id": self.session,
                       "traces": [], "files": {}}
        self.prefix = [sys.executable, "-I", "-B", "-m", "swcli"]
        self.request_ids = set()
        self.owned_documents = set()

    def event(self, label, payload):
        with (self.run / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"event": label, "payload": payload}, ensure_ascii=True) + "\n")

    def remaining(self, limit):
        remaining = self.deadline - time.monotonic()
        require(remaining > 0, "Diameter gate deadline reached")
        return min(remaining, limit)

    def cli(self, label, *argv, cleanup=False):
        command = [*self.prefix, "--endpoint", self.endpoint, "--session", self.session,
                   "--request-timeout", str(TIMEOUT), *argv]
        self.event(label + "-intent", command)
        result = subprocess.run(command, capture_output=True, timeout=30 if cleanup else self.remaining(TIMEOUT + 10),
                                encoding="utf-8", errors="replace", env={**os.environ, "PYTHONUTF8": "1"})
        self.event(label, {"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
        return result

    def sdk(self, label, method, **kwargs):
        request = str(uuid.uuid4())
        self.event(label + "-intent", {"request_id": request, "arguments": kwargs})
        response = method(request_id=request, **kwargs)
        self.event(label, response.raw)
        return response.raw

    async def mcp(self, label, session, tool, arguments):
        self.event(label + "-intent", {"tool": tool, "arguments": arguments})
        reply = await asyncio.wait_for(session.call_tool(tool, arguments), timeout=self.remaining(TIMEOUT + 10))
        self.event(label, reply.model_dump(mode="json"))
        body = reply.structuredContent
        texts = [item.text for item in reply.content if item.type == "text"]
        require(type(body) is dict and texts and json.loads(texts[0]) == body,
                label + " MCP text and structured payload differ")
        require(not body.get("outcome_unknown"), label + " MCP outcome is unknown")
        return body

    def trace_rows(self, request_id):
        rows = []
        for line in self.trace.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if '"swcli.native-call"' in line:
                value = json.loads(line)
                if value.get("request_id") == request_id:
                    rows.append(value)
        return rows

    def native(self, label, request_id, operation, stage, getters):
        require(type(request_id) is str and request_id and request_id not in self.request_ids,
                label + " missing or reused request ID")
        self.request_ids.add(request_id)
        rows = self.trace_rows(request_id)
        calls = [(row["stage"], row["call"], row["sequence"]) for row in rows if row["phase"] == "begin"]
        terminal = [(row["stage"], row["call"], row["sequence"]) for row in rows if row["phase"] == "end"]
        require(bool(rows) and rows[0]["phase"] == "begin" and rows[-1]["phase"] == "end"
                and rows[0]["call"] == rows[-1]["call"] == operation
                and rows[0]["sequence"] == rows[-1]["sequence"] == 0
                and all(row["operation"] == operation and row["phase"] in ("begin", "end") for row in rows)
                and sorted(calls) == sorted(terminal) and len(set(calls)) == len(calls),
                label + " incomplete native operation or call trace")
        require([sequence for _, _, sequence in calls] == list(range(len(calls))),
                label + " duplicate, missing or out-of-order native sequence")
        wrapped = [(group, call) for group, call, _ in calls[1:]]
        require(wrapped[:3] == [COMMAND_STATE, COMMAND_ENTER, COMMAND_STATE]
                and wrapped[-2:] == [COMMAND_RESTORE, COMMAND_STATE],
                label + " missing or misplaced daemon CommandInProgress lifecycle")
        observed = []
        metadata_count = 0
        for group, call in wrapped[3:-2]:
            if group == stage:
                observed.append(call)
            else:
                require(group == "read" and call in METADATA_READS,
                        label + f" unexpected native call {group}/{call}")
                metadata_count += 1
        require(observed == getters, label + f" unexpected native getter sequence {observed!r}")
        workers = {row["worker_pid"] for row in rows}
        require(len(workers) == 1 and all(type(pid) is int and pid > 0 for pid in workers),
                label + " native worker identity is invalid")
        worker = workers.pop()
        require(self.report.setdefault("worker_pid", worker) == worker, label + " native worker changed")
        self.report["traces"].append({"label": label, "request_id": request_id, "worker_pid": worker,
                                      "operation": operation, "native_calls": observed,
                                      "metadata_reads": metadata_count, "command_state_restored": True})

    def payload(self, label, envelope, operation):
        require(envelope.get("success") is True and envelope.get("replayed") is not True, label + " failed")
        result = envelope.get("result")
        validate_operation_result(operation, result)
        require(result["ok"] is True and result.get("session_id") == self.session, label + " result failed")
        return result

    def cli_payload(self, label, operation, *argv):
        process = self.cli(label, *argv, "--json")
        require(process.returncode == 0, label + " CLI failed")
        result = json.loads(process.stdout)
        request_id = result.pop("request_id")
        require(result.pop("replayed", False) is False, label + " CLI request replayed")
        validate_operation_result(operation, result)
        require(result["ok"] is True and result["session_id"] == self.session, label + " CLI result failed")
        return request_id, result

    def state(self, label):
        return self.payload(label, self.sdk(label, self.client.document.list), "document.list")

    def capabilities(self, payload):
        require(payload.get("success") is True, "capability request failed")
        value = payload["result"]
        expected = self.manifest["contracts"]
        require(set(value["operations"]) >= set(expected) and READ + "-set" not in value["operations"],
                "public operation inventory differs")
        for operation, contract in expected.items():
            require(value["operation_schemas"][operation] == contract["parameters"]
                    and value["operation_result_schemas"][operation] == contract["result"],
                    operation + " public discovery contract differs")

    def verify_read(self, result, descriptor, name, expected):
        require(result["document"] == descriptor and type(result[name]) is type(expected)
                and result[name] == expected, name + " or native document state differs")

    async def business(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        fixtures, ids = {}, set()
        initial = self.state("before-open")
        require(initial["documents"] == [] and initial["current_document_id"] is None, "daemon registry is not empty")
        for case in self.manifest["fixtures"]:
            point = case["precision"]
            path = self.packet / case["path"]
            before = self.state(f"{point}-before-open")
            require(all(Path(doc["path"]) != path for doc in before["documents"]), "saved fixture is already open")
            label = f"{point}-open"
            opened = self.payload(label, self.sdk(label, self.client.document.open, path=str(path),
                                  read_only=True, mode="resolved"), "document.open")
            document = opened["document"]
            self.owned_documents.add(document["document_id"])
            mode = opened["open_mode"]
            require(Path(document["path"]) == path and Path(opened["path"]) == path and document["type"] == 1
                    and document["modified"] is False and type(document["update_stamp"]) is int
                    and document["document_id"] not in ids and mode["matches_request"] is True
                    and mode["actual"] == "resolved" and mode["view_only"] is False
                    and mode["actual_read_only"] is True, label + " native resolved READONLY open differs")
            ids.add(document["document_id"])
            fixtures[point] = (document["document_id"], case)
        before = self.state("before-reads")
        by_id = {doc["document_id"]: doc for doc in before["documents"]}
        require(set(by_id) == ids and sum(doc["active"] is True for doc in by_id.values()) == 1
                and before["current_document_id"] == fixtures[8][0],
                "foreground/current and three distinct fixture identities are not proven")
        self.capabilities(self.sdk("sdk-capabilities", self.client.daemon.capabilities, include_schemas=True))
        args = self.cli("cli-capabilities", "capabilities", "--full", "--json")
        require(args.returncode == 0, "CLI discovery failed")
        self.capabilities({"success": True, "result": json.loads(args.stdout)})

        arguments = self.prefix[1:] + ["--endpoint", self.endpoint, "--session", self.session,
                                      "--request-timeout", str(TIMEOUT), "mcp", "serve"]
        server = StdioServerParameters(command=sys.executable, args=arguments,
                                       env={**os.environ, "PYTHONUTF8": "1"})
        self.event("mcp-stdio", {"command": [sys.executable, *arguments], "mcp_version": version("mcp")})
        with (self.run / "mcp.stderr.log").open("x", encoding="utf-8") as errors:
            async with stdio_client(server, errlog=errors) as (reader, writer):
                async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=TIMEOUT)) as session:
                    initialized = await asyncio.wait_for(session.initialize(), timeout=self.remaining(30))
                    tools = await asyncio.wait_for(session.list_tools(), timeout=self.remaining(30))
                    self.event("mcp-initialize", initialized.model_dump(mode="json"))
                    self.event("mcp-tools", tools.model_dump(mode="json"))
                    require(initialized.serverInfo.name == "swcli" and {"execute", "capabilities"} <=
                            {tool.name for tool in tools.tools}, "wrong MCP STDIO server or tools")
                    for operation, contract in self.manifest["contracts"].items():
                        body = await self.mcp("mcp-capabilities-" + operation, session, "capabilities",
                                              {"operation": operation})
                        require(body.get("success") is True and body["result"]["operations"] == [operation]
                                and body["result"]["operation_schemas"][operation] == contract["parameters"]
                                and body["result"]["operation_result_schemas"][operation] == contract["result"],
                                operation + " MCP operation contract differs")
                    for point, (doc_id, case) in fixtures.items():
                        await self.case(session, point, by_id[doc_id], case)
                    await self.refuse(session, by_id[fixtures[0][0]], ids)
        after = self.state("after-reads-and-refusals")
        require(after == before, "reads/refusals changed the public document registry, foreground or stamp")
        for doc_id, _ in fixtures.values():
            self.close("close-" + doc_id, self.client, doc_id)
        require(self.state("after-close") == initial, "owned public registry did not return to empty")

    def close(self, label, client, doc_id):
        self.owned_documents.remove(doc_id)
        closed = self.payload(label, self.sdk(label, client.document.close, document_id=doc_id),
                              "document.close")
        require(closed["closed"] is True and closed["discard"] is False
                and closed["document"]["document_id"] == doc_id, label + " clean close differs")

    async def case(self, session, point, document, case):
        doc_id, stamp = document["document_id"], document["update_stamp"]
        context = {"document_id": doc_id, "expected_update_stamp": stamp}
        for operation, name, expected, stage, getters, sdk_method in (
            (READ, "primary_precision", point, "document-diameter-precision", [GET_INTEGER],
             self.client.document.diameter_precision),
            (FORMAT, "format", case["format"], "document-dimension-format", [GET_TOGGLE, GET_INTEGER, GET_TOGGLE],
             self.client.document.dimension_format),
        ):
            suffix = f"{point}-" + operation
            label = "cli-" + suffix
            request, result = self.cli_payload(label, operation, "document", operation.partition(".")[2],
                                               "--document", doc_id, "--if-update-stamp", str(stamp))
            self.verify_read(result, document, name, expected)
            self.native(label, request, operation, stage, getters)
            label = "sdk-" + suffix
            envelope = self.sdk(label, sdk_method, **context)
            self.verify_read(self.payload(label, envelope, operation), document, name, expected)
            self.native(label, envelope["request_id"], operation, stage, getters)
            label = "mcp-" + suffix
            request = str(uuid.uuid4())
            envelope = await self.mcp(label, session, "execute", {"operation": operation, "parameters": {},
                                      "request_id": request, **context})
            require(envelope["request_id"] == request, label + " response request ID differs")
            self.verify_read(self.payload(label, envelope, operation), document, name, expected)
            self.native(label, request, operation, stage, getters)

    def refusal(self, label, envelope, expected_code, message=None):
        error = envelope.get("error") or {}
        require(envelope.get("success") is False and error.get("code") == expected_code
                and (message is None or message in error.get("message", ""))
                and "result" not in envelope, label + " refusal differs")
        require(not any(row["stage"] == "document-diameter-precision" for row in
                        self.trace_rows(envelope["request_id"])), label + " reached the Diameter getter")

    async def refuse(self, session, document, used_ids):
        doc_id, stamp = document["document_id"], document["update_stamp"]
        missing = self.cli("cli-missing-document", "document", "diameter-precision", "--json")
        require(missing.returncode != 0 and "requires --document" in missing.stdout + missing.stderr,
                "CLI missing document was not rejected")
        missing = self.cli("cli-no-write", "document", "diameter-precision-set", "--document", doc_id)
        require(missing.returncode != 0 and "invalid choice" in missing.stderr, "CLI advertised a Diameter writer")
        self.refusal("sdk-stale-stamp", self.sdk("sdk-stale-stamp", self.client.document.diameter_precision,
                     document_id=doc_id, expected_update_stamp=stamp + 1), "DocumentUpdateConflict")
        self.refusal("sdk-unknown-document", self.sdk("sdk-unknown-document", self.client.document.diameter_precision,
                     document_id=next(f"d-{i:06d}" for i in range(4) if f"d-{i:06d}" not in used_ids)),
                     "DocumentNotFound")
        for label, operation, values, extra, message in (
            ("mcp-missing-document", READ, {}, {}, "requires document_id"),
            ("mcp-forbidden-lease", READ, {}, {"document_id": doc_id, "lease_id": "l-deadbeef0000"}, "lease_id"),
            ("mcp-no-write", READ + "-set", {"value": 3}, {"document_id": doc_id}, READ + "-set"),
        ):
            request = str(uuid.uuid4())
            envelope = await self.mcp(label, session, "execute", {"operation": operation, "parameters": values,
                                      "request_id": request, **extra})
            # Envelope admission errors use the daemon validation error type.
            require(envelope["request_id"] == request, label + " response request ID differs")
            self.refusal(label, envelope, "ValueError", message)

    def first(self, exc):
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        if self.report["first_error"] is None:
            self.report["first_error"] = {"type": type(exc).__name__, "message": str(exc),
                                          "traceback": traceback.format_exc()}
            (self.run / "first-error.json").write_text(json.dumps(self.report["first_error"], indent=2), encoding="utf-8")
        else:
            self.report["cleanup_errors"].append({"type": type(exc).__name__, "message": str(exc)})

    def fixtures(self, checkpoint):
        values = self.report["files"][checkpoint] = {
            case["path"]: digest(self.packet / case["path"]) for case in self.manifest["fixtures"]
        }
        require(values == {case["path"]: case["sha256"] for case in self.manifest["fixtures"]},
                checkpoint + " saved fixture bytes differ")

    def ownership(self, pid, launched):
        import win32api
        import win32con
        import win32process
        handle = win32api.OpenProcess(win32con.SYNCHRONIZE | 0x1000, False, pid)
        try:
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            query = kernel.QueryFullProcessImageNameW
            query.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
            query.restype = wintypes.BOOL
            image = ctypes.create_unicode_buffer(32768)
            length = wintypes.DWORD(len(image))
            if not query(int(handle), 0, image, ctypes.byref(length)):
                raise ctypes.WinError(ctypes.get_last_error())
            created = win32process.GetProcessTimes(handle)["CreationTime"].timestamp()
            self.report["retained_host"] = {"pid": pid, "image": image.value, "created": created, "launched": launched}
            require(win32process.GetProcessId(handle) == pid and launched <= created <= time.time()
                    and Path(image.value).samefile(self.manifest["solidworks_exe"]) and solidworks_process_ids() == [pid],
                    "live CAD process is not the uniquely owned expected SOLIDWORKS executable")
        except Exception:
            handle.Close()
            raise
        return handle

    def daemon_command(self, port):
        return [*self.prefix[:1], "-u", *self.prefix[1:], "daemon", "serve", "--host", "127.0.0.1",
                "--port", str(port), "--startup-timeout", "120", "--tray", "off"]

    def run_once(self):
        import win32event
        import win32process
        daemon = handle = None
        owned_identity = False
        try:
            require(sys.flags.isolated and sys.dont_write_bytecode and Path(swcli.__file__).is_relative_to(sys.prefix),
                    "gate must run on the isolated installed wheel")
            require(version("swcli") == self.manifest["swcli_version"] and version("mcp") == "1.30.0"
                    and version("pywin32") == "312", "installed wheel/dependencies differ")
            adapter = Path(swcli.__file__).parent / "hosts" / "windows_diameter_precision.py"
            require(digest(adapter) == self.manifest["adapter_sha256"], "installed Diameter adapter differs")
            self.event("installation", {"python": sys.executable, "swcli": swcli.__file__})
            self.fixtures("before")
            require(solidworks_process_ids() == [], "preexisting CAD prevents owned startup")
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                port = reservation.getsockname()[1]
            self.endpoint = f"127.0.0.1:{port}"
            self.client = Client(endpoint=self.endpoint, session_id=self.session, timeout_seconds=TIMEOUT)
            output = self.run / "daemon.stdout.log"
            command = self.daemon_command(port)
            self.event("daemon-start-intent", command)
            with output.open("xb") as stdout, self.trace.open("xb") as stderr:
                launched = time.time()
                daemon = subprocess.Popen(command, stdout=stdout, stderr=stderr,
                                          env={**os.environ, "SWCLI_TRACE_NATIVE_CALLS": "1", "PYTHONUTF8": "1"})
            self.report["daemon_pid"] = daemon.pid
            startup = time.monotonic() + 150
            while b'"action": "daemon.serve"' not in output.read_bytes():
                require(daemon.poll() is None and time.monotonic() < startup, "owned daemon startup failed")
                time.sleep(0.2)
            health = self.sdk("daemon-health", self.client.daemon.health)
            require(health.get("success") is True, "daemon health failed")
            status = health["result"]
            host = self.report["host"] = status["host"]
            require(status["host_connected"] is True and host["owned_by_daemon"] is True
                    and host["shared_interactive"] is False and host["visible"] is False
                    and type(host["process_id"]) is int and host["process_id"] > 0,
                    "daemon ownership or visibility mismatch")
            handle = self.ownership(host["process_id"], launched)
            owned_identity = True
            require(status["server_version"] == version("swcli") and host["platform"] == "windows"
                    and host["revision"] == "33.5.0", "candidate host or version differs")
            asyncio.run(self.business())
        except Exception as exc:
            self.first(exc)
        finally:
            if self.owned_documents and owned_identity and daemon.poll() is None:
                cleanup_client = Client(endpoint=self.endpoint, session_id=self.session, timeout_seconds=30)
                for doc_id in sorted(self.owned_documents):
                    try:
                        self.close("cleanup-close-" + doc_id, cleanup_client, doc_id)
                    except Exception as exc:
                        self.first(exc)
            try:
                if daemon is not None and daemon.poll() is None and owned_identity:
                    stop = self.cli("daemon-stop", "daemon", "stop", "--json", cleanup=True)
                    require(stop.returncode == 0 and json.loads(stop.stdout).get("result", {}).get("stopping") is True,
                            "owned daemon stop did not acknowledge")
                if daemon is not None:
                    self.report["daemon_exit"] = daemon.wait(timeout=40)
                    require(self.report["daemon_exit"] == 0, "owned daemon exit code differs")
                if handle is not None:
                    require(win32event.WaitForSingleObject(handle, 30_000) == win32event.WAIT_OBJECT_0,
                            "owned SOLIDWORKS process did not signal exit")
                    self.report["host_exit"] = win32process.GetExitCodeProcess(handle)
                    require(self.report["host_exit"] == 0, "owned SOLIDWORKS exit code differs")
                if daemon is not None:
                    with socket.socket() as probe:
                        probe.settimeout(2)
                        self.report["listener_closed"] = probe.connect_ex(("127.0.0.1", port)) != 0
                    require(self.report["listener_closed"], "owned daemon listener remains")
                self.report["native_after"] = solidworks_process_ids()
                require(self.report["native_after"] == [], "native CAD remains after gate")
            except Exception as exc:
                self.first(exc)
            finally:
                if handle is not None:
                    handle.Close()
            try:
                self.fixtures("after")
            except Exception as exc:
                self.first(exc)
        self.report["success"] = (self.report["first_error"] is None and self.report.get("host_exit") == 0
                                  and len(self.report["traces"]) == self.EXPECTED_TRACES)
        (self.run / "report.json").write_text(json.dumps(self.report, indent=2), encoding="utf-8")
        return 0 if self.report["success"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    args = parser.parse_args()
    return Gate(args.packet.resolve(), args.run.resolve()).run_once()


if __name__ == "__main__":
    raise SystemExit(main())
