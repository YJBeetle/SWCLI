"""Exercise the SDK reducer through actual surface-page request and reply validation."""
from copy import deepcopy
from dataclasses import is_dataclass
import unittest
from unittest import mock

import test_surface_page_points as fixtures
from swcli import PROTOCOL_VERSION
from swcli.sdk import Client, ProtocolError, RemoteError, TransportError
from swcli.surface_page import OP, validate_reply


class PagedPointsTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SurfacePagePointsTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.client = Client(session_id="reader")
        self.points = [[5, 0, 0], [5.00000001, 0, 0], [1.5, 0, 0], [9, 0, 0], [5, 0, 0]]
        self.params = dict(points_mm=self.points, page_size=2, surface_kind="all", **self.fixture.ctx)
        wire = mock.patch("swcli.sdk.client.call_daemon", side_effect=self.reply)
        self.wire = wire.start()
        self.addCleanup(wire.stop)

    def prepare(self, **options):
        self.params.update(options)
        self.pages = []
        self.sent = []
        self.wire.reset_mock()
        params = dict(page_size=self.params["page_size"], surface_kind=self.params["surface_kind"])
        if "region_mm" in self.params:
            params["region_mm"] = self.params["region_mm"]
        if self.params.get("samples_only"):
            params["samples_only"] = True
        while True:
            page = self.fixture.page(points_mm=deepcopy(self.points), **params)
            self.pages.append(page)
            if not page["has_more"]:
                return
            params["cursor"] = page["next_cursor"]

    def reply(self, operation, params, **context):
        page = self.pages[len(self.sent)]
        self.sent.append((operation, deepcopy(params), context))
        if isinstance(page, Exception):
            raise page
        result = dict(api_version=PROTOCOL_VERSION, request_id=context["request_id"], duration_ms=1)
        if page is None:
            return dict(result, success=False, error=dict(code="CursorExpired", message="expired"))
        return dict(result, success=True, result=deepcopy(page))

    def query(self):
        return self.client.closest_points_paged(**self.params)

    def test_region_reduction_and_no_match(self):
        for center, count in (([9, 0, 0], 1), ([15, 0, 0], 0)):
            region = dict(center_mm=center, radius_mm=.25)
            self.prepare(region_mm=region, samples_only=True)
            result = self.query()
            self.assertEqual(result.region_mm, region)
            self.assertEqual((result.visited_count, result.matched_count), (9, count))
            self.assertTrue(all(p["region_mm"] == region for _, p, _ in self.sent))
            self.assertTrue(all((hit is not None) == bool(count) for hit in result.samples))

    def test_slim_matches_default_across_bodies_and_filters(self):
        for kind in ("all", "cylinder", "cone"):
            self.prepare(surface_kind=kind, samples_only=False)
            expected = self.query()
            self.prepare(samples_only=True)
            self.assertEqual(self.query(), expected)
            for _, params, _ in self.sent:
                self.assertIs(params["samples_only"], True)

    def test_slim_checks_mode(self):
        self.prepare()
        self.params["samples_only"] = 1
        with self.assertRaises(ValueError):
            self.query()
        self.wire.assert_not_called()
        self.params["samples_only"] = True
        with self.assertRaises(ProtocolError):
            self.query()

    def test_strict_minima_and_stable_indices_across_page_and_body_boundaries(self):
        self.prepare()
        report = self.query()
        self.assertTrue(is_dataclass(report))
        self.assertIsInstance(report.samples, tuple)
        self.assertEqual((report.page_count, report.visited_count, report.matched_count), (5, 9, 9))
        self.assertEqual(report.body_face_counts, (5, 4))
        self.assertEqual([s["input_mm"] for s in report.samples], self.points)
        # x=5 ties across bodies. A shift much smaller than the local tie tolerance still changes the minimum.
        self.assertEqual([(s["body_index"], s["face_index"]) for s in report.samples],
                         [(0, 4), (1, 0), (0, 1), (1, 3), (0, 4)])
        for index, sample in enumerate(report.samples):
            candidate = min((page["page_samples"][index] for page in self.pages),
                            key=lambda s: (s["distance_mm"], s["body_index"], s["face_index"]))
            self.assertEqual(sample, {k: v for k, v in candidate.items() if k != "tied_faces"})
        self.assertEqual(len(self.sent), len(self.pages))

    def test_exact_tie_and_near_tie_when_body_boundary_is_page_boundary(self):
        self.prepare(page_size=5)
        left, right = self.pages
        self.assertEqual(left["page_samples"][0]["distance_mm"], right["page_samples"][0]["distance_mm"])
        delta = left["page_samples"][1]["distance_mm"] - right["page_samples"][1]["distance_mm"]
        self.assertTrue(0 < delta < 1e-7)
        report = self.query()
        self.assertEqual(report.page_count, 2)
        self.assertEqual([(s["body_index"], s["face_index"]) for s in report.samples[:2]], [(0, 4), (1, 0)])
        self.assertEqual(report.samples[1]["distance_mm"], right["page_samples"][1]["distance_mm"])

    def test_empty_pages_keep_query_order_and_do_not_end_traversal(self):
        self.prepare(surface_kind="cylinder")
        report = self.query()
        self.assertEqual((report.page_count, report.visited_count, report.matched_count), (5, 9, 2))
        self.assertEqual([s["input_mm"] for s in report.samples], self.points)
        self.assertEqual([(s["body_index"], s["face_index"]) for s in report.samples],
                         [(0, 2), (1, 2), (0, 2), (1, 2), (0, 2)])
        self.prepare(surface_kind="cone")
        empty = self.query()
        self.assertEqual((empty.page_count, empty.visited_count, empty.matched_count), (5, 9, 0))
        self.assertEqual(empty.samples, (None,) * len(self.points))

    def test_default_options_and_no_query_mutation(self):
        self.prepare(page_size=32)
        report = self.client.closest_points_paged(points_mm=self.points, **self.fixture.ctx)
        self.assertEqual((report.page_count, report.visited_count, report.matched_count), (1, 9, 9))
        self.assertEqual(self.points, [s["input_mm"] for s in report.samples])
        self.assertTrue(all("tied_faces" not in sample for sample in report.samples))

    def test_freezes_nested_points_and_forwards_cursor_and_read_context(self):
        self.prepare(surface_kind="plane")
        original = deepcopy(self.points)

        def mutate(*args, **kwargs):
            reply = self.reply(*args, **kwargs)
            if len(self.sent) == 1:
                self.points[0][0] = 50
                self.points.pop()
            return reply

        self.wire.side_effect = mutate
        report = self.query()
        self.assertEqual([s["input_mm"] for s in report.samples], original)
        self.assertEqual(len(self.sent), 5)
        self.assertEqual(len({ctx["request_id"] for _, _, ctx in self.sent}), 5)
        for index, (operation, params, context) in enumerate(self.sent):
            self.assertEqual(operation, OP)
            self.assertEqual(params["points_mm"], original)
            self.assertEqual(params.get("cursor"), self.pages[index - 1]["next_cursor"] if index else None)
            self.assertEqual(context["session_id"], "reader")
            for field, value in self.fixture.ctx.items():
                self.assertEqual(context[field], value)

    def test_cursor_cannot_follow_endpoint_or_session_switch(self):
        self.prepare()
        endpoint = self.client.endpoint

        def redirect(*args, **kwargs):
            result = self.reply(*args, **kwargs)
            self.client.endpoint = "127.0.0.1:34567"
            return result

        self.wire.side_effect = redirect
        self.query()
        self.assertTrue(all(ctx["endpoint"] == endpoint for _, _, ctx in self.sent))
        self.assertTrue(all(ctx["security"] is self.sent[0][2]["security"] for _, _, ctx in self.sent))

        def switch_session(*args, **kwargs):
            result = self.reply(*args, **kwargs)
            self.client.session_id = "other"
            return result

        self.prepare()
        self.wire.side_effect = switch_session
        with self.assertRaisesRegex(ValueError, "session changed"):
            self.query()
        self.assertEqual(self.wire.call_count, 1)

    def assert_protocol_stop(self, calls):
        with self.assertRaises(ProtocolError):
            self.query()
        self.assertEqual(self.wire.call_count, calls)

    def test_skipped_page_and_repeated_nonadjacent_cursor(self):
        self.prepare()
        del self.pages[1]
        self.assert_protocol_stop(2)
        self.prepare()
        self.pages[2]["next_cursor"] = self.pages[0]["next_cursor"]
        self.assert_protocol_stop(3)

    def test_replayed_continuation_is_not_reused(self):
        self.prepare()

        def replay(*args, **kwargs):
            reply = self.reply(*args, **kwargs)
            if len(self.sent) == 2:
                reply["replayed"] = True
            return reply

        self.wire.side_effect = replay
        self.assert_protocol_stop(2)

    def test_individually_valid_pages_cannot_mix_document_state_or_body_counts(self):
        for field in ("configuration", "modified", "path", "body_face_counts"):
            with self.subTest(field=field):
                self.prepare()
                page = self.pages[1]
                if field == "configuration":
                    for phase in ("before", "after"):
                        page["observation"][phase][field] = "Other"
                elif field == "modified":
                    page["document"][field] = True
                    for phase in ("before", "after"):
                        page["observation"][phase][field] = True
                elif field == "path":
                    page["document"][field] = r"C:\models\renamed.SLDPRT"
                else:
                    page[field] = [6, 3]
                # A standalone request accepts this page. The aggregate must still refuse it.
                params = dict(points_mm=self.points, page_size=2, surface_kind="all",
                              cursor=self.pages[0]["next_cursor"])
                request = dict(request_id="page", session_id="reader", parameters=params, **self.fixture.ctx)
                reply = dict(api_version=PROTOCOL_VERSION, request_id="page", duration_ms=1,
                             success=True, result=page)
                validate_reply(OP, reply, request)
                self.assert_protocol_stop(2)

    def test_invalid_or_unbound_page_does_not_produce_partial_results(self):
        for change in ("stamp", "samples", "input_order", "filter"):
            with self.subTest(change=change):
                self.prepare()
                page = self.pages[1]
                if change == "stamp":
                    page["document"]["update_stamp"] += 1
                elif change == "samples":
                    del page["page_samples"]
                elif change == "input_order":
                    page["page_samples"].reverse()
                else:
                    page["surface_kind"] = "cylinder"
                self.assert_protocol_stop(2)

    def test_refusal_and_connection_loss_stop_without_retry(self):
        for failure, exception in ((None, RemoteError), (ConnectionError("lost page"), TransportError)):
            with self.subTest(exception=exception):
                self.prepare()
                self.pages[1] = failure
                with self.assertRaises(exception):
                    self.query()
                self.assertEqual(self.wire.call_count, 2)

    def test_invalid_inputs_fail_before_transport(self):
        for params in (dict(points_mm=[]), dict(points_mm=[[1, 2, 3]]*33), dict(points_mm=[[True, 1, 2]]),
                       dict(page_size=65), dict(surface_kind="unknown")):
            with self.subTest(params=params), self.assertRaises(ValueError):
                self.client.closest_points_paged(**dict(self.params, **params))
        self.wire.assert_not_called()
