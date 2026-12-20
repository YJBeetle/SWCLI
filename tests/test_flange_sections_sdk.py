import math
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from swcli.operation_schemas import validate_operation_request
from test_flange_chamfer_probe import finished

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_flange_sections_sdk as case


def response(probes, cone):
    result = dict(coordinate_system="part-model", distance_kind="unsigned", body_count=1,
                  observation=dict(unchanged=True), samples=[])
    if cone:
        result["candidates"] = [dict(face_index=5, face_id=cone)]
    for p, hit, normal, delta in probes:
        result["samples"].append(dict(input_mm=p, point_mm=hit, distance_mm=math.dist(p, hit),
                                      body_index=0, face_index=5, tied_faces=1, outward_normal=normal,
                                      normal_projection_mm=delta))
    return result


class FlangeSectionTests(unittest.TestCase):
    def test_query_contract_and_distances(self):
        groups = case.sections()
        self.assertEqual(list(map(len, groups)), [32, 32, 24])
        for i, probes in enumerate(groups):
            cone = "e-aaaaaa" if i < 2 else None
            fetch = Mock(return_value=response(probes, cone))
            case.query(fetch, probes, cone, normals=i == 0)
            validate_operation_request("entity.closest-points", fetch.call_args.kwargs,
                                       document_id="d-aaaaaa", expected_update_stamp=247)
            for p, hit, normal, delta in probes:
                r = math.dist(hit[:2], (20, 20))
                self.assertAlmostEqual(r+hit[2], 19)
                self.assertTrue(4 <= hit[2] <= 6)
                if normal:
                    self.assertAlmostEqual(math.dist(normal, (0, 0, 0)), 1)
                    self.assertAlmostEqual(math.dist(p, hit), .25)
                    self.assertAlmostEqual(sum((a-b)*n for a, b, n in zip(p, hit, normal)), delta)
        for i, (p, hit, *_) in enumerate(groups[2]):
            self.assertAlmostEqual(math.dist(p, hit), (2 if i%3 == 0 else 1.5)/math.sqrt(2))

    def test_wrong_face_normal_projection_and_trim(self):
        for i, changes in [(0, dict(face_index=4)), (0, dict(normal_projection_mm=.25)),
                           (0, dict(outward_normal=[0, 0, -1])), (1, dict(point_mm=[35.25, 20, 3.75])),
                           (2, dict(distance_mm=0)), (2, dict(tied_faces=2))]:
            probes = case.sections()[i]
            cone = "e-aaaaaa" if i < 2 else None
            result = response(probes, cone)
            result["samples"][0].update(changes)
            with self.subTest(changes), self.assertRaises(ValueError):
                case.query(Mock(return_value=result), probes, cone, normals=i == 0)

    def test_changed_original_hole(self):
        rows = finished()
        rows[-1]["entity_id"] = "e-aaaaaa"
        self.assertEqual(case.check_geometry(rows), "e-aaaaaa")
        rows[2]["surface_geometry"]["cylinder"]["radius_mm"] += .1
        with self.assertRaises(ValueError):
            case.check_geometry(rows)

    def test_cannot_switch_to_create_or_another_digest(self):
        client = Mock()
        for digest in (None, "f"*64):
            with self.assertRaises(ValueError):
                case.run_stage(client, "unexpected.SLDPRT", digest)
        self.assertFalse(client.mock_calls)
