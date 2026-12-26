"""Portable SDK checks for binding mixed contour receipts to the next write."""
from copy import deepcopy
import math
import unittest
from unittest.mock import patch

from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client, ProtocolError, parse_batch_plan
from test_batch_contour_reference import PLAN, reply
from test_batch_model_references import CONTEXT, DOC, FID, REREAD, SID
from test_contour_geometry import arc, line, point
from test_sdk import envelope


def notched(holes=True):
    """The 20 mm square, semicircular notch and four holes of multiloop01."""
    params = dict(plane="front", profile="mixed", start_mm=point(30, 30), segments=[
        line(50, 30), line(50, 50), line(45, 50),
        dict(kind="arc3", through_mm=point(40, 45), end_mm=point(35, 50)),
        line(30, 50), line(30, 30)])
    if holes:
        params["holes"] = [dict(center_mm=point(x, y), radius_mm=1.5)
                           for x in (34, 46) for y in (34, 42)]
    return params


def mixed_plan(params=None):
    plan = deepcopy(PLAN)
    plan[0]["parameters"] = notched() if params is None else params
    return plan


def sketch_evidence(result, params):
    # Independent analytic values. A native arc may run backwards provided
    # both endpoints and the rotation are reversed together.
    if params == dict(PLAN[0]["parameters"], profile="mixed"):
        # The existing capsule fixture is also a valid explicit mixed loop.
        result["dimensions"]["profile"] = "mixed"
        return
    dimensions = deepcopy(params)
    result["plane"] = dimensions.pop("plane")
    proof = result["geometry_verification"]
    if len(dimensions["segments"]) == 2:
        sign = 1 if dimensions["segments"][1]["direction"] == "ccw" else -1
        area, perimeter = sign * 12.5 * math.pi, 10 + 5 * math.pi
        proof["segments"] = [
            dict(kind=0, start_mm=[-5, 0], end_mm=[5, 0], length_mm=10),
            dict(kind=1, start_mm=[-5, 0], end_mm=[5, 0], length_mm=5 * math.pi,
                 center_mm=[0, 0], radius_mm=5, rotation=-sign)]
    else:
        area, perimeter = 400 - 12.5 * math.pi, 70 + 5 * math.pi
        proof["segments"] = [
            dict(kind=0, start_mm=[30, 30], end_mm=[50, 30], length_mm=20),
            dict(kind=0, start_mm=[50, 30], end_mm=[50, 50], length_mm=20),
            dict(kind=0, start_mm=[50, 50], end_mm=[45, 50], length_mm=5),
            dict(kind=1, start_mm=[45, 50], end_mm=[35, 50], length_mm=5 * math.pi,
                 center_mm=[40, 50], radius_mm=5, rotation=-1),
            dict(kind=0, start_mm=[35, 50], end_mm=[30, 50], length_mm=5),
            dict(kind=0, start_mm=[30, 50], end_mm=[30, 30], length_mm=20)]
    proof.pop("holes", None)
    if "holes" in dimensions:
        proof["holes"] = []
        for hole in dimensions["holes"]:
            radius, xy = hole["radius_mm"], hole["center_mm"]
            area -= math.pi * radius ** 2
            perimeter += math.tau * radius
            proof["holes"].append(dict(center_mm=[xy["x"], xy["y"]], radius_mm=radius))
    result["dimensions"] = dict(dimensions, unit="millimeter", signed_area_mm2=area, perimeter_mm=perimeter)


class MixedBatchReceiptTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.client = Client(session_id="mixed")

    def execute(self, plan, step=None, alter=None):
        self.requests, self.replies = [], []

        def send(operation, parameters, **context):
            req = dict(operation=operation, parameters=parameters, **context)
            self.requests.append(req)
            raw = reply(req)
            if operation == "sketch.contour":
                sketch_evidence(raw["result"], parameters)
            if len(self.requests) == step:
                alter(raw)
            self.replies.append(deepcopy(raw))
            return raw

        with patch("swcli.sdk.client.call_daemon", side_effect=send):
            receipts = self.client.execute_batch(parse_batch_plan(plan), **CONTEXT)
        self.assertEqual([r.operation for r in receipts], [s["operation"] for s in plan])
        self.assertEqual(len({r.request_id for r in receipts}), len(plan))
        self.assertEqual([(r.operation, r.request_id) for r in receipts[:len(self.requests)]],
                         [(q["operation"], q["request_id"]) for q in self.requests])
        return receipts

    def test_exact_profile_and_live_sketch_are_forwarded_with_or_without_save(self):
        clockwise = dict(plane="front", profile="mixed", start_mm=point(-5, 0),
                         segments=[line(5, 0), arc(-5, 0, 0, 0, "cw")])
        for params in (notched(), notched(False), clockwise):
            for n in (2, 3):
                with self.subTest(profile=params, steps=n):
                    plan = mixed_plan(params)[:n]
                    original = deepcopy(plan)
                    receipts = self.execute(plan)
                    self.assertEqual([r.status for r in receipts], ["succeeded"] * n)
                    self.assertEqual([r.response.raw for r in receipts], self.replies)
                    self.assertEqual([r["parameters"] for r in self.requests],
                                     [params, dict(depth_mm=10, sketch_id=SID), {}][:n])
                    self.assertEqual([r["expected_update_stamp"] for r in self.requests], [10, 11, 13][:n])
                    for req in self.requests:
                        self.assertEqual((req["document_id"], req["lease_id"], req["session_id"]),
                                         (DOC, CONTEXT["lease_id"], "mixed"))
                    self.assertEqual(plan, original)

    def test_dispatch_uses_the_original_plan_and_observed_stamp(self):
        plan = mixed_plan()

        def change(raw):
            # A stamp need not increase on sketch exit. The caller's mutable
            # JSON may also change while the request is in flight.
            raw["result"]["document"]["update_stamp"] = CONTEXT["expected_update_stamp"]
            plan[0]["parameters"]["holes"].reverse()
            plan[1]["parameters"].update(depth_mm=4, sketch_id="s-others")

        receipts = self.execute(plan, 1, change)
        self.assertEqual([r.status for r in receipts], ["succeeded"] * 3)
        self.assertEqual(self.requests[0]["parameters"], notched())
        self.assertEqual(self.requests[1]["parameters"], dict(sketch_id=SID, depth_mm=10))
        self.assertEqual([r["expected_update_stamp"] for r in self.requests], [10, 10, 13])

    def test_only_solvable_sketch_and_standard_front_frame_can_feed_a_boss(self):
        for status in (2, 3):
            with self.subTest(status=status):
                receipts = self.execute(mixed_plan(), 1, lambda raw: raw["result"]["sketch"].update(
                    constraint_status=status))
                self.assertEqual([r.status for r in receipts], ["succeeded"] * 3)
        for status in (0, 1, 4, 7):
            with self.subTest(status=status):
                self.assert_blocked(mixed_plan(), 1, lambda raw: raw["result"]["sketch"].update(
                    constraint_status=status))
        for index in range(16):
            def change(raw):
                raw["result"]["model_to_sketch_transform"][index] += 0.25

            with self.subTest(transform_entry=index):
                self.assert_blocked(mixed_plan(), 1, change)

        # Valid as a JSON number, but converting to a native double overflows.
        # The first sketch may already exist, so the caller still needs its receipt.
        for offset in (5e-8, 10**400):
            def translation(raw):
                raw["result"]["model_to_sketch_transform"][9] = offset

            with self.subTest(translation=offset):
                self.assert_blocked(mixed_plan(), 1, translation)

    def assert_blocked(self, plan, step, alter):
        """An individually valid reply can still describe the wrong request."""
        receipts = self.execute(plan, step, alter)
        self.assertEqual(len(self.requests), step)
        validate_operation_result(receipts[step - 1].operation, self.replies[-1]["result"])
        self.assertEqual([r.status for r in receipts], ["succeeded"] * step + ["not_executed"] * (len(plan) - step))
        self.assertEqual(receipts[step - 1].response.raw, self.replies[-1])
        self.assertIsInstance(receipts[step].error, ValueError)
        self.assertIsNone(receipts[step].response)
        for later in receipts[step + 1:]:
            self.assertIsNone(later.error)
            self.assertIsNone(later.response)

    def assert_unknown(self, plan, step, alter):
        """Preserve the bad response and the identity of the affected write."""
        receipts = self.execute(plan, step, alter)
        self.assertEqual(len(self.requests), step)
        self.assertEqual([r.status for r in receipts],
                         ["succeeded"] * (step - 1) + ["outcome_unknown"] + ["not_executed"] * (len(plan) - step))
        failed = receipts[step - 1]
        self.assertIsInstance(failed.error, ProtocolError)
        self.assertEqual((failed.error.operation, failed.error.request_id), (failed.operation, failed.request_id))
        self.assertEqual(failed.error.raw, self.replies[-1])
        for later in receipts[step:]:
            self.assertIsNone(later.error)
            self.assertIsNone(later.response)

    def test_internally_valid_foreign_contour_cannot_authorize_a_boss(self):
        moved, resized, reordered, missing, through = (notched() for _ in range(5))
        moved["holes"][1]["center_mm"]["x"] += 1
        resized["holes"][0]["radius_mm"] = 1
        reordered["holes"].reverse()
        missing["holes"].pop()
        # Different point on the same circle. Even the solved arc, net area and
        # perimeter are identical, but the echoed three-point request is wrong.
        through["segments"][3]["through_mm"] = point(43, 46)
        for variant in (moved, resized, reordered, missing, notched(False), through):
            with self.subTest(variant=variant):
                self.assert_blocked(mixed_plan(), 1, lambda raw: sketch_evidence(raw["result"], variant))
        self.assert_blocked(mixed_plan(notched(False)), 1, lambda raw: sketch_evidence(raw["result"], notched()))
        upper = dict(plane="front", profile="mixed", start_mm=point(-5, 0),
                     segments=[line(5, 0), arc(-5, 0, 0, 0, "ccw")])
        lower = dict(upper, segments=[line(5, 0), arc(-5, 0, 0, 0, "cw")])
        self.assert_blocked(mixed_plan(upper), 1, lambda raw: sketch_evidence(raw["result"], lower))

    def test_identical_capsule_geometry_does_not_erase_explicit_mixed_mode(self):
        plan = mixed_plan(dict(PLAN[0]["parameters"], profile="mixed"))
        self.assertEqual([r.status for r in self.execute(plan)], ["succeeded"] * 3)
        self.assert_blocked(plan, 1, lambda raw: raw["result"]["dimensions"].pop("profile"))

    def test_invalid_native_geometry_never_reaches_extrusion(self):
        def gap(proof):
            # Both endpoints are within 1e-6 mm of the nominal point, but the
            # two solved segments disagree by more than that tolerance.
            proof["segments"][0]["end_mm"][0] += 8e-7
            proof["segments"][1]["start_mm"][0] -= 8e-7

        for label, change in {
            "not verified": lambda p: p.update(passed=False),
            "open": lambda p: p.update(native_closed=False),
            "gap": gap,
            "arc direction": lambda p: p["segments"][3].update(rotation=1),
            "wrong center": lambda p: p["segments"][3].update(center_mm=[40, 49]),
            "length": lambda p: p["segments"][0].update(length_mm=21),
            "missing holes": lambda p: p.pop("holes"),
            "duplicate hole": lambda p: p["holes"][1].update(p["holes"][0]),
            "wrong radius": lambda p: p["holes"][0].update(radius_mm=2),
            "wrong order": lambda p: p["holes"].reverse(),
        }.items():
            with self.subTest(change=label):
                self.assert_unknown(mixed_plan(), 1, lambda raw: change(raw["result"]["geometry_verification"]))
        for change in (lambda r: r.update(editing=True), lambda r: r["sketch"].update(sketch_id=FID),
                       lambda r: r["dimensions"].update(signed_area_mm2=400 - 12.5 * math.pi),
                       lambda r: r["dimensions"].update(perimeter_mm=70 + 5 * math.pi)):
            with self.subTest(change=change):
                self.assert_unknown(mixed_plan(), 1, lambda raw: change(raw["result"]))

    def test_foreign_or_unusable_receipts_stop_the_next_write(self):
        for step in (1, 2):
            for label, change in {
                "replayed": lambda raw: raw.update(replayed=True),
                "wrong session": lambda raw: raw["result"].update(session_id="other"),
                "missing session": lambda raw: raw["result"].pop("session_id"),
                "wrong document": lambda raw: raw["result"]["document"].update(document_id=REREAD),
                "stamp unavailable": lambda raw: raw["result"]["document"].update(update_stamp=None),
                "invalid stamp": lambda raw: raw["result"]["document"].update(update_stamp=-1),
                "not dirty": lambda raw: raw["result"]["document"].update(modified=False),
            }.items():
                with self.subTest(step=step, change=label):
                    self.assert_blocked(mixed_plan(), step, change)
            self.assert_unknown(mixed_plan(), step, lambda raw: raw.update(request_id="other"))
            self.assert_unknown(mixed_plan(), step, lambda raw: raw["result"]["document"].update(update_stamp=True))
        self.assert_blocked(mixed_plan(), 1, lambda raw: raw["result"]["document"].update(path=""))
        self.assert_blocked(mixed_plan(), 1, lambda raw: raw["result"].update(plane="right"))
        self.assert_blocked(mixed_plan(), 2, lambda raw: raw["result"]["document"].update(path="other.SLDPRT"))

    def test_partial_sketch_handle_is_evidence_and_cannot_authorize_an_extrusion(self):
        def refuse(raw):
            result = raw["result"]
            raw.update(success=False, error=dict(code="SketchVerificationFailed", message="open contour"))
            result.update(ok=False, error=dict(type="SketchVerificationFailed", message="open contour"))
            del result["geometry_verification"]

        receipts = self.execute(mixed_plan(), 1, refuse)
        self.assertEqual(len(self.requests), 1)
        validate_operation_result("sketch.contour", self.replies[0]["result"])
        self.assertEqual([r.status for r in receipts], ["outcome_unknown", "not_executed", "not_executed"])
        self.assertEqual(receipts[0].response.raw, self.replies[0])
        self.assertEqual(receipts[0].response.result["sketch"]["sketch_id"], SID)
        self.assertEqual(receipts[0].response.error.code, "SketchVerificationFailed")

    def test_wrong_ref_is_refused_before_any_write(self):
        for change in (dict(step=2), dict(step=True), dict(field="sketch.name"), dict(field="feature.feature_id")):
            plan = mixed_plan()
            plan[1]["parameters"]["sketch_id"]["$ref"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.execute(plan)
            self.assertEqual(self.requests, [])

    def test_boss_binding_and_terminal_native_checks(self):
        for label, change in {
            "substituted sketch": lambda r: r.update(sketch_id="s-others"),
            "ICE without underlying type": lambda r: r["feature"].update(type="ICE"),
            "reversed": lambda r: r["geometry_verification"].update(actual_reverse=True),
            "unmerged": lambda r: r["geometry_verification"].update(actual_merge=False),
            "not blind": lambda r: r["geometry_verification"].update(end_condition=1),
            "depth": lambda r: r["geometry_verification"].update(actual_depth_mm=9),
        }.items():
            with self.subTest(change=label):
                self.assert_blocked(mixed_plan(), 2, lambda raw: change(raw["result"]))
                self.assert_unknown(mixed_plan()[:2], 2, lambda raw: change(raw["result"]))
        for plan in (mixed_plan(), mixed_plan()[:2]):
            with self.subTest(truncated_at_step=2, steps=len(plan)):
                self.assert_unknown(plan, 2, lambda raw: raw["result"]["diagnostics"].update(truncated=True))
        for change in (lambda r: r.update(rebuilt=False), lambda r: r["diagnostics"].update(healthy=False),
                       lambda r: r["geometry_verification"].update(passed=False)):
            with self.subTest(change=change):
                self.assert_unknown(mixed_plan(), 2, lambda raw: change(raw["result"]))

    def test_failed_or_mismatched_save_is_never_success(self):
        for change in (lambda r: r.update(api_saved=False), lambda r: r.update(save_errors=1),
                       lambda r: r["document"].update(update_stamp=11),
                       lambda r: r["document_after"].update(modified=True),
                       lambda r: r["document_after"].update(document_id=REREAD),
                       lambda r: r.update(session_id="other")):
            with self.subTest(change=change):
                self.assert_unknown(mixed_plan(), 3, lambda raw: change(raw["result"]))

    def test_explicit_lease_or_stamp_failure_is_not_an_unconfirmed_write(self):
        for step, code in ((1, "DocumentUpdateConflict"), (2, "DocumentLeaseNotFound")):
            def refuse(raw):
                refusal = envelope(success=False, request_id=raw["request_id"], error=dict(code=code, message="stale"))
                raw.clear()
                raw.update(refusal)

            with self.subTest(step=step):
                receipts = self.execute(mixed_plan(), step, refuse)
                self.assertEqual(len(self.requests), step)
                self.assertEqual([r.status for r in receipts],
                                 ["succeeded"] * (step - 1) + ["failed"] + ["not_executed"] * (3 - step))
                self.assertEqual(receipts[step - 1].response.error.code, code)
                self.assertEqual(receipts[step - 1].response.raw, self.replies[-1])
