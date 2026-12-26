"""Check request correlation on partial and completed edits."""

import unittest

from swcli.fillet_radius_contract import OPERATION, MUTATION_KEYS, area, volume
from swcli.reply_contracts import CONTRACTS


def observation(r):
    return dict(definition=dict(radius_mm=r, type=0, profile="circular", edge_count=1,
                                asymmetric=False, multiple_radius=False, constant_width=False,
                                curvature_continuous=False, partial_edge=False, tangent_propagation=False),
                geometry=dict(radius_mm=r, volume_mm3=volume(r), area_mm2=area(r), face_count=7,
                              edge_count=15, vertex_count=10, tangent_sample_count=6, complete=True,
                              adjacency_verified=True, tangency_verified=True))


class FilletReplies(unittest.TestCase):
    def test_binding(self):
        check = CONTRACTS[OPERATION].validate_reply
        params = dict(feature_id="f-abc123", expected_radius_mm=.173, radius_mm=.2)
        request = dict(parameters=params, session_id="writer", request_id="edit",
                       document_id="d-ab12cd", expected_update_stamp=12)
        result = dict(action=OPERATION, ok=True, **params, native_acceptance=False, ticket_consumed=True,
                      rollback_restored=True, cleanup_errors=[], mutation=dict.fromkeys(MUTATION_KEYS, True),
                      before=observation(.173), after=observation(.2), session_id="writer",
                      document=dict(document_id="d-ab12cd", title="part", type=1, path="",
                                    modified=True, current=True, active=True, update_stamp=16))
        reply = dict(api_version="swcli/v1", request_id="edit", success=True, duration_ms=1, result=result)
        for ok in (True, False):
            if not ok:
                reply.update(success=False, error=dict(code="Failed", message="after commit"))
                result.update(ok=False, error=dict(type="Failed", message="after commit"))
                del result["after"]
            check(OPERATION, reply, request)
            for key, value in dict(radius_mm=.175, expected_radius_mm=.1, feature_id="f-abc321",
                                   request_id="stale", session_id="other", document_id="d-abcdef").items():
                bad = dict(request, parameters=params.copy())
                (bad["parameters"] if key in params else bad)[key] = value
                with self.subTest(ok=ok, key=key), self.assertRaisesRegex(ValueError, "fillet"):
                    check(OPERATION, reply, bad)
