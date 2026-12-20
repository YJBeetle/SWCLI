import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.diagnostics import review_twelfth_sdk as audit


def batches():
    result = []
    for y, new, old in [(7.5, 3.072330322265625, 3.0046875), (15, 3.185, 3.075),
                        (22.5, 3.072330322265625, 3.0046875)]:
        for radius in (new, old):
            points = []
            for i in range(20):
                x, z = math.cos(i*math.pi/10), math.sin(i*math.pi/10)
                points.append(dict(input_mm=[radius*x, y, radius*z], point_mm=[new*x, y, new*z],
                                   body_index=0, face_index=i+3, tied_faces=1, distance_mm=new-radius))
            state = dict(configuration="默认", update_stamp=283, modified=False,
                         editing=False, foreground_present=True)
            result.append(dict(body_count=1, face_count=23, bodies=[dict(faces=[dict(surface_kind="unclassified")]*23)],
                               observation=dict(before=state, after=state.copy(), unchanged=True),
                               coordinate_system="part-model", distance_kind="unsigned", samples=points))
    return result


class TestReview(unittest.TestCase):
    def test_positive(self):
        stats = audit.samples(batches(), False)
        self.assertEqual(stats["target_count"], 60)
        self.assertEqual(stats["control_count"], 60)

    def test_reject_bad_samples(self):
        for key, value in [("face_index", 4), ("distance_mm", math.nan), ("tied_faces", 2),
                           ("input_mm", [0]*3), ("point_mm", [0]*3)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                data = batches()
                data[4]["samples"][0][key] = value
                audit.samples(data, False)

    def test_missing_angle(self):
        data = batches()
        data[-1]["samples"].pop()
        with self.assertRaises(ValueError):
            audit.samples(data, False)

    def test_observation_changed(self):
        data = batches()
        data[0]["observation"]["after"]["modified"] = True
        with self.assertRaises(ValueError):
            audit.samples(data, False)

    def test_process_and_path(self):
        for index in range(4):
            w, r = [1, 1, "a", "w", [], .03, {}], [2, 2, "b", "r", [], .03, {}]
            r[index] = w[index]
            with patch.object(audit, "phase", side_effect=[w, r]), self.assertRaisesRegex(ValueError, "independent"):
                audit.review([], [])

    def test_pin(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/"alternate"
            path.write_bytes(b"other archive")
            with self.assertRaisesRegex(ValueError, "SHA256"):
                audit.load(path, "quartic0571")

    def test_frame_requires_original_endpoints_and_variable(self):
        curve = dict(segment_id=[1, 2], xyz=[audit.NEW, "30*t", "0*t"], parameter_range=[0, 1],
                     angle_range=False, rotation_and_offsets=[0]*3, locked=[False]*2, length_m=.03002155,
                     endpoints_m=[[.0027, 0, 0], [.0027, .03, 0]],
                     domain_quartiles_m=[[.003072330322265625, .0075, 0], [.003185, .015, 0],
                                         [.003072330322265625, .0225, 0]])
        kinds = ["other"]*25 + ["3DProfileFeature", "BlendCut", "3DProfileFeature", "CirPattern"]
        tree = [dict(index=i, name=str(i), kind=k, suppressed=False, rolled_back=False)
                for i, k in enumerate(kinds)]
        tree[-4]["equation_curves"] = [curve]
        variable = dict(index=0, expression='"bulge"= 2', value=2, global_variable=True, configuration_option=2)
        data = dict(scope="tree_end", configuration="默认", update_stamp=283, features=tree,
                    equations=[variable], first_rolled_back_index=None)
        diag = dict(healthy=True, truncated=False, issues=[], issue_count=0, scanned_feature_count=29)
        reply = dict(parametric=data, diagnostics=diag, needs_rebuild=0, document=dict(update_stamp=283))
        audit.frame(reply, True)
        for obj, changes in [(curve, dict(locked=[True, False])), (curve, dict(endpoints_m=[[0]*3]*2)),
                             (variable, dict(value=1.5)), (variable, dict(configuration_option=1))]:
            with patch.dict(obj, changes), self.assertRaises(ValueError):
                audit.frame(reply, True)
