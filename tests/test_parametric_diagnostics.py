from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from jsonschema import Draft202012Validator

from swcli.cli import build_parser, _typed_operation
from swcli.hosts import windows_parametric as host
from swcli.hosts.windows_documents import _diagnose_features
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import _PARAMETRIC, DIAGNOSTICS
from swcli.sdk._generated import DocumentOperations


class ParametricDiagnosticsTests(unittest.TestCase):
    def test_diagnose_scope_in_help_and_capabilities(self):
        out = StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as exit_info:
            build_parser().parse_args(["document", "diagnose", "--help"])
        self.assertEqual(exit_info.exception.code, 0)
        help_text = " ".join(out.getvalue().split())
        self.assertIn("Assembly interference is not checked", help_text)
        self.assertIn("incomplete scan", help_text)

        from swcli.daemon.server import WorkerManager
        from swcli.mcp import DaemonBridge
        from swcli import PROTOCOL_VERSION

        manager = Mock()
        manager.health.return_value = {}
        def capabilities(operation, parameters, **kwargs):
            self.assertEqual(operation, "daemon.capabilities")
            return dict(api_version=PROTOCOL_VERSION, request_id="diag-1", success=True,
                        duration_ms=0, result=WorkerManager.capabilities(manager, **parameters))

        with patch("swcli.mcp.call_daemon", side_effect=capabilities):
            reply = DaemonBridge(session_id="diag").call("capabilities", {"operation": "document.diagnose"})
        description = reply["result"]["operation_schemas"]["document.diagnose"]["description"]
        for term in ("diagnostics.healthy", "diagnostics.truncated", "needs_rebuild", "assembly interference"):
            self.assertIn(term, description)

    def test_assembly_scope_in_text_only(self):
        from swcli.cli import _print_action_result
        for kind, truncated in ((1, False), (2, False), (2, True), (3, False)):
            payload = dict(ok=True, action="document.diagnose", document={"type": kind}, needs_rebuild=0,
                           diagnostics=dict(healthy=True, issues=[], issue_count=0, scanned_feature_count=4,
                                            truncated=truncated, limit=4))
            text, raw = StringIO(), StringIO()
            with redirect_stdout(text):
                _print_action_result(payload, False)
            self.assertIn("Feature scan incomplete" if truncated else "Feature scan healthy", text.getvalue())
            self.assertEqual("Assembly interference was not checked" in text.getvalue(), kind == 2)
            self.assertEqual("assembly scan-preflight" in text.getvalue(), kind == 2)
            with redirect_stdout(raw):
                _print_action_result(payload, True)
            self.assertEqual(json.loads(raw.getvalue()), payload)

    def test_cli_opt_in(self):
        parser = build_parser()
        for flags, expected in [([], {}), (["--parametric"], {"parametric": True})]:
            op, args, *_ = _typed_operation(parser.parse_args(["document", "diagnose", *flags]))
            self.assertEqual(op, "document.diagnose")
            self.assertEqual(args, dict(max_features=500, **expected))
            validate_operation_request(op, args)

    def test_text_output_and_wrong_flag_type(self):
        from swcli.cli import _print_action_result
        frame = dict(configuration="A", scope="rolled_back", update_stamp=7,
                     equations=[dict(index=0, expression='"宽"=12', value=12)], features=[])
        with patch("builtins.print") as output:
            _print_action_result(dict(ok=True, action="document.diagnose", parametric=frame), False)
        self.assertIn("rolled_back", str(output.call_args_list))
        self.assertIn("宽", str(output.call_args_list))
        with self.assertRaises(ValueError):
            validate_operation_request("document.diagnose", {"parametric": 1})

    def test_error_pair_captured_before_parametric_details(self):
        client = SimpleNamespace(VARIANT=lambda vt, value: SimpleNamespace(value=value))
        modules = {"pythoncom": SimpleNamespace(VT_BYREF=16384, VT_BOOL=11),
                   "win32com": SimpleNamespace(client=client), "win32com.client": client}
        state = {"code": 71, "warning": False}
        calls = []

        def error(flag):
            calls.append("error")
            flag.value = state["warning"]
            return state["code"]

        def details(feature, index):
            calls.append("details")
            state.update(code=1, warning=True)
            return {"index": index}

        feature = SimpleNamespace(Name="L", GetTypeName2="BlendCut", GetErrorCode2=error, GetNextFeature=None)
        doc = SimpleNamespace(FirstFeature=feature)
        observations = []
        with patch.dict("sys.modules", modules), patch.object(host, "observe_feature", side_effect=details):
            report = _diagnose_features(doc, 1, observations=observations)
            later = _diagnose_features(doc, 1)
        self.assertEqual(calls, ["error", "details", "error"])
        self.assertEqual(observations, [{"index": 0}])
        self.assertEqual([(r["issues"][0]["code"], r["issues"][0]["severity"])
                          for r in (report, later)], [(71, "error"), (1, "warning")])

    def test_named_feature_errors_and_cli(self):
        from swcli.cli import _print_action_result
        def feature(code, warning, following):
            def report(flag):
                flag.value = warning
                return code
            return SimpleNamespace(GetErrorCode2=report, GetNextFeature=following,
                                   Name="切除放样", GetTypeName2="BlendCut")

        client = SimpleNamespace(VARIANT=lambda vt, value: SimpleNamespace(value=value))
        modules = {"pythoncom": SimpleNamespace(VT_BYREF=16384, VT_BOOL=11),
                   "win32com": SimpleNamespace(client=client), "win32com.client": client}
        doc = SimpleNamespace(FirstFeature=feature(71, False, feature(1, True, feature(9876, False, None))))
        with patch.dict("sys.modules", modules):
            report = _diagnose_features(doc, 10)
            partial = _diagnose_features(doc, 1)
        self.assertFalse(report["healthy"])
        self.assertEqual([(r["code"], r.get("code_name"), r["severity"]) for r in report["issues"]],
                         [(71, "swFeatureErrorCutNotIntersectModel", "error"),
                          (1, "swFeatureErrorUnknown", "warning"), (9876, None, "error")])
        check = Draft202012Validator(DIAGNOSTICS)
        check.validate(report)
        with patch("builtins.print") as output:
            _print_action_result(dict(ok=True, action="document.diagnose", needs_rebuild=0,
                                      diagnostics=partial), False)
        self.assertIn("incomplete", str(output.call_args_list))
        self.assertIn("swFeatureErrorCutNotIntersectModel", str(output.call_args_list))
        report["issues"][0]["code_name"] = "swFeatureErrorUnknown"
        self.assertFalse(check.is_valid(report))
        del report["issues"][0]["code_name"]
        check.validate(report)

    def test_sdk(self):
        client = Mock()
        DocumentOperations(client).diagnose(parametric=True, document_id="d", expected_update_stamp=4)
        client._execute.assert_called_once_with("document.diagnose", {"parametric": True},
                                                request_id=None, document_id="d", expected_update_stamp=4)

    def test_rolled_back_and_suppressed_are_distinct(self):
        for rolled, suppressed in [(True, False), (False, True)]:
            obj = SimpleNamespace(Name="引导", GetTypeName2="3DProfileFeature",
                                  IsRolledBack=rolled, IsSuppressed=suppressed)
            row = host.observe_feature(obj, 0)
            self.assertNotIn("equation_curves", row)
            self.assertEqual(row["suppressed"], suppressed)
            self.assertEqual(row["rolled_back"], rolled)

    def test_unknown_flags_fail(self):
        with self.assertRaises(ValueError):
            host.observe_feature(SimpleNamespace(Name="a", GetTypeName2="a", IsRolledBack=None), 0)

    def test_scope_and_stale_state(self):
        doc = SimpleNamespace(ConfigurationManager=SimpleNamespace(ActiveConfiguration=SimpleNamespace(Name="A")),
                              GetUpdateStamp=7, GetSaveFlag=False, GetEquationMgr=SimpleNamespace(GetCount=0))
        before = host.state(doc)
        row = dict(index=0, name="草图", kind="3DProfileFeature", rolled_back=True, suppressed=False)
        for items, truncated, scope in [([], False, "tree_end"), ([row], False, "rolled_back"),
                                        ([row], True, "truncated")]:
            frame = host.snapshot(doc, before, items, truncated)
            Draft202012Validator(_PARAMETRIC).validate(frame)
            self.assertEqual(frame["scope"], scope)
            self.assertEqual(frame["first_rolled_back_index"], 0 if items else None)
        for stale in [("B", 7, False), ("A", 8, False), ("A", 7, True)]:
            with self.assertRaises(ValueError):
                host.snapshot(doc, stale, [], False)

    def test_spline_endpoints_independent_of_expression_range(self):
        segment = Mock()
        segment.GetID = [1, 2]
        segment.GetLength = .012
        segment.GetCurve.Evaluate2.side_effect = lambda u, order: ((u - 2) * .003, 0., 0., 99)
        params = (True, '"宽"*t', "0", "0", 0., 0., False, 0., 0., 0., False, True)
        with patch.dict("sys.modules", {"pythoncom": Mock()}), patch.object(
                host, "_outputs", side_effect=[params, (True, 2., 6., False, False)]):
            curve = host.spline_parameters(segment)
        self.assertEqual(curve["domain_quartiles_m"], [[.003 * i, 0., 0.] for i in (1, 2, 3)])
        self.assertEqual(curve["parameter_range"], [0., 0.])
        self.assertEqual(curve["endpoints_m"][1], [.012, 0., 0.])

    def test_bad_numeric_readings(self):
        for value in (True, None, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                host._numbers([value], 1)
