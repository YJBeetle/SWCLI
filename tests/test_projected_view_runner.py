"""Portable runner controls. Does not execute the Windows-only main or CAD."""
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as Obj
from unittest import TestCase, mock

from swcli import cli, projected_view as contract
from swcli.result_schemas import validate_operation_result
import test_projected_view

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci/verify-projected-view-public.py"
spec = importlib.util.spec_from_file_location("v21_phase", SCRIPT)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class PhaseRunner(TestCase):
    def fixture(self):
        f = test_projected_view.ProjectedView()
        f.setUp()
        self.addCleanup(f.doCleanups)
        return f

    def test_cli_translation_all_surfaces_have_explicit_context(self):
        f = self.fixture()
        for op in contract.OPERATIONS:
            p = dict(f.params, **(f.ticket() if op == contract.CREATE else {}))
            args = cli.build_parser().parse_args(runner.cli_args(op,p,f.ctx))
            self.assertEqual(cli._typed_operation(args),
                (op,p,True,f.ctx["document_id"],7,f.ctx["lease_id"]))

    def test_writer_reader_script_drives_actual_product_handlers(self):
        f = self.fixture()
        report = dict(phase="writer", phase_completed=False, receipts=[], surface="sdk", projection="third-angle",
            product_sha="a"*40, wheel_sha256="b"*64, runner_pid=-1, session="writer",
            source_path=str(f.source), drawing_path=str(f.file))
        args = Obj(phase="writer",source_document=f.source_entry.document_id,document=f.entry.document_id,
            stamp=7,lease=f.ctx["lease_id"],source_path=f.source,drawing_path=f.file,projection="third-angle")
        calls=[]
        def invoke(label, op, p, ctx, *, expected=True):
            calls.append((label,op))
            if op == "document.inspect":
                self.assertEqual(ctx, dict(document_id=f.source_entry.document_id))
                return dict(document=f.docs.describe(f.source_entry, session_id="v21"))
            if op == "document.save":
                f.doc.GetSaveFlag = False
                f.file.write_bytes(b"synthetic-saved-projected")
                return dict(api_saved=True,save_errors=0,save_warnings=0,
                            document=dict(modified=True,update_stamp=7,path=str(f.file),document_id=args.document),
                            document_after=dict(modified=False,update_stamp=8,path=str(f.file)))
            if label == "saved-inspection":
                self.assertEqual(ctx["expected_update_stamp"], 8)
            result=f.call(op,**{k:v for k,v in p.items() if k!="source_document_id"})
            self.assertIs(result["ok"],expected,result)
            return result
        runner.run_phase(args,report,invoke)
        self.assertTrue(report["phase_completed"])
        self.assertEqual([label for label,_ in calls], ["old-inspection","inspection","source-identity","stale-refused","create",
                                                       "repeat-refused","save","saved-inspection"])
        f.native_create.assert_called_once()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"writer.json"
            path.write_text(json.dumps(report),encoding="utf-8")
            args.phase,args.surface,args.writer_report="reader","sdk",path
            args.product_sha,args.wheel_sha256,args.session="a"*40,"b"*64,"reader"
            f.doc.IsOpenedReadOnly=True
            fresh=dict(phase_completed=False)
            runner.run_phase(args,fresh,invoke)
            self.assertTrue(fresh["phase_completed"])
            self.assertEqual(fresh["reopened_frame"],report["saved_frame"])
            f.file.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"files changed"):
                runner.run_phase(args,{},invoke)

    def test_writer_rejects_hashes_of_files_unrelated_to_document_ids(self):
        f = self.fixture()
        def invoke(label, op, p, ctx, **kw):
            if op == "document.inspect":
                return dict(document=f.docs.describe(f.source_entry, session_id="v21"))
            self.assertEqual(op, contract.INSPECT)
            return f.call()
        for source_path, drawing_path in ((f.file, f.file), (f.source, f.source)):
            args = Obj(phase="writer", source_document=f.source_entry.document_id, document=f.entry.document_id,
                stamp=7, lease=f.ctx["lease_id"], source_path=source_path, drawing_path=drawing_path,
                projection="third-angle")
            with self.assertRaisesRegex(ValueError, "fingerprinted file"):
                runner.run_phase(args, {}, invoke)
        f.native_create.assert_not_called()
        f.select_mock.assert_not_called()

    def test_runner_refuses_claiming_fresh_reader_from_same_session(self):
        f=self.fixture()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"writer.json"
            prior=dict(phase_completed=True,phase="writer",surface="mcp",projection="first-angle",
                       product_sha="a"*40,wheel_sha256="b"*64,runner_pid=-1,session="same")
            path.write_text(json.dumps(prior),encoding="utf-8")
            args=Obj(phase="reader",source_document=f.source_entry.document_id,document=f.entry.document_id,
                stamp=7,lease=f.ctx["lease_id"],source_path=f.source,drawing_path=f.file,projection="first-angle",
                writer_report=path,surface="mcp",product_sha="a"*40,wheel_sha256="b"*64,session="same")
            never=mock.Mock(side_effect=AssertionError("reader must stop before public calls"))
            with self.assertRaisesRegex(ValueError,"distinct process/session"):
                runner.run_phase(args,{},never)
            never.assert_not_called()

    def test_surface_cli_preserves_response_and_checks_failure_boundary(self):
        f=self.fixture()
        p=dict(f.params,**f.ticket())
        result=f.call(contract.CREATE,**{k:v for k,v in p.items() if k!="source_document_id"})
        args=Obj(endpoint="tcp://127.0.0.1:17383",session="v21",surface="cli")
        report=dict(receipts=[])
        surface=runner.Surface(args,report)
        completed=Obj(returncode=0,stdout=json.dumps(dict(result,request_id="recorded")),stderr="")
        with mock.patch.object(runner.subprocess,"run",return_value=completed) as process:
            actual=surface.call("create",contract.CREATE,p,f.ctx)
        self.assertEqual(actual,result)
        self.assertEqual(report["receipts"][0]["surface"],"cli")
        self.assertIn("projected-view",process.call_args.args[0])

    def test_nonwindows_main_does_not_connect_or_create_evidence(self):
        f=self.fixture()
        output=f.file.parent/"report.json"
        argv=["v21", "--phase","writer","--surface","sdk","--projection","third-angle",
            "--endpoint","tcp://127.0.0.1:17383","--session","v21","--document",f.ctx["document_id"],
            "--source-document",f.params["source_document_id"],"--lease",f.ctx["lease_id"],"--stamp","7",
            "--product-sha","a"*40,"--wheel-sha256","b"*64,"--drawing-path",str(f.file),
            "--source-path",str(f.source),"--output",str(output),"--ack-isolated-native"]
        with mock.patch.object(runner.sys,"argv",argv),mock.patch.object(runner.sys,"platform","darwin"), \
             mock.patch.object(runner,"Surface") as connect:
            with self.assertRaisesRegex(ValueError,"Windows x64"):
                runner.main()
            connect.assert_not_called()
        self.assertFalse(output.exists())
