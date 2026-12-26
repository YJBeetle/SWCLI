"""Run the isolated preview driver through the SDK with a simulated transport."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_variable_preview_sdk as driver


class PreviewSDKTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "original.SLDPRT"
        self.path = self.source.with_name("working.SLDPRT")
        self.source.write_bytes(b"example")
        original = patch.object(driver, "SOURCE", driver.digest(self.source))
        original.start()
        self.addCleanup(original.stop)
        self.host = dict(revision="33", solidworks_revision="33", language="en", process_id=1234,
                         visible=False, startup_wait_seconds=1, owned_by_daemon=True,
                         shared_interactive=False, platform="windows")
        self.client = Client(session_id="preview-test")
        transport = patch("swcli.sdk.client.call_daemon", side_effect=self.handle)
        self.transport = transport.start()
        self.addCleanup(transport.stop)
        self.events = []
        self.opens = []
        self.closes = []
        self.depth = 10
        self.busy = False
        self.changed = False
        self.first_file = None
        self.token = "pv-" + "a" * 32
        self.reason = "file identity or version changed"

    def handle(self, op, params, **context):
        result = dict(ok=True, action=op, session_id=self.client.session_id)
        if op == "daemon.health":
            result = dict(server_version="0.5.0", protocol_versions=["swcli/v1"], worker_alive=True,
                          host_connected=True, recovery_required=False, recovery_error=None, host=dict(self.host))
        elif op == "document.list":
            result.update(count=0, documents=[], current_document_id=None)
        else:
            if op == "document.open":
                if self.busy:
                    raise AssertionError("previous document still open")
                self.busy = True
                path = Path(params["path"])
                self.opens.append(path)
                readonly = len(self.opens) == 1
                if readonly:
                    self.first_file = path.stat()
                result.update(path=str(path), configuration=None, read_only=readonly, api_errors=0, api_warnings=0,
                              open_mode=dict(actual="resolved", actual_read_only=readonly, view_only=False,
                                             requested="resolved", matches_request=True, options={}))
            ident = "d-00000" + str(len(self.opens))
            lease = "l-" + str(len(self.opens)) * 12
            if op == "document.lease.acquire":
                result["lease"] = dict(lease_id=lease, document_id=ident, session_id=self.client.session_id,
                                       expires_in_seconds=240)
            elif op in ("document.preview-variables", "document.apply-variables", "document.close"):
                self.assertEqual(context["document_id"], ident)
                self.assertEqual(context["lease_id"], lease)
                self.assertEqual(context["expected_update_stamp"], self.depth)
                if op == "document.close":
                    self.closes.append(params["discard"])
                    self.busy = False
                    result.update(closed=True, discard=params["discard"])
                elif op == "document.preview-variables":
                    self.assertIs(params["prepare_apply"], True)
                    result.update(copy_attempted=True, discarded=True, source_unchanged=True,
                                  source_sha256=driver.SOURCE, completed=["depth", "ForceRebuild3"],
                                  cleanup_errors=[], added_mm3=0, removed_mm3=2*driver.AREA,
                                  net_mm3=-2*driver.AREA, intersection_mm3=180+8*driver.AREA, preview_id=self.token)
                else:
                    self.assertEqual(params["preview_id"], self.token)
                    self.assertEqual(params["changes"], [driver.CHANGE])
                    if self.case == "apply":
                        self.depth = 8
                        result.update(attempted=True, may_have_changed=True, completed=["depth", "ForceRebuild3"],
                                      cleanup_errors=[])
                    else:
                        result.update(ok=False, attempted=False, may_have_changed=self.changed, completed=[],
                                      cleanup_errors=[], error=dict(type="ValueError", message=self.reason))
            if op == "document.measure":
                body = dict(centroid_mm=dict(x=0, y=0, z=0), surface_area_mm2=100,
                            volume_mm3=180+self.depth*driver.AREA)
                result.update(scope="sum-of-solid-bodies", coordinate_system="part-model",
                              method="native-body-mass-properties", metrics=dict(body, solid_body_count=1),
                              bodies=[dict(body, index=0)])
            if op == "document.diagnose" or (op == "document.apply-variables" and result["ok"]):
                row = dict(index=0, expression=f'"depth"= {self.depth}', value=self.depth,
                           global_variable=True, configuration_option=2)
                result.update(needs_rebuild=0,
                              parametric=dict(configuration="P0B", scope="tree_end", first_rolled_back_index=None,
                                              update_stamp=self.depth, equations=[row], features=[]),
                              diagnostics=dict(healthy=True, issues=[], issue_count=0, scanned_feature_count=0,
                                               truncated=False, limit=500))
            result.update(document=dict(type=1, document_id=ident, title=self.opens[-1].name, active=self.busy,
                                        path=str(self.opens[-1]), update_stamp=self.depth, modified=self.depth == 8))
        validate_operation_result(op, result)
        response = dict(request_id=context["request_id"], duration_ms=0.5, api_version="swcli/v1",
                        success=result.get("ok", True), result=result)
        if not result.get("ok", True):
            response["error"] = dict(code="ValueError", message=self.reason)
        return response

    def stage(self, case):
        self.case = case
        return driver.run_stage(self.client, self.source, self.path, lambda **event: self.events.append(event),
                                case=case)

    def count(self, op):
        return sum(call.args[0] == op for call in self.transport.call_args_list)

    def test_shared_daemon_rejected_before_copy(self):
        self.host.update(owned_by_daemon=False, shared_interactive=True)
        with self.assertRaisesRegex(ValueError, "hidden daemon-owned"):
            self.stage("apply")
        self.assertFalse(self.path.exists())
        self.assertEqual(self.opens, [])

    def test_same_path_replacement(self):
        self.assertFalse(self.stage("replace")["applied"])
        self.assertEqual(self.opens, [self.path, self.path])
        self.assertEqual(self.path.read_bytes(), self.source.read_bytes())
        self.assertNotEqual(self.path.stat().st_ino, self.first_file.st_ino)
        self.assertEqual(self.path.stat().st_mtime_ns, self.first_file.st_mtime_ns)
        self.assertEqual(self.closes, [False, False])
        self.assertEqual(self.count("document.apply-variables"), 1)
        self.assertNotIn(self.token, str(self.events))
        self.assertNotIn("l-" + "1"*12, str(self.events))

    def test_apply_discards_only_the_proven_dirty_copy(self):
        self.assertTrue(self.stage("apply")["applied"])
        self.assertEqual(self.closes, [False, True])
        self.assertEqual(self.count("document.apply-variables"), 1)
        self.assertEqual(self.count("document.save"), 0)
        self.assertEqual(self.path.read_bytes(), self.source.read_bytes())

    def test_different_path_control(self):
        self.reason = "source path changed"
        self.assertFalse(self.stage("different")["applied"])
        self.assertNotEqual(self.opens[0], self.opens[1])
        self.assertEqual(self.closes, [False, False])

    def test_never_replace_a_preexisting_file(self):
        self.path.write_bytes(b"owned by someone else")
        with self.assertRaisesRegex(ValueError, "fresh part path"):
            self.stage("replace")
        self.assertEqual(self.path.read_bytes(), b"owned by someone else")
        self.transport.assert_not_called()

    def test_never_retry_a_locked_file(self):
        with patch.object(Path, "replace", side_effect=PermissionError("locked")) as replace:
            with self.assertRaisesRegex(PermissionError, "locked"):
                self.stage("replace")
            replace.assert_called_once()
        self.assertEqual(self.closes, [False])
        self.assertEqual(self.count("document.apply-variables"), 0)

    def test_wrong_refusal_does_not_pass_or_close(self):
        self.reason = "wrong session"
        with self.assertRaisesRegex(ValueError, "wrong refusal"):
            self.stage("replace")
        self.assertEqual(self.closes, [False])
        self.assertEqual(self.count("document.apply-variables"), 1)

    def test_unknown_mutation_is_never_discarded_or_retried(self):
        self.changed = True
        with self.assertRaisesRegex(ValueError, "wrong refusal"):
            self.stage("replace")
        self.assertEqual(self.closes, [False])
        self.assertEqual(self.count("document.apply-variables"), 1)
