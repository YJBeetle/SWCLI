"""Exercise the three public transports with a simulated native plate and real registry."""

import importlib
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from swcli.cli import build_parser, _typed_operation
from swcli.daemon.operations import execute_operation, DocumentUpdateConflict
from swcli.hosts.windows_plate_depth import source_plate
from swcli.mcp import DaemonBridge
from swcli.sdk import Client
from test_plate_sizes import native_data
import test_public_capsule_depth

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    gate = importlib.import_module("verify-public-plate-edit")


class GeneratedPlateTests(unittest.TestCase):
    target = 10

    def setUp(self):
        host = self.host = test_public_capsule_depth.CapsuleDispatchTests()
        host.setUp()
        self.addCleanup(host.doCleanups)
        self.trial = trial = host.trial
        self.part = part = host.part
        part.app.RevisionNumber = "33.5.0"
        part.fixture.modified = True
        part.sketch = native_data(source_plate())["profile"]()
        trial.install(patch("swcli.hosts.windows_plate_depth._native_windows", return_value=True))
        trial.install(patch("swcli.hosts.windows_two_hole_plate.observe_part_faces_with_handles",
                            side_effect=self.observe_faces))
        self.drift = False
        part.feature.ModifyDefinition.side_effect = self.commit
        part.feature.GetDefinition = self.definition
        self.set_depth(1)
        self.create(source_plate())

    def create(self, params):
        result = dict(action="feature.two-hole-plate", ok=True, dimensions=params, update_stamp=17,
                      topology_verified=True, rebuilt=True, modification_may_have_happened=True,
                      closed_contours=3, metrics=native_data(params)["metrics"]())
        with patch("swcli.hosts.windows_two_hole_plate.create_plate",
                   return_value=(result, self.part.profile, self.part.feature)):
            reply = execute_operation(self.part.app, "feature.two-hole-plate", params,
                                      documents=self.host.registry, session_id="writer",
                                      document_id=self.host.entry.document_id, lease_id=self.host.lease,
                                      expected_update_stamp=17)
            self.assertTrue(reply["ok"], reply)
            self.assertEqual(reply["feature_id"], self.host.feature_id)

    def set_depth(self, depth):
        self.trial.fixture.depth(depth)
        self.data = native_data(dict(source_plate(), depth_mm=depth))
        metrics = self.data["metrics"]()
        self.trial.fixture.properties[3:5] = [metrics["volume_mm3"]/1e9, metrics["surface_area_mm2"]/1e6]

    def observe_faces(self, *args):
        rows = self.data["faces"]()
        if self.drift:
            rows[-1]["area_mm2"] += 0.01
        handles = [NS(face=NS(GetLoopCount=row.pop("loop_count", None))) for row in rows]
        return dict(ok=True, faces=rows), handles

    def definition(self):
        data = self.trial.definition()
        def stage(forward, depth):
            self.assertTrue(forward)
            self.assertEqual(depth, self.target / 1000)
            data.GetDepth = lambda direction: depth
        data.SetDepth = stage
        return data

    def commit(self, data, doc, null):
        self.assertFalse(self.trial.rollback)
        self.assertEqual(data.GetDepth(True), self.target / 1000)
        self.set_depth(self.target)
        self.part.fixture.stamp += 1
        return True

    def test_refuse_other_targets_and_unbound_source(self):
        for target in (1, 4.99999999, 5.00000001, 9, 10.00000001, 11):
            self.assertEqual(self.host.invoke(target)["error"]["type"], "UnsupportedDepthProfile")
        with self.assertRaises(DocumentUpdateConflict):
            self.host.invoke(self.target, expected_update_stamp=18)
        self.assertFalse(self.host.invoke(self.target, expected_update_stamp=None)["ok"])
        self.host.entry.plate_depth_binding = None
        self.create(dict(source_plate(), depth_mm=2))
        self.assertIsNone(self.host.entry.plate_depth_binding)
        self.assertFalse(self.host.invoke(self.target)["ok"])
        self.trial.access.assert_not_called()

    def test_refuse_drift_before_access(self):
        for obj, name, value in (
            (self.part.app, "RevisionNumber", "33.4.0"),
            (self.part.feature, "GetNextFeature", NS(GetID=4, GetFirstSubFeature=None, GetNextFeature=None)),
            (self.part.sketch.GetSketchSegments[0], "GetRadius", .004),
            (self.part.sketch.GetSketchContours[0], "IsClosed", False),
            (self.part.fixture.definition, "Merge", False), (self, "drift", True),
            (self.part.fixture, "stamp", 18),
        ):
            with self.subTest(name=name), patch.object(obj, name, value):
                self.assertFalse(self.host.invoke(self.target)["ok"])
        self.part.document.IsOpenedReadOnly.return_value = True
        self.assertFalse(self.host.invoke(self.target)["ok"])
        self.trial.access.assert_not_called()
        self.part.feature.ModifyDefinition.assert_not_called()

    def test_new_lease_cannot_inherit_creation_binding(self):
        host = self.host
        host.registry.release_lease(session_id="writer", lease_id=host.lease)
        host.lease = host.registry.acquire_lease(host.entry, session_id="writer", ttl_seconds=300)["lease_id"]
        self.assertEqual(host.invoke(10)["error"]["type"], "DocumentUpdateConflict")
        self.trial.access.assert_not_called()

    def test_sketch_binding_and_contour_selection(self):
        binding = self.host.entry.plate_depth_binding
        with patch.dict(self.host.entry.sketches, {binding.sketch_id: self.part.plane}):
            self.assertEqual(self.host.invoke(self.target)["error"]["type"], "DocumentUpdateConflict")
        self.trial.access.assert_not_called()
        self.trial.contours = 1
        self.assertFalse(self.host.invoke(self.target)["ok"])
        self.trial.release.assert_called_once()
        self.part.feature.ModifyDefinition.assert_not_called()

    def test_lost_binding_after_stage(self):
        def expire(*args):
            self.host.entry.plate_depth_binding = None
            return True
        self.trial.configure.side_effect = expire
        result = self.host.invoke(self.target)
        self.assertTrue(result["mutation"]["staging_attempted"])
        self.assertFalse(result["mutation"]["commit_attempted"])
        self.part.feature.ModifyDefinition.assert_not_called()

    def test_post_commit_drift_is_not_retried(self):
        def drift(*args):
            self.commit(*args)
            self.drift = True
            return True
        self.part.feature.ModifyDefinition.side_effect = drift
        result = self.host.invoke(self.target)
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["committed"])
        self.assertIsNone(self.host.entry.plate_depth_binding)
        self.part.feature.ModifyDefinition.assert_called_once()

    def transport(self, route):
        host = self.host
        def wire(operation, parameters, **kwargs):
            self.assertEqual(operation, "feature.set-depth")
            self.assertEqual(parameters["feature_id"], host.feature_id)
            context = {k: kwargs[k] for k in ("document_id", "lease_id", "expected_update_stamp")}
            result = host.invoke(parameters["depth_mm"], **context)
            return dict(api_version="swcli/v1", success=result["ok"], request_id=kwargs["request_id"],
                        result=result, duration_ms=1)

        def cli(label, *args, expected=0):
            op, params, _, doc, stamp, token = _typed_operation(build_parser().parse_args([*args, "--json"]))
            if op == "document.inspect":
                return dict(document=host.registry.describe(host.entry, session_id="writer"))
            try:
                reply = wire(op, params, session_id="writer", request_id=label, document_id=doc,
                             lease_id=token, expected_update_stamp=stamp)["result"]
            except DocumentUpdateConflict:
                self.assertEqual(expected, 1)
                return dict(error=dict(type="DocumentUpdateConflict"))
            self.assertEqual(reply["ok"], expected == 0, reply)
            return reply

        def mcp(label, op, params, **context):
            return DaemonBridge(session_id="writer").call(
                "execute", dict(operation=op, parameters=params, **context))["result"]

        with tempfile.TemporaryDirectory() as directory, patch("swcli.sdk.client.call_daemon", side_effect=wire), \
                patch("swcli.mcp.call_daemon", side_effect=wire):
            client = NS(cli=cli, client=Client(session_id="writer"), root=Path(directory), mcp=mcp)
            gate.edit(client, route, host.feature_id, host.entry.document_id, host.lease, 17, source_plate(), depth=self.target)
        self.assertIsNone(host.entry.plate_depth_binding)
        self.assertFalse(host.invoke(5 if self.target == 10 else 10)["ok"])
        self.assertEqual(self.trial.release.call_count, 2)
        self.part.feature.ModifyDefinition.assert_called_once()

    def test_cli(self):
        self.transport("cli")

    def test_sdk(self):
        self.transport("sdk")

    def test_mcp(self):
        self.transport("mcp")


class FiveMillimetrePlateTests(GeneratedPlateTests):
    target = 5

    def test_wrong_allowed_depth_after_commit_is_rejected(self):
        def wrong_depth(*args):
            self.commit(*args)
            self.set_depth(10)
            return True
        self.part.feature.ModifyDefinition.side_effect = wrong_depth
        result = self.host.invoke(self.target)
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["committed"])
        self.assertIsNone(self.host.entry.plate_depth_binding)
        self.part.feature.ModifyDefinition.assert_called_once()
