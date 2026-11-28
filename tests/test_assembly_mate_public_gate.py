"""Offline controls for the installed-wheel acceptance packet."""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


RUNNER = Path(__file__).resolve().parents[1]/"scripts/ci/verify-assembly-mates-public.py"
SPEC = importlib.util.spec_from_file_location("assembly_mates_public_packet",RUNNER)
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


class PacketTests(unittest.TestCase):
    def mock_result(self, case, configuration):
        assembly = dict(document_id="d-aaaaaa",path=gate.CASES[case][0],update_stamp=12)
        source = dict(document_id="d-bbbbbb",path=gate.CASES[case][1],update_stamp=10)
        names = (["coincident-aligned-component-1","coincident-aligned-component-2"]
                 if case == "two-mates" else ["component-1"])
        def state(doc):
            return dict(path=doc["path"],configuration=configuration,update_stamp=doc["update_stamp"],
                        readonly=True,modified=False,view_only=False)
        mates = []
        if case == "two-mates":
            for kind, face, surface in (("coincident",2,"plane"),("concentric",0,"cylinder")):
                mates.append(dict(kind=kind,alignment="aligned",mate_id="am-"+str(face)*64,
                                  endpoints=[dict(component_name=name,face_index=face,surface_kind=surface)
                                             for name in names]))
        value = dict(ok=True,action=gate.OPERATION,document=assembly,update_stamp=12,
                     session_id="assembly-mate-public",mates=mates,
                     read_gate=dict(identity="assembly-mate-group",component_relationships_verified=True,
                                    write_authorized=False,assembly=state(assembly),
                                    sources=[dict(component_name=name,document=state(source)) for name in names]))
        return value,assembly,source

    def test_distinct_frozen_configuration_names_and_native_state(self):
        for case, configuration in (("two-mates","Default"),("zero-mates","默认")):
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
