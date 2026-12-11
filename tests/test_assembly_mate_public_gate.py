"""Offline controls for the installed-wheel acceptance packet."""
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest import mock


RUNNER = Path(__file__).resolve().parents[1]/"scripts/ci/verify-assembly-mates-public.py"
SPEC = importlib.util.spec_from_file_location("assembly_mates_public_packet",RUNNER)
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


class PacketTests(unittest.TestCase):
    def mock_result(self, case, configuration):
        assembly = dict(document_id="d-aaaaaa",path=gate.CASES[case][0],update_stamp=12)
        source = dict(document_id="d-bbbbbb",path=gate.CASES[case][1],update_stamp=10)
        stem = Path(source["path"]).stem
        names = ["component-1"] if case == "zero-mates" else [f"{stem}-1", f"{stem}-2"]
        def state(doc):
            return dict(path=doc["path"],configuration=configuration,update_stamp=doc["update_stamp"],
                        readonly=True,modified=False,view_only=False)
        mates = []
        expected = {
            "two-mates": (("coincident", 2, "plane", "aligned"), ("concentric", 0, "cylinder", "aligned")),
            "anti-coincident": (("coincident", 2, "plane", "anti-aligned"),),
            "zero-mates": (),
        }
        for kind, face, surface, alignment in expected[case]:
            mates.append(dict(kind=kind,alignment=alignment,mate_id="am-"+str(face)*64,
                              endpoints=[dict(component_name=name,face_index=face,surface_kind=surface)
                                         for name in names]))
        value = dict(ok=True,action=gate.OPERATION,document=assembly,update_stamp=12,
                     session_id="assembly-mate-public",mates=mates,
                     read_gate=dict(identity="assembly-mate-group",component_relationships_verified=True,
                                    write_authorized=False,assembly=state(assembly),
                                    sources=[dict(component_name=name,document=state(source)) for name in names]))
        return value,assembly,source

    def test_owned_host_capture_persists_path_as_json_string(self):
        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            image = output/"SLDWORKS.exe"
            args = SimpleNamespace(case="two-mates", packet_sha="a"*64, expected_image=image)
            run = gate.Run(output, {"source_commit": "b"*40}, args)
            host = {"process_id": 123, "owned_by_daemon": True, "platform": "windows"}
            handle = object()
            identity = {"pid": host["process_id"]}

            def capture(pid, launched, expected_image, *, terminate_right, observe):
                self.assertEqual((pid, launched), (host["process_id"], 10.0))
                self.assertIs(terminate_right, False)
                observe({"expected_image": expected_image, "observed_identity": identity})
                return handle, identity

            with mock.patch.object(run, "cli", return_value={"result": {"host": host}}), \
                 mock.patch.object(gate.owned, "capture", side_effect=capture):
                self.assertEqual(run.capture_owned_host(10.0), (handle, identity))
            self.assertEqual(gate.read(output/"cad-os-identity.json"),
                             {"expected_image": str(image), "observed_identity": identity})

    def test_distinct_frozen_configuration_names_and_native_state(self):
        for case, configuration in (("two-mates","Default"),("zero-mates","默认"),("anti-coincident","Default")):
            with self.subTest(case=case):
                value,assembly,source = self.mock_result(case,configuration)
                self.assertEqual(gate.verify_mates(value,assembly,source,case=case)["mates"],value["mates"])
                value["read_gate"]["sources"][0]["document"]["readonly"] = False
                with self.assertRaisesRegex(RuntimeError,"actual SOLIDWORKS open/state flags"):
                    gate.verify_mates(value,assembly,source,case=case)
                other = "默认" if configuration == "Default" else "Default"
                bad,assembly,source = self.mock_result(case,other)
                with self.assertRaisesRegex(RuntimeError,"actual SOLIDWORKS open/state flags"):
                    gate.verify_mates(bad,assembly,source,case=case)

    def test_anti_fixture_rejects_aligned_or_mismatched_endpoint_readback(self):
        case = "anti-coincident"
        value, assembly, source = self.mock_result(case, "Default")
        mate = value["mates"][0]
        mate["alignment"] = "aligned"
        with self.assertRaisesRegex(RuntimeError, "fixed fixture mate endpoints differ"):
            gate.verify_mates(value, assembly, source, case=case)
        mate["alignment"] = "anti-aligned"
        mate["endpoints"][1]["face_index"] = 1
        with self.assertRaisesRegex(RuntimeError, "fixed fixture mate endpoints differ"):
            gate.verify_mates(value, assembly, source, case=case)

    def test_frontend_receipt_proves_result_and_fail_closed_stale_stamp(self):
        success = dict(request_id="read", success=True, result={"mates": []})
        presentation = dict(structuredContent=success, isError=False,
                            content=[dict(type="text", text=json.dumps(success))])
        self.assertEqual(gate.check_frontend_reply("mcp", success, "read", negative=False,
                                                  presentation=presentation), {"mates": []})
        with self.assertRaisesRegex(RuntimeError, "MCP presentation differs"):
            gate.check_frontend_reply("mcp", success, "read", negative=False,
                                      presentation=dict(presentation, isError=True))
        with self.assertRaisesRegex(RuntimeError, "response differs"):
            gate.check_frontend_reply("sdk", dict(success, success=1), "read", negative=False)
        refusal = dict(request_id="stale", success=False, error={"code": "DocumentUpdateConflict"})
        self.assertIsNone(gate.check_frontend_reply("sdk", refusal, "stale", negative=True))
        with self.assertRaisesRegex(RuntimeError, "stale stamp did not reject"):
            gate.check_frontend_reply("sdk", dict(refusal, result={"mates": []}), "stale", negative=True)

    def test_owner_trace_counts_physical_reads_once_and_rejects_background_activation(self):
        with TemporaryDirectory() as tmp:
            output=Path(tmp)
            trace=output/"daemon.stderr"
            def event(stage,call,request="observed"):
                return dict(event="swcli.native-call",stage=stage,call=call,request_id=request,phase="begin")
            events = [event("assembly-mates","GetMates")]*2 + [event("read","GetComponent")]*14
            events += [event("assembly-mates","GetComponent")]*8
            def dump():
                trace.write_text("".join(json.dumps(row)+"\n" for row in events))
            dump()
            report=dict(case="two-mates",requests={"list-mates":"observed","background":"background"})
            self.assertEqual(gate.audit_trace(output,report)["list-mates"]["owners"],14)
            events.append(event("document-activate","SldWorks.ActivateDoc3","background"))
            dump()
            with self.assertRaisesRegex(RuntimeError,"called activation"):
                gate.audit_trace(output,report)
            report = dict(case="anti-coincident", requests={"list-mates": "observed"})
            events = [event("assembly-mates", "GetMates")]*2 + [event("read", "GetComponent")]*10
            dump()
            self.assertEqual(gate.audit_trace(output, report)["list-mates"]["owners"], 10)
            events.pop()
            dump()
            with self.assertRaisesRegex(RuntimeError, "exact GetMates/owner count differs"):
                gate.audit_trace(output, report)

    def test_audit_retains_native_first_error_and_partial_exit_chain(self):
        sha="a"*64
        data=dict(source_commit="b"*40,case="zero-mates")
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            code, result=gate.audit_ticket(root,data,sha)
            self.assertEqual((code,result["status"]),(2,"incomplete-originals"))
            receipts=(
                ("bootstrap-exit.json",dict(exit=1,supervisor_exit=1)),
                ("output/supervisor-report.json",dict(parent_exit=1,first_error=dict(message="wrapper"))),
                ("output/parent/parent-report.json",dict(first_error=dict(message="native first"))),
            )
            for relative, facts in receipts:
                path=root/relative
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(dict(packet_sha=sha,case=data["case"],**facts)))
            code,result=gate.audit_ticket(root,data,sha)
            self.assertEqual(code,1)
            self.assertEqual(result["first_error"],dict(message="native first"))
            self.assertEqual(list(result["real_exits"].values()),[1,1,1,None,None])
            self.assertEqual(len(result["original_sha256"]),3)

    def test_admission_rejects_unbound_packet_mode_pid_and_console_before_pipe(self):
        with TemporaryDirectory() as tmp:
            args=SimpleNamespace(packet_sha="a"*64,output=Path(tmp))
            executable,_=gate.worker_python()
            data=dict(ticket="once",admission_only=True,python=dict(sha256=gate.digest(executable)))
            base=dict(packet_sha=args.packet_sha,ticket="once",admission_only=True,
                      child_pid=os.getpid(),parent_pid=os.getppid(),session=1,
                      parent_prefix=sys.prefix,launch_executable=executable)
            with mock.patch.object(gate,"console_session",return_value=1), \
                 mock.patch.object(sys,"flags",SimpleNamespace(isolated=1)):
                for field, wrong in (("packet_sha","wrong"),("ticket","reused"),("admission_only",False),
                                     ("child_pid",os.getpid()+1),("session",2),("parent_pid",os.getppid()+1)):
                    with self.subTest(field=field):
                        stream=io.BytesIO(f"{os.getpid()}\n".encode())
                        with self.assertRaises(RuntimeError):
                            gate.admit_child(dict(base,**{field:wrong}),args,data,stream)
                with self.assertRaisesRegex(RuntimeError,"launch pipe"):
                    gate.admit_child(base,args,data,io.BytesIO(b"wrong\n"))
                stream=io.BytesIO(f"{os.getpid()}\n".encode())
                self.assertEqual(gate.admit_child(base,args,data,stream)["worker_pid"],os.getpid())
                (args.output/"supervisor-stop.json").touch()
                with self.assertRaisesRegex(RuntimeError,"withdrew admission"):
                    gate.admit_child(base,args,data,io.BytesIO(f"{os.getpid()}\n".encode()))

    def test_parent_nonzero_keeps_admission_first_error_without_native_report(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"parent").mkdir()
            stderr=root/"parent.stderr"
            stderr.write_text("RuntimeError: inside original child")
            report=gate.child_first_error(root,7)
            self.assertEqual(report["message"],"parent exited 7")
            self.assertIn("inside original child",report["stderr_tail"])
            path=root/"parent/admission-error.json"
            path.write_text("{")
            self.assertEqual(gate.child_first_error(root,7),report)
            first=dict(type="RuntimeError",message="original admission failure")
            path.write_text(json.dumps(dict(first_error=first)))
            self.assertEqual(gate.child_first_error(root,7),first)

    def test_qualification_grant_cannot_authorize_cad_or_another_packet(self):
        data=dict(case="two-mates",source_commit="a"*40,admission_only=True)
        sha="b"*64
        grant=dict(authorized=True,write_authorized=False,case=data["case"],
                   source_commit=data["source_commit"],admission_only=True,packet_sha=sha)
        gate.require_grant(grant,data,sha)
        for item in (dict(grant,admission_only=False),dict(grant,authorized=1),
                     dict(grant,write_authorized=True),dict(grant,packet_sha="wrong")):
            with self.assertRaisesRegex(RuntimeError,"exact packet"):
                gate.require_grant(item,data,sha)
