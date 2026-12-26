"""Compact surface pages report local offsets but retain absolute sample positions."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import unittest
from unittest import mock

from jsonschema import Draft202012Validator

import test_surface_page_points as fixtures
from swcli import PROTOCOL_VERSION, cli, mcp
from swcli.operation_schemas import OPERATION_SCHEMAS, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError
from swcli.surface_page import OP


class PageSamplesOnlyTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SurfacePagePointsTests()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.params = dict(points_mm=self.fx.points, samples_only=True)

    def compact(self, **params):
        result = self.fx.page(**self.params, **params)
        self.assertNotIn("faces", result)
        return result

    def test_relative_offsets_and_absolute_samples_across_bodies(self):
        first = self.compact(page_size=4, surface_kind="plane")
        self.assertEqual(first["matched_offsets"], [0, 1, 3])
        second = self.compact(cursor=first["next_cursor"])
        self.assertEqual((second["offset"], second["visited_count"]), (4, 4))
        self.assertEqual(second["matched_offsets"], [0, 1, 2])
        self.assertEqual([(s["body_index"], s["face_index"]) for s in second["page_samples"]],
                         [(0, 4), (1, 0), (0, 4), (0, 4)])
        self.assertEqual([s["tied_faces"] for s in second["page_samples"]], [2, 1, 1, 2])
        last = self.compact(cursor=second["next_cursor"])
        self.assertEqual((last["offset"], last["matched_offsets"]), (8, [0]))
        self.assertEqual([s["face_index"] for s in last["page_samples"]], [3]*4)
        self.assertFalse(last["has_more"])
        self.fx.f.bodies[1].faces[2].GetClosestPointOn.assert_not_called()
        for body in self.fx.f.bodies:
            body.GetFaces.assert_not_called()

    def test_full_page_boundary_and_short_final_page(self):
        self.fx.layout(65)
        first = self.compact(page_size=64)
        self.assertEqual(first["matched_offsets"], list(range(64)))
        last = self.compact(cursor=first["next_cursor"])
        self.assertEqual((last["offset"], last["matched_offsets"]), (64, [0]))
        self.assertEqual([s["face_index"] for s in last["page_samples"]], [64]*4)
        for page, offsets in ((first, list(range(63))), (last, [1]), (last, [64])):
            with self.subTest(offsets=offsets), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(page, matched_offsets=offsets))

    def test_empty_filtered_page_then_one_hit(self):
        first = self.compact(page_size=2, surface_kind="cylinder")
        self.assertEqual((first["matched_offsets"], first["page_samples"]), ([], []))
        self.fx.bind.assert_not_called()
        second = self.compact(cursor=first["next_cursor"])
        self.assertEqual(second["matched_offsets"], [0])
        self.assertEqual([s["face_index"] for s in second["page_samples"]], [2]*4)
        for forged in (dict(first, matched_offsets=[0]), dict(first, page_samples=second["page_samples"]),
                       dict(second, page_samples=[]), dict(second, matched_offsets=[])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, forged)

    def test_schema_and_semantics_require_points_and_literal_true(self):
        schema = Draft202012Validator(OPERATION_SCHEMAS[OP])
        schema.validate(self.params)
        invalid = [dict(self.params, samples_only=v) for v in (False, 1, None, "true")]
        invalid.extend([dict(samples_only=True), dict(samples_only=True, points_mm=[]),
                        dict(samples_only=True, cursor="sfpg-"+"a"*32)])
        for candidate in invalid:
            with self.subTest(params=candidate):
                self.assertFalse(schema.is_valid(candidate))
                with self.assertRaises(ValueError):
                    validate_operation_request(OP, candidate, **self.fx.ctx)

    def test_cursor_refuses_switching_modes_even_on_an_empty_page(self):
        full = dict(points_mm=self.fx.points)
        for initial, resume in ((self.params, full), (full, self.params),
                                (self.params, dict(self.params, points_mm=self.fx.points[::-1]))):
            with self.subTest(initial=initial, resume=resume):
                token = self.fx.page(page_size=2, surface_kind="cylinder", **initial)["next_cursor"]
                failed = self.fx.f.read(cursor=token, **resume)
                self.assertFalse(failed["ok"], failed)
                self.assertTrue({"faces", "matched_offsets", "page_samples", "next_cursor"}.isdisjoint(failed))
                self.assertNotIn(token, self.fx.f.entry.surface_cursors)
        self.fx.bind.assert_not_called()

    def test_failed_candidate_yields_no_partial_offsets_or_cursor(self):
        self.fx.f.bodies[0].faces[1].GetClosestPointOn.return_value = None
        failure = self.fx.f.read(page_size=3, **self.params)
        self.assertFalse(failure["ok"])
        self.assertTrue({"faces", "matched_offsets", "page_samples", "next_cursor"}.isdisjoint(failure))
        self.assertFalse(self.fx.f.entry.surface_cursors)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(failure, matched_offsets=[]))

    def test_rejects_forged_offsets_and_unmatched_samples(self):
        first = self.compact(page_size=4, surface_kind="plane")
        page = self.compact(cursor=first["next_cursor"])
        for offsets in ([0, 1, 1], [0, 2, 1], [0, 1, 4], [-1, 0, 1], [0, 1.0, 2],
                        [False, 1, 2], [0, 2, 3], [4, 5, 6]):
            with self.subTest(offsets=offsets), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(page, matched_offsets=offsets))
        for change in (dict(body_index=0, face_index=0), dict(body_index=1, face_index=2),
                       dict(body_index=0, face_index=5), dict(tied_faces=4)):
            forged = deepcopy(page)
            forged["page_samples"][0].update(change)
            with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, forged)
        for key in ("matched_offsets", "page_samples"):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, {k: v for k, v in page.items() if k != key})
        full = self.fx.page(page_size=4, points_mm=self.fx.points, surface_kind="plane")
        self.assertNotIn("matched_offsets", full)
        self.assertEqual(full["page_samples"], first["page_samples"])
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(first, faces=full["faces"]))

    def check_clients(self, params, result, *, accepted):
        reply = dict(api_version=PROTOCOL_VERSION, request_id="page", duration_ms=1,
                     success=True, result=result)
        argv = ["--session", "reader", "--request-id", "page", "entity", "surface-page",
                "--document", self.fx.ctx["document_id"], "--if-update-stamp", "12", "--json"]
        for key, value in params.items():
            argv.append("--" + key.replace("_", "-"))
            if key != "samples_only":
                argv.append(value if isinstance(value, str) else json.dumps(value))
        with mock.patch("swcli.cli.call_daemon", return_value=deepcopy(reply)) as command, \
             redirect_stdout(StringIO()) as out:
            code = cli.main(argv)
        payload = json.loads(out.getvalue())
        if accepted:
            self.assertEqual(code, 0, payload)
            self.assertEqual(payload["matched_offsets"], result["matched_offsets"])
            self.assertEqual(payload["page_samples"], result["page_samples"])
            self.assertNotIn("faces", payload)
        else:
            self.assertEqual(code, 1, payload)
            self.assertTrue(payload["outcome_unknown"])
            self.assertTrue({"matched_offsets", "page_samples", "faces"}.isdisjoint(payload))
        with mock.patch("swcli.sdk.client.call_daemon", return_value=deepcopy(reply)) as sdk:
            page = Client(session_id="reader").entity.surface_page
            if accepted:
                self.assertEqual(page(request_id="page", **self.fx.ctx, **params).require_result(), result)
            else:
                with self.assertRaises(ProtocolError):
                    page(request_id="page", **self.fx.ctx, **params)
        with mock.patch("swcli.mcp.call_daemon", return_value=deepcopy(reply)) as bridge:
            response = mcp.DaemonBridge(session_id="reader").call(
                "execute", dict(operation=OP, parameters=params, request_id="page", **self.fx.ctx))
            if accepted:
                self.assertEqual(response, reply)
            else:
                self.assertFalse(response["success"])
                self.assertTrue(response["outcome_unknown"])
                self.assertNotIn("result", response)
        for wire in (command, sdk, bridge):
            wire.assert_called_once()
            self.assertEqual(wire.call_args.args, (OP, params))
            self.assertEqual(wire.call_args.kwargs["expected_update_stamp"], 12)

    def test_clients_bind_mode_and_points_on_empty_and_nonempty_pages(self):
        start = dict(self.params, page_size=2, surface_kind="cylinder")
        empty = self.fx.page(**start)
        self.check_clients(start, empty, accepted=True)
        full_params = {k: v for k, v in start.items() if k != "samples_only"}
        full = self.fx.page(**full_params)
        self.check_clients(full_params, empty, accepted=False)
        self.check_clients(start, full, accepted=False)
        resume = dict(self.params, cursor=empty["next_cursor"])
        page = self.fx.page(**resume)
        self.check_clients(resume, page, accepted=True)
        self.check_clients(dict(resume, points_mm=self.fx.points[::-1]), page, accepted=False)
        self.check_clients(resume, dict(page, matched_offsets=[1]), accepted=False)
        self.check_clients(resume, dict(page, page_samples=page["page_samples"][:-1]), accepted=False)
