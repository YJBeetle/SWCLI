from copy import deepcopy
from unittest import mock

from swcli.cli import build_parser, _typed_operation
from swcli.hosts.windows_entity_observation import FaceBinding
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sample_comparison import OP
from swcli.sdk import Client

from test_multibody_references import MultibodyFixture


class SampleComparisonTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.bind = self.start_patch("windows_closest_points.bind_closest_point",
                                     side_effect=lambda face, *args: face)
        self.other = self.registry.register(self.foreground)
        self.ctx = dict(document_id=self.entry.document_id, expected_update_stamp=12)
        ids = []
        for entry, body, x in zip((self.entry, self.other), self.bodies, (0., .001)):
            entry.document.GetBodies2 = lambda kind, visible, b=body: [b] if kind == 0 else None
            for face, y in zip(body.faces, (0., .003)):
                face.GetClosestPointOn = mock.Mock(return_value=(x, y, 0., 0., 0.))
            ids.append(entry.entities.register_faces([FaceBinding(f, body, f.reference) for f in body.faces],
                                                      configuration="Default", update_stamp=12))
        self.params = dict(other_document_id=self.other.document_id, other_update_stamp=12,
                           face_ids=ids[0], other_face_ids=ids[1], points_mm=[[0, 0, 0], [0, 3, 0]],
                           other_points_mm=[[1, 0, 0], [1, 3, 0]], tolerance_mm=.5, match_limit_mm=2.)

    def run_case(self, **changes):
        return self.call(OP, dict(self.params, **changes), expected_update_stamp=12)

    def test_exceeded_and_equal_threshold(self):
        result = self.run_case()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"], "exceeded")
        for key in ("forward", "reverse"):
            self.assertEqual(result[key]["max_mm"], 1.)
            self.assertEqual(result[key]["rms_mm"], 1.)
            self.assertEqual(result[key]["peak_index"], 0)
        self.assertEqual(self.run_case(tolerance_mm=1.)["status"], "within")
        self.app.ActivateDoc3.assert_not_called()

    def test_incomplete_or_ambiguous_never_passes(self):
        for params in [dict(match_limit_mm=.9), dict(points_mm=[[0, 0, 0]]),
                       dict(points_mm=[[0, 0, 0], [0, 3.1, 0]])]:
            result = self.run_case(**params)
            self.assertEqual(result["status"], "unknown")
            self.assertNotIn("rms_mm", result["forward"])
        self.bodies[1].faces[1].GetClosestPointOn.return_value = (.001, 0., 0., 0., 0.)
        self.assertEqual(self.run_case()["forward"]["samples"][0]["status"], "ambiguous")

    def test_invalid_input(self):
        for override in (dict(other_document_id=self.entry.document_id), dict(match_limit_mm=.1),
                         dict(face_ids=self.params["other_face_ids"]), dict(other_update_stamp=True),
                         dict(points_mm=[[1., 2.]]), dict(tolerance_mm=0)):
            with self.subTest(override=override), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **override), **self.ctx)
        for key in self.ctx:
            with self.assertRaises(ValueError):
                validate_operation_request(OP, self.params, **dict(self.ctx, **{key: None}))

    def test_stale_other_and_wrong_handles(self):
        for change in (dict(other_update_stamp=13), dict(other_face_ids=["e-xxxxxx"])):
            result = self.run_case(**change)
            self.assertFalse(result["ok"])
            self.assertNotIn("forward", result)
        self.bind.assert_not_called()

    def test_detect_state_change(self):
        def switch(*point):
            self.app.ActiveDoc = self.doc
            return (0., 0., 0., 0., 0.)
        self.bodies[0].faces[0].GetClosestPointOn.side_effect = switch
        result = self.run_case()
        self.assertFalse(result["ok"])
        self.assertNotIn("reverse", result)

    def test_invalid_metrics(self):
        result = self.run_case()
        for override in (dict(max_mm=0.), dict(peak_index=1), dict(status="within"),
                         dict(uncovered_face_ids=self.params["face_ids"])):
            bad = deepcopy(result)
            bad["forward"].update(override)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_asymmetric_coverage_and_rms(self):
        result = self.run_case(face_ids=self.params["face_ids"][:1], points_mm=[[0, 0, 0]],
                               tolerance_mm=1., match_limit_mm=4.)
        self.assertEqual(result["forward"]["status"], "within")
        self.assertEqual(result["reverse"]["status"], "exceeded")
        self.assertAlmostEqual(result["reverse"]["max_mm"], 10**.5)
        self.assertAlmostEqual(result["reverse"]["rms_mm"], 5.5**.5)
        self.assertEqual(result["reverse"]["peak_index"], 1)
        self.assertEqual(result["status"], "exceeded")

    def test_explicit_pairs_do_not_choose_nearer_neighbor(self):
        swapped = self.params["other_face_ids"][::-1]
        defaults = dict(other_face_ids=swapped, tolerance_mm=1., match_limit_mm=4.)
        self.assertEqual(self.run_case(**defaults)["status"], "within")
        result = self.run_case(**defaults, pair_by_index=True)
        self.assertEqual(result["status"], "exceeded")
        for key in ("forward", "reverse"):
            self.assertAlmostEqual(result[key]["max_mm"], 10**.5)
            self.assertEqual([s["target_ties"] for s in result[key]["samples"]], [1, 1])
        for override in (dict(target_face_id=swapped[1]), dict(target_ties=2)):
            bad = deepcopy(result)
            bad["forward"]["samples"][0].update(override)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_pairing_preserves_point_order_and_unknown(self):
        p = dict(pair_by_index=True, points_mm=[[0, 3, 0], [0, 0, 0], [0, 3, 0]])
        rows = self.run_case(**p)["forward"]["samples"]
        self.assertEqual([s["input_mm"] for s in rows], p["points_mm"])
        self.assertEqual([s["target_face_id"] for s in rows],
                         self.params["other_face_ids"][::-1] + self.params["other_face_ids"][1:])
        self.assertEqual(self.run_case(pair_by_index=True, match_limit_mm=.9)["status"], "unknown")
        self.bodies[0].faces[1].GetClosestPointOn.return_value = (.0, .0, .0, .0, .0)
        self.assertEqual(self.run_case(**p)["forward"]["samples"][1]["status"], "ambiguous")

    def test_pairing_requires_two_equal_id_lists(self):
        for override in (dict(other_face_ids=self.params["other_face_ids"][:1]), dict(pair_by_index=1)):
            params = dict(self.params, pair_by_index=True)
            params.update(override)
            with self.assertRaises(ValueError):
                validate_operation_request(OP, params, **self.ctx)

    def test_sampled_split_merge_and_unmatched(self):
        from swcli.sample_comparison import coverage

        def group(*matches):
            return {"samples": [dict(source_face_id=a, target_face_id=b, status=status)
                                for a, b, status in matches]}

        a = group(("a", "x", "within"), ("a", "y", "within"))
        b = group(("x", "a", "within"), ("y", "a", "within"), ("z", "a", "outside-limit"))
        report = coverage(a, b, ["a"], ["x", "y", "z"])
        self.assertEqual(report["forward"], [dict(face_id="a", matched_face_ids=["x", "y"], status="one-to-many")])
        self.assertEqual([v["status"] for v in report["reverse"]], ["many-to-one", "many-to-one", "unmatched"])
        self.assertEqual(coverage(b, a, ["x", "y", "z"], ["a"])["forward"], report["reverse"])
        for status in ("outside-limit", "off-source", "ambiguous"):
            b["samples"][1]["status"] = status
            self.assertEqual(coverage(a, b, ["a"], ["x", "y", "z"])["forward"][0]["status"], "unknown")

    def test_many_to_many_is_not_a_split(self):
        from swcli.sample_comparison import coverage

        def all_links(left, right):
            return dict(samples=[dict(source_face_id=a, target_face_id=b, status="within")
                                 for a in left for b in right])
        left, right = ["a", "b"], ["x", "y"]
        r = coverage(all_links(left, right), all_links(right, left), left, right)
        self.assertTrue(all(row["status"] == "unknown" for row in r["forward"] + r["reverse"]))

    def test_coverage_request_and_result(self):
        p = dict(self.params, analyze_coverage=True)
        with self.assertRaises(ValueError):
            validate_operation_request(OP, dict(p, pair_by_index=True), **self.ctx)
        r = self.run_case(analyze_coverage=True)
        self.assertEqual([v["status"] for v in r["coverage"]["forward"]], ["one-to-one"] * 2)
        self.assertEqual(r["status"], "exceeded")
        bad = deepcopy(r)
        bad["coverage"]["forward"][0]["status"] = "one-to-many"
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, bad)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(r, analyze_coverage=False))
        limited = self.run_case(analyze_coverage=True, match_limit_mm=.9)
        self.assertEqual(limited["coverage"]["forward"][0]["status"], "unmatched")
        missing = self.run_case(analyze_coverage=True, points_mm=[[0, 0, 0]])
        self.assertEqual(missing["coverage"]["forward"][1]["status"], "unknown")

    def test_clients(self):
        import json
        p = self.params
        args = ["entity", "compare-samples", "--document", self.entry.document_id,
                "--if-update-stamp", "12", "--other-document", self.other.document_id,
                "--other-update-stamp", "12", "--tolerance-mm", ".5", "--match-limit-mm", "2",
                "--points-mm", json.dumps(p["points_mm"]), "--other-points-mm", json.dumps(p["other_points_mm"])]
        for key in ("", "other_"):
            for face in p[key + "face_ids"]:
                args.extend(["--" + key.replace("_", "-") + "face-id", face])
        self.assertEqual(_typed_operation(build_parser().parse_args(args + ["--json"])),
                         (OP, p, True, *self.ctx.values(), None))
        self.assertEqual(_typed_operation(build_parser().parse_args(args + ["--analyze-coverage", "--json"])),
                         (OP, dict(p, analyze_coverage=True), True, *self.ctx.values(), None))
        unpaired = p
        p = dict(p, pair_by_index=True)
        self.assertEqual(_typed_operation(build_parser().parse_args(args + ["--json", "--pair-by-index"])),
                         (OP, p, True, *self.ctx.values(), None))
        p = dict(p, report_pairs=True)
        self.assertEqual(_typed_operation(build_parser().parse_args(args + ["--json", "--pair-by-index", "--report-pairs"])),
                         (OP, p, True, *self.ctx.values(), None))
        response = dict(api_version="swcli/v1", request_id="diff", duration_ms=5, success=True,
                        result=self.run_case(pair_by_index=True, report_pairs=True))
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="reader").entity.compare_samples(**p, **self.ctx, request_id="diff")
            DaemonBridge(session_id="reader").call("execute", dict(operation=OP, parameters=p,
                                                                    request_id="diff", **self.ctx))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, p))
            self.assertEqual(transport.call_args.kwargs["expected_update_stamp"], 12)

        p = dict(unpaired, analyze_coverage=True)
        response["result"] = self.run_case(analyze_coverage=True)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="reader").entity.compare_samples(**p, **self.ctx, request_id="diff")
            DaemonBridge(session_id="reader").call("execute", dict(operation=OP, parameters=p,
                                                                    request_id="diff", **self.ctx))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, p))

    def test_report_pairs_keeps_global_indices_and_reuses_hits(self):
        points = [[0, 3, 0], [0, 0, 0], [0, 3, 0]]
        plain = self.run_case(points_mm=points, pair_by_index=True)
        calls = self.bind.call_count
        self.bind.reset_mock()
        report = self.run_case(points_mm=points, pair_by_index=True, report_pairs=True)
        self.assertEqual(self.bind.call_count, calls)
        self.assertNotIn("pairs", plain)
        self.assertEqual(plain["forward"], report["forward"])
        first, second = report["pairs"]
        self.assertEqual(first["forward"]["peak_index"], 1)
        self.assertEqual(second["forward"], dict(sample_count=2, peak_index=0, max_mm=1.,
                                                rms_mm=1., status="exceeded"))
        self.assertEqual(second["reverse"]["peak_index"], 1)
        for change in (dict(status="within"), dict(face_id=first["face_id"]),
                       dict(forward=dict(second["forward"], sample_count=1)),
                       dict(forward=dict(second["forward"], rms_mm=0.5)),
                       dict(reverse=dict(second["reverse"], peak_index=0))):
            bad = deepcopy(report)
            bad["pairs"][1].update(change)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_pair_report_preserves_local_evidence_and_global_unknown(self):
        result = self.run_case(pair_by_index=True, report_pairs=True, points_mm=[[0, 0, 0]])
        self.assertEqual(result["status"], "unknown")
        first, second = result["pairs"]
        self.assertEqual(first["status"], "exceeded")
        self.assertEqual(second["status"], "unknown")
        self.assertEqual(second["forward"], dict(sample_count=0, status="unknown"))
        self.assertEqual(second["reverse"]["status"], "exceeded")
        for bad in (dict(result, pairs=[]), dict(result, report_pairs=False), dict(result, pair_by_index=False)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)
        with self.assertRaises(ValueError):
            validate_operation_request(OP, dict(self.params, report_pairs=True), **self.ctx)

    def test_reply_binds_ordered_samples_and_context(self):
        from swcli.sdk import ProtocolError

        p = dict(self.params, tolerance_mm=1.)
        response = dict(api_version="swcli/v1", request_id="diff", duration_ms=5,
                        success=True, result=self.run_case(**p))
        sdk = Client(session_id="reader").entity
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response):
            def submit(params, ctx=self.ctx):
                return sdk.compare_samples(**params, **ctx, request_id="diff").require_result()

            self.assertEqual(submit(p)["status"], "within")
            extra = dict(p, points_mm=p["points_mm"] + [[0, 3.1, 0]])
            self.assertEqual(self.run_case(**extra)["status"], "unknown")
            changes = [extra, dict(other_update_stamp=13), dict(other_document_id="d-zzzzzz"),
                       dict(pair_by_index=True), dict(analyze_coverage=True),
                       dict(match_limit_mm=3.), dict(tolerance_mm=.5)]
            for key in ("points_mm", "other_points_mm", "face_ids", "other_face_ids"):
                changes.append({key: p[key][::-1]})
            for key in ("points_mm", "other_points_mm"):
                changes.extend([{key: p[key][:1] * 2}, {key: p[key] + p[key][:1]}])
            for change in changes:
                with self.subTest(change=change), self.assertRaises(ProtocolError):
                    submit(dict(p, **change))
            for ctx in (dict(self.ctx, expected_update_stamp=13), dict(self.ctx, document_id="d-yyyyyy")):
                with self.assertRaises(ProtocolError):
                    submit(p, ctx)
            repeated = dict(p, points_mm=p["points_mm"] + p["points_mm"][:1])
            response["result"] = self.run_case(**repeated)
            self.assertEqual(submit(repeated)["status"], "within")

    def test_host_rejects_truncated_target_before_pairing(self):
        from swcli.hosts.windows_closest_points import sample_faces
        calls = []

        def truncated(*args, **options):
            rows = sample_faces(*args, **options)
            calls.append(len(rows))
            return rows[:-1] if len(calls) == 2 else rows

        self.start_patch("windows_sample_comparison.sample_faces", side_effect=truncated)
        result = self.run_case()
        self.assertFalse(result["ok"])
        self.assertEqual(calls, [2, 2])
        self.assertNotIn("forward", result)
