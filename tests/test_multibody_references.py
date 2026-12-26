"""Read-only multibody references through the registered document operation."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from swcli.cli import build_parser, _typed_operation
from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.hosts.windows_feature_inspection import _state
from swcli.mcp import DaemonBridge
from swcli.multibody_reference_contracts import COMPARE, SNAPSHOT, decode_snapshot, encode_snapshot
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client

import test_edge_operations
from test_edge_result_schemas import edge_result
from test_entity_result_schemas import face_result


class MultibodyFixture(unittest.TestCase):
    def setUp(self):
        self.objects = {}
        self.bodies = [self.body("left"), self.body("right")]
        self.doc, self.foreground = (test_edge_operations.EdgeOperationTests.document(title) for title in ("A", "B"))
        self.doc.GetPathName = lambda: r"C:\models\multibody.SLDPRT"
        self.doc.GetConfigurationCount = lambda: 1
        self.doc.GetConfigurationNames = lambda: ("Default",)
        self.doc.GetBodies2 = mock.Mock(side_effect=lambda kind, visible: self.bodies if kind == 0 else None)
        self.doc.Extension = SimpleNamespace(GetPersistReference3=lambda obj: obj.reference)
        self.app = SimpleNamespace(ActiveDoc=self.foreground, GetDocuments=lambda: (self.doc, self.foreground),
                                   IsSame=lambda a, b: int(a is b), ActivateDoc3=mock.Mock())
        self.registry = DocumentRegistry(self.app)
        self.entry = self.registry.register(self.doc)
        other = self.registry.register(self.foreground)
        self.registry.set_current(other, session_id="reader")
        self.registry.acquire_lease(self.entry, session_id="writer", ttl_seconds=60)
        self.resolution = self.start_patch(
            "windows_entity_references._resolve_native", side_effect=self.resolve_native)
        self.compare_resolution = self.start_patch(
            "windows_multibody_references._resolve_native", side_effect=self.resolve_native)
        self.start_patch("windows_multibody_references._geometry", return_value=face_result(public=False)["entities"][0])
        self.start_patch("windows_multibody_references.observe_edge_geometry",
                         return_value=edge_result(public=False)["entities"][0])

    def start_patch(self, name, **options):
        patch = mock.patch("swcli.hosts." + name, **options)
        self.addCleanup(patch.stop)
        return patch.start()

    def native_object(self, key, **members):
        ref = key.encode("ascii")
        obj = SimpleNamespace(reference=ref, **members)
        self.objects[ref] = obj
        return obj

    def body(self, label):
        body = self.native_object(label)
        for kind in ("Face", "Edge"):
            members = [self.native_object(f"{label}-{kind}-{i}", GetBody=lambda: body) for i in range(2)]
            setattr(body, kind.lower() + "s", members)
            setattr(body, "Get" + kind + "s", lambda values=members: values)
            setattr(body, "Get" + kind + "Count", lambda values=members: len(values))
        return body

    def resolve_native(self, extension, reference):
        self.assertIs(extension, self.doc.Extension)
        return self.objects[reference], 0

    def call(self, operation, values=None, **options):
        result = execute_operation(self.app, operation, values or {}, documents=self.registry,
                                   session_id="reader", document_id=self.entry.document_id, **options)
        validate_operation_result(operation, result)
        return result


class MultibodyReferenceTests(MultibodyFixture):
    def capture(self):
        value = self.call(SNAPSHOT)
        self.assertTrue(value["ok"], value)
        return value

    def compare(self, snapshot, **options):
        return self.call(COMPARE, {"reference": snapshot["reference"]}, **options)

    def assert_rejected(self, result, error_type):
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["error"]["type"], error_type)
        self.assertTrue({"reference", "bodies", "correspondence"}.isdisjoint(result))

    def test_complete_reordered_native_bijection_through_daemon(self):
        captured = self.capture()
        self.assertEqual(self.resolution.call_count, 10)
        self.bodies.reverse()
        self.bodies[0].edges.reverse()
        self.bodies[1].faces.reverse()
        self.doc.GetUpdateStamp = lambda: 13
        result = self.compare(captured, expected_update_stamp=13)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["correspondence"], [
            {"body": 1, "faces": [1, 0], "edges": [0, 1]},
            {"body": 0, "faces": [0, 1], "edges": [1, 0]},
        ])
        self.assertEqual(self.compare_resolution.call_count, 10)
        self.assertEqual(result["captured_update_stamp"], 12)
        self.assertFalse(result["document"]["active"] or result["document"]["current"])
        self.assertTrue(result["observation"]["unchanged"])
        self.assertEqual(self.registry._issued_entity_ids, set())
        self.app.ActivateDoc3.assert_not_called()

    def test_resolved_member_must_match_in_both_directions(self):
        captured = self.capture()
        body = self.bodies[0]
        for current in (body, body.faces[0], body.edges[0]):
            old = SimpleNamespace(reference=current.reference, GetBody=lambda: body)

            def asymmetric(a, b):
                return int(a is b or (a is old and b is current))

            with self.subTest(member=current.reference), mock.patch.object(self.app, "IsSame", asymmetric), \
                    mock.patch.dict(self.objects, {current.reference: old}):
                self.assert_rejected(self.compare(captured), "PersistentReferenceTopologyChanged")

    def test_cross_body_face_and_edge_are_rejected_with_equal_counts(self):
        captured = self.capture()
        for kind in ("faces", "edges"):
            with self.subTest(kind=kind):
                payload = decode_snapshot(captured["reference"])
                left, right = (row[kind] for row in payload["bodies"])
                left[0], right[0] = right[0], left[0]
                self.assert_rejected(self.compare({"reference": encode_snapshot(payload)}),
                                     "PersistentReferenceTopologyChanged")

    def test_wrong_path_config_multi_config_and_stale_stamp_fail_before_native_reads(self):
        captured = self.capture()
        self.doc.GetBodies2.reset_mock()
        for key, value in (("document_path", r"c:\models\copy.sldprt"), ("configuration", "default")):
            payload = decode_snapshot(captured["reference"])
            payload[key] = value
            self.assert_rejected(self.compare({"reference": encode_snapshot(payload)}),
                                 "PersistentReferenceScopeMismatch")
        self.doc.GetConfigurationCount = lambda: 2
        self.doc.GetConfigurationNames = lambda: ("Default", "Other")
        self.assert_rejected(self.compare(captured), "PersistentReferenceScopeMismatch")
        with self.assertRaises(DocumentUpdateConflict):
            self.compare(captured, expected_update_stamp=11)
        self.doc.GetBodies2.assert_not_called()
        self.compare_resolution.assert_not_called()

    def test_added_body_and_split_member_reject_complete_comparison(self):
        captured = self.capture()
        self.bodies.append(self.body("third"))
        self.assert_rejected(self.compare(captured), "PersistentReferenceTopologyChanged")
        self.compare_resolution.assert_not_called()
        self.bodies.pop()
        body = self.bodies[0]
        body.faces.append(self.native_object("split-face", GetBody=lambda: body))
        self.assert_rejected(self.compare(captured), "PersistentReferenceTopologyChanged")

    def test_incomplete_duplicate_or_cross_owned_native_census_fails(self):
        body = self.bodies[0]
        faces = body.faces.copy()
        for native in (faces[:1], [faces[0], faces[0]], [faces[0], self.bodies[1].faces[1]]):
            with self.subTest(native=[face.reference for face in native]):
                body.faces[:] = native
                body.GetFaceCount = lambda: 2
                self.assert_rejected(self.call(SNAPSHOT), "PersistentReferenceTopologyChanged")
        self.resolution.assert_not_called()

    def test_aggregate_overflow_precedes_any_member_enumeration(self):
        a, b = self.bodies
        a.GetFaces = mock.Mock(spec=[])
        b.GetFaces = mock.Mock(spec=[])
        for kind in ("Face", "Edge"):
            with self.subTest(kind=kind):
                setattr(a, "Get" + kind + "Count", lambda: 60)
                setattr(b, "Get" + kind + "Count", lambda: 5)
                result = self.call(SNAPSHOT)
                self.assert_rejected(result, "PersistentReferenceUnsupportedScope")
                self.assertIn(kind + " census exceeds total limit (actual=65, limit=64)", result["error"]["message"])
                a.GetFaces.assert_not_called()
                b.GetFaces.assert_not_called()
                setattr(a, "Get" + kind + "Count", lambda: 2)
                setattr(b, "Get" + kind + "Count", lambda: 2)

    def test_sheet_and_incomplete_scope_never_publish_a_snapshot(self):
        self.doc.GetBodies2.side_effect = lambda kind, visible: self.bodies if kind == 0 else (object(),)
        self.assert_rejected(self.call(SNAPSHOT), "PersistentReferenceUnsupportedScope")
        self.assertEqual(self.doc.GetBodies2.call_args_list, [mock.call(0, False), mock.call(1, False)])
        self.doc.GetBodies2.side_effect = lambda kind, visible: self.bodies if kind == 0 else None
        self.bodies[0].GetFaceCount = lambda: 65
        self.assert_rejected(self.call(SNAPSHOT), "PersistentReferenceUnsupportedScope")
        self.bodies.pop()
        self.assert_rejected(self.call(SNAPSHOT), "PersistentReferenceUnsupportedScope")
        self.resolution.assert_not_called()

    def test_unwritable_status_or_duplicate_native_resolution_fails(self):
        captured = self.capture()
        for status in (1, 2, 4, None, True, 0.0):
            self.compare_resolution.side_effect = lambda ext, ref: (self.objects[ref], status)
            result = self.compare(captured)
            self.assert_rejected(result, "PersistentReferenceNativeState")
            self.assertEqual(result.get("native_status"), status if type(status) is int else None)
        for alias in (b"right", b"left-Face-1", b"left-Edge-1"):
            duplicate = alias.rsplit(b"-", 1)[0] + b"-0" if b"-" in alias else b"left"
            self.compare_resolution.side_effect = lambda ext, ref: (
                self.objects[duplicate if ref == alias else ref], 0)
            self.assert_rejected(self.compare(captured), "PersistentReferenceTopologyChanged")

    def test_first_error_survives_final_state_failure_and_partial_result_is_never_published(self):
        captured = self.capture()
        self.compare_resolution.side_effect = RuntimeError("first native body resolution")
        with mock.patch("swcli.daemon.multibody_references._state",
                        side_effect=[_state(self.app, self.doc), RuntimeError("secondary state failure")]):
            result = self.compare(captured)
        self.assert_rejected(result, "RuntimeError")
        self.assertEqual(result["error"]["message"], "first native body resolution")
        self.assertEqual(result["warnings"][0]["message"], "secondary state failure")
        self.compare_resolution.side_effect = self.resolve_native
        before, edit, foreground = _state(self.app, self.doc)
        with mock.patch("swcli.daemon.multibody_references._state",
                        side_effect=[(before, edit, foreground),
                                     (dict(before, update_stamp=13), edit, foreground)]):
            self.assert_rejected(self.compare(captured), "RuntimeError")

    def test_contract_rejects_duplicate_tokens_bad_bijections_and_partial_failure(self):
        captured = self.capture()
        payload = decode_snapshot(captured["reference"])
        payload["bodies"][1]["body"] = payload["bodies"][0]["body"]
        with self.assertRaises(ValueError):
            encode_snapshot(payload)
        for rows in ({"body": 0}, {"faces": [1, 1]}, {"edges": [0]}):
            result = self.compare(captured)
            result["correspondence"][1].update(rows)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(COMPARE, result)
        failure = deepcopy(captured)
        failure.update(ok=False, error={"type": "NativeFailure", "message": "failed"})
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(SNAPSHOT, failure)

    def test_public_cli_sdk_and_mcp_use_same_context_and_schema(self):
        captured = self.capture()
        reference = captured["reference"]
        for name in (SNAPSHOT, COMPARE):
            spec = OPERATION_CATALOG[name]
            self.assertTrue(spec.selected_document)
            self.assertFalse(spec.lease_guarded or spec.temporary_activation)
        args = build_parser().parse_args(["entity", "reference-snapshot", "--document", "d-ab12cd",
                                          "--if-update-stamp", "12", "--json"])
        self.assertEqual(_typed_operation(args), (SNAPSHOT, {}, True, "d-ab12cd", 12, None))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capture.json"
            path.write_text(json.dumps({"result": captured}), encoding="utf-8")
            args = build_parser().parse_args(["entity", "reference-compare", "--reference-file", str(path)])
            self.assertEqual(_typed_operation(args)[:2], (COMPARE, {"reference": reference}))
        failed = {"api_version": "swcli/v1", "success": False, "request_id": "id",
                  "duration_ms": 1, "error": {"code": "NativeFailure", "message": "first"}}
        with mock.patch("swcli.sdk.client.call_daemon", return_value=failed) as wire:
            Client(session_id="reader").entity.reference_snapshot(document_id="d-ab12cd", request_id="id")
            self.assertEqual(wire.call_args.args[:2], (SNAPSHOT, {}))
            Client(session_id="reader").entity.reference_compare(reference=reference, document_id="d-ab12cd",
                                                                 expected_update_stamp=12, request_id="id")
            self.assertEqual(wire.call_args.args[:2], (COMPARE, {"reference": reference}))
            self.assertEqual(wire.call_args.kwargs["expected_update_stamp"], 12)
        with mock.patch("swcli.mcp.call_daemon", return_value=failed) as wire:
            DaemonBridge(session_id="reader").call("execute", {"operation": COMPARE,
                "parameters": {"reference": reference}, "document_id": "d-ab12cd"})
            self.assertEqual(wire.call_args.args[:2], (COMPARE, {"reference": reference}))
        with self.assertRaises(ValueError):
            validate_operation_request(COMPARE, {"reference": reference}, lease_id="l-ab12cd34ef56")


class SurfaceReadTests(MultibodyFixture):
    def test_current_configuration_without_edge_or_persistence_calls(self):
        self.doc.GetConfigurationCount = lambda: 2
        for body in self.bodies:
            body.GetEdges = body.GetEdgeCount = mock.Mock(side_effect=AssertionError)
        for count in (2, 1):
            result = self.call("entity.surfaces", expected_update_stamp=12)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["body_count"], count)
            self.assertEqual(result["face_count"], count * 2)
            self.assertNotIn("entity_id", result["bodies"][0]["faces"][0])
            self.assertTrue(result["observation"]["unchanged"])
            self.bodies.pop()
        self.assertFalse(self.registry._issued_entity_ids)
        self.resolution.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()

    def test_observed_members_require_a_bidirectional_permutation(self):
        body = self.bodies[0]
        a, b = body.faces
        x, y = (self.native_object(key, GetBody=lambda: body) for key in ("new-x", "new-y"))
        for links, accepted in [([(a, x), (x, a), (b, x), (x, b)], False),
                                ([(a, x), (b, y), (y, b)], False),
                                ([(a, y), (y, a), (b, x), (x, b)], True)]:
            def same(left, right):
                return int(left is right or any(left is u and right is v for u, v in links))

            with mock.patch.object(self.app, "IsSame", same):
                body.GetFaces = mock.Mock(spec=[], side_effect=[(a, b), (x, y)])
                result = self.call("entity.surfaces", expected_update_stamp=12)
                self.assertIs(result["ok"], accepted, result)
                self.assertIs("bodies" in result, accepted)

    def test_incomplete_or_changed_census(self):
        a, b = self.bodies
        for bodies in ([], [a, a], [a, b, a, b, a]):
            self.bodies = bodies
            self.assertFalse(self.call("entity.surfaces")["ok"])
        self.bodies = [a, b]
        a.GetFaceCount = lambda: 64
        self.assertFalse(self.call("entity.surfaces")["ok"])
        a.GetFaceCount = lambda: 2
        a.GetFaces = mock.Mock(side_effect=[a.faces, [a.faces[0], b.faces[1]]])
        error = self.call("entity.surfaces")
        self.assertFalse(error["ok"])
        self.assertNotIn("bodies", error)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("entity.surfaces", dict(error, face_count=4))

    def test_total_limit_and_sheet_bodies(self):
        a, b = self.bodies
        a.faces.extend(self.native_object(f"extra-{i}", GetBody=lambda: a) for i in range(60))
        self.assertEqual(self.call("entity.surfaces")["face_count"], 64)
        b.faces.append(self.native_object("excess", GetBody=lambda: b))
        self.assertFalse(self.call("entity.surfaces")["ok"])
        self.doc.GetBodies2.side_effect = lambda kind, visible: [a] if kind == 0 else [b]
        self.assertFalse(self.call("entity.surfaces")["ok"])

    def test_changed_foreground_drops_geometry(self):
        current = self.app.ActiveDoc
        def switch():
            self.app.ActiveDoc = self.doc
            return self.bodies[0].faces
        self.bodies[0].GetFaces = switch
        error = self.call("entity.surfaces")
        self.assertFalse(error["ok"])
        self.assertFalse(error["observation"]["unchanged"])
        self.assertNotIn("bodies", error)
        self.assertIsNot(current, self.app.ActiveDoc)
        self.app.ActivateDoc3.assert_not_called()

    def test_refuse_stale_and_invalid_receipts(self):
        with self.assertRaises(DocumentUpdateConflict):
            self.call("entity.surfaces", expected_update_stamp=11)
        self.doc.GetBodies2.assert_not_called()
        result = self.call("entity.surfaces")
        for change in (dict(body_count=1), dict(face_count=2), dict(bodies=result["bodies"][:1])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("entity.surfaces", dict(result, **change))
        result["observation"]["after"]["modified"] = True
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("entity.surfaces", result)

    def test_surface_clients(self):
        op = "entity.surfaces"
        ctx = dict(document_id="d-abc123", expected_update_stamp=12)
        args = build_parser().parse_args(["entity", "surfaces", "--document", ctx["document_id"],
                                          "--if-update-stamp", "12", "--json"])
        self.assertEqual(_typed_operation(args), (op, {}, True, *ctx.values(), None))
        with self.assertRaises(ValueError):
            validate_operation_request(op, {"kind": "edge"}, **ctx)
        response = dict(api_version="swcli/v1", request_id="read", duration_ms=5, success=True,
                        result=self.call(op))
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="reader").entity.surfaces(**ctx, request_id="read")
            DaemonBridge(session_id="reader").call("execute", dict(operation=op, parameters={},
                                                                    request_id="read", **ctx))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (op, {}))


class CountReadTests(MultibodyFixture):
    def test_large_counts_do_not_enumerate_or_allocate(self):
        self.bodies = self.bodies[:1]
        body = self.bodies[0]
        body.GetFaces = body.GetEdges = mock.Mock(spec=[], side_effect=AssertionError("member read"))
        for faces, edges in ((64, 65), (65, 64), (745, 1001), (1, 0)):
            body.GetFaceCount, body.GetEdgeCount = faces, edges
            result = self.call("entity.counts", expected_update_stamp=12)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["bodies"], [dict(face_count=faces, edge_count=edges)])
            self.assertEqual(result["count_checks"], dict(limit=64, list_faces=faces <= 64,
                             surfaces=faces <= 64, list_edges=0 < edges <= 64))
        body.GetFaces.assert_not_called()
        self.resolution.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()
        self.assertFalse(self.registry._issued_entity_ids)

    def test_reordered_bodies_and_independent_limits(self):
        a, b = self.bodies
        a.GetFaceCount, b.GetFaceCount = 60, 4
        self.doc.GetBodies2.side_effect = [(a, b), None, (b, a), None]
        result = self.call("entity.counts")
        self.assertEqual(result["face_count"], 64)
        self.assertEqual(result["count_checks"], dict(limit=64, list_faces=False, list_edges=False, surfaces=True))
        self.assertEqual([row["face_count"] for row in result["bodies"]], [60, 4])

    def test_counts_must_match_each_body_even_when_total_is_constant(self):
        a, b = self.bodies
        a.GetFaceCount = mock.Mock(spec=[], side_effect=[5, 7])
        b.GetFaceCount = mock.Mock(spec=[], side_effect=[7, 5])
        result = self.call("entity.counts")
        self.assertFalse(result["ok"])
        self.assertNotIn("bodies", result)

    def test_reject_stale_context_before_any_count(self):
        with self.assertRaises(DocumentUpdateConflict):
            self.call("entity.counts", expected_update_stamp=13)
        self.doc.GetBodies2.assert_not_called()

    def test_count_contract_rejects_inconsistent_results(self):
        baseline = self.call("entity.counts")
        for key, value in (("body_count", 1), ("edge_count", 0), ("face_count", 7),
                           ("ok", False), ("count_checks", dict(baseline["count_checks"], list_edges=True))):
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result("entity.counts", dict(baseline, **{key: value}))

    def test_invalid_counts_or_unsupported_scope_never_publish_partial_results(self):
        a, b = self.bodies
        for solids, sheets, count in (([], [], 1), ([a, a], [], 2), ([a], [b], 2),
                                      ([a], [], -1), ([a], [], True), ([a], [], 1.5)):
            self.doc.GetBodies2.side_effect = lambda kind, _: sheets if kind else solids
            a.GetFaceCount = count
            result = self.call("entity.counts")
            self.assertFalse(result["ok"])
            self.assertNotIn("face_count", result)

    def test_changed_state_discards_results(self):
        from swcli.hosts import windows_multibody_references as native
        before, edit, foreground = _state(self.app, self.doc)
        with mock.patch.object(native, "_state", side_effect=[
                (before, edit, foreground), (dict(before, update_stamp=13), edit, foreground)]):
            result = self.call("entity.counts")
        self.assertFalse(result["ok"])
        self.assertFalse(result["observation"]["unchanged"])
        self.assertNotIn("count_checks", result)

    def test_cli_sdk_mcp_entity_counts(self):
        args = build_parser().parse_args(["entity", "counts", "--document", "d-ab12cd",
                                          "--if-update-stamp", "12", "--json"])
        self.assertEqual(_typed_operation(args), ("entity.counts", {}, True, "d-ab12cd", 12, None))
        failed = {"api_version": "swcli/v1", "success": False, "request_id": "id",
                  "duration_ms": 1, "error": {"code": "NativeFailure", "message": "first"}}
        with mock.patch("swcli.sdk.client.call_daemon", return_value=failed) as wire:
            Client(session_id="reader").entity.counts(document_id="d-ab12cd", expected_update_stamp=12, request_id="id")
            self.assertEqual(wire.call_args.args[:2], ("entity.counts", {}))
            self.assertEqual(wire.call_args.kwargs["expected_update_stamp"], 12)
        with mock.patch("swcli.mcp.call_daemon", return_value=failed) as wire:
            DaemonBridge(session_id="reader").call("execute", {"operation": "entity.counts",
                "parameters": {}, "document_id": "d-ab12cd", "expected_update_stamp": 12})
            self.assertEqual(wire.call_args.args[:2], ("entity.counts", {}))
            self.assertEqual(wire.call_args.kwargs["expected_update_stamp"], 12)
        with self.assertRaises(ValueError):
            validate_operation_request("entity.counts", {}, lease_id="l-ab12cd34ef56")


if __name__ == "__main__":
    unittest.main()
