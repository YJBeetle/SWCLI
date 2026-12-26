"""Pagination, measured lengths, adjacency, session binding and public clients."""

import math
import struct
from types import SimpleNamespace
from unittest import mock

from swcli import cli, mcp
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.edge_page import OP, TOTAL_LIMIT, validate_reply
from swcli.hosts.windows_entity_observation import FaceBinding
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from test_multibody_references import MultibodyFixture


class EdgePageTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.configure(3, 2)
        self.ctx = dict(document_id=self.entry.document_id, expected_update_stamp=12)

    def configure(self, *counts):
        self.bodies = [self.body(str(i)) for i in range(len(counts))]
        self.measured = []
        for b, (body, n) in enumerate(zip(self.bodies, counts)):
            body.faces[0].GetArea = 1e-6
            body.faces[1].GetArea = 2e-6
            body.edges[:] = [self.edge(body, b, i) for i in range(n)]
            body.GetEdges = mock.Mock(spec=[], side_effect=lambda body=body: body.edges)

    def edge(self, body, b, i):
        extent = (i + 1) * .001

        def length(a, z):
            self.measured.append((b, i, a, z))
            return z - a

        curve = SimpleNamespace(IsLine=True, IsCircle=False, LineParams=[0, 0, 0, 1, 0, 0],
                                GetLength3=length)
        params = SimpleNamespace(StartPoint=[0, 0, 0], EndPoint=[extent, 0, 0], CurveType=3001,
                                 UMinValue=0., UMaxValue=extent, Sense=True)
        return self.native_object(f"edge-{b}-{i}", GetBody=lambda: body, GetCurve=curve, GetCurveParams3=params,
                                  GetTwoAdjacentFaces2=lambda: body.faces)

    def read(self, **params):
        return self.call(OP, params, expected_update_stamp=12)

    def reject(self, **params):
        result = self.read(**params)
        self.assertFalse(result["ok"], result)
        self.assertIn("error", result)
        self.assertFalse({"edges", "offset", "next_cursor", "face_area_mm2"} & result.keys())

    def face_id(self):
        body = self.bodies[0]
        face = body.faces[0]
        face.GetEdgeCount = len(body.edges)
        face.GetEdges = lambda: body.edges
        return self.entry.entities.register_faces(
            [FaceBinding(f, body, f.reference) for f in body.faces], configuration="Default", update_stamp=12)[0]

    def test_multibody_offsets_thresholds_and_reordered_bodies(self):
        page = self.read(page_size=2, short_edge_mm=2., small_face_mm2=1.)
        self.assertTrue(page["ok"], page)
        self.assertEqual(page["edge_counts"], [3, 2])
        self.assertEqual(page["short_edge_offsets"], [0, 1])
        self.assertEqual(page["small_face_offsets"], [0, 1])
        self.assertEqual(page["edges"][1]["adjacent_areas_mm2"], [1, 2])
        self.assertNotIn("entity_id", page["edges"][0]["edge"])
        self.bodies.reverse()
        page = self.read(cursor=page["next_cursor"])
        self.assertEqual(page["short_edge_offsets"], [1])
        self.assertEqual([r["body_index"] for r in page["edges"]], [0, 1])
        last = self.read(cursor=page["next_cursor"])
        self.assertFalse(last["has_more"])
        self.assertEqual(last["visited_count"], 1)
        self.assertNotIn("next_cursor", last)
        self.assertFalse(self.entry.surface_cursors)
        self.app.ActivateDoc3.assert_not_called()

    def test_large_linear_traversal(self):
        self.configure(1055)
        same = mock.Mock(side_effect=self.app.IsSame)
        self.app.IsSame = same
        page = self.read(page_size=64)
        self.assertEqual(len(self.measured), 64)
        self.bodies[0].GetEdges.assert_called_once()
        while page["has_more"]:
            page = self.read(cursor=page["next_cursor"])
            self.assertTrue(page["ok"], page.get("error"))
        self.assertEqual([r[1] for r in self.measured], list(range(1055)))
        self.assertLess(same.call_count, 12 * 1055)
        self.assertEqual(self.bodies[0].GetEdges.call_count, 2)

    def test_local_face_only_and_absent_target(self):
        self.configure(5)
        token = self.face_id()
        page = self.read(face_id=token, page_size=3)
        self.assertTrue(page["ok"], page)
        self.assertEqual(page["face_area_mm2"], 1.)
        self.assertEqual(page["scope"], "face-boundary")
        self.assertEqual(self.read(cursor=page["next_cursor"])["face_id"], token)
        self.bodies[0].GetEdges.assert_not_called()
        self.bodies[0].edges[0].GetTwoAdjacentFaces2 = [self.bodies[0].faces[1]] * 2
        self.reject(face_id=token)
        self.reject(face_id="e-xxxxxx")
        self.objects[self.bodies[0].faces[0].reference] = self.bodies[0].faces[1]
        self.reject(face_id=token)

    def test_length_uses_negative_reversed_trim_and_classifies_circles(self):
        self.configure(1)
        edge = self.bodies[0].edges[0]
        edge.GetCurve = SimpleNamespace(IsLine=False, IsCircle=True, CircleParams=[0, 0, 0, 0, 0, 1, .003],
                                        GetLength3=mock.Mock(return_value=.003 * math.pi))
        edge.GetCurveParams3 = SimpleNamespace(StartPoint=[.003, 0, 0], EndPoint=[-.003, 0, 0], CurveType=3002,
                                              UMinValue=-math.pi, UMaxValue=0., Sense=False)
        row, = self.read()["edges"]
        edge.GetCurve.GetLength3.assert_called_once_with(0., math.pi)
        self.assertAlmostEqual(row["length_mm"], 3 * math.pi)
        edge.GetCurve.GetLength3.return_value = .006
        self.reject()

    def test_general_curve_endpoints_before_length(self):
        self.configure(1)
        edge = self.bodies[0].edges[0]
        status, = struct.unpack("<d", struct.pack("<ii", 1, 0))
        edge.GetCurve.IsLine = False
        edge.GetCurveParams3.CurveType = 3005
        edge.GetCurve.Evaluate2 = lambda u, n: (u, 0., 0., status)
        self.assertEqual(self.read()["edges"][0]["length_mm"], 1.)
        edge.GetCurve.Evaluate2 = lambda u, n: (u, .001, 0., status)
        self.reject()
        self.assertEqual(len(self.measured), 1)

    def test_invalid_native_lengths_and_areas(self):
        edge = self.bodies[0].edges[0]
        for value in (None, 0, False, -1., math.inf, math.nan, .0001, .002):
            edge.GetCurve.GetLength3 = lambda a, b: value
            self.reject()
        self.configure(1)
        self.bodies[0].faces[0].GetArea = math.nan
        self.reject()

    def test_cursor_binding_and_drift(self):
        token = self.read(page_size=1)["next_cursor"]
        with self.assertRaisesRegex(ValueError, "foreign"):
            execute_operation(self.app, OP, dict(cursor=token), documents=self.registry, session_id="other", **self.ctx)
        self.reject(cursor=token, short_edge_mm=2)
        with self.assertRaisesRegex(ValueError, "expired"):
            self.read(cursor=token)
        self.reject(cursor=self.read(page_size=2)["next_cursor"], page_size=3)
        token = self.read(page_size=2)["next_cursor"]
        self.doc.ConfigurationManager.ActiveConfiguration.Name = "alt"
        self.reject(cursor=token)
        token = self.read(page_size=2)["next_cursor"]
        self.doc.GetUpdateStamp = lambda: 13
        with self.assertRaises(DocumentUpdateConflict):
            self.read(cursor=token)
        self.assertFalse(self.call(OP, {"cursor": token}, expected_update_stamp=13)["ok"])

    def test_duplicate_foreign_incomplete_and_extra(self):
        self.bodies[0].GetEdgeCount = TOTAL_LIMIT
        self.reject()
        self.bodies[0].GetEdges.assert_not_called()
        for count in (1, 7):
            self.bodies[0].GetEdgeCount = count
            self.reject()
        self.configure(3, 2)
        self.bodies[0].edges[-1] = self.bodies[0].edges[0]
        self.configure(3, 2)
        self.bodies[0].edges[0].GetBody = self.bodies[1]
        self.reject()
        self.configure(3, 2)
        self.bodies[0].faces[1].GetBody = self.bodies[1]
        self.reject()

    def test_same_count_final_replacement_and_modified_flag(self):
        self.configure(3)
        token = self.read(page_size=2)["next_cursor"]
        self.bodies[0].edges[0] = self.edge(self.bodies[0], 0, 8)
        self.reject(cursor=token)
        def change(a, b):
            self.doc.GetSaveFlag = True
            return b - a
        self.bodies[0].edges[-1].GetCurve.GetLength3 = change
        self.reject()

    def test_request_validation_and_clients(self):
        for bad in (dict(page_size=65), dict(page_size=True), dict(page_size=0), dict(cursor="sfpg-"+"0"*32),
                    dict(face_id="e-abc123\n"), dict(short_edge_mm=0), dict(small_face_mm2=math.inf)):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, bad, **self.ctx)
        for bad in (dict(document_id="active"), dict(expected_update_stamp=True), dict(expected_update_stamp=None)):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, {}, **dict(self.ctx, **bad))
        params = dict(page_size=2, short_edge_mm=1., small_face_mm2=2.)
        args = cli.build_parser().parse_args(["entity", "edge-page", "--document", self.entry.document_id,
                                              "--if-update-stamp", "12", "--page-size", "2",
                                              "--short-edge-mm", "1", "--small-face-mm2", "2", "--json"])
        self.assertEqual(cli._typed_operation(args), (OP, params, True, self.entry.document_id, 12, None))
        response = dict(api_version="swcli/v1", request_id="page", duration_ms=1,
                        success=True, result=self.read(**params))
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as bridge:
            Client(session_id="reader").entity.edge_page(request_id="page", **self.ctx, **params).require_result()
            mcp.DaemonBridge(session_id="reader").call("execute", dict(operation=OP, parameters=params,
                                                                     request_id="page", **self.ctx))
        for wire in (sdk, bridge):
            self.assertEqual(wire.call_args.args, (OP, params))

    def test_reply_correlation_and_incomplete_results(self):
        request = dict(request_id="page", session_id="reader", parameters=dict(page_size=3, short_edge_mm=1.), **self.ctx)
        result = self.read(**request["parameters"])
        reply = dict(api_version="swcli/v1", request_id="page", duration_ms=1, success=True, result=result)
        validate_reply(OP, reply, request)
        for change in (dict(session_id="other"), dict(document_id="d-123456"), dict(expected_update_stamp=11),
                       dict(parameters=dict(page_size=3, short_edge_mm=2.))):
            with self.assertRaises(ValueError):
                validate_reply(OP, reply, dict(request, **change))
        for change in (dict(short_edge_offsets=[2]), dict(edges=result["edges"][1:]),
                       dict(has_more=False), dict(visited_count=3.), dict(face_id="e-abc123")):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **change))
        reply["result"] = self.read(cursor=result["next_cursor"])
        request["parameters"] = dict(cursor=result["next_cursor"])
        validate_reply(OP, reply, request)
        with self.assertRaisesRegex(ValueError, "cursor"):
            validate_reply(OP, reply, dict(request, parameters=dict(cursor="edpg-"+"0"*32)))
