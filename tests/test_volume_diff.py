from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from swcli.cli import build_parser, _typed_operation
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.volume_diff import OP, totals
from test_multibody_references import MultibodyFixture


def solid(center=0., volume=10., temporary=True):
    obj = SimpleNamespace(IsTemporaryBody=temporary, center=center, _FlagAsMethod=lambda name: None)
    obj.GetMassProperties = lambda density: (0., 0., obj.center/1000, volume/1e9) + (0.,)*8

    def move(delta):
        obj.center += delta[2]
        return True

    obj.ApplyTransform = mock.Mock(side_effect=move)
    return obj


class VolumeDiffTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.other = self.registry.register(self.foreground)
        self.ctx = dict(document_id=self.entry.document_id, expected_update_stamp=12)
        self.params = dict(other_document_id=self.other.document_id, other_update_stamp=12,
                           translation_mm=[0., 0., 1.])
        self.doc.GetBodies2 = lambda k, visible: self.bodies[:1] if k == 0 else None
        self.foreground.GetBodies2 = lambda k, visible: self.bodies[1:] if k == 0 else None
        self.copies = [solid(), solid()]
        for b, temp in zip(self.bodies, self.copies):
            b.IsTemporaryBody = False
            b.Copy = mock.Mock(spec=[], return_value=temp)
            b.GetMassProperties = solid().GetMassProperties
        self.pieces = [solid(.5, 4.), solid(.6, 2.)]

        def check(a, b, coincident, f1, f2, output):
            self.assertFalse(coincident)
            self.assertTrue(a.IsTemporaryBody and b.IsTemporaryBody)
            output.value = self.pieces
            return bool(self.pieces)

        self.kernel = mock.Mock(side_effect=check)
        self.app.GetModeler = lambda: SimpleNamespace(_FlagAsMethod=lambda name: None,
                                                     CheckInterferenceBetweenTwoBodies=self.kernel)
        self.start_patch("windows_volume_diff._outputs",
                         side_effect=lambda: [SimpleNamespace(value=None) for _ in range(3)])
        self.start_patch("windows_volume_diff._dispatch", side_effect=lambda obj: obj)
        self.start_patch("windows_volume_diff._transform", side_effect=lambda app, params: params["translation_mm"])

    def run_case(self, **kw):
        return self.call(OP, dict(self.params, **kw), expected_update_stamp=12)

    def test_equal_net_hidden_changes_and_temporary_only(self):
        r = self.run_case()
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["net_mm3"], 0.)
        self.assertEqual(r["intersection_mm3"], 6.)
        self.assertEqual(r["added_mm3"], 4.)
        self.assertEqual(r["removed_mm3"], 4.)
        self.assertEqual(r["translated_bodies"][0]["centroid_mm"], [0., 0., 1.])
        self.copies[0].ApplyTransform.assert_not_called()
        self.copies[1].ApplyTransform.assert_called_once()
        self.app.ActivateDoc3.assert_not_called()

    def test_face_point_uses_trimmed_query_and_undoes_pose_and_motion(self):
        from swcli.hosts import windows_assembly_motion as host

        face = SimpleNamespace(GetBox=[0., 0., 0., .01, .02, .03], GetArea=.000048)
        matrix = [1., 0., 0., 0., 1., 0., 0., 0., 1., .0095, 0., -.003, 1., 0., 0., 0.]
        motion = dict(rotation_axis=[0, 0, 1], pivot_mm=[6.5, 0, 0], angle_deg=180, translation_mm=[1, 0, 0])
        with mock.patch.object(host, "bind_closest_point") as bind:
            closest = bind.return_value.GetClosestPointOn
            closest.return_value = [.0045, -.002, 0., .1, .2]
            result = host._face_observation(face, matrix, motion)
            closest.assert_called_once_with(.005, .01, .015)
            self.assertEqual(result["assembly_point_mm"], [4.5, -2., 0.])
            self.assertAlmostEqual(result["area_mm2"], 48.)
            for actual, expected in zip(result["part_point_mm"], [0., 2., 3.]):
                self.assertAlmostEqual(actual, expected)
            closest.return_value = [0.] * 4
            with self.assertRaises(RuntimeError):
                host._face_observation(face, matrix, motion)

    def test_interference_details_reuse_native_query(self):
        from swcli.hosts.windows_volume_diff import _intersections

        def check(a, b, coincident, first, second, bodies):
            first.value, second.value = [object()], [object(), object()]
            bodies.value = self.pieces
            return True

        self.kernel.side_effect = check
        details = {}
        masses = _intersections(self.app.GetModeler(), *self.copies, details=details)
        self.kernel.assert_called_once()
        self.assertEqual(details, dict(fixed_face_count=1, moving_face_count=2, pieces=masses))
        self.assertEqual([m["volume_mm3"] for m in masses], [4., 2.])
        self.assertEqual([m["centroid_mm"][2] for m in masses], [.5, .6])

    def test_contact_without_intersection_body_stays_unresolved(self):
        from swcli.hosts.windows_volume_diff import _intersections

        for flag in (True, False):
            def contact(a, b, coincident, first, second, bodies):
                first.value, second.value = [object()], [object(), object()]
                return flag

            self.kernel.side_effect = contact
            with self.assertRaises(ValueError) as caught:
                _intersections(self.app.GetModeler(), *self.copies[:2])
            self.assertIn(f"hit={flag}, faces=(1, 2), bodies=0", str(caught.exception))

    def test_intersection_identity_before_summing(self):
        self.params["translation_mm"] = [0., 0., 0.]
        first = solid(.5, 4.)
        self.pieces = [first, first]
        duplicate = self.run_case()
        self.assertFalse(duplicate["ok"])
        self.assertNotIn("intersection_mm3", duplicate)
        second = solid(.5, 4.)
        self.pieces = [first, second]
        result = self.run_case()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["intersection_mm3"], 8.)
        for forward, reverse in [(1, 1), (1, 0), (0, 1), (2, 0), (0, 2), (False, 0)]:
            def same(a, b):
                if a is first and b is second:
                    return forward
                if a is second and b is first:
                    return reverse
                return int(a is b)

            with self.subTest(forward=forward, reverse=reverse), mock.patch.object(self.app, "IsSame", same):
                rejected = self.run_case()
                self.assertFalse(rejected["ok"])
                self.assertNotIn("intersection_mm3", rejected)

    def test_duplicate_intersection_across_source_pairs(self):
        extra = self.body("third")
        extra.GetMassProperties = solid().GetMassProperties
        extra.IsTemporaryBody = False
        extra.Copy = mock.Mock(spec=[], return_value=solid())
        self.doc.GetBodies2 = lambda kind, visible: [self.bodies[0], extra] if kind == 0 else None
        self.pieces = self.pieces[:1]
        check = self.kernel.side_effect
        self.kernel.side_effect = lambda a, b, *args: check(a, b, *args) if b is self.copies[1] else False
        result = self.run_case()
        self.assertFalse(result["ok"])
        self.assertIn("duplicate", result["error"]["message"])
        self.assertNotIn("intersection_mm3", result)

    def test_full_overlap_contradiction_reports_both_sides_without_metrics(self):
        source, shared = 2280.7212950604826, 2280.806881
        for body in self.bodies:
            body.GetMassProperties = solid(volume=source).GetMassProperties
            body.Copy.return_value = solid(volume=source)
        self.pieces = [solid(volume=shared)]
        r = self.run_case(translation_mm=[0., 0., 0.])
        self.assertFalse(r["ok"])
        self.kernel.assert_called_once()
        self.assertEqual(r["error"]["message"], "intersection larger than its source solid")
        self.assertTrue({"bodies", "translated_bodies", "intersections", "intersection_mm3",
                         "added_mm3", "removed_mm3", "net_mm3"}.isdisjoint(r))
        self.assertEqual([w["side"] for w in r["warnings"]], ["source", "other"])
        for w in r["warnings"]:
            self.assertEqual((w["code"], w["body_index"], w["piece_count"]), ("volume-diff-excess", 0, 1))
            self.assertAlmostEqual(w["original_mm3"], source)
            self.assertAlmostEqual(w["copy_mm3"], source)
            self.assertAlmostEqual(w["overlap_mm3"], shared)
            self.assertAlmostEqual(w["excess_mm3"], shared - source)
            self.assertAlmostEqual(w["limit_mm3"], source * (1 + 1e-9))
            self.assertEqual(w["counterpart_contributions"], [
                dict(body_index=0, piece_count=1, overlap_mm3=w["overlap_mm3"]),
            ])

    def test_only_exceeded_side_reported_across_pieces_and_state_failure(self):
        self.bodies[0].GetMassProperties = solid(volume=12.).GetMassProperties
        self.bodies[0].Copy.return_value = solid(volume=12.)
        self.pieces = [solid(volume=5.), solid(volume=6.)]
        from swcli.hosts import windows_volume_diff as host
        with mock.patch.object(host, "confirm_volume_census", side_effect=[ValueError("drift"), None]):
            r = self.run_case()
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"]["message"], "intersection larger than its source solid")
        excess, state = r["warnings"]
        self.assertEqual((excess["side"], excess["piece_count"], excess["overlap_mm3"]), ("other", 2, 11.))
        self.assertEqual(excess["counterpart_contributions"], [
            dict(body_index=0, piece_count=2, overlap_mm3=11.),
        ])
        self.assertEqual(state, dict(code="volume-diff-state", message="drift"))

    def test_excess_diagnostics_aggregate_all_counterparts_without_listing_pieces(self):
        def mass(volume):
            return dict(volume_mm3=volume, centroid_mm=[0., 0., 0.])

        left = [mass(100.)]
        right = [mass(300.) for _ in range(4)]
        pieces = [dict(mass(float(index + 1)), body_index=0, other_body_index=index)
                  for index in reversed(range(4)) for _ in range(64)]
        expected = [dict(body_index=index, piece_count=64, overlap_mm3=64. * (index + 1))
                    for index in range(4)]
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                excesses = []
                if reverse:
                    swapped = [dict(piece, body_index=piece["other_body_index"], other_body_index=piece["body_index"])
                               for piece in pieces]
                    first, second, intersections = right, left, swapped
                else:
                    first, second, intersections = left, right, pieces
                with self.assertRaisesRegex(ValueError, "intersection larger than its source solid"):
                    totals(first, second, intersections, excesses=excesses)
                warning, = excesses
                self.assertEqual(warning["side"], "other" if reverse else "source")
                self.assertEqual(warning["piece_count"], 256)
                self.assertEqual(warning["overlap_mm3"], 640.)
                self.assertEqual(warning["counterpart_contributions"], expected)

    def test_roundoff_inside_existing_bound_is_not_a_contradiction(self):
        self.pieces = [solid(volume=10. * (1 + 5e-10))]
        r = self.run_case(translation_mm=[0., 0., 0.])
        self.assertTrue(r["ok"], r)
        self.assertGreater(r["intersection_mm3"], 10.)
        self.assertFalse(r.get("warnings"))

    def test_empty_and_asymmetric(self):
        self.pieces = []
        self.bodies[1].GetMassProperties = solid(volume=12.).GetMassProperties
        self.bodies[1].Copy.return_value = solid(volume=12.)
        r = self.run_case(translation_mm=[0., 0., 0.])
        self.assertEqual((r["intersection_mm3"], r["net_mm3"], r["added_mm3"], r["removed_mm3"]),
                         (0., 2., 12., 10.))

    def test_only_public_volume_operation_opts_in_to_large_parts(self):
        from swcli.hosts import windows_volume_diff, windows_multibody_references as refs

        body = self.bodies[0]
        faces = [SimpleNamespace(GetBody=lambda: body) for _ in range(65)]
        for i, face in enumerate(faces):
            face.GetNextFace = lambda i=i: faces[i + 1] if i < 64 else None
        body.GetFaces = lambda: faces
        body.GetFirstFace = lambda: faces[0]
        body.GetFaceCount = lambda: len(faces)
        with self.assertRaisesRegex(refs.PersistentReferenceUnsupportedScope, "limit=64"):
            windows_volume_diff._source(self.app, self.doc, 12)
        body.Copy.assert_not_called()
        with mock.patch.object(refs, "_volume_member", side_effect=lambda obj, name: getattr(obj, name)()):
            result = self.run_case()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["intersection_mm3"], 6.)

    def test_wrong_scope_stops_before_copy(self):
        self.assertFalse(self.run_case(other_update_stamp=13)["ok"])
        for b in self.bodies:
            b.Copy.assert_not_called()
        for bad in (dict(other_document_id=self.entry.document_id), dict(translation_mm=[1, 2]),
                    dict(translation_mm=[1, 2, True]), dict(translation_mm=[0, 0, 1e7])):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **bad), **self.ctx)

    def test_refuse_source_as_copy(self):
        self.bodies[1].Copy.return_value = self.bodies[1]
        self.assertFalse(self.run_case()["ok"])
        self.kernel.assert_not_called()

    def test_unapplied_translation(self):
        self.copies[1].ApplyTransform.side_effect = lambda delta: True
        self.assertFalse(self.run_case()["ok"])
        self.kernel.assert_not_called()

    def test_internal_overlap(self):
        self.doc.GetBodies2 = lambda k, visible: self.bodies if k == 0 else None
        self.bodies[1].Copy.side_effect = lambda: solid()
        result = self.run_case()
        self.assertFalse(result["ok"])
        self.assertIn("double count", result["error"]["message"])

    def test_changed_document_withholds_metrics(self):
        self.kernel.side_effect = lambda *args: setattr(self.app, "ActiveDoc", self.doc) or False
        result = self.run_case()
        self.assertFalse(result["ok"])
        self.assertNotIn("net_mm3", result)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(result, net_mm3=0.))

    def test_malformed_kernel_evidence(self):
        for pieces in ([solid(volume=11.)], [solid(volume=float("nan"))], [solid(temporary=False)]):
            self.pieces = pieces
            self.assertFalse(self.run_case()["ok"])
        self.kernel.side_effect = lambda *args: True
        self.assertFalse(self.run_case()["ok"])

    def test_semantics(self):
        result = self.run_case()
        for key in ("added_mm3", "net_mm3", "intersection_mm3", "removed_mm3"):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **{key: 7.}))
        bad = deepcopy(result)
        bad["intersections"][0]["body_index"] = 1
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, bad)

    def test_rotation_order_and_direction(self):
        from swcli.volume_diff import transform_point
        p = dict(rotation_axis=[0., 0., 1.], pivot_mm=[1., 2., 3.], angle_deg=90.,
                 translation_mm=[2., 3., 4.])
        for actual, expected in zip(transform_point(p, [4., 1., 1.]), [4., 8., 5.]):
            self.assertAlmostEqual(actual, expected)
        p.update(rotation_axis=[1., 0., 0.], angle_deg=-90.)
        for actual, expected in zip(transform_point(p, [4., 1., 1.]), [6., 3., 8.]):
            self.assertAlmostEqual(actual, expected)

    def test_invalid_rotation(self):
        p = dict(self.params, rotation_axis=[1., 0., 0.], pivot_mm=[0., 0., 0.], angle_deg=90.)
        for field in ("rotation_axis", "pivot_mm", "angle_deg"):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, {k: v for k, v in p.items() if k != field}, **self.ctx)
        for override in (dict(angle_deg=361.), dict(rotation_axis=[1, 1, 0]), dict(rotation_axis=[0, 0, 0])):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(p, **override), **self.ctx)

    def test_order_limits_are_per_pair_and_overall(self):
        from swcli.volume_diff import check_order
        def parts(a, b):
            return [dict(body_index=i, other_body_index=0, volume_mm3=v) for i, v in enumerate((a, b))]
        check_order(parts(1, 2), parts(1, 2)[::-1], 0)
        with self.assertRaisesRegex(ValueError, "total"):
            check_order(parts(1, 2), parts(1.125, 2.125), .125)
        with self.assertRaisesRegex(ValueError, "order mismatch"):
            check_order(parts(1, 2), parts(1.25, 1.75), .125)
        with self.assertRaisesRegex(ValueError, "counts"):
            check_order(parts(1, 2), parts(1, 2)[:1], 100)

    def test_order_option_is_bound_to_the_request(self):
        from swcli.reply_contracts import for_reply
        params = dict(self.params, max_order_delta_mm3=0.)
        for invalid in (False, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(params, max_order_delta_mm3=invalid), **self.ctx)
        args = ["entity", "volume-diff", "--document", self.entry.document_id, "--if-update-stamp", "12",
                "--other-document", self.other.document_id, "--other-update-stamp", "12",
                "--translation-mm", "[0,0,1]", "--max-order-delta-mm3", "0", "--json"]
        self.assertEqual(_typed_operation(build_parser().parse_args(args))[1], params)
        request = dict(self.ctx, parameters=params, request_id="order", session_id="reader")
        result = self.run_case(max_order_delta_mm3=0.)
        self.assertTrue(result["ok"], result)
        reply = dict(api_version="swcli/v1", request_id="order", duration_ms=5, success=True, result=result)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=reply) as mcp:
            Client(session_id="reader").entity.volume_diff(**params, **self.ctx, request_id="order")
            DaemonBridge(session_id="reader").call("execute", dict(operation=OP, **request))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, params))
        for bad in (dict(result, max_order_delta_mm3=1.), dict(result, reverse_intersections=[]),
                    dict(result, other_update_stamp=10), dict(result, translation_mm=[0., 0., 0.]),
                    {k: v for k, v in result.items() if k not in ("reverse_intersections", "max_order_delta_mm3")}):
            response = dict(reply, result=bad)
            with self.assertRaises((ValueError, OperationResultInvalid)):
                for_reply(OP, params, response).validate_reply(OP, response, request)

    def test_clients(self):
        self.params.update(rotation_axis=[0., 0., 1.], pivot_mm=[0., 0., 0.], angle_deg=90.)
        args = ["entity", "volume-diff", "--document", self.entry.document_id, "--if-update-stamp", "12",
                "--other-document", self.other.document_id, "--other-update-stamp", "12",
                "--translation-mm", "[0,0,1]", "--json",
                "--rotation-axis", "[0,0,1]", "--angle-deg", "90", "--pivot-mm", "[0,0,0]"]
        self.assertEqual(_typed_operation(build_parser().parse_args(args)),
                         (OP, self.params, True, *self.ctx.values(), None))
        response = dict(api_version="swcli/v1", request_id="diff", duration_ms=5, success=True,
                        result=self.run_case())
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="reader").entity.volume_diff(**self.params, **self.ctx, request_id="diff")
            DaemonBridge(session_id="reader").call("execute", dict(operation=OP, parameters=self.params,
                                                                    request_id="diff", **self.ctx))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, self.params))
            self.assertEqual(transport.call_args.kwargs["expected_update_stamp"], 12)
