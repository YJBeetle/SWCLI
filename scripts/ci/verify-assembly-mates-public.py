"""Run or audit one exact installed-wheel read-only assembly mate case."""
import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import uuid
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.assembly_target_public_evidence import WireProxy, trace_budget
from gate_support.assembly_target_public_plan import digest, durable, require
from gate_support import unit_owned_native as owned
from gate_support import assembly_mate_creation_public as creation
from gate_support import assembly_mate_mutation_public as mutation
from gate_support.step_periodic_launch import verify_worker_identity, verify_worker_receipt, worker_python

from gate_support import assembly_mate_configuration_probe as configuration_probe
from gate_support import assembly_mate_suppression_public as suppression

CASES = {
    "two-mates": ("coincident-aligned.SLDASM", "coincident-aligned-component.SLDPRT",
                  "concentric-aligned-component.SLDPRT"),
    "zero-mates": ("generated.SLDASM", "component.SLDPRT"),
}
CASES.update({case: (creation.source_file(case),) for case in creation.CASES})
CASES.update(dict.fromkeys(mutation.CASES, ()))
CASES[configuration_probe.CASE] = (creation.SOURCE,)
CASES.update(dict.fromkeys(configuration_probe.SUPPRESSION_CASES, (creation.SOURCE, configuration_probe.SAVED_FIXTURE)))
PUBLIC_CONFIGURATION_CASE = "list-mate-configurations"
PUBLIC_CONFIGURATION_ASSEMBLY = "configured-parallel.SLDASM"
CASES[PUBLIC_CONFIGURATION_CASE] = (creation.SOURCE, PUBLIC_CONFIGURATION_ASSEMBLY)
CONFIGURATION_CASES = (configuration_probe.CASE, *configuration_probe.SUPPRESSION_CASES)
CASES[suppression.CASE] = (creation.SOURCE, configuration_probe.SAVED_FIXTURE)
WORKER_CASES = (*CONFIGURATION_CASES, suppression.CASE)
CONFIGURATIONS = {"two-mates": "Default", "zero-mates": "默认", **dict.fromkeys(creation.CASES, "Default"),
                  **dict.fromkeys(mutation.CASES, "generated"), **dict.fromkeys(WORKER_CASES, "Default"), PUBLIC_CONFIGURATION_CASE: "Default"}
OPERATION = "assembly.mates.list"
PROHIBITED = ("CreateMate", "AddMate", "EditMate", "ModifyDefinition", "Save3", "SaveAs",
              "SaveSilent", "SetSaveFlag", "SetSuppression", "EntitiesToMate")


def read(path):
    return json.loads(path.read_bytes())


def require_grant(grant, data, packet_sha):
    expected = dict(authorized=True, write_authorized=data.get("write_authorized", False), case=data["case"],
                    packet_sha=packet_sha, source_commit=data["source_commit"],
                    admission_only=data["admission_only"])
    require(grant == expected and all(grant[field] is expected[field]
            for field in ("authorized","write_authorized","admission_only")),
            "coordinator did not authorize this exact packet")


def plan(args):
    package = args.packet.resolve()
    manifest = package/"packet.json"
    require(digest(manifest) == args.packet_sha, "exact packet digest differs")
    data = read(manifest)
    require(data["case"] == args.case and tuple(data["fixtures"]) == CASES[args.case]
            and data["configuration"] == CONFIGURATIONS[args.case]
            and type(data["admission_only"]) is bool
            and data["budgets_seconds"] == {"native": 600, "group": 1800, "outer": 1840}
            and data["write_authorized"] is (args.case in creation.CASES or args.case in mutation.CASES
                                        or args.case in WORKER_CASES)
            and not (data["write_authorized"] and data["admission_only"]), "packet scope differs")
    if args.case in mutation.CASES:
        require(data["fixture_recipe"] == mutation.RECIPE, "synthetic mate recipe differs")
    for name, expected in data["files"].items():
        path = package/name
        require(path.resolve().is_relative_to(package) and not path.is_symlink()
                and digest(path) == expected, "packet bytes differ: "+name)
    return data


def console_session(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get_session = kernel.ProcessIdToSessionId
    get_session.argtypes = (wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    get_session.restype = wintypes.BOOL
    active = kernel.WTSGetActiveConsoleSessionId
    active.argtypes = ()
    active.restype = wintypes.DWORD
    session = wintypes.DWORD()
    require(get_session(pid, ctypes.byref(session)) and session.value == active() == 1,
            "process is outside active Console 1")
    return session.value


def check_fixture(directory, data, *, attributes=True):
    result = {}
    for name, expected in data["fixtures"].items():
        path = directory/name
        require(not path.is_symlink() and path.is_file()
                and path.resolve().parent == directory.resolve(), "unsafe fixture path")
        result[name] = digest(path)
        require(result[name] == expected, "fixture bytes differ: "+name)
        if attributes:
            require(path.stat().st_file_attributes & 1, "fixture is writable: "+name)
    return result


def check_installation(args, data):
    from importlib.metadata import version
    import swcli
    require(sys.platform == "win32" and sys.flags.isolated == 1
            and Path(sys.prefix).resolve() != Path(sys.base_prefix).resolve(), "isolated Windows venv required")
    require(digest(sys._base_executable) == data["python"]["sha256"]
            and ".".join(map(str, sys.version_info[:3])) == data["python"]["version"],
            "installed Python identity differs")
    require(all(version(name) == value for name, value in data["dependencies"].items()),
            "installed runtime dependencies differ")
    require(digest(args.expected_image) == data["host"]["exe"]
            and digest(args.expected_image.with_name("sldworks.tlb")) == data["host"]["tlb"],
            "SOLIDWORKS executable or owning TLB differs")
    prefix = Path(swcli.__file__).resolve().parent
    require(prefix.is_relative_to(Path(sys.prefix).resolve()), "imported SWCLI is outside the pinned venv")
    with ZipFile(args.packet/data["wheel"]) as wheel:
        payload = {name.removeprefix("swcli/"): wheel.read(name) for name in wheel.namelist()
                   if name.startswith("swcli/") and not name.endswith("/")}
    observed = {path.relative_to(prefix).as_posix() for path in prefix.rglob("*")
                if path.is_file() and "__pycache__" not in path.parts}
    require(payload and observed == set(payload), "installed SWCLI inventory differs from wheel")
    for name, content in payload.items():
        require((prefix/name).read_bytes() == content, "installed SWCLI bytes differ: "+name)
    require(digest(Path(__file__)) == data["files"]["verify-assembly-mates-public.py"],
            "runner source differs from packet")
    return len(payload)


def exact_docs(result, expected):
    docs = result["documents"]
    require(result["ok"] is True and result["count"] == len(docs) == len(expected),
            "document catalog count differs")
    by_id = {doc["document_id"]: doc for doc in docs}
    require(set(by_id) == set(expected), "open document catalog identity differs")
    for doc_id, prior in expected.items():
        actual = by_id[doc_id]
        require(all(actual[k] == prior[k] for k in ("path", "type", "update_stamp"))
                and actual["modified"] is False, "catalog state drifted")
    return by_id


def verify_mates(value, assembly, source, *, case):
    require(value["ok"] is True and value["action"] == OPERATION
            and value["document"]["document_id"] == assembly["document_id"]
            and value["document"]["path"] == assembly["path"]
            and value["update_stamp"] == assembly["update_stamp"]
            and value["session_id"] == "assembly-mate-public", "mate read ID, stamp or session differs")
    gate = value["read_gate"]
    require(gate["identity"] == "assembly-mate-group" and gate["component_relationships_verified"] is True
            and gate["write_authorized"] is False, "mate read proof flags differ")
    names = (["coincident-aligned-component-1", "coincident-aligned-component-2"] if case == "two-mates"
             else ["component-1"])
    state = gate["assembly"]
    require(state["path"] == assembly["path"] and state["update_stamp"] == assembly["update_stamp"],
            "native ASM proof differs from the opened document")
    require([row["component_name"] for row in gate["sources"]] == names, "actual source instance inventory differs")
    for row in gate["sources"]:
        require(row["document"]["path"] == source["path"], "actual component refers to a different PRT")
    for doc in [state, *(row["document"] for row in gate["sources"])]:
        require(doc["readonly"] is True and doc["modified"] is doc["view_only"] is False
                and doc["configuration"] == CONFIGURATIONS[case], "actual SOLIDWORKS open/state flags differ")
    expected = {"coincident": (2,"plane"), "concentric": (0,"cylinder")} if case == "two-mates" else {}
    mates = value["mates"]
    require(set(mate["kind"] for mate in mates) == set(expected) and len(mates) == len(expected)
            and len({mate["mate_id"] for mate in mates}) == len(expected), "fixed fixture mate inventory differs")
    for mate in mates:
        index, surface = expected[mate["kind"]]
        require(mate["alignment"] == "aligned" and mate["endpoints"] == [
            dict(component_name=name, face_index=index, surface_kind=surface) for name in names],
            "fixed fixture mate endpoints differ")
    return dict(open_state=gate, mates=mates)


class Run:
    def __init__(self, output, data, args):
        self.output, self.data, self.args = output, data, args
        self.started = time.monotonic()
        self.report = dict(success=False, first_error=None, cleanup_errors=[], requests={}, case=args.case,
                           packet_sha=args.packet_sha, source_commit=data["source_commit"],
                           assembly_write_authorized=data.get("write_authorized", False))
        self.endpoint = None
        self.proxy = None
        self.planned = {}

    def remaining(self):
        now = time.monotonic()
        seconds = min(self.started+1800, self.args.outer_stop)-now
        require(seconds > 0 and not (self.output.parent/"supervisor-stop.json").exists(), "group stopped or expired")
        return seconds

    def cli(self,label, argv, *, expected=0, operation=None, wire=None):
        directory = self.output/label
        directory.mkdir()
        request_id = str(uuid.uuid4())
        if operation is not None:
            self.planned[request_id] = (operation, wire)
        endpoint = self.proxy.endpoint if operation is not None else self.endpoint
        command = [sys.executable, "-I", "-m", "swcli", "--endpoint", endpoint,
                   "--session", "assembly-mate-public", "--request-id", request_id,
                   "--request-timeout", str(min(600,self.remaining())), *argv, "--json"]
        durable(directory/"intent.json", dict(argv=command, request_id=request_id, operation=operation))
        self.report["requests"][label] = request_id
        try:
            done = subprocess.run(command, capture_output=True, timeout=min(610,self.remaining()))
        except subprocess.TimeoutExpired as error:
            (directory/"stdout.bin").write_bytes(error.stdout or b"")
            (directory/"stderr.bin").write_bytes(error.stderr or b"")
            durable(directory/"exit.json", dict(exit=None, unknown=True))
            raise
        (directory/"stdout.bin").write_bytes(done.stdout)
        (directory/"stderr.bin").write_bytes(done.stderr)
        durable(directory/"exit.json", dict(exit=done.returncode, unknown=False))
        value = json.loads(done.stdout)
        if done.returncode != expected:
            fault = value.get("error", {})
            if self.report["first_error"] is None:
                first_error = dict(label=label, cli_exit=done.returncode, native_error=fault)
                if isinstance(value.get("mutation"), dict):
                    first_error["mutation"] = value["mutation"]
                self.report["first_error"] = first_error
            raise RuntimeError(f"{label} returned {fault!r} with exit {done.returncode}")
        if operation is not None:
            require(value.get("action") == operation and value.get("request_id") == request_id
                    and value.get("ok") is (expected == 0), "CLI result identity or status differs")
        return value

    def authorize(self, request):
        operation, wire = self.planned.pop(request.get("request_id"), (None, None))
        require(operation is not None and request.get("operation") == operation
                and request.get("session_id") == "assembly-mate-public"
                and type(request.get("timeout_ms")) is int and 0 < request["timeout_ms"] <= 600000,
                "undeclared or mismatched public wire request")
        require(wire is None or all(request.get(key) == value for key, value in wire.items()),
                "public write parameters or context differ from the fixed fixture intent")

    def open(self,label,path,kind):
        args = ["document","open",str(path),"--read-only"]
        value = self.cli(label,args,operation="document.open")
        doc = value["document"]
        require(value["read_only"] is True and value["api_errors"] == 0
                and str(path).casefold() == doc["path"].casefold() and doc["type"] == kind
                and doc["modified"] is False and type(doc["update_stamp"]) is int, "CLI readonly open differs")
        return doc

    def list_mates(self, label, doc, *, stamp=None, expected=0):
        chosen = doc["update_stamp"] if stamp is None else stamp
        return self.cli(label,["assembly","mates","list","--document",doc["document_id"],
                              "--if-update-stamp",str(chosen)],expected=expected,operation=OPERATION)

    def catalog(self,label, docs):
        return exact_docs(self.cli(label,["document","list"],operation="document.list"),
                          {doc["document_id"]:doc for doc in docs})

    def close(self,label,doc):
        value=self.cli(label,["document","close","--document",doc["document_id"]],operation="document.close")
        require(value["closed"] is True and value["discard"] is False
                and value["document"]["document_id"] == doc["document_id"], "exact clean close differs")

    def capture_owned_host(self, launched):
        host = self.cli("host-identity", ["daemon", "status"])["result"]["host"]
        require(type(host["process_id"]) is int and host["process_id"] > 0
                and host["owned_by_daemon"] is True and host["platform"] == "windows", "expected owned native host")
        return owned.capture(
            host["process_id"], launched, os.fspath(self.args.expected_image),
            terminate_right=False,
            observe=lambda value: durable(self.output/"cad-os-identity.json", value),
        )

    def read_case(self, fixture):
        asm, prt, *peer_name = CASES[self.args.case]
        source = self.open("open-source",fixture/prt,1)
        assembly = self.open("open-assembly",fixture/asm,2)
        self.report["mate_read"] = verify_mates(self.list_mates("list-mates",assembly),assembly,source,case=self.args.case)
        bad_stamp = self.list_mates("wrong-stamp",assembly,stamp=assembly["update_stamp"]+1,expected=1)
        require(bad_stamp["error"]["type"] == "DocumentUpdateConflict" and "mates" not in bad_stamp,
                "wrong-stamp request did not reject before list")
        if peer_name:
            peer = self.open("open-peer",fixture/peer_name[0],1)
            opened = (source,assembly,peer)
            observed = self.catalog("before-background",opened)
            require(observed[peer["document_id"]]["active"] is True
                    and observed[assembly["document_id"]]["active"] is False, "background negative control unavailable")
            result = self.list_mates("background",assembly,expected=1)
            require(result["error"]["type"] == "AssemblyNotActive" and "mates" not in result,
                    "background request did not reject before list")
            require(self.catalog("after-background",opened) == observed, "background request changed document bindings")
        self.close("close-assembly",assembly)
        if peer_name:
            self.close("close-peer",peer)
        remaining = self.cli("after-close",["document","list"],operation="document.list")
        if remaining["count"]:
            exact_docs(remaining,{source["document_id"]:source})
            self.close("close-source",source)

    def read_configuration_case(self, fixture):
        source = self.open("open-configured-source", fixture / creation.SOURCE, 1)
        path = fixture / PUBLIC_CONFIGURATION_ASSEMBLY
        opened = creation._command(
            self, "open-configured-assembly",
            ["document", "open", str(path), "--read-only", "--configuration", configuration_probe.ORIGINAL],
            "document.open", {"path": str(path), "read_only": True, "configuration": configuration_probe.ORIGINAL},
        )
        doc = opened["document"]
        require(opened["read_only"] is True and opened["api_errors"] == 0 and doc["type"] == 2
                and doc["modified"] is False and creation.same_path(path, doc["path"]), "configured readonly open differs")
        operation = "assembly.mates.configurations"
        def query(label, stamp, expected=0):
            argv = ["assembly", "mates", "configurations", "--document", doc["document_id"],
                    "--if-update-stamp", str(stamp)]
            return self.cli(label, argv, operation=operation, expected=expected, wire={
                "document_id": doc["document_id"], "expected_update_stamp": stamp, "parameters": {},
            })

        matrix = query("configured-mates", doc["update_stamp"])
        verify_configuration_matrix(matrix, doc, str(fixture / creation.SOURCE))
        stale = query("wrong-stamp", doc["update_stamp"] + 1, expected=1)
        require(stale["error"]["type"] == "DocumentUpdateConflict" and "configurations" not in stale,
                "wrong stamp published state or crossed observation boundary")
        self.close("close-configured-assembly", doc)
        creation._close_source_after(self, "configured-remainder", source)
        return matrix

    def execute(self):
        import win32event
        import win32process
        from swcli.host_processes import solidworks_process_ids

        handle = None
        fixture = self.args.fixtures.resolve()
        first = None
        try:
            self.report["installed_package_files"] = check_installation(self.args,self.data)
            self.report["files_before"] = check_fixture(fixture,self.data)
            self.report["native_before"] = solidworks_process_ids()
            require(self.report["native_before"] == [], "active native CAD belongs to another run")
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1",0))
                port = reservation.getsockname()[1]
            self.endpoint = f"127.0.0.1:{port}"
            command = [sys.executable,"-u","-I","-m","swcli","daemon","serve","--host","127.0.0.1",
                       "--port",str(port),"--startup-timeout","120","--tray","off"]
            if self.args.case in WORKER_CASES:
                launcher = self.args.packet.resolve() / "run-assembly-mate-configuration-daemon.py"
                command[3:5] = [str(launcher), str(self.output)]
            durable(self.output/"daemon-intent.json",dict(argv=command,packet_sha=self.args.packet_sha))
            launched = datetime.now(timezone.utc).timestamp()
            with (self.output/"daemon.stdout").open("xb") as stdout, (self.output/"daemon.stderr").open("xb") as stderr:
                daemon = subprocess.Popen(command,stdout=stdout,stderr=stderr,env={**os.environ,"SWCLI_TRACE_NATIVE_CALLS":"1"})
                self.report["daemon_pid"] = daemon.pid
                began = time.monotonic()
                while b'"action": "daemon.serve"' not in (self.output/"daemon.stdout").read_bytes():
                    require(daemon.poll() is None and time.monotonic()-began < 180, "single owned daemon startup failed")
                    self.remaining()
                    time.sleep(.2)
                handle, identity = self.capture_owned_host(launched)
                self.report["host"] = identity
                self.proxy = WireProxy(("127.0.0.1",port),self.output/"wire",authorize=self.authorize)
                self.proxy.start()
                if self.args.case in mutation.CASES:
                    self.report["mutation_evidence"] = mutation.run(self, fixture)
                elif self.args.case in CONFIGURATION_CASES:
                    self.report["configuration_probe"] = configuration_probe.run(self, fixture)
                elif self.args.case == suppression.CASE:
                    self.report["public_suppression"] = suppression.run(self, fixture)
                elif self.data["write_authorized"]:
                    self.report["creation"] = creation.run(self, fixture)
                elif self.args.case == PUBLIC_CONFIGURATION_CASE:
                    self.report["configured_mates"] = self.read_configuration_case(fixture)
                else:
                    self.read_case(fixture)
                self.catalog("closed-catalog",())
                stop = self.cli("daemon-stop",["daemon","stop"])
                require(stop["success"] is True and stop["result"]["stopping"] is True, "daemon stop receipt differs")
                require(win32event.WaitForSingleObject(handle,int(self.remaining()*1000)) == win32event.WAIT_OBJECT_0,
                        "held CAD exit unknown")
                self.report["held_cad_exit"] = win32process.GetExitCodeProcess(handle)
                self.report["daemon_exit"] = daemon.wait(timeout=self.remaining())
                require(self.report["held_cad_exit"] == self.report["daemon_exit"] == 0,
                        "owned CAD or daemon exit differs")
                self.report["native_after"] = solidworks_process_ids()
                require(self.report["native_after"] == [], "owned CAD survived clean stop")
                require(not self.proxy.errors and not self.planned, "wire capture has incomplete requests")
            self.report["files_after"] = check_fixture(fixture,self.data)
            require(self.report["files_before"] == self.report["files_after"], "fixture checksum changed")
            if self.args.case in mutation.CASES:
                mutation.audit_trace(self.output, self.report)
            elif self.args.case in CONFIGURATION_CASES:
                pass  # Direct COM actions are scoped and journaled by the diagnostic.
            elif self.args.case == suppression.CASE:
                suppression.audit_trace(self.output, self.report)
            elif self.data["write_authorized"]:
                creation.audit_trace(self.output, self.report)
            else:
                audit_trace(self.output,self.report)
            self.report["success"] = True
        except BaseException as error:
            first = error
            self.report["first_error"] = self.report["first_error"] or dict(type=type(error).__name__,message=str(error))
        finally:
            if self.args.case in WORKER_CASES and first is not None and handle is not None:
                try:
                    configuration_probe.close_ticket_documents(self, fixture)
                    stop = self.cli("diagnostic-daemon-stop", ["daemon", "stop"])
                    require(stop["success"] is True and stop["result"]["stopping"] is True,
                            "diagnostic daemon stop failed")
                    require(win32event.WaitForSingleObject(handle, int(min(120, self.remaining()) * 1000))
                            == win32event.WAIT_OBJECT_0, "diagnostic CAD exit unknown")
                    self.report["held_cad_exit"] = win32process.GetExitCodeProcess(handle)
                    self.report["daemon_exit"] = daemon.wait(timeout=min(120, self.remaining()))
                    self.report["native_after"] = solidworks_process_ids()
                except Exception as error:
                    self.report["cleanup_errors"].append(dict(type=type(error).__name__, message=str(error)))
            cleanups = [resource.close for resource in (self.proxy,) if resource is not None]
            if handle is not None:
                cleanups.append(handle.Close)
            for cleanup in cleanups:
                try:
                    cleanup()
                except BaseException as error:
                    self.report["cleanup_errors"].append(dict(type=type(error).__name__,message=str(error)))
                    first = first or error
            self.report["success"] = first is None and self.report["success"]
            durable(self.output/"parent-report.json",self.report)
        if first:
            raise first


def audit_trace(output,report):
    lines = (output/"daemon.stderr").read_bytes().splitlines()
    events = []
    for line in lines:
        if line.startswith(b'{"event": "swcli.native-call"'):
            events.append(json.loads(line))
    require(events, "worker native trace is absent")
    require(not any(any(token in row["call"] for token in PROHIBITED) for row in events),
            "trace shows a model write, mate write or save")
    totals = {}
    for label in ("list-mates","wrong-stamp","background"):
        if label not in report["requests"]:
            continue
        request = report["requests"][label]
        calls = [row for row in events if row["request_id"] == request and row["phase"] == "begin"]
        require(not any("ActivateDoc" in row["call"] for row in calls), "mate request called activation")
        getmates = sum(row["stage"] == "assembly-mates" and row["call"] == "GetMates" for row in calls)
        owners = sum(row["call"] == "GetComponent" and row["stage"] == "read" for row in calls)
        expected = ((2,14) if report["case"] == "two-mates" else (1,0)) if label == "list-mates" else (0,0)
        require((getmates,owners) == expected, "exact GetMates/owner count differs: "+label)
        totals[label] = dict(get_mates=getmates,owners=owners,native_call_count=len(calls))
    return totals


def verify_configuration_matrix(value, document, source_path):
    require(value["configuration"] == configuration_probe.ORIGINAL
            and value["document"]["document_id"] == document["document_id"]
            and value["update_stamp"] == document["update_stamp"]
            and value["document"]["modified"] is False, "configured mate document identity differs")
    require(value["configurations"] == [
        {"name": configuration_probe.ORIGINAL, "configuration_id": 0, "suppressed": False},
        {"name": configuration_probe.PEER, "configuration_id": 1, "suppressed": True},
    ], "configured mate suppression matrix differs")
    mate, = value["mates"]
    require(mate["kind"] == "parallel" and mate["name"] == configuration_probe.MATE_NAME
            and mate["alignment"] == "aligned" and mate["endpoints"] == [
                {"component_name": f"coincident-aligned-component-{index}", "face_index": 2, "surface_kind": "plane"}
                for index in (1, 2)
            ], "configured mate endpoints differ")
    gate = value["read_gate"]
    require(gate["write_authorized"] is False and gate["component_relationships_verified"] is True,
            "configured mate read gate differs")
    for row in gate["sources"]:
        require(creation.same_path(row["document"]["path"], source_path), "configured fixture source path differs")
    for observed in (gate["assembly"], *(row["document"] for row in gate["sources"])):
        require(observed["readonly"] is True and observed["view_only"] is observed["modified"] is False,
                "configured observation needs actual clean readonly documents")


def audit_public_configuration(parent, report, result):
    source = result("open-configured-source")["document"]
    assembly = result("open-configured-assembly")
    require(assembly["read_only"] is True, "configured assembly open was not readonly")
    matrix = result("configured-mates")
    verify_configuration_matrix(matrix, assembly["document"], source["path"])
    require(matrix == report["configured_mates"], "configured mate report differs from the wire")
    require(result("wrong-stamp")["error"]["type"] == "DocumentUpdateConflict", "wrong stamp control differs")
    trace = audit_trace(parent, report)
    events = [json.loads(line) for line in (parent / "daemon.stderr").read_bytes().splitlines()
              if line.startswith(b'{"event": "swcli.native-call"')]
    for label, expected in (("configured-mates", 3), ("wrong-stamp", 0)):
        calls = [row["call"] for row in events
                 if row["request_id"] == report["requests"][label] and row["phase"] == "begin"]
        require(calls.count("IsSuppressed2") == expected and "ShowConfiguration2" not in calls,
                "named observation or stale rejection native trace differs")
    return {"configured_mates": matrix, "trace": trace}


def audit(output,data):
    supervisor = read(output/"supervisor-report.json")
    parent = output/"parent"
    report = read(parent/"parent-report.json")
    require(supervisor["parent_exit"] == report["daemon_exit"] == report["held_cad_exit"] == 0
            and supervisor["success"] is report["success"] is True, "raw exit chain is incomplete")
    require(not report["cleanup_errors"] and report["first_error"] is None
            and report["files_before"] == report["files_after"] == data["fixtures"]
            and report["native_before"] == report["native_after"] == [], "fixed fixture or resource result differs")
    receipt=admission_evidence(output,data)
    def result(label):
        value = read(parent/label/"stdout.bin")
        code = read(parent/label/"exit.json")
        expected_failure = label in ("wrong-stamp", "background", "stale-snapshot", "wrong-mate")
        angle_control = data["case"] == "create-angle" and label == "wrong-direction-face"
        expected = 1 if expected_failure or angle_control or (data["case"] == suppression.CASE and label in suppression.NEGATIVES) else 0
        require(code == dict(exit=expected,unknown=False), "CLI exit differs: "+label)
        request_id = report["requests"][label]
        wire = parent/"wire"/request_id
        route = read(wire/"receipt.json")
        request, response = read(wire/"request.bin"), read(wire/"response.bin")
        require(route["forward_attempts"] == 1 and route["request_sha256"] == digest(wire/"request.bin")
                and route["response_sha256"] == digest(wire/"response.bin")
                and request["request_id"] == response["request_id"] == value["request_id"] == request_id
                and response["success"] is (expected == 0), "original public wire exchange differs: "+label)
        if expected == 0:
            require(response["result"] == {key: item for key,item in value.items() if key != "request_id"},
                    "CLI success differs from native daemon reply")
        else:
            require(response["error"]["code"] == value["error"]["type"], "CLI failure differs from daemon")
        return value
    if data["case"] in mutation.CASES:
        facts = mutation.audit(parent, report, data, result)
        facts["trace"] = mutation.audit_trace(parent, report)
    elif data["case"] in CONFIGURATION_CASES:
        facts = configuration_probe.audit(parent, report, data, result)
    elif data["case"] == suppression.CASE:
        facts = {"public_suppression": suppression.audit(parent, report, result)}
    elif data["case"] == PUBLIC_CONFIGURATION_CASE:
        facts = audit_public_configuration(parent, report, result)
    elif data["write_authorized"]:
        facts = creation.audit(parent, report, data, result)
        facts["trace"] = creation.audit_trace(parent, report)
    else:
        facts = audit_readonly(parent, report, data, result)
    hashes = {file.relative_to(output).as_posix():digest(file) for file in sorted(output.rglob("*"))
              if file.is_file() and file.name != "offline-audit.json"}
    return dict(status="public-diagnostic-pass",case=data["case"],source_commit=data["source_commit"],
                real_exits=dict(parent=supervisor["parent_exit"],daemon=report["daemon_exit"],held_cad=report["held_cad_exit"]),
                admission=receipt, original_sha256=hashes, **facts)


def audit_readonly(parent, report, data, result):
    assembly, source = result("open-assembly")["document"], result("open-source")["document"]
    require(verify_mates(result("list-mates"), assembly, source, case=data["case"]) == report["mate_read"],
            "mirrored raw list receipt differs")
    require(result("wrong-stamp")["error"]["type"] == "DocumentUpdateConflict", "wrong-stamp control differs")
    for label, expected_stamp in (("list-mates",assembly["update_stamp"]), ("wrong-stamp",assembly["update_stamp"]+1)):
        request = read(parent/"wire"/report["requests"][label]/"request.bin")
        require(request["operation"] == OPERATION and request["parameters"] == {}
                and request["document_id"] == assembly["document_id"]
                and request["expected_update_stamp"] == expected_stamp, "raw mate request context differs")
    for label in ("open-assembly","open-source"):
        opened = result(label)
        request = read(parent/"wire"/report["requests"][label]/"request.bin")
        require(request["operation"] == "document.open" and request["parameters"]["read_only"] is True
                and opened["read_only"] is True and opened["api_errors"] == 0, "readonly CLI open receipt differs")
    if data["case"] == "two-mates":
        require(result("background")["error"]["type"] == "AssemblyNotActive"
                and result("before-background")["documents"] == result("after-background")["documents"],
                "background control differs")
    return dict(read=report["mate_read"], trace=audit_trace(parent,report))


def audit_ticket(root, data, packet_sha):
    def optional(path):
        return read(path) if path.is_file() else {}

    bootstrap = optional(root/"bootstrap-exit.json")
    supervisor = optional(root/"output/supervisor-report.json")
    parent = optional(root/"output/parent/parent-report.json")
    audit_error = optional(root/"output/supervisor-audit-error.json")
    for receipt in (bootstrap,supervisor,parent):
        if receipt:
            require(receipt["packet_sha"] == packet_sha and receipt["case"] == data["case"],
                    "original exit receipt belongs to another ticket")
    if bootstrap.get("exit") == bootstrap.get("supervisor_exit") == 0:
        receipt = audit_admission(root/"output",data) if data.get("admission_only") else audit(root/"output",data)
        receipt["real_exits"].update(bootstrap=bootstrap["exit"],supervisor=bootstrap["supervisor_exit"])
        receipt["bootstrap_receipt_sha256"] = digest(root/"bootstrap-exit.json")
        return 0,receipt
    paths = [path for path in root.iterdir() if path.is_file()] if root.is_dir() else []
    paths += [path for path in (root/"output").rglob("*") if path.is_file()]
    return 1 if bootstrap else 2,dict(
        status="recorded-failure" if bootstrap else "incomplete-originals",
        source_commit=data["source_commit"],case=data["case"],
        first_error=(parent.get("first_error") or supervisor.get("first_error")
                     or audit_error.get("first_error") or bootstrap.get("first_error")),
        real_exits=dict(bootstrap=bootstrap.get("exit"),supervisor=bootstrap.get("supervisor_exit"),
                        parent=supervisor.get("parent_exit"),daemon=parent.get("daemon_exit"),
                        held_cad=parent.get("held_cad_exit")),
        original_sha256={path.relative_to(root).as_posix():digest(path) for path in sorted(paths)},
    )


def child_first_error(root, exit_code):
    for name in ("admission-error.json", "parent-report.json"):
        path = root/"parent"/name
        if path.is_file():
            try:
                failure = read(path).get("first_error")
            except (ValueError, AttributeError):
                continue  # The original partial record remains beside the raw stderr.
            if failure:
                return failure
    stderr = (root/"parent.stderr").read_bytes()
    return dict(type="ParentExit", message=f"parent exited {exit_code}",
                stderr_tail=stderr[-4096:].decode("utf-8", errors="replace"))


def admission_evidence(root, data):
    report = read(root/"supervisor-report.json")
    receipt = read(root/"parent/admission-receipt.json")
    admitted = read(root/"admitted-parent.json")
    observed = read(root/"parent-os-identity.json")
    require(report["success"] is True and report["parent_exit"] == 0
            and report["admission"] == receipt
            and receipt["packet_sha"] == admitted["packet_sha"] == report["packet_sha"]
            and receipt["worker_pid"] == admitted["child_pid"] == receipt["spawned_pid"] == observed["observed_identity"]["pid"]
            and receipt["parent_pid"] == admitted["parent_pid"]
            and receipt["session"] == admitted["session"] == 1
            and receipt["process_image_sha256"] == data["python"]["sha256"]
            and admitted["ticket"] == data["ticket"] and admitted["admission_only"] is data["admission_only"]
            and observed["image_path_identity"]["samefile"] is True
            and observed["image_path_identity"]["recorded_file_ids_match"] is True,
            "direct installed-worker admission evidence differs")
    return receipt


def audit_admission(root, data):
    receipt = admission_evidence(root,data)
    report = read(root/"supervisor-report.json")
    result = read(root/"parent/no-cad-result.json")
    require(data["admission_only"] is True and result == dict(success=True, cad_calls=0, com_calls=0)
            and not (root/"parent/daemon-intent.json").exists(), "zero-CAD admission evidence differs")
    return dict(status="no-cad-admission-pass",case=data["case"],source_commit=data["source_commit"],
                real_exits=dict(parent=report["parent_exit"],daemon=None,held_cad=None),
                admission=receipt,result=result)


def supervise(args,data):
    root=args.output
    root.mkdir(parents=True,exist_ok=False)
    report=dict(success=False,parent_exit=None,first_error=None,packet_sha=args.packet_sha,case=args.case)
    started=time.monotonic()
    executable,environment=worker_python()
    require(os.path.samefile(executable,data["python"]["path"]) and digest(executable)==data["python"]["sha256"],
            "direct worker executable differs from the pinned base Python")
    session=console_session(os.getpid())
    command=[sys.executable,"-I","-B",str(Path(__file__).resolve()),"parent",*args.forward]
    durable(root/"supervisor-intent.json",dict(argv=command,packet_sha=args.packet_sha,
            launch_executable=executable,parent_pid=os.getpid(),parent_prefix=sys.prefix,session=session))
    with (root/"parent.stdout").open("xb") as stdout,(root/"parent.stderr").open("xb") as stderr:
        launched=datetime.now(timezone.utc).timestamp()
        process=subprocess.Popen(command,executable=executable,env=environment,stdin=subprocess.PIPE,
                                 stdout=stdout,stderr=stderr)
        handle=identity=None
        try:
            handle,identity=owned.capture(process.pid,launched,executable,terminate_right=True,
                                          observe=lambda facts: durable(root/"parent-os-identity.json",facts))
            require(console_session(process.pid)==session,"direct worker session differs")
            admission=dict(parent_pid=os.getpid(),parent_prefix=sys.prefix,launch_executable=executable,
                           child_pid=process.pid,session=session,packet_sha=args.packet_sha,
                           ticket=data["ticket"],admission_only=data["admission_only"])
            pending=root/"admitted-parent.pending"
            durable(pending,admission)
            pending.rename(root/"admitted-parent.json")
            process.stdin.write(f"{process.pid}\n".encode("ascii"))
            process.stdin.close()
            while process.poll() is None:
                require(time.monotonic() < min(started+1800,args.outer_stop), "one-group deadline exceeded")
                trace_budget([path for path in (root/"parent/daemon.stderr",) if path.exists()], group_started=started)
                time.sleep(.2)
            report["parent_exit"]=process.returncode
            if process.returncode != 0:
                report["first_error"]=child_first_error(root,process.returncode)
                raise RuntimeError("direct worker did not pass")
            receipt=read(root/"parent/admission-receipt.json")
            verify_worker_receipt(receipt,admission,process.pid)
            require(receipt["packet_sha"] == args.packet_sha and receipt["session"] == session
                    and receipt["process_image_sha256"] == data["python"]["sha256"],
                    "admitted worker receipt differs")
            report["admission"]=receipt
            if not data["admission_only"]:
                final=read(root/"parent/parent-report.json")
                require(not trace_budget([root/"parent/daemon.stderr"], group_started=started)["pending"],
                        "worker native trace still pending at exit")
                require(final["success"] is True, "native parent did not pass")
            report["success"]=True
        except BaseException as first:
            rc=process.poll()
            report["first_error"]=report["first_error"] or (
                child_first_error(root,rc) if rc not in (None,0)
                else dict(type=type(first).__name__,message=str(first)))
            try:
                durable(root/"supervisor-stop.json",report)
            finally:
                if not process.stdin.closed:
                    process.stdin.close()
                if process.poll() is None and handle is not None:
                    owned.terminate(handle,identity)
                try:
                    report["parent_exit"]=process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    report["parent_exit"]=None
        finally:
            if handle is not None:
                handle.Close()
            durable(root/"supervisor-report.json",report)
    if report["success"]:
        try:
            evidence=audit_admission(root,data) if data["admission_only"] else audit(root,data)
            durable(root/"offline-audit.json",evidence)
        except BaseException as error:
            durable(root/"supervisor-audit-error.json",dict(first_error=dict(type=type(error).__name__,message=str(error))))
            return 1
    return 0 if report["success"] else 1


def admit_child(admission, args, data, stream):
    require(admission["packet_sha"] == args.packet_sha and admission["ticket"] == data["ticket"]
            and admission["admission_only"] is data["admission_only"]
            and type(admission["child_pid"]) is int and admission["child_pid"] == os.getpid(),
            "admission belongs to another packet, mode or process")
    require(console_session(os.getpid()) == admission["session"] == console_session(admission["parent_pid"]),
            "worker and supervisor Console identity differs")
    receipt=verify_worker_identity(admission,stream)
    image=receipt["process_image"] or receipt["executable"]
    image_sha=digest(image)
    require(image_sha==data["python"]["sha256"],"worker executable digest differs")
    require(not (args.output/"supervisor-stop.json").exists(), "supervisor withdrew admission")
    receipt.update(packet_sha=args.packet_sha,session=admission["session"],process_image_sha256=image_sha)
    return receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role",choices=("verify","run","parent","audit"))
    parser.add_argument("--case",required=True,choices=CASES)
    parser.add_argument("--packet",required=True,type=Path)
    parser.add_argument("--packet-sha",required=True)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--fixtures",type=Path)
    parser.add_argument("--expected-image",type=Path)
    parser.add_argument("--grant",type=Path)
    parser.add_argument("--outer-stop",type=float)
    args=parser.parse_args()
    args.forward=sys.argv[2:]
    data=plan(args)
    if args.role == "verify":
        print(json.dumps(dict(verified=True,case=args.case,source_commit=data["source_commit"])))
        return 0
    require(args.output is not None, "output directory required")
    if args.role == "audit":
        code,receipt = audit_ticket(args.output,data,args.packet_sha)
        print(json.dumps(receipt,indent=2))
        return code
    require(args.fixtures and args.expected_image and args.grant, "exact Windows runtime inputs required")
    require(args.outer_stop is not None and 0 < args.outer_stop-time.monotonic() <= 1810,
            "exact outer deadline required")
    require_grant(read(args.grant),data,args.packet_sha)
    if args.role == "run":
        require(args.output.resolve() == Path(data["run_root"]).resolve()/"output",
                "fresh exact ticket output path required")
        check_installation(args,data)
        check_fixture(args.fixtures,data)
        return supervise(args,data)
    output=args.output/"parent"
    output.mkdir()
    try:
        gate=args.output/"admitted-parent.json"
        started=time.monotonic()
        while not gate.exists():
            require(time.monotonic()-started < 15 and not (args.output/"supervisor-stop.json").exists(),
                    "exact child was not admitted before CAD")
            time.sleep(.05)
        admission=read(gate)
        receipt=admit_child(admission,args,data,sys.stdin.buffer)
        durable(output/"admission-receipt.json",receipt)
    except BaseException as error:
        durable(output/"admission-error.json",dict(first_error=dict(type=type(error).__name__, message=str(error)),
                packet_sha=args.packet_sha,case=args.case,pid=os.getpid(),ppid=os.getppid()))
        raise
    if data["admission_only"]:
        check_installation(args,data)
        durable(output/"no-cad-result.json",dict(success=True,cad_calls=0,com_calls=0))
        return 0
    Run(output,data,args).execute()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
