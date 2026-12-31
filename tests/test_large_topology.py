"""Large complete reads preserve the original bounded write-side token."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from swcli.cli import build_parser, _typed_operation
from swcli.multibody_reference_contracts import COMPARE, LARGE_LIMITS, SNAPSHOT, decode_snapshot, validate_reply
from swcli.operation_schemas import validate_operation_request
from swcli.mcp import DaemonBridge
from swcli.sdk import Client
from test_multibody_references import MultibodyFixture


class LargeTopologyTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.reader = mock.patch("swcli.hosts.windows_large_topology._chain_member",
                                 side_effect=lambda obj, name: getattr(obj, name)())
        self.reader.start()
        self.addCleanup(self.reader.stop)
        self.bodies[:] = self.bodies[:1]
        self.body1 = b = self.bodies[0]
        b.faces.extend(self.native_object(f"f{i}", GetBody=lambda: b) for i in range(65))
        b.edges.extend(self.native_object(f"e{i}", GetBody=lambda: b) for i in range(130))
        b.GetFirstFace = lambda: b.faces[0]
        self.link_faces(b)
        for i, edge in enumerate(b.edges):
            edge.GetTwoAdjacentFaces2 = lambda i=i: (b.faces[i % 66], b.faces[i % 66 + 1])
        self.ctx = dict(document_id=self.entry.document_id, expected_update_stamp=12)

    @staticmethod
    def link_faces(body):
        for face, successor in zip(body.faces, [*body.faces[1:], None]):
            face.GetNextFace = lambda next_face=successor: next_face

    def test_exact_upper_bounds_and_transport(self):
        from swcli.daemon.client import MAX_RESPONSE_BYTES
        from swcli.daemon.server import MAX_REQUEST_BYTES

        b = self.body1
        for kind, limit in LARGE_LIMITS.items():
            members = getattr(b, kind)
            for i in range(len(members), limit):
                # Similar raw reference size to the previous native staircase evidence.
                key = f"{kind}-{i:05}".ljust(560, "_")
                members.append(self.native_object(key, GetBody=lambda: b))
        self.link_faces(b)
        edges = LARGE_LIMITS["edges"]
        faces = LARGE_LIMITS["faces"]
        for i, edge in enumerate(b.edges):
            edge.GetTwoAdjacentFaces2 = lambda i=i: (b.faces[i % faces], b.faces[(i + 1) % faces])

        # Count calls directly to avoid collecting thousands of Mock call records.
        comparisons = 0

        def same(a, b):
            nonlocal comparisons
            comparisons += 1
            return int(a is b)

        self.app.IsSame = same
        capture = self.call(SNAPSHOT, dict(large_topology=True), expected_update_stamp=12)
        self.assertTrue(capture["ok"], capture.get("error"))
        ref = capture["reference"]
        self.assertGreater(len(ref), 4 << 20)
        self.assertEqual([len(capture["bodies"][0][kind]) for kind in LARGE_LIMITS], [faces, edges])
        params = dict(large_topology=True, reference=ref)
        validate_operation_request(COMPARE, params, **self.ctx)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text(json.dumps(capture), encoding="utf-8")
            args = ["entity", "reference-compare", "--large-topology", "--reference-file", str(path),
                    "--document", self.ctx["document_id"], "--if-update-stamp", "12"]
            self.assertEqual(_typed_operation(build_parser().parse_args(args))[:2], (COMPARE, params))
        request = dict(api_version="swcli/v1", request_id="test", session_id="reader",
                       operation=COMPARE, parameters=params, **self.ctx)
        self.assertLessEqual(len(json.dumps(request).encode("utf-8")) + 1, MAX_REQUEST_BYTES)
        for kind in LARGE_LIMITS:
            getattr(b, kind).reverse()
        self.link_faces(b)
        comparison = self.call(COMPARE, params, expected_update_stamp=12)
        self.assertTrue(comparison["ok"], comparison.get("error"))
        self.assertEqual(comparison["correspondence"], [
            dict(body=0, faces=list(reversed(range(faces))), edges=list(reversed(range(edges))))])
        self.assertLess(comparisons, 40 * (faces + edges))
        for operation, result in ((SNAPSHOT, capture), (COMPARE, comparison)):
            reply = dict(api_version="swcli/v1", request_id="test", success=True, duration_ms=0, result=result)
            self.assertLessEqual(len(json.dumps(reply, ensure_ascii=False).encode("utf-8")) + 1, MAX_RESPONSE_BYTES)
            if operation == COMPARE:
                validate_reply(operation, reply, request)

    def test_native_reference_budget_fails_without_partial_results(self):
        ref = self.read()["reference"]
        with mock.patch("swcli.hosts.windows_large_topology.LARGE_TOKEN_CHARS", 256):
            for token, reason in ((None, "token budget"), (ref, "index exceeds")):
                failed = self.read(token)
                self.assertFalse(failed["ok"])
                self.assertIn(reason, failed["error"]["message"])
                self.assertTrue({"bodies", "reference", "correspondence"}.isdisjoint(failed))
                self.assertTrue(failed["observation"]["unchanged"])

    def read(self, token=None, **options):
        params = dict(large_topology=True, **options)
        if token:
            params["reference"] = token
        op = COMPARE if token else SNAPSHOT
        out = self.call(op, params, expected_update_stamp=12)
        if out["ok"]:
            req = dict(request_id="test", session_id="reader", parameters=params, **self.ctx)
            reply = dict(api_version="swcli/v1", request_id="test", success=True, duration_ms=0, result=out)
            validate_reply(op, reply, req)
            with mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as sdk:
                method = getattr(Client(session_id="reader").entity, op.split(".")[1].replace("-", "_"))
                method(**params, **self.ctx, request_id="test")
                self.assertEqual(sdk.call_args.args[:2], (op, params))
            with mock.patch("swcli.mcp.call_daemon", return_value=reply) as mcp:
                DaemonBridge(session_id="reader").call("execute", dict(operation=op, parameters=params,
                                                                      request_id="test", **self.ctx))
                self.assertEqual(mcp.call_args.args[:2], (op, params))
            with self.assertRaises(ValueError):
                validate_reply(op, reply, dict(req, expected_update_stamp=13))
        return out

    def test_census_reorders_and_stays_read_only(self):
        self.app.IsSame = mock.Mock(side_effect=self.app.IsSame)
        capture = self.read()
        self.assertTrue(capture["ok"], capture.get("error"))
        ref = capture["reference"]
        self.assertEqual(decode_snapshot(ref, large=True)["version"], 3)
        with self.assertRaises(ValueError):
            decode_snapshot(ref)
        with self.assertRaises(ValueError):
            validate_operation_request(COMPARE, dict(reference=ref), **self.ctx)
        self.body1.edges.reverse()
        self.body1.faces.reverse()
        self.link_faces(self.body1)
        compare = self.read(ref)
        self.assertTrue(compare["ok"], compare.get("error"))
        row, = compare["correspondence"]
        self.assertEqual(row["edges"], list(reversed(range(132))))
        self.assertEqual(row["faces"], list(reversed(range(67))))
        self.assertLess(self.app.IsSame.call_count, 10000)

    def test_added_members_keep_every_original_identity(self):
        from copy import deepcopy
        from swcli.result_schemas import OperationResultInvalid

        ref = self.read()["reference"]
        b = self.body1
        b.faces.insert(1, self.native_object("new-face", GetBody=lambda: b))
        self.link_faces(b)
        b.edges.append(self.native_object("new-edge", GetBody=lambda: b,
                                         GetTwoAdjacentFaces2=lambda: b.faces[:2]))
        self.assertFalse(self.read(ref)["ok"])
        out = self.read(ref, allow_added_members=True)
        self.assertTrue(out["ok"], out.get("error"))
        self.assertEqual(out["added_members"], [dict(body=0, faces=[1], edges=[132])])
        self.assertEqual(out["correspondence"][0]["faces"], [0, *range(2, 68)])
        params = dict(reference=ref, large_topology=True, allow_added_members=True)
        req = dict(request_id="test", session_id="reader", parameters=params, **self.ctx)
        reply = dict(api_version="swcli/v1", request_id="test", success=True, duration_ms=0, result=out)
        with self.assertRaisesRegex(ValueError, "policy"):
            validate_reply(COMPARE, reply, dict(req, parameters=dict(reference=ref, large_topology=True)))
        for field, bad in (("faces", []), ("faces", [0]), ("edges", [132, 132]), ("body", 1)):
            altered = deepcopy(reply)
            altered["result"]["added_members"][0][field] = bad
            with self.assertRaises(OperationResultInvalid):
                validate_reply(COMPARE, altered, req)
        # No substitution: removing one old member restores the old count but not its identity.
        b.edges.pop(0)
        failed = self.read(ref, allow_added_members=True)
        self.assertFalse(failed["ok"])
        self.assertNotIn("added_members", failed)
        self.assertNotIn("correspondence", failed)
        from swcli.result_schemas import validate_operation_result
        for key in ("added_members", "correspondence", "bodies"):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(COMPARE, dict(failed, **{key: out[key]}))

    def test_additions_are_explicit_and_body_count_is_strict(self):
        ref = self.read()["reference"]
        args = ["entity", "reference-compare", "--large-topology", "--reference", ref,
                "--allow-added-members", "--document", self.entry.document_id, "--if-update-stamp", "12"]
        self.assertEqual(_typed_operation(build_parser().parse_args(args))[:2],
                         (COMPARE, dict(reference=ref, large_topology=True, allow_added_members=True)))
        with self.assertRaisesRegex(ValueError, "requires large_topology"):
            validate_operation_request(COMPARE, dict(reference=ref, allow_added_members=True), **self.ctx)
        unchanged = self.read(ref, allow_added_members=True)
        self.assertEqual(unchanged["added_members"], [dict(body=0, faces=[], edges=[])])
        other = self.body("another")
        other.GetFirstFace = lambda: other.faces[0]
        other.faces[0].GetNextFace = lambda: other.faces[1]
        other.faces[1].GetNextFace = lambda: None
        for edge in other.edges:
            edge.GetTwoAdjacentFaces2 = lambda: other.faces
        self.bodies.append(other)
        failed = self.read(ref, allow_added_members=True)
        self.assertIn("counts changed", failed["error"]["message"])

    def test_oversized_and_missing_census(self):
        b = self.body1
        b.GetFaces = mock.Mock(side_effect=AssertionError)
        b.GetEdgeCount = lambda: LARGE_LIMITS["edges"] + 1
        self.assertIn(str(LARGE_LIMITS["edges"] + 1), self.read()["error"]["message"])
        b.GetFaceCount = lambda: LARGE_LIMITS["faces"] + 1
        self.assertIn(str(LARGE_LIMITS["faces"] + 1), self.read()["error"]["message"])
        b.GetFaces.assert_not_called()

    def test_reject_duplicate_wrong_owner_and_drift(self):
        b = self.body1
        with mock.patch.object(b, "GetEdges", lambda: b.edges[:-1] + [b.edges[0]]):
            self.assertIn("repeated", self.read()["error"]["message"])
        with mock.patch.object(b.faces[0], "GetBody", lambda: object()):
            self.assertIn("owner", self.read()["error"]["message"])
        reads = iter([b.edges, b.edges[::-1]])
        with mock.patch.object(b, "GetEdges", lambda: next(reads)):
            self.assertFalse(self.read()["ok"])
        with mock.patch.object(b.faces[0], "GetNextFace", lambda: None):
            self.assertFalse(self.read()["ok"])
        with mock.patch.object(b.edges[0], "GetTwoAdjacentFaces2", lambda: []):
            self.assertFalse(self.read()["ok"])

    def test_large_token_budget_is_separate_from_legacy_and_transport(self):
        from swcli.multibody_reference_contracts import LARGE_TOKEN_CHARS, encode_snapshot
        from swcli.topology_references import _b64
        payload = decode_snapshot(self.read()["reference"], large=True)
        body, = payload["bodies"]
        body["edges"] = [_b64(i.to_bytes(4, "big") + bytes(500)) for i in range(LARGE_LIMITS["edges"])]
        token = encode_snapshot(payload, large=True)
        self.assertTrue(2**20 < len(token) <= LARGE_TOKEN_CHARS)
        validate_operation_request(COMPARE, dict(reference=token, large_topology=True), **self.ctx)
        with self.assertRaises(ValueError):
            decode_snapshot("swref3." + "A"*LARGE_TOKEN_CHARS, large=True)
        body["edges"].append(_b64(b"extra edge"))
        with self.assertRaises(ValueError):
            encode_snapshot(payload, large=True)

    def test_diagnostic_reports_count_direction_without_claiming_lineage(self):
        from swcli.result_schemas import OperationResultInvalid
        b = self.body1
        ref = self.read()["reference"]
        edge = b.edges.pop()
        shorter = self.read()["reference"]
        for added in (False, True):
            result = self.read(ref, allow_added_members=added)
            d = result["topology_diagnostic"]
            self.assertEqual(d, dict(body_index=0, kind="edges", reason="count_decreased",
                                     current_count=len(b.edges), stored_count=len(b.edges)+1, stored_indices=[]))
            req = dict(request_id="test", session_id="reader", parameters=dict(
                reference=ref, large_topology=True, allow_added_members=added), **self.ctx)
            reply = dict(api_version="swcli/v1", request_id="test", success=False, duration_ms=1, error=dict(code="Error", message="changed"), result=result)
            validate_reply(COMPARE, reply, req)
            with self.assertRaises(ValueError):
                validate_reply(COMPARE, reply, dict(req, expected_update_stamp=13))
            for altered in (dict(reason="count_increased"), dict(stored_indices=[0]), dict(body_index=True)):
                with self.assertRaises(OperationResultInvalid):
                    validate_reply(COMPARE, dict(reply, result=dict(result, topology_diagnostic=dict(d, **altered))), req)
        b.edges.append(edge)
        self.assertEqual(self.read(shorter)["topology_diagnostic"]["reason"], "count_increased")
        self.assertNotIn("topology_diagnostic", self.read(shorter, allow_added_members=True))

    def test_unresolved_is_not_proof_of_deletion(self):
        ref = self.read()["reference"]
        self.compare_resolution.side_effect = lambda ext, raw: (
            (None, 2) if raw == self.body1.faces[3].reference else self.resolve_native(ext, raw))
        result = self.read(ref)
        self.assertEqual(result["native_status"], 2)
        self.assertEqual(result["topology_diagnostic"]["reason"], "unresolved")
        self.assertEqual(result["topology_diagnostic"]["stored_indices"], [3])
        self.assertNotIn("correspondence", result)

    def test_stored_aliases_require_unique_native_matches(self):
        payload = decode_snapshot(self.read()["reference"], large=True)
        row, = payload["bodies"]
        from swcli.topology_references import _b64
        from swcli.multibody_reference_contracts import encode_snapshot
        alias = b"prior-reference"
        row["edges"][0] = _b64(alias)
        ref = encode_snapshot(payload, large=True)
        # Old bytes need not equal current bytes if the native lookup succeeds.
        self.objects[alias] = self.body1.edges[0]
        self.assertTrue(self.read(ref)["ok"])
        self.objects[alias] = self.body1.edges[1]
        failed = self.read(ref)
        self.assertIn("multiple stored", failed["error"]["message"])
        self.assertEqual(failed["topology_diagnostic"]["reason"], "many_to_one")
        self.assertEqual(failed["topology_diagnostic"]["stored_indices"], [0, 1])
        # A current byte key alone cannot identify an unrelated object.
        self.objects[alias] = type(self.body1)(reference=self.body1.edges[0].reference)
        self.assertIn("unverified", self.read(ref)["error"]["message"])

    def test_multibody_order_and_cross_body_reference(self):
        from swcli.multibody_reference_contracts import encode_snapshot
        other = self.body("additional")
        self.bodies.append(other)
        other.GetFirstFace = lambda: other.faces[0]
        other.faces[0].GetNextFace = lambda: other.faces[1]
        other.faces[1].GetNextFace = lambda: None
        for edge in other.edges:
            edge.GetTwoAdjacentFaces2 = lambda: other.faces
        ref = self.read()["reference"]
        self.bodies.reverse()
        comparison = self.read(ref)
        self.assertEqual([row["body"] for row in comparison["correspondence"]], [1, 0])
        stored = decode_snapshot(ref, large=True)
        left, right = stored["bodies"]
        left["edges"][0], right["edges"][0] = right["edges"][0], left["edges"][0]
        outcome = self.read(encode_snapshot(stored, large=True))
        self.assertFalse(outcome["ok"])
        self.assertNotIn("correspondence", outcome)

    def test_reopen_audit_rejects_equal_count_misbinding(self):
        from copy import deepcopy
        from scripts.ci.check_topology_reopen import check_reopen

        captured = self.read()
        ref = captured["reference"]
        self.body1.faces.reverse()
        self.link_faces(self.body1)
        compared = deepcopy(self.read(ref))
        with self.assertRaisesRegex(ValueError, "bound"):
            check_reopen(captured, compared, submitted_reference=ref)
        compared["document"]["document_id"] = "d-reopen"
        # Distinguish two otherwise identical synthetic faces by their areas.
        captured = deepcopy(captured)
        captured["bodies"][0]["faces"][0] = dict(captured["bodies"][0]["faces"][0], area_mm2=987.0)
        compared["bodies"][0]["faces"][-1] = dict(compared["bodies"][0]["faces"][-1], area_mm2=987.0)
        with self.assertRaisesRegex(ValueError, "bound"):
            check_reopen(captured, compared, submitted_reference=ref + "x")
        report = check_reopen(captured, compared, submitted_reference=ref)
        self.assertEqual(report["faces_reordered"], 66)
        order = compared["correspondence"][0]["faces"]
        order[0], order[1] = order[1], order[0]
        with self.assertRaisesRegex(ValueError, "differs at body"):
            check_reopen(captured, compared, submitted_reference=ref)

    def test_group_budget_and_ambiguous_owner(self):
        body = self.body1
        for edge in body.edges:
            edge.GetTwoAdjacentFaces2 = lambda: body.faces[:2]
        self.assertIn("too many edges", self.read()["error"]["message"])
        self.assertEqual(self.compare_resolution.call_count, 0)

    def test_scope_and_cli(self):
        for op, params in ((SNAPSHOT, {}), (COMPARE, {"reference": self.read()["reference"]})):
            args = ["entity", op.split(".")[1], "--large-topology", "--document", self.entry.document_id,
                    "--if-update-stamp", "12"]
            if params:
                args += ["--reference", params["reference"]]
            params["large_topology"] = True
            self.assertEqual(_typed_operation(build_parser().parse_args(args))[:2], (op, params))
            with self.assertRaises(ValueError):
                validate_operation_request(op, params, document_id=self.entry.document_id)
