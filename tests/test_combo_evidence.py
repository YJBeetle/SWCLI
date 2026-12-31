"""Exercise result binding independently of the native writer."""
import unittest

from jsonschema import Draft202012Validator

from swcli import combo_pattern, radial_pattern
from swcli.loft_downstream import rotate
from test_combo_transport import BASE, COMBO, combo_with_wall_count


def result(create, cut_walls=4, count=3):
    combo = combo_with_wall_count(cut_walls)
    total = 4 + cut_walls
    instances = []
    for i in range(count):
        def turn(p):
            return list(rotate(p, combo["axis_origin_mm"], combo["axis_direction"], i, count))
        walls = []
        for group in combo["seed_wall_points_mm"]:
            for points in group:
                index = total*i + len(walls)
                samples = [dict(input_mm=turn(p), point_mm=turn(p), uv_native=[0, 0],
                                distance_mm=0, face_index=index, body_index=0, tied_faces=1,
                                outward_normal=turn([1, 0, 0]), normal_projection_mm=0) for p in points]
                walls.append(dict(face_index=index, area_mm2=1, samples=samples))
        openings = [dict(input_mm=turn(p), distance_mm=1) for p in combo["opening_points_mm"]]
        instances.append(dict(instance=i, walls=walls, openings=openings))
    copies = list(range(total, total*count))
    proof = dict(**{k: combo[k] for k in combo_pattern.AXIS}, instances=instances,
                 seed_kinds=["BlendCut", "Cut"], target_face_count=3+total*count, update_stamp=123,
                 seed_face_indices=[list(range(4)), list(range(4, total))],
                 pattern_face_indices=copies.copy(), copied_face_indices=copies.copy(),
                 unwitnessed_pattern_face_indices=[], control_bodies=[],
                 clearance=dict(method="native-trimmed-face-extrema", checked_pairs=count*(2*count-1), minimum_gap_mm=.5),
                 scope=dict(loft_explicit=True, loft_released=True, cut_through_all=True))
    params = dict(BASE, combo=combo, total_instances=count)
    return dict(**params, verification=proof, ok=True, feature_id="f-000003", rebuilt=create,
                document=dict(type=1, modified=create, active=True, update_stamp=123),
                mutation=dict(attempted=create, creation_returned=create, selection_access_attempted=True,
                              may_have_changed=True), cleanup_errors=[],
                diagnostics=dict(healthy=True, truncated=False, issues=[], issue_count=0),
                before_volume_mm3=1100 if create else 1000, after_volume_mm3=1000)


class Evidence(unittest.TestCase):
    def test_both_modes(self):
        for name in radial_pattern.OPERATIONS:
            for walls, n in ((3, 2), (3, 4), (4, 3), (4, 7), (5, 3), (6, 6)):
                reply = result(name == radial_pattern.CREATE, walls, n)
                with self.subTest(name=name, walls=walls, n=n):
                    Draft202012Validator(combo_pattern.PROOF).validate(reply["verification"])
                    radial_pattern.validate_result(name, reply)

    def test_nonlegacy_wall_proof_rejects_schema_valid_incomplete_arrays(self):
        for missing in ("seed", "instance"):
            reply = result(True, 5)
            proof = reply["verification"]
            (proof["seed_face_indices"][1] if missing == "seed" else proof["instances"][1]["walls"]).pop()
            Draft202012Validator(combo_pattern.PROOF).validate(proof)
            with self.assertRaisesRegex(ValueError, "wall"):
                radial_pattern.validate_result(radial_pattern.CREATE, reply)

    def test_schema_valid_but_inconsistent(self):
        for path, value in (
            (("seed_kinds", 0), "Cut"), (("seed_face_indices", 1, 2), 0),
            (("pattern_face_indices", 1), 9 + 1), (("copied_face_indices",), list(range(8, 23))),
            (("instances", 2, "instance"), 1), (("instances", 1, "walls", 0, "face_index"), 1),
            (("instances", 2, "walls", 3, "samples", 1, "distance_mm"), .001),
            (("instances", 1, "openings", 0, "input_mm"), [1, 2, 3]),
            (("clearance", "checked_pairs"), 14), (("update_stamp",), 124),
        ):
            reply = result(True)
            target = reply["verification"]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path):
                Draft202012Validator(combo_pattern.PROOF).validate(reply["verification"])
                with self.assertRaises(ValueError):
                    radial_pattern.validate_result(radial_pattern.CREATE, reply)


class AxisBinding(unittest.TestCase):
    def test_only_one_compatible_cylinder_on_common_owner(self):
        from types import SimpleNamespace as Obj
        from unittest.mock import patch
        from swcli.hosts import windows_combo_axis as axis

        body = object()
        first = Obj(GetFaces=[Obj(GetBody=body) for _ in range(4)])
        cylinder = Obj(GetSurface=Obj(IsCylinder=True, CylinderParams=[0, 0, .04, 0, 0, 1, .03]))
        row = Obj(body=body, faces=[cylinder, Obj(GetSurface=Obj(IsCylinder=False))])
        app = Obj(IsSame=lambda a, b: int(a is b))

        def resolve(groups, **options):
            with patch.object(axis, "_types", side_effect=[("", "BlendCut"), ("ICE", "Cut")]), \
                 patch.object(axis, "observe_census", return_value=[row]), \
                 patch.object(axis, "_feature_faces", side_effect=groups), \
                 patch.object(axis, "confirm_census"):
                return axis.resolve(app, object(), [first, object()], dict(COMBO, **options))

        groups = [{1, 2, 3, 4}, {5, 6, 7, 8}]
        self.assertIs(resolve(groups), cylinder)
        triangle = [{1, 2, 3, 4}, {5, 6, 7}]
        self.assertIs(resolve(triangle, **combo_with_wall_count(3)), cylinder)
        with self.assertRaisesRegex(ValueError, "requested wall count differs"):
            resolve(triangle)
        for options in (dict(axis_radius_mm=31), dict(axis_origin_mm=[1, 0, 0]), dict(axis_direction=[0, 0, -1])):
            with self.assertRaisesRegex(ValueError, "one matching"):
                resolve(groups, **options)
        with self.assertRaisesRegex(ValueError, "ambiguous seed walls"):
            resolve([groups[0], {4, 5, 6, 7}])
        row.faces.append(Obj(GetSurface=cylinder.GetSurface))
        with self.assertRaisesRegex(ValueError, "one matching"):
            resolve(groups)
