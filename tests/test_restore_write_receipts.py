"""Worker postflight faults after an operation returned. No CAD or network."""
import json
from unittest import TestCase, mock

from swcli.daemon import server
from swcli.reply_contracts import CONTRACTS
from swcli.sdk import Client
import test_curve_130 as curve
import test_cut_end_contract as cut
import test_experiments as trial
import test_fillet_edges as fillet
import test_guided_loft as guided
import test_loft_edit as loft
import test_move_face_130 as move
import test_point_distance as point
import test_radial_pattern as radial


class OwnedApp:
    GetProcessID = 1234
    RevisionNumber = "33.5.0"
    ActiveDoc = object()
    entered = False

    @property
    def CommandInProgress(self):
        return self.entered

    @CommandInProgress.setter
    def CommandInProgress(self, value):
        if not value:
            raise RuntimeError(r"C:\temp\snapshot.SLDPRT")
        self.entered = value


class RestoreReceipts(TestCase):
    def worker(self, request, result):
        responses, lifecycle, client = mock.Mock(), mock.Mock(), mock.Mock()
        with mock.patch.dict("sys.modules", {"pythoncom": mock.Mock(), "win32com": mock.Mock(client=client),
                                             "win32com.client": client}), \
                mock.patch.object(server, "acquire_resident_app", return_value=(OwnedApp(), True)), \
                mock.patch.object(server, "wait_windows_host_ready", return_value=0), \
                mock.patch.object(server, "_describe_app", return_value={"process_id": 1234}), \
                mock.patch.object(server, "_wait_for_worker_request", side_effect=[request, None]) as wait, \
                mock.patch.object(server, "execute_operation", return_value=result) as execute:
            server._worker_main(mock.Mock(), responses, lifecycle, False, 120, False)
        wait.assert_called_once()
        execute.assert_called_once()
        self.assertEqual(lifecycle.put.call_args.args[0]["event"], "host-disconnected")
        response = responses.put.call_args.args[0]
        self.assertFalse(response["success"])
        self.assertEqual(response["error"]["code"], "NativeCommandRestoreFailed")
        return response

    def check(self, params, ctx, result, *, session_id=None):
        op = result["action"]
        request = dict(ctx, session_id=session_id or result["session_id"], operation=op, parameters=params, request_id="restore")
        validate = CONTRACTS[op].validate_reply
        original = dict(api_version="swcli/v1", request_id="restore", success=result["ok"], result=result, duration_ms=1)
        if not result["ok"]:
            original["error"] = dict(code=result["error"]["type"], message=result["error"]["message"])
        validate(op, original, request)
        response = self.worker(request, result)
        validate(op, response, request)
        partial = response["result"]
        self.assertFalse(partial["ok"])
        self.assertNotIn("snapshot.SLDPRT", json.dumps(response))
        self.assertFalse({"preview_id", "references", "after", "before", "document"} & partial.keys())
        for key in ("mutation", "attempted", "may_have_changed", "completed", "point_distance", "ticket_consumed",
                    "save_attempted", "api_saved", "copy_attempted", "discarded", "source_unchanged", "loft_edit"):
            if key in result:
                self.assertEqual(partial[key], result[key])
        return response

    def test_move_commit_and_first_error_reach_sdk(self):
        op = move.c.EDIT
        result = move.success(op)
        self.assertTrue(result["mutation"]["committed"])
        for failed in (False, True):
            if failed:
                result.pop("references")
                result.update(ok=False, error=dict(type="ReadbackError", message="first failure"),
                              cleanup_errors=[dict(stage="release", error="not released")])
            response = self.check(move.params(op), move.CTX, result)
            with mock.patch("swcli.sdk.client.call_daemon", return_value=response):
                reply = Client(session_id="move-test").execute(op, move.params(op), request_id="restore", **move.CTX)
            self.assertFalse(reply.ok)
            self.assertTrue(reply.result["mutation"]["committed"])
            if failed:
                self.assertEqual(reply.result["error"]["message"], "first failure")
                self.assertEqual(reply.result["cleanup_errors"], result["cleanup_errors"])
                self.assertEqual(reply.result["error"]["worker_error"]["type"], "NativeCommandRestoreFailed")

    def test_existing_creation_and_edit_receipts(self):
        for op in move.c.OPERATIONS:
            self.check(move.params(op), move.CTX, move.success(op))
        for op in (cut.EDIT, cut.VERIFY):
            self.check(cut.parameters(op), cut.CONTEXT, cut.success(op))
        self.check(fillet.EDIT, fillet.CONTEXT, fillet.result())
        self.check(point.PARAM, point.CTX, point.result())
        self.check(curve.PLAN, curve.api.CTX, curve.sample())
        for op in radial.radial.OPERATIONS:
            request, reply = radial.example(op)
            self.check(request.pop("parameters"), request, reply["result"])
        for fixture, method in ((guided.GuidedLoft(), "execute"), (loft.LoftEditTests(), "run_edit")):
            fixture.setUp()
            try:
                result = getattr(fixture, method)()
                self.assertTrue(result["ok"])
                self.check(fixture.plan, fixture.ctx, result)
            finally:
                fixture.doCleanups()

    def test_no_experiment_ticket_or_paths_and_original_error_bound(self):
        fixture = trial.ExperimentTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        preview = fixture.preview()
        token = preview["preview_id"]
        params = dict(trial.PLAN, preview_id=token)
        apply = trial.host.apply(fixture.apply_ctx, params)
        for plan, result, stamp in ((dict(trial.PLAN, prepare_apply=True), preview, 7), (params, apply, 8)):
            result.update(session_id="test", document=dict(title="part", path="", type=1, modified=True,
                          update_stamp=stamp, document_id=trial.IDS["document_id"], active=True))
            response = self.check(plan, trial.IDS, result)
            self.assertNotIn(token, json.dumps(response))
            self.assertFalse(set(trial.contract.METRICS) & response["result"].keys())
        apply.update(ok=False, error=dict(type="Abort", message="first"), cleanup_errors=["/private/tmp/trial", token])
        response = self.check(params, trial.IDS, apply)
        self.assertEqual(response["result"]["error"]["message"], "first")
        self.assertNotIn(token, json.dumps(response))
        self.assertNotIn("/private", json.dumps(response))
        response["result"]["error"]["worker_error"]["message"] = "different"
        with self.assertRaises(ValueError):
            trial.contract.validate_reply(trial.contract.APPLY, response,
                                          dict(trial.IDS, session_id="test", parameters=params, request_id="restore"))

    def test_never_attribute_foreign_or_contradictory_write(self):
        op = move.c.EDIT
        request = dict(move.CTX, session_id="move-test", operation=op, parameters=move.params(op), request_id="r")
        for key in ("document_id", "session_id", "mutation", "all_false"):
            result = move.success(op)
            if key == "document_id":
                result["document"]["document_id"] = "d-zzzzzz"
            elif key == "session_id":
                result["session_id"] = "foreign"
            elif key == "all_false":
                result["mutation"] = dict.fromkeys(result["mutation"], False)
            else:
                result["mutation"]["may_have_changed"] = False
            self.assertNotIn("result", self.worker(request, result))

    def test_early_failure_does_not_create_a_write(self):
        op = move.c.CREATE
        result = dict(action=op, ok=False, session_id="move-test", inputs=move.params(op), initial_update_stamp=11,
                      mutation=dict.fromkeys(move.c.MUTATION, False), cleanup_errors=[],
                      error=dict(type="Rejected", message="selection changed"))
        response = self.check(result["inputs"], move.CTX, result)
        self.assertFalse(any(response["result"]["mutation"].values()))
        self.assertEqual(response["result"]["error"]["type"], "Rejected")

    def test_point_distance_refusal_without_metadata(self):
        result = point.result()
        proof = {k: result["point_distance"][k] for k in point.pd.ALWAYS}
        proof.update(attempted=False, may_have_changed=False)
        refusal = dict(action=point.pd.OP, ok=False, value_mm=result["value_mm"], point_distance=proof,
                       error=dict(type="ValueError", message="driver changed"))
        response = self.check(point.PARAM, point.CTX, refusal, session_id="test")
        self.assertEqual(response["result"]["error"]["message"], "driver changed")
