"""Portable tests for the unexecuted installed Windows candidate trial."""
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as Obj
from unittest import TestCase, mock

from swcli import drawing_dimension as d9
import test_drawing_dimension as product

PATH = Path(__file__).resolve().parents[1] / "scripts/ci/verify-drawing-dimension-candidate.py"
spec = importlib.util.spec_from_file_location("d9_candidate_trial", PATH)
trial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)


class D9TrialTests(TestCase):
    def setUp(self):
        self.product = product.D9ProductTests()
        self.product.setUp()
        self.addCleanup(self.product.doCleanups)
        self.request = self.product.request(d9.PREFLIGHT)
        for key in ("operation", "request_id"):
            self.request.pop(key)

    def test_strict_input_refuses_duplicates_nonfinite_and_authority_fields(self):
        for raw in ('{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}'):
            with self.assertRaises(ValueError):
                trial.strict_json(raw)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"request.json"
            path.write_text(json.dumps(self.request),encoding="utf-8")
            self.assertEqual(trial.load_request(path),self.request)
            for change in (dict(native_verified=True),dict(session_id=" "),dict(operation=d9.CREATE)):
                path.write_text(json.dumps(dict(self.request,**change)),encoding="utf-8")
                with self.assertRaises(ValueError):
                    trial.load_request(path)
            path.write_bytes(b" "*16385)
            with self.assertRaises(ValueError):
                trial.load_request(path)

    def test_cli_uses_only_explicit_installed_entry_and_current_session(self):
        args = trial.cli_arguments(self.request,d9.PREFLIGHT,"127.0.0.1:1234","once")
        from swcli.daemon.client import parse_endpoint
        self.assertEqual(parse_endpoint(args[args.index("--endpoint")+1]),("127.0.0.1",1234))
        self.assertEqual(args[1:4],["-IB","-m","swcli"])
        self.assertNotIn("start",args)
        self.assertIn(self.request["session_id"],args)
        self.assertIn(self.request["parameters"]["entity_id"],args)

    def test_trial_replays_three_frontends_without_changing_native_claim(self):
        baseline = self.product.call()
        self.assertTrue(baseline["ok"],baseline)
        refused = self.product.call(d9.CREATE)
        def sdk(operation, parameters, **kwargs):
            result = baseline if operation == d9.PREFLIGHT else refused
            return dict(self.product.reply(operation,result),request_id=kwargs["request_id"])
        def cli(args, **kwargs):
            op = d9.CREATE if "create" in args else d9.PREFLIGHT
            result = refused if op == d9.CREATE else baseline
            return Obj(stdout=json.dumps(dict(result,request_id=args[args.index("--request-id")+1])),stderr="",
                       returncode=1 if op == d9.CREATE else 0)
        report = dict(status="blocked",completed=[],cli_exit_codes={},native_verified=False,full_acceptance_eligible=False)
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(trial.subprocess,"run",side_effect=cli) as command, \
                mock.patch("swcli.sdk.client.call_daemon",side_effect=sdk), mock.patch("swcli.mcp.call_daemon",side_effect=sdk):
            trial.run(self.request,"127.0.0.1:1234",Path(directory),report)
        self.assertEqual(command.call_count,3)
        self.assertEqual(len(report["completed"]),9)
        self.assertEqual(report["status"],"candidate-guards-pass/native-association-blocked")
        self.assertFalse(report["native_verified"])
        self.assertFalse(report["full_acceptance_eligible"])

    def test_bad_cli_receipt_stops_trial_before_another_route(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(trial.subprocess,"run",
                return_value=Obj(stdout='{}',stderr='',returncode=0)) as command:
            with self.assertRaises(ValueError):
                trial.run(self.request,"127.0.0.1:1234",Path(directory),dict(completed=[],cli_exit_codes={}))
            command.assert_called_once()

    def test_trial_rejects_wrong_binding_even_when_preflight_shape_is_valid(self):
        result = self.product.call()
        wrong = dict(result,session_id="other")
        with self.assertRaises(ValueError):
            trial.verify_result(d9.PREFLIGHT,wrong,self.request)

    def test_nonwindows_is_rejected_before_creating_output_or_contacting_daemon(self):
        with mock.patch.object(trial.sys,"platform","linux"), mock.patch.object(trial.Path,"mkdir") as mkdir, \
                mock.patch.object(trial,"run") as run, mock.patch("sys.stderr"):
            with self.assertRaises(SystemExit) as error:
                trial.main(["--request","not-read.json","--output","not-created","--endpoint","127.0.0.1:1234",
                            "--product-sha","b"*40])
        self.assertEqual(error.exception.code,2)
        mkdir.assert_not_called()
        run.assert_not_called()
