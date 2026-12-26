"""Small faces use traversal offsets even on sparse filtered pages."""

import unittest
from unittest import mock

from swcli import cli, mcp
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.surface_page import OP, validate_reply
import test_surface_page


class SurfacePageAreaTests(unittest.TestCase):
    def setUp(self):
        self.f = test_surface_page.SurfacePageTests()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.f.large(6, 3)
        self.ctx = dict(document_id=self.f.entry.document_id, expected_update_stamp=12)

    def test_sparse_full_and_empty_pages(self):
        page = self.f.read(page_size=4, surface_kind="plane", small_face_mm2=4.)
        self.assertEqual(page["small_face_offsets"], [0, 1, 3])
        next_page = self.f.read(cursor=page["next_cursor"], small_face_mm2=4.)
        self.assertEqual(next_page["small_face_offsets"], [2, 3])
        last = self.f.read(cursor=next_page["next_cursor"], small_face_mm2=4.)
        self.assertEqual(last["small_face_offsets"], [])
        self.assertFalse(last["has_more"])
        self.assertNotIn("small_face_offsets", self.f.read())
        for forged in ([0, 1, 2], [0, 1], [0., 1, 3]):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(page, small_face_offsets=forged))

    def test_invalid_thresholds_and_drift(self):
        for params in (dict(small_face_mm2=-1), dict(small_face_mm2=True),
                       dict(small_face_mm2=1., points_mm=[[1, 2, 3]], samples_only=True)):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, params, **self.ctx)
        for params in ({}, dict(small_face_mm2=2.)):
            cursor = self.f.read(page_size=3, small_face_mm2=1.)["next_cursor"]
            failure = self.f.read(cursor=cursor, **params)
            self.assertFalse(failure["ok"])
            self.assertNotIn("small_face_offsets", failure)

    def test_transport_and_echo(self):
        args = cli.build_parser().parse_args(["entity", "surface-page", "--document", self.f.entry.document_id,
                                              "--if-update-stamp", "12", "--small-face-mm2", "2", "--json"])
        params = dict(small_face_mm2=2.)
        self.assertEqual(cli._typed_operation(args), (OP, params, True, self.f.entry.document_id, 12, None))
        response = dict(api_version="swcli/v1", request_id="area", duration_ms=1,
                        success=True, result=self.f.read(**params))
        request = dict(request_id="area", session_id="reader", parameters={}, **self.ctx)
        with self.assertRaisesRegex(ValueError, "small_face_mm2"):
            validate_reply(OP, response, request)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as bridge:
            Client(session_id="reader").entity.surface_page(request_id="area", **self.ctx, **params).require_result()
            mcp.DaemonBridge(session_id="reader").call("execute", dict(operation=OP, parameters=params,
                                                                     request_id="area", **self.ctx))
        for wire in (sdk, bridge):
            self.assertEqual(wire.call_args.args, (OP, params))
