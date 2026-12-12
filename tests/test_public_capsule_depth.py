"""Public depth dispatch with a simulated native selection and commit lifecycle."""

from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import test_contour_depth_trial
from swcli.daemon.documents import DocumentLeaseConflict, DocumentLeaseNotFound, DocumentRegistry, FeatureNotFound
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.result_schemas import validate_operation_result


class CapsuleDispatchTests(unittest.TestCase):
    def setUp(self):
        trial = self.trial = test_contour_depth_trial.DepthTrialTests()
        trial.setUp()
        self.addCleanup(trial.doCleanups)
        part = self.part = trial.part
        doc = part.document
        part.app.GetDocuments = lambda: (doc,)
        doc.GetTitle = "Capsule"
        doc.GetPathName = ""
        doc.FirstFeature = lambda: part.plane
        part.plane.GetNextFeature = lambda: part.feature
        part.feature.GetNextFeature = lambda: None
        self.registry = DocumentRegistry(part.app)
        self.entry = self.registry.register(doc)
        self.feature_id = self.registry.register_feature(self.entry, part.feature)
        self.lease = self.registry.acquire_lease(self.entry, session_id="writer", ttl_seconds=300)["lease_id"]
        for key in ("windows_feature_selections._null_dispatch", "windows_feature_depth_edits._null_dispatch",
                    "windows_feature_depth_edits._empty_variant"):
            trial.install(patch("swcli.hosts." + key, return_value=None))
        trial.install(patch("swcli.hosts.windows_feature_selections._healthy", return_value=dict(healthy=True)))
        trial.release.side_effect = self.advance

    def advance(self):
        self.part.fixture.stamp += 2

    def invoke(self, depth=15, feature_id=None, **override):
        context = dict(session_id="writer", document_id=self.entry.document_id,
                       expected_update_stamp=self.part.fixture.stamp, lease_id=self.lease)
        context.update(override)
        result = execute_operation(self.part.app, "feature.set-depth",
                                   dict(feature_id=feature_id or self.feature_id, depth_mm=depth),
                                   documents=self.registry, **context)
        validate_operation_result("feature.set-depth", result)
        return result

    def test_success_with_native_stamp_changes_and_no_second_edit(self):
        result = self.invoke()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["feature_id"], self.feature_id)
        self.assertEqual(result["before_depth_mm"], 10)
        self.assertEqual(result["definition_after"]["depth_mm"], 15)
        self.assertEqual(result["document"]["update_stamp"], 22)
        self.assertNotIn("profile", result)
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(self.trial.release.call_count, 2)
        self.assertFalse(self.invoke()["ok"])
        self.assertEqual(self.part.feature.ModifyDefinition.call_count, 1)

    def test_read_only_and_missing_cas(self):
        self.assertEqual(self.invoke(expected_update_stamp=None)["error"]["type"], "DocumentUpdateConflict")
        self.part.document.IsOpenedReadOnly.return_value = True
        self.assertEqual(self.invoke()["error"]["type"], "DocumentNotWritable")
        self.trial.access.assert_not_called()

    def test_binding_failures_before_native_access(self):
        with self.assertRaises(DocumentUpdateConflict):
            self.invoke(expected_update_stamp=16)
        with self.assertRaises(DocumentLeaseConflict):
            self.invoke(lease_id=None)
        with self.assertRaises(FeatureNotFound):
            self.invoke(feature_id="f-abcdef")
        self.registry.release_lease(session_id="writer", lease_id=self.lease)
        self.assertFalse(self.invoke(lease_id=None)["ok"])
        self.trial.access.assert_not_called()

    def test_lease_lost_after_stage_prevents_commit(self):
        def release(*args):
            self.registry.release_lease(session_id="writer", lease_id=self.lease)
            return True

        self.trial.configure.side_effect = release
        result = self.invoke()
        self.assertEqual(result["error"]["type"], DocumentLeaseNotFound.__name__)
        self.assertTrue(result["mutation"]["staging_attempted"])
        self.assertFalse(result["mutation"]["commit_attempted"])
        self.part.feature.ModifyDefinition.assert_not_called()

    def test_unsupported_variants_fail_before_access(self):
        for depth in (10, 14, 15.00000001, 16):
            with self.subTest(depth=depth):
                self.assertFalse(self.invoke(depth)["ok"])
        for obj, key, value in (
            (self.part.feature, "GetTypeName2", "Cut"),
            (self.part.feature, "GetNextFeature", NS(GetID=4, GetFirstSubFeature=None, GetNextFeature=None)),
            (self.part.fixture.definition, "ReverseDirection", True),
            (self.part.fixture.definition, "Merge", False),
            (self.part.profile, "GetOwnerFeature", self.part.plane),
            (self.part.sketch.GetSketchSegments[0], "GetRotationDir", 1),
        ):
            with self.subTest(key=key), patch.object(obj, key, value):
                self.assertFalse(self.invoke()["ok"])
        self.trial.access.assert_not_called()

    def test_bad_metrics_and_wrong_source_depth(self):
        self.trial.fixture.depth(11)
        self.assertFalse(self.invoke()["ok"])
        self.trial.fixture.depth(10)
        self.trial.fixture.properties[0] += 0.01
        self.assertFalse(self.invoke()["ok"])
        self.trial.access.assert_not_called()

    def test_bad_post_commit_geometry_retains_actual_commit(self):
        def drift(*args):
            self.trial.commit(*args)
            self.trial.fixture.properties[3] *= 1.001
            return True

        self.part.feature.ModifyDefinition.side_effect = drift
        result = self.invoke()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["committed"])
        self.assertEqual(result["error"]["type"], "FeatureDepthVerificationFailed")
        self.assertEqual(self.part.feature.ModifyDefinition.call_count, 1)

    def _transport(self, route):
        from pathlib import Path
        import tempfile
        from swcli.cli import _typed_operation, build_parser
        from swcli.mcp import DaemonBridge
        from swcli.sdk import Client
        from gate_support import public_capsule_depth as gate

        def wire(operation, parameters, **kwargs):
            self.assertEqual(kwargs["session_id"], "writer")
            self.assertEqual(operation, "feature.set-depth")
            self.assertEqual(parameters, dict(feature_id=self.feature_id, depth_mm=15))
            context = {k: kwargs[k] for k in ("document_id", "lease_id", "expected_update_stamp")}
            self.assertEqual(context["document_id"], self.entry.document_id)
            result = self.invoke(**context)
            return dict(api_version="swcli/v1", success=True, request_id=kwargs["request_id"],
                        result=result, duration_ms=1)

        def cli(label, *args):
            op, params, _, doc, stamp, token = _typed_operation(build_parser().parse_args([*args, "--json"]))
            return wire(op, params, session_id="writer", request_id=label, document_id=doc, lease_id=token,
                        expected_update_stamp=stamp)["result"]

        def mcp(label, op, params, **context):
            response = DaemonBridge(session_id="writer").call(
                "execute", dict(operation=op, parameters=params, **context))
            self.assertTrue(response["success"], response)
            return response["result"]

        with tempfile.TemporaryDirectory() as directory, patch("swcli.sdk.client.call_daemon", side_effect=wire), \
                patch("swcli.mcp.call_daemon", side_effect=wire):
            client = NS(cli=cli, client=Client(session_id="writer"), root=Path(directory), mcp=mcp)
            result = gate._edit(client, route, self.feature_id, self.entry.document_id, self.lease, 17)
            self.assertEqual(result["definition_after"]["depth_mm"], 15)
            self.part.feature.ModifyDefinition.assert_called_once()

    def test_cli(self):
        self._transport("cli")

    def test_sdk(self):
        self._transport("sdk")

    def test_mcp(self):
        self._transport("mcp")


class GateTraceTests(unittest.TestCase):
    def test_write_counts_bound_to_distinct_requests(self):
        import json
        from pathlib import Path
        import tempfile
        from gate_support import public_capsule_depth as gate

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            events = []
            for route in gate.ROUTES:
                (root / (route + "-edit.json")).write_text(json.dumps(dict(request_id=route)))
                for i, (stage, method) in enumerate(gate.WRITES):
                    for phase in ("begin", "end"):
                        events.append(dict(event="swcli.native-call", worker_pid=6, request_id=route,
                                           stage=stage, call=method, sequence=i, phase=phase,
                                           operation="feature.set-depth"))

            def audit(items):
                (root / "daemon.stderr").write_text("\n".join(map(json.dumps, items)))
                return gate.verify_trace(root)

            self.assertEqual(audit(events)["calls"], 12)
            for bad in (events[:-1], events + events[:2], [dict(events[0], request_id="stale"), *events[1:]],
                        [dict(events[0], worker_pid=7), *events[1:]], [dict(events[0], sequence=3), *events[1:]]):
                with self.assertRaises(RuntimeError):
                    audit(bad)
