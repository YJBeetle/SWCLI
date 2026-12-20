import math
import unittest

from swcli import guide_twelfth as guide


EQ = [dict(index=0, expression='"bulge"= 2', value=2., configuration_option=2, global_variable=True)]


def point(t, edited):
    q = t*(1-t)
    return [.0027+.002*q*(1-.03*(4*q)**5 if edited else 1-q), .03*t, 0.]


def curve(edited):
    return dict(segment_id=[1, 2], xyz=list(guide.AFTER if edited else guide.BEFORE),
                parameter_range=[0., 1.], locked=[False, False], angle_range=False,
                rotation_and_offsets=[0., 0., 0.], length_m=.030021 if edited else .030014,
                endpoints_m=[point(t, edited) for t in (0., 1.)],
                domain_quartiles_m=[point(t, edited) for t in (.249825, .5, .750175)])


class TwelfthContract(unittest.TestCase):
    def test_plan(self):
        plan = dict(configuration="A", sketch="导线", segment_id=[1, 2],
                    expected_xyz=list(guide.BEFORE), xyz=list(guide.AFTER))
        self.assertTrue(guide.matches_plan(plan))
        for change in (dict(segment_id=[True, 2]), dict(restore_before_feature="cut"),
                       dict(parameter_range=[0, 1]), dict(expected_xyz=list(guide.AFTER)),
                       dict(xyz=[guide.AFTER[0].replace("bulge", "other"), "30*t", "0*t"])):
            self.assertFalse(guide.matches_plan(dict(plan, **change)))

    def test_noise_is_not_clamped_interior(self):
        before, after = curve(False), curve(True)
        after["endpoints_m"][0][1] = -7.37e-14
        after["domain_quartiles_m"][0][0] += 4.99e-7
        guide.verify_transition(before, after, EQ, EQ, [1, 2])
        after["domain_quartiles_m"][0][0] += 2e-9
        with self.assertRaises(ValueError):
            guide.verify_transition(before, after, EQ, EQ, [1, 2])
        for t in (-1e-12, math.inf, True):
            with self.assertRaises(ValueError):
                guide.point_m(t, edited=True)

    def test_state_and_dependency(self):
        for change in (dict(locked=[True, False]), dict(segment_id=[1, 3]), dict(length_m=.03),
                       dict(parameter_range=[False, True]), dict(xyz=list(guide.BEFORE)),
                       dict(domain_quartiles_m=curve(True)["domain_quartiles_m"][::-1])):
            with self.assertRaises(ValueError):
                guide.verify_transition(curve(False), dict(curve(True), **change), EQ, EQ, [1, 2])
        for eq in (EQ*2, [dict(EQ[0], value=1.5)], [dict(EQ[0], configuration_option=1)]):
            with self.assertRaises(ValueError):
                guide.verify_transition(curve(False), curve(True), EQ, eq, [1, 2])

    def test_native_sampling(self):
        for edited in (False, True):
            def evaluate(u, order):
                p = point(((u-2)/4)**2, edited)
                if u == 2:
                    p[1] = -7.37e-14
                return p
            rows = guide.sample_native(evaluate, 2., 6., edited=edited)
            self.assertEqual(len(rows), 9 if edited else 5)
            self.assertAlmostEqual(rows[len(rows)//2]["point_m"][0], .003185 if edited else .003075)
        for fn in (lambda u, _: point(u, False), lambda u, _: [0., math.nan, 0.],
                   lambda u, _: point(0.5 if 0 < u < 1 else u, True)):
            with self.assertRaises(ValueError):
                guide.sample_native(fn, 0., 1., edited=True)
