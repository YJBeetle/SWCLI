"""Exercise the optional second native argument order on the volume worker."""

from types import SimpleNamespace

from swcli.hosts import windows_volume_diff as host
from test_multibody_references import MultibodyFixture
from test_volume_diff import solid


class VolumeReverseHostTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        other = self.registry.register(self.foreground)
        self.context = SimpleNamespace(app=self.app, documents=self.registry, session_id="reader",
                                       entry=self.entry, expected_update_stamp=12)
        self.params = dict(other_document_id=other.document_id, other_update_stamp=12,
                           translation_mm=[0., 0., 1.])
        self.source_bodies = self.bodies[:1]
        self.other_bodies = self.bodies[1:]
        self.doc.GetBodies2 = lambda kind, visible: self.source_bodies if kind == 0 else None
        self.foreground.GetBodies2 = lambda kind, visible: self.other_bodies if kind == 0 else None
        self.fixed, self.moving = [self.make_copy(body) for body in self.bodies]
        self.responses = {}
        self.calls = []
        self.app.GetModeler = lambda: SimpleNamespace(_FlagAsMethod=lambda name: None,
                                                     CheckInterferenceBetweenTwoBodies=self.interfere)
        self.start_patch("windows_volume_diff._outputs",
                         side_effect=lambda: [SimpleNamespace(value=None) for _ in range(3)])
        self.start_patch("windows_volume_diff._dispatch", side_effect=lambda obj: obj)
        self.transform = self.start_patch("windows_volume_diff._transform",
                                          side_effect=lambda app, params: params["translation_mm"])

    def make_copy(self, body):
        copy = solid()
        body.IsTemporaryBody = False
        body.GetMassProperties = solid(temporary=False).GetMassProperties
        body.Copy = lambda: copy
        return copy

    def interfere(self, first, second, coincident, fixed_faces, moving_faces, pieces):
        self.assertFalse(coincident)
        self.assertTrue(first.IsTemporaryBody and second.IsTemporaryBody)
        pair = id(first), id(second)
        self.calls.append(pair)
        pieces.value = self.responses.get(pair, [])
        return bool(pieces.value)

    def compare(self, *, large_parts=True, **params):
        return host.compare(self.context, dict(self.params, **params), large_parts=large_parts)

    def assert_withheld(self, result):
        self.assertFalse(result["ok"], result)
        self.assertTrue({
            "bodies", "translated_bodies", "intersections", "reverse_intersections",
            "intersection_mm3", "added_mm3", "removed_mm3", "net_mm3",
        }.isdisjoint(result))

    def test_legacy_default_only_calls_forward(self):
        forward = id(self.fixed), id(self.moving)
        self.responses[forward] = [solid(volume=4.)]
        result = self.compare()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.calls, [forward])
        self.assertNotIn("reverse_intersections", result)

    def test_private_path_does_not_reverse(self):
        forward = id(self.fixed), id(self.moving)
        self.responses[forward] = [solid(volume=4.)]
        result = self.compare(large_parts=False, max_order_delta_mm3=0.)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.calls, [forward])
        self.assertNotIn("reverse_intersections", result)

    def test_swaps_native_operands_preserves_pair_indexes_and_pose(self):
        extra = self.body("extra-source")
        self.source_bodies.append(extra)
        additional = self.make_copy(extra)
        first, added, second = map(id, (self.fixed, additional, self.moving))
        self.responses[(first, second)] = [solid(volume=2.)]
        self.responses[(added, second)] = [solid(volume=1.)]
        self.responses[(second, first)] = [solid(volume=2.125)]
        self.responses[(second, added)] = [solid(volume=1.)]
        result = self.compare(max_order_delta_mm3=.25)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.calls, [(first, added), (first, second), (added, second),
                                     (second, first), (second, added)])
        self.assertEqual([(row["body_index"], row["other_body_index"], row["volume_mm3"])
                          for row in result["reverse_intersections"]], [(0, 0, 2.125), (1, 0, 1.)])
        self.assertEqual(result["intersection_mm3"], 3.)
        self.assertEqual(result["translated_bodies"][0]["centroid_mm"], [0., 0., 1.])
        self.transform.assert_called_once()
        self.moving.ApplyTransform.assert_called_once()
        self.fixed.ApplyTransform.assert_not_called()
        additional.ApplyTransform.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()

    def test_empty_intersections_are_preserved_in_both_orders(self):
        result = self.compare(max_order_delta_mm3=0.)
        self.assertTrue(result["ok"], result)
        first, second = id(self.fixed), id(self.moving)
        self.assertEqual(self.calls, [(first, second), (second, first)])
        self.assertEqual(result["intersections"], [])
        self.assertEqual(result["reverse_intersections"], [])

    def test_first_totals_failure_stops_before_reverse(self):
        forward = id(self.fixed), id(self.moving)
        self.responses[forward] = [solid(volume=11.)]
        result = self.compare(max_order_delta_mm3=100.)
        self.assert_withheld(result)
        self.assertEqual(result["error"]["message"], "intersection larger than its source solid")
        self.assertEqual(self.calls, [forward])

    def test_reverse_totals_failure_is_independent_of_order_tolerance(self):
        first, second = id(self.fixed), id(self.moving)
        self.responses[(first, second)] = [solid(volume=8.)]
        self.responses[(second, first)] = [solid(volume=11.)]
        result = self.compare(max_order_delta_mm3=100.)
        self.assert_withheld(result)
        self.assertEqual(result["error"]["message"], "intersection larger than its source solid")
        self.assertEqual(self.calls, [(first, second), (second, first)])

    def test_order_disagreement_does_not_publish_metrics(self):
        first, second = id(self.fixed), id(self.moving)
        self.responses[(first, second)] = [solid(volume=4.)]
        for reverse, detail in (([solid(volume=4.5)], "delta=0.5"),
                                ([solid(volume=2.), solid(volume=2.)], "counts=1/2")):
            with self.subTest(detail=detail):
                self.moving.center = 0.
                self.responses[(second, first)] = reverse
                result = self.compare(max_order_delta_mm3=.25)
                self.assert_withheld(result)
                self.assertIn("intersection order mismatch (0, 0)", result["error"]["message"])
                self.assertIn(detail, result["error"]["message"])
                self.assertIn("limit=0.25", result["error"]["message"])

    def test_reverse_checks_duplicates_across_pairs(self):
        extra = self.body("extra-source")
        self.source_bodies.append(extra)
        additional = self.make_copy(extra)
        first, added, second = map(id, (self.fixed, additional, self.moving))
        self.responses[(first, second)] = [solid(volume=1.)]
        self.responses[(added, second)] = [solid(volume=1.)]
        duplicate = solid(volume=1.)
        self.responses[(second, first)] = self.responses[(second, added)] = [duplicate]
        result = self.compare(max_order_delta_mm3=0.)
        self.assert_withheld(result)
        self.assertIn("duplicate", result["error"]["message"])

    def test_piece_limit_is_independent_per_order_and_cumulative_across_pairs(self):
        extra = self.body("extra-source")
        self.source_bodies.append(extra)
        additional = self.make_copy(extra)
        first, added, second = map(id, (self.fixed, additional, self.moving))
        left = [solid(volume=.01) for _ in range(128)]
        right = [solid(volume=.01) for _ in range(128)]
        self.responses[(first, second)] = self.responses[(second, first)] = left
        self.responses[(added, second)] = self.responses[(second, added)] = right
        accepted = self.compare(max_order_delta_mm3=0.)
        self.assertTrue(accepted["ok"], accepted)
        self.assertEqual(len(accepted["reverse_intersections"]), 256)
        self.moving.center = 0.
        self.responses[(second, added)] = [*right, solid(volume=.01)]
        rejected = self.compare(max_order_delta_mm3=100.)
        self.assert_withheld(rejected)
        self.assertEqual(rejected["error"]["message"], "too many intersections")

    def test_reverse_document_change_withholds_all_metrics(self):
        first, second = id(self.fixed), id(self.moving)
        self.responses[(first, second)] = self.responses[(second, first)] = [solid(volume=4.)]
        interfere = self.interfere

        def reverse_changes_document(a, b, *outputs):
            result = interfere(a, b, *outputs)
            if a is self.moving:
                self.app.ActiveDoc = self.doc
            return result

        self.interfere = reverse_changes_document
        result = self.compare(max_order_delta_mm3=0.)
        self.assert_withheld(result)
        self.assertIn("document changed", result["error"]["message"])
