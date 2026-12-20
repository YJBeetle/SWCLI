"""Profile batch dispatch against synthetic but schema-checked native replies."""

import unittest
from unittest.mock import patch

from swcli.sdk import Client, check_batch, parse_batch_plan
from test_material_profiles_api import OWNER, SKETCH, receipt
from test_profile_extrusion_api import Case, CTX
from test_sdk import envelope


def plan(x=0, y=2):
    ref = dict(step=1, field="material_profiles", point_mm=dict(x=x, y=y))
    return [dict(operation="sketch.inspect", parameters=dict(sketch_id=SKETCH, material_profiles=True)),
            dict(operation="feature.extrude-profile", parameters=dict(
                sketch_id=SKETCH, profile_id={"$ref": ref}, depth_mm=5.5, reverse=True))]


class ProfileBatch(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.read = receipt()
        self.case = Case()
        self.write = self.case.run()

    def send(self, name, params, **context):
        self.calls.append((name, params, context))
        result = self.read if len(self.calls) == 1 else self.write
        return envelope(result, request_id=context["request_id"])

    def dispatch(self, rows):
        self.calls.clear()
        with patch("swcli.sdk.client.call_daemon", side_effect=self.send):
            return Client(session_id=OWNER).execute_batch(parse_batch_plan(rows), **CTX)

    def test_profile_route(self):
        steps = parse_batch_plan(plan())
        self.assertEqual(check_batch(steps, include_types=True)["steps"][1]["bindings"][0]["value_type"],
                         "profile-handle")
        first, second = self.dispatch(plan())
        self.assertEqual(first.status, "succeeded", first.error)
        self.assertEqual(second.status, "succeeded", second.error)
        self.assertIsNone(self.calls[0][2]["lease_id"])
        self.assertEqual(self.calls[1][1], self.case.params)
        self.assertEqual(self.calls[1][2]["lease_id"], CTX["lease_id"])
        self.assertEqual([row[2]["expected_update_stamp"] for row in self.calls], [12, 12])

    def test_offline_clients_agree(self):
        from swcli.mcp import DaemonBridge
        from test_batch_inspect_preflight import cli
        expected = check_batch(parse_batch_plan(plan()))
        self.assertEqual(cli(plan()), (0, expected))
        self.assertEqual(DaemonBridge().call("batch_check", {"plan": plan()})["result"], expected)
        self.assertFalse(expected["live_state_checked"])

    def test_hole_boundary_and_outside_never_write(self):
        for x, y in [(0, 0), (0, 6), (0, 5.999999), (0, -1), (24, 4), (22, 4),
                     (-2, 2), (-1, 2), (10, 2), (20, 5)]:
            with self.subTest(x=x, y=y):
                a, b = self.dispatch(plan(x, y))
                self.assertEqual((a.status, b.status), ("succeeded", "not_executed"))
                self.assertEqual(len(self.calls), 1)

    def test_other_outline_cannot_reuse_first_boss(self):
        a, b = self.dispatch(plan(21, 4))
        self.assertEqual(a.status, "succeeded")
        profile, = [p for p in self.read["material_profiles"] if len(p["hole_contour_ids"]) == 1]
        self.assertEqual(self.calls[1][1]["profile_id"], profile["profile_id"])
        self.assertEqual(b.status, "outcome_unknown")
        self.assertEqual(len(self.calls), 2)

    def test_mutated_read_receipts_block_extrusion(self):
        for change in (lambda r: r["document"].update(active=False),
                       lambda r: r["document"].update(update_stamp=13),
                       lambda r: r.update(session_id="other"),
                       lambda r: r["material_profiles"].pop(),
                       lambda r: r["material_profiles"][0].update(hole_contour_ids=[]),
                       lambda r: r["sketch"].update(sketch_id="s-zzzzzz")):
            self.read = receipt()
            change(self.read)
            _, b = self.dispatch(plan())
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(b.status, "not_executed")

    def test_invalid_reference_rejected_before_transport(self):
        for change in (lambda a, b, ref: ref.update(point_mm={"x": False, "y": 0}),
                       lambda a, b, ref: ref.update(point_mm={"x": 0, "z": 0}),
                       lambda a, b, ref: ref.update(step=True),
                       lambda a, b, ref: ref.update(step=2),
                       lambda a, b, ref: ref.update(index=1),
                       lambda a, b, ref: ref.update(field="sketch.sketch_id"),
                       lambda a, b, ref: a["parameters"].update(material_profiles=False),
                       lambda a, b, ref: b["parameters"].update(sketch_id="s-zzzzzz"),
                       lambda a, b, ref: b["parameters"].update(depth_mm=0),
                       lambda a, b, ref: b.update(expected_update_stamp=12)):
            a, b = plan()
            change(a, b, b["parameters"]["profile_id"]["$ref"])
            with self.assertRaises(ValueError):
                check_batch(parse_batch_plan([a, b]))
            with self.assertRaises(ValueError):
                self.dispatch([a, b])
            self.assertFalse(self.calls)

    def test_receipt_path_change_is_uncertain(self):
        self.write["document"]["path"] = "elsewhere.SLDPRT"
        _, b = self.dispatch(plan())
        self.assertEqual(b.status, "outcome_unknown")

    def test_cli_dispatch_and_static_guards(self):
        from test_cli_batch import BatchCliTests
        context = ["--document", CTX["document_id"], "--lease", CTX["lease_id"], "--if-update-stamp", "12"]
        with patch("swcli.sdk.client.call_daemon", side_effect=self.send):
            code, result = BatchCliTests().run_plan(plan(), options=["--session", OWNER], context=context)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.calls[1][1], self.case.params)
        for rows in [plan(1e-322), plan(1e7), plan() + [dict(operation="document.save")],
                     [dict(plan()[0], expected_update_stamp=11), plan()[1]]]:
            with self.assertRaises(ValueError):
                self.dispatch(rows)
            self.assertFalse(self.calls)
