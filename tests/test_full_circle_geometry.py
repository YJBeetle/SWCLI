"""Non-fixture geometry and request binding for full-circle pattern replies."""

import math
import unittest

from swcli.full_circle import OP, PROOF, UV_PROOF, inspect_disk, project, validate_success
from swcli.reply_contracts import CONTRACTS


def sample(n=7):
    request = dict(request_id="ring", session_id="test", document_id="d-ab12cd", expected_update_stamp=12,
                   parameters=dict(feature_id="f-ab12cd", entity_id="e-ab12cd", total_instances=n))
    centers = [[3 - 22 * math.sin(i * math.tau / n), -2 + 22 * math.cos(i * math.tau / n)] for i in range(n)]
    result = dict(ok=True, action=OP, session_id="test", **request["parameters"],
                  document=dict(document_id="d-ab12cd", title="disk", path="", type=1,
                                modified=True, update_stamp=13, active=True, current=True),
                  feature=dict(feature_id="f-c12345", name="Pattern1", type="CirPattern"),
                  rebuilt=True, cleanup_errors=[],
                  mutation=dict(attempted=True, creation_returned=True, may_have_changed=True),
                  diagnostics=dict(healthy=True, truncated=False, issue_count=0, issues=[],
                                   scanned_feature_count=5, limit=200),
                  verification=dict(passed=True, axis_matches=True, seed_matches=True, equal_spacing=True,
                                    total_instances=n, outer_radius_mm=40., hole_radius_mm=1., depth_mm=5.,
                                    axis_xy_mm=[3., -2.], seed_xy_mm=[3., 20.], hole_centers_xy_mm=centers[::-1]),
                  before_volume_mm3=1599 * 5 * math.pi, after_volume_mm3=(1600 - n) * 5 * math.pi)
    return request, dict(api_version="swcli/v1", request_id="ring", success=True, duration_ms=1, result=result)


def disk(axis, centers):
    def xyz(u, v, w):
        return {"x": [w, u, v], "y": [v, w, u], None: [u, v, w]}[axis]

    area = (1600 - len(centers)) * math.pi
    rows = [dict(surface_kind="plane", area_mm2=area, surface_geometry=dict(
        plane=dict(point_mm=xyz(3, -2, w), outward_normal=xyz(0, 0, sign))))
        for w, sign in ((-6, 1), (-11, -1))]
    for u, v, radius in [(3, -2, 40), *((u, v, 1) for u, v in centers)]:
        rows.append(dict(surface_kind="cylinder", area_mm2=math.tau * radius * 5, surface_geometry=dict(
            cylinder=dict(axis_point_mm=xyz(u, v, 8), axis_direction=xyz(0, 0, -1), radius_mm=radius))))
    return rows, area * 5


class FullCircleGeometryTests(unittest.TestCase):
    def test_right_handed_projection_and_axis_inheritance(self):
        for axis, projected in ((None, (1, 2, 3)), ("x", (2, 3, 1)), ("y", (3, 1, 2))):
            with self.subTest(axis=axis):
                self.assertEqual(project([1, 2, 3], axis), projected)
                request, reply = sample()
                result = reply["result"]
                centers = result["verification"]["hole_centers_xy_mm"]
                before = inspect_disk(*disk(axis, [[3, 20]]), 7, principal_axis=axis)
                self.assertEqual(before["low_mm"], -11)
                proof = inspect_disk(*disk(axis, centers), 7, before)
                if axis is None:
                    self.assertEqual(set(proof), set(PROOF))
                    self.assertEqual(proof, result["verification"])
                else:
                    self.assertEqual(set(proof), set(UV_PROOF))
                    self.assertEqual(proof["principal_axis"], axis)
                    self.assertEqual(proof["axis_uv_mm"], [3, -2])
                    self.assertEqual(proof["seed_uv_mm"], [3, 20])
                    self.assertEqual(proof["hole_centers_uv_mm"], centers)
                    result["principal_axis"] = request["parameters"]["principal_axis"] = axis
                result["verification"] = proof
                validate_success(result)
                CONTRACTS[OP].validate_reply(OP, reply, request)
                request["parameters"]["principal_axis"] = "y" if axis == "x" else "x"
                with self.assertRaisesRegex(ValueError, "principal_axis"):
                    CONTRACTS[OP].validate_reply(OP, reply, request)
                proof["principal_axis"] = request["parameters"]["principal_axis"]
                with self.assertRaisesRegex(ValueError, "principal_axis"):
                    validate_success(result)

    def test_reject_wrong_axis_or_changed_disk(self):
        seed = disk("x", [[3, 20]])
        before = inspect_disk(*seed, 7, principal_axis="x")
        for axis in (None, "y", "z", "X", 1):
            with self.subTest(axis=axis), self.assertRaises(ValueError):
                inspect_disk(*seed, 7, principal_axis=axis)
        centers = sample()[1]["result"]["verification"]["hole_centers_xy_mm"]
        final = disk("x", centers)
        with self.assertRaisesRegex(ValueError, "principal_axis"):
            inspect_disk(*final, 7, before, principal_axis="y")
        with self.assertRaisesRegex(ValueError, "geometry changed"):
            inspect_disk(*final, 7, dict(before, low_mm=11))
        with self.assertRaisesRegex(ValueError, "geometry changed"):
            inspect_disk(*final, 7, dict(before, axis_uv_mm=[-2, 3]))
        final[0][-1]["surface_geometry"]["cylinder"]["axis_direction"] = [0, 0, 1]
        with self.assertRaisesRegex(ValueError, "cylindrical wall"):
            inspect_disk(*final, 7, before)

    def test_unordered_centers_and_shifted_axis(self):
        for n in (2, 7, 60):
            request, reply = sample(n)
            CONTRACTS[OP].validate_reply(OP, reply, request)

    def test_mismatched_request(self):
        for key, value in dict(request_id="other", session_id="other", document_id="d-abc123",
                               expected_update_stamp=13, entity_id="e-abc123", feature_id="f-abc123",
                               total_instances=8).items():
            request, reply = sample()
            target = request if key in request else request["parameters"]
            target[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "pattern"):
                CONTRACTS[OP].validate_reply(OP, reply, request)

    def test_invalid_proof(self):
        for defect in ("duplicate", "missing", "tangent", "overlap", "volume", "seed"):
            result = sample()[1]["result"]
            proof = result["verification"]
            centers = proof["hole_centers_xy_mm"]
            if defect == "duplicate":
                centers[0] = centers[1]
            elif defect == "missing":
                centers.pop()
            elif defect == "tangent":
                proof["outer_radius_mm"] = 23.
            elif defect == "overlap":
                proof["hole_radius_mm"] = 10.
            elif defect == "volume":
                result["after_volume_mm3"] += .01
            else:
                result["feature_id"] = result["feature"]["feature_id"]
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                validate_success(result)

    def test_refusal_still_binds_seed_and_reports_possible_write(self):
        request, reply = sample()
        result = reply["result"]
        reply.update(success=False, error=dict(code="RuntimeError", message="verification failed"))
        result.update(ok=False, error=dict(type="RuntimeError", message="verification failed"))
        for key in ("verification", "diagnostics", "feature", "after_volume_mm3", "rebuilt"):
            del result[key]
        CONTRACTS[OP].validate_reply(OP, reply, request)
        request["parameters"]["principal_axis"] = "y"
        with self.assertRaisesRegex(ValueError, "principal_axis"):
            CONTRACTS[OP].validate_reply(OP, reply, request)
        result["principal_axis"] = "x"
        with self.assertRaisesRegex(ValueError, "principal_axis"):
            CONTRACTS[OP].validate_reply(OP, reply, request)
        result["principal_axis"] = "y"
        CONTRACTS[OP].validate_reply(OP, reply, request)
        result["feature_id"] = "f-abc123"
        with self.assertRaisesRegex(ValueError, "feature_id"):
            CONTRACTS[OP].validate_reply(OP, reply, request)
