import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from swcli.hosts import windows_equation_guides as guides


class EquationGuideTests(unittest.TestCase):
    def setUp(self):
        self.owner = dict(name="放样", type="BlendCut")
        self.geometry = dict(kind="arc", complete_circle=True, radius_mm=.2,
                             center_mm=dict(x=2.5, y=.4, z=0))
        transform = list(guides.STANDARD_REVOLVE_FRAMES["top"])
        transform[11] = -.03
        self.section = dict(ok=True, editing=False, geometry_complete=True,
                            unit="millimeter", coordinate_system="sketch-local",
                            sketch=dict(absorbed=True, owner=self.owner),
                            model_to_sketch_transform=transform,
                            segments=[dict(construction=False, geometry=self.geometry)])
        self.curve = dict(parameter_range=[0., 1.], angle_range=False,
                          rotation_and_offsets=[0., 0., 0.],
                          xyz=['2.7+"弯曲"*t*(1-t)', '30*t', '0*t'],
                          endpoints_m=[[.0027, 0., -.0004], [.0027, .03, -.0004]])

    def test_section_frame_and_unique_endpoint_assignment(self):
        circle = guides._circle(self.section, self.owner)
        self.assertEqual(circle, (2.5, 30, -.4, .2))
        circles = {2: circle, 1: (2.5, 0., -.4, .2)}
        points = self.curve["endpoints_m"]
        self.assertEqual(guides._bind_ends(points, circles), (1, 2))
        self.assertEqual(guides._bind_ends(points[::-1], circles), (2, 1))
        for end in (points[0], [.0027, .024, -.0004], [.0027, .03, .0006]):
            with self.assertRaises(ValueError):
                guides._bind_ends([points[0], end], circles)
        with self.assertRaises(ValueError):
            guides._bind_ends(points, {1: circle, 2: circle})

    def test_only_owned_full_profile(self):
        for change in (dict(editing=True), dict(unit="meter"), dict(geometry_complete=False),
                       dict(sketch=dict(absorbed=True, owner=dict(name="其他", type="BlendCut"))),
                       dict(segments=self.section["segments"]*2),
                       dict(model_to_sketch_transform=[0.]*16)):
            with self.assertRaises(ValueError):
                guides._circle(dict(self.section, **change), self.owner)
        self.geometry["complete_circle"] = False
        with self.assertRaises(ValueError):
            guides._circle(self.section, self.owner)

    def test_moving_end_or_unknown_dependency_is_rejected(self):
        guides._fixed_bend(self.curve, {"弯曲"})
        for factor in (0, 11):
            with self.assertRaises(ValueError):
                guides._fixed_bend(dict(self.curve, xyz=[f'2.7+{factor}*"弯曲"*t*(1-t)', '30*t', '0*t']), {"弯曲"})
        for change in (dict(parameter_range=[.1, 1]), dict(angle_range=True),
                       dict(xyz=['"弯曲"*t', '30*t', '0*t']),
                       dict(xyz=[self.curve["xyz"][0], '"弯曲"*t', '0*t']),
                       dict(xyz=[self.curve["xyz"][0], '0*t', '0*t'])):
            with self.assertRaises(ValueError):
                guides._fixed_bend(dict(self.curve, **change), {"弯曲"})

    def test_direct_edit_rejected_before_selection(self):
        parent = SimpleNamespace(Name="引导", GetTypeName2="3DProfileFeature", _oleobj_=object())
        loft = SimpleNamespace(GetParents=[parent])
        frame = dict(features=[dict(name="引导", kind="3DProfileFeature", equation_curves=[self.curve]),
                               dict(name="放样", kind="BlendCut", suppressed=False)])
        doc, app = Mock(), Mock()
        doc.FeatureByName.side_effect = {"放样": loft, "引导": parent}.__getitem__
        self.assertEqual(guides.bindings(app, doc, frame, {"其他"}), {})
        doc.FeatureByName.assert_not_called()
        app.IsSame.return_value = 1
        with self.assertRaisesRegex(ValueError, "preserve both"):
            guides.bindings(app, doc, frame, set(), "引导")
        app.IsSame.side_effect = [1, 0]
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            guides.bindings(app, doc, frame, {"弯曲"})
