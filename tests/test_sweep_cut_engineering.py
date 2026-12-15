"""Synthetic evidence. No native acceptance or shared tolerance changes."""
import math
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from swcli.sweep_cut import AFTER_VOLUME, SweepCutRejected, verify_volumes

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from gate_support.sweep_cut_engineering import evaluate_sample


def mass(before, delta=0):
    volume = ((48000 if before else AFTER_VOLUME) + delta) / 1e9
    state = dict(configuration="test", update_stamp=142 if before else 146,
                 modified=True, editing=False, foreground_present=True)
    return dict(after=state, units="documented metric; volume m3", accuracy_requested=2,
                status=0, use_selected=False, selection_after=2 if before else 0,
                volume_m3=volume, volume_mm3=volume*1e9, reported_accuracy=2.,
                raw=[0.]*3 + [volume] + [0.]*8 + [2.])


def port(outlet, shift=0., radius=3.):
    samples = []
    for i in range(129):
        u = math.tau * (i/128)
        a, b = radius * math.cos(u), radius * math.sin(u)
        xyz = [30., 50+shift+a, b] if outlet else [a, 0., b]
        samples.append(dict(u=u, xyz_mm=xyz, packed_status=[1, 32763]))
    edge = dict(is_circle=not outlet, is_line=False, kind=3004 if outlet else 3002,
                sense=True, samples=samples, edge_range=[0., math.tau], curve_range=[0., math.tau],
                length_mm=6*math.pi, start_mm=samples[0]["xyz_mm"][:], end_mm=samples[-1]["xyz_mm"][:])
    return dict(outer_flags=[False, True], edges=[edge])


def evidence(delta=0., shift=-.00231):
    before, after = mass(True), mass(False, delta)
    faces = []
    for normal, offset, area, role in [
            ((1,0,0), 30, 1200-9*math.pi, "exit"), ((-1,0,0), 10, 1200, None),
            ((0,-1,0), 0, 800-9*math.pi, "entry"), ((0,1,0), 60, 800, None),
            ((0,0,-1), 10, 2400, None), ((0,0,1), 10, 2400, None)]:
        frame = dict(point_mm=[q*offset for q in normal], outward_normal=normal, surface_normal=normal)
        faces.append(dict(role=role, area_mm2=area, plane=True, cylinder=False, frame=frame))
    faces.extend([dict(area_mm2=120*math.pi, plane=False, cylinder=True),
                  dict(area_mm2=90*math.pi**2, plane=False, cylinder=False)])
    rings = [dict(params=[0, y, 0, 0, 1, 0, .003], length=.006*math.pi, low=0., high=math.tau)
             for y in (0., .02)]
    census = dict(initial=dict(after["after"]), after=dict(after["after"]), faces=faces,
                  ports=dict(entry=port(False), exit=port(True, shift)))
    return census, rings, before, after


class EngineeringScreen(unittest.TestCase):
    def test_local_budget_does_not_change_strict_rule(self):
        result = evaluate_sample(*evidence(-.225))
        self.assertTrue(result["sample_within_budget"])
        self.assertFalse(result["native_acceptance"])
        self.assertAlmostEqual(result["outlet"]["design_peak_mm"], .00231)
        with self.assertRaises(SweepCutRejected):
            verify_volumes(48000., AFTER_VOLUME-.225)

    def test_both_volume_limits(self):
        for sign in (-1, 1):
            evaluate_sample(*evidence(.24999*sign))
            with self.assertRaisesRegex(ValueError, "volume outside"):
                evaluate_sample(*evidence(.25001*sign))
        c, rings, _, after = evidence(-.24999)
        with self.assertRaisesRegex(ValueError, "volume outside"):
            evaluate_sample(c, rings, mass(True, .00009), after)

    def test_mass_metadata(self):
        for key, value in [("accuracy_requested", 1), ("reported_accuracy", 1),
                           ("status", False), ("selection_after", True), ("use_selected", True),
                           ("units", "mm3"), ("volume_m3", 1), ("volume_mm3", math.inf)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                args = evidence()
                args[3][key] = value
                evaluate_sample(*args)

    def test_design_center_is_nonnegotiable(self):
        for sign in (-1, 1):
            evaluate_sample(*evidence(shift=sign*.00299))
            with self.assertRaisesRegex(ValueError, "design radius"):
                evaluate_sample(*evidence(shift=sign*.00301))

    def test_form_and_fitted_radius_independent_of_design_peak(self):
        for shape in ("oversize", "local"):
            c, rings, before, after = evidence(shift=0.)
            if shape == "oversize":
                c["ports"]["exit"] = port(True, radius=3.00011)
            else:
                c["ports"]["exit"]["edges"][0]["samples"][32]["xyz_mm"][2] += .0002
            with self.assertRaisesRegex(ValueError, "size or form"):
                evaluate_sample(c, rings, before, after)

    def test_nonanalytical_entry_or_missing_junction(self):
        for case in ("no rings", "duplicate", "quarter", "noncircle"):
            c, rings, before, after = evidence()
            if case == "no rings":
                rings.clear()
            elif case == "duplicate":
                rings[1] = rings[0]
            elif case == "quarter":
                rings[1]["high"] = math.pi/2
            else:
                c["ports"]["entry"]["edges"][0].update(kind=3004, is_circle=False)
            with self.subTest(case=case), self.assertRaises(ValueError):
                evaluate_sample(c, rings, before, after)

    def test_native_edge_evidence(self):
        for role in ("entry", "exit"):
            for mutate in (
                lambda e: e.update(length_mm=6*math.pi+.001),
                lambda e: e.update(sense=False),
                lambda e: e.update(start_mm=[0,0,0]),
                lambda e: e["samples"].pop(),
                lambda e: e["samples"][1].update(u=0.),
                lambda e: e["samples"][1].update(packed_status=[True, 1]),
                lambda e: e["samples"][1].update(xyz_mm=e["samples"][0]["xyz_mm"]),
                lambda e: e["samples"][1].update(xyz_mm=[math.nan, 0, 0]),
            ):
                args = evidence()
                mutate(args[0]["ports"][role]["edges"][0])
                with self.subTest(role=role, mutation=mutate), self.assertRaises(ValueError):
                    evaluate_sample(*args)

    def test_topology_and_state(self):
        for mutate in (
            lambda c: c["faces"].pop(),
            lambda c: c["faces"][0].update(area_mm2=1200-9*math.pi+.015),
            lambda c: c["faces"][0]["frame"].update(point_mm=[30.1,0,0]),
            lambda c: c["faces"][1]["frame"].update(outward_normal=[1,0,0]),
            lambda c: c["faces"][-1].update(area_mm2=890.),
            lambda c: c["ports"]["exit"].update(outer_flags=[True, True]),
            lambda c: c["ports"]["entry"]["edges"].append({}),
            lambda c: c["initial"].update(update_stamp=141),
        ):
            args = evidence()
            mutate(args[0])
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                evaluate_sample(*args)
