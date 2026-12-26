"""Non-fixture geometry and request binding for full-circle pattern replies."""

import math
import unittest

from swcli.full_circle import OP, validate_success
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


class FullCircleGeometryTests(unittest.TestCase):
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
        result["feature_id"] = "f-abc123"
        with self.assertRaisesRegex(ValueError, "feature_id"):
            CONTRACTS[OP].validate_reply(OP, reply, request)
