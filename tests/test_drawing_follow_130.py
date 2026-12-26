from types import SimpleNamespace as NS
from unittest import TestCase, mock

from scripts.ci import direct_drawing_follow_130 as trial


class FollowTests(TestCase):
    def test_origin_must_follow_whole_view(self):
        before = dict(position=[.142, .131], left=[.124, .123, .004],
                      right=[.160, .123, .004], origin=[.136, .091, 0.])
        after = {k: [v[0]+.007, v[1]-.004, *v[2:]] for k, v in before.items()}
        trial.verify_shift(before, after)
        for key in before:
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, key):
                trial.verify_shift(before, dict(after, **{key: before[key]}))

    def test_retains_primary_and_records_failed_restore(self):
        app = NS(GetUserPreferenceToggle=mock.Mock(side_effect=[True, False, False]),
                 SetUserPreferenceToggle=mock.Mock())
        record = mock.Mock()
        with mock.patch.object(trial, "_trial_horizontal_dimension", side_effect=RuntimeError("write uncertain")) as op:
            with self.assertRaisesRegex(RuntimeError, "write uncertain"):
                trial.create(app, None, None, None, None, None, mock.Mock(), record)
        op.assert_called_once()
        self.assertEqual(app.SetUserPreferenceToggle.call_args_list, [mock.call(10, False), mock.call(10, True)])
        self.assertIn("restore_error", record.call_args.kwargs["creation"])

    def test_restoration_uncertain_stops_follow(self):
        app = NS(GetUserPreferenceToggle=mock.Mock(side_effect=[True, False, False]),
                 SetUserPreferenceToggle=mock.Mock())
        with mock.patch.object(trial, "_trial_horizontal_dimension") as op:
            with self.assertRaisesRegex(RuntimeError, "restoration uncertain"):
                trial.create(app, None, None, None, None, None, mock.Mock(), mock.Mock())
        op.assert_called_once()

    def test_reverse_visibility_disallows_hidden_replacement(self):
        front, rear, extra, other, last = (object() for _ in range(5))
        bodies = [front, rear, extra, other, last]
        rows = [dict(parameter_data=dict(start_point_mm=[-9, -4, z], end_point_mm=[9, -4, z]))
                for z in (4, 0, 1, 2, 3)]
        app = NS(IsSame=lambda a, b: int(a is b))
        models = [front, extra, other, last]
        view = NS(GetVisibleComponents=[object()], GetVisibleEntities2=lambda *_: models)
        part = NS(Extension=NS(GetCorrespondingEntity2=lambda item: item))
        args = (app, part, view, [b"a", b"b"], mock.Mock())
        with mock.patch.object(trial, "census", return_value=(rows, [NS(edge=b) for b in bodies])), \
             mock.patch.object(trial, "_dispatch", side_effect=lambda o: o), \
             mock.patch.object(trial, "_get", side_effect=getattr), \
             mock.patch.object(trial, "resolve_verified_reference", side_effect=[front, rear]*2), \
             mock.patch.object(trial, "_visible_model_edge", return_value=front):
            self.assertEqual(trial.mapping(*args), (front, front))
            models[-1] = rear
            with self.assertRaisesRegex(RuntimeError, "occluded edge"):
                trial.mapping(*args)
