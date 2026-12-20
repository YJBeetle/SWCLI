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

    def test_save_on_pathless_part_stops_before_extrusion(self):
        rows = plan() + [dict(operation="document.save")]
        check_batch(parse_batch_plan(rows))
        self.assertEqual([r.status for r in self.dispatch(rows)], ["succeeded", "not_executed", "not_executed"])
        self.assertEqual(len(self.calls), 1)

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
        for rows in [plan(1e-322), plan(1e7), plan() + [dict(operation="document.save-as")],
                     [dict(plan()[0], expected_update_stamp=11), plan()[1]]]:
            with self.assertRaises(ValueError):
                self.dispatch(rows)
            self.assertFalse(self.calls)


def edit_plan(x=0, y=2):
    from copy import deepcopy

    check, boss = plan(x, y)
    check["parameters"]["circle_relations"] = True
    binding = deepcopy(boss["parameters"]["profile_id"])
    boss["parameters"]["profile_id"]["$ref"]["step"] = 3
    edit = dict(operation="sketch.link-diameter", parameters=dict(
        sketch_id=SKETCH, profile_id=binding, mode="set", from_mm=1, diameter_mm=2,
        segment_ids={"$ref": dict(step=1, field="profile.holes", count=2)}))
    return [check, edit, deepcopy(check), boss]


def inspected(diameter, stamp, neighbor=2):
    from swcli.material_profile_replies import describe_profiles, profile_index
    from test_material_profiles_api import DOC, fixture, inspect
    from test_sdk import document

    scope = OWNER, DOC, SKETCH, stamp
    host = fixture()
    host.document.GetUpdateStamp = stamp
    result = inspect(host, scope)
    result.update(document=dict(document(stamp), modified=True), session_id=OWNER)
    result["sketch"]["sketch_id"] = SKETCH
    circles = sorted((s for s in result["segments"] if s["geometry"].get("complete_circle")),
                     key=lambda s: s["geometry"]["center_mm"]["x"])
    for s, r in zip(circles, (diameter/2, diameter/2, neighbor)):
        s["geometry"]["radius_mm"] = float(r)
    ids = [s["references"]["segment"] for s in circles[:2]]
    result["material_profiles"] = describe_profiles(profile_index(
        result["segments"], result["model_to_sketch_transform"], scope))
    result["circle_relations"] = [
        dict(kind="equal_radius", first=ids[0], second=ids[1]),
        dict(kind="diameter", segment=ids[0], diameter_mm=diameter, driven_state=2, read_only=False,
             configuration="Default", native_name="D1@Sketch1")]
    return result, ids


class EditBatch(unittest.TestCase):
    def setUp(self):
        from test_profile_linked_diameter import scoped

        self.calls = []
        self.first, self.initial = inspected(1, 10)
        self.fresh, self.updated = inspected(2, 12)
        self.profile = next(p for p in self.first["material_profiles"] if len(p["hole_contour_ids"]) == 2)
        self.edit = dict(scoped(), session_id=OWNER, mode="set", added_pairs=0, sketch_id=SKETCH,
                         from_mm=1, diameter_mm=2, segment_ids=self.initial, profile_id=self.profile["profile_id"],
                         centers_mm=[[-2, 2], [2, 2]], diameters_mm=[2, 2], before_update_stamp=10,
                         final_update_stamp=12, document=self.fresh["document"].copy())
        self.boss = Case().run()

    def run_plan(self, rows):
        self.calls.clear()
        replies = iter((self.first, self.edit, self.fresh, self.boss, getattr(self, "save", None)))

        def send(op, params, **kwargs):
            self.calls.append((op, params, kwargs))
            return envelope(next(replies), request_id=kwargs["request_id"])

        with patch("swcli.sdk.client.call_daemon", side_effect=send):
            return Client(session_id=OWNER).execute_batch(parse_batch_plan(rows),
                                                        **dict(CTX, expected_update_stamp=10))

    def saved_plan(self):
        for reply in (self.first, self.edit, self.fresh, self.boss):
            reply["document"]["path"] = "part.SLDPRT"
        doc = self.boss["document"].copy()
        self.save = dict(action="document.save", ok=True, session_id=OWNER, document=doc,
                         document_after=dict(doc, modified=False, update_stamp=15), api_saved=True,
                         save_errors=0, save_warnings=0, save_error_names=[], save_warning_names=[])
        return edit_plan() + [dict(operation="document.save", parameters={})]

    def test_explicit_save_after_verified_boss(self):
        rows = self.saved_plan()
        check_batch(parse_batch_plan(rows))
        results = self.run_plan(rows)
        self.assertEqual([r.status for r in results], ["succeeded"] * 5, [r.error for r in results])
        self.assertEqual(self.calls[-1][:2], ("document.save", {}))
        self.assertEqual(self.calls[-1][2]["expected_update_stamp"], 14)
        self.assertEqual(self.calls[-1][2]["lease_id"], CTX["lease_id"])

    def test_save_requires_existing_path_before_edit(self):
        rows = self.saved_plan()
        self.first["document"]["path"] = ""
        self.assertEqual([r.status for r in self.run_plan(rows)], ["succeeded"] + ["not_executed"] * 4)
        self.assertEqual(len(self.calls), 1)

    def test_save_stops_after_wrong_boss(self):
        rows = self.saved_plan()
        self.boss["document"]["path"] = "other.SLDPRT"
        self.assertEqual(self.run_plan(rows)[-1].status, "not_executed")
        self.assertEqual(len(self.calls), 4)

    def test_wrong_save_stamp_is_uncertain(self):
        rows = self.saved_plan()
        self.save["document"]["update_stamp"] = 12
        self.assertEqual(self.run_plan(rows)[-1].status, "outcome_unknown")

    def test_no_duplicate_or_configurable_save(self):
        rows = self.saved_plan()
        for extra in (rows[-1:], [dict(operation="document.save", parameters=dict(output="x"))],
                      [dict(operation="document.save", parameters={}, expected_update_stamp=14)]):
            with self.assertRaises(ValueError):
                self.run_plan((rows if extra == rows[-1:] else rows[:-1]) + extra)
            self.assertFalse(self.calls)

    def test_uses_refreshed_profile_and_same_lease(self):
        report = check_batch(parse_batch_plan(edit_plan()), include_types=True)
        self.assertEqual(report["steps"][1]["bindings"][1]["value_type"], "circle-handles")
        results = self.run_plan(edit_plan())
        self.assertEqual([r.status for r in results], ["succeeded"] * 4, [r.error for r in results])
        self.assertEqual([r[2]["expected_update_stamp"] for r in self.calls], [10, 10, 12, 12])
        self.assertEqual([r[2]["lease_id"] for r in self.calls], [None, CTX["lease_id"]] * 2)
        self.assertEqual(self.calls[1][1]["segment_ids"], self.initial)
        self.assertNotEqual(self.calls[1][1]["profile_id"], self.calls[3][1]["profile_id"])

    def test_covered_point_stops_before_edit(self):
        results = self.run_plan(edit_plan(-1.25, 2))
        self.assertEqual(len(self.calls), 1)
        self.assertIn("cover the material point", str(results[1].error))

    def test_old_driver_count_and_foreign_region(self):
        for rows in (edit_plan(), edit_plan(21, 4)):
            rows[1]["parameters"]["segment_ids"]["$ref"]["count"] = 3
            self.assertEqual(self.run_plan(rows)[1].status, "not_executed")
            self.assertEqual(len(self.calls), 1)
        self.first["circle_relations"][1]["read_only"] = True
        self.assertEqual(self.run_plan(edit_plan())[1].status, "not_executed")

    def test_changed_neighbor_or_swapped_driver_blocks_boss(self):
        for case in ("neighbor", "swap", "stamp", "name"):
            self.fresh, ids = inspected(2, 14 if case == "stamp" else 12, 1.9 if case == "neighbor" else 2)
            if case == "swap":
                self.fresh["circle_relations"][1]["segment"] = ids[1]
            if case == "name":
                self.fresh["circle_relations"][1]["native_name"] = "D2@Sketch1"
            replies = self.run_plan(edit_plan())
            self.assertEqual(len(self.calls), 3, case)
            third = "outcome_unknown" if case == "stamp" else "succeeded"
            self.assertEqual([r.status for r in replies], ["succeeded", "succeeded", third, "not_executed"])

    def test_static_plan_rejects_old_reference_or_changed_selector(self):
        for action in (lambda p: p[3]["parameters"]["profile_id"]["$ref"].update(step=1),
                       lambda p: p[1]["parameters"]["profile_id"]["$ref"]["point_mm"].update(x=1),
                       lambda p: p[2].update(expected_update_stamp=10),
                       lambda p: p[2]["parameters"].update(material_profiles=1),
                       lambda p: p[2]["parameters"].update(circle_relations=1.0),
                       lambda p: p[1]["parameters"].update(mode="create"),
                       lambda p: p[1]["parameters"].update(diameter_mm=1),
                       lambda p: p[1]["parameters"]["segment_ids"]["$ref"].update(count=True)):
            rows = edit_plan()
            action(rows)
            with self.assertRaises(ValueError):
                check_batch(parse_batch_plan(rows))
            with self.assertRaises(ValueError):
                self.run_plan(rows)
            self.assertFalse(self.calls)
