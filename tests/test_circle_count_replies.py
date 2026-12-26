import math
import unittest

from swcli.circle_count import OP, MUTATION, validate_reply
from swcli.result_schemas import OperationResultInvalid
from test_full_circle_geometry import sample


def edit():
    request, reply = sample()
    result = reply["result"]
    for record in (request["parameters"], result):
        del record["entity_id"]
        record["expected_instances"] = 11
    del result["feature"]
    result.update(action=OP, mutation=dict.fromkeys(MUTATION, True),
                  before_volume_mm3=(1600-11)*5*math.pi)
    return request, reply


class CircleCountReplies(unittest.TestCase):
    def test_success_and_request_binding(self):
        request, reply = edit()
        validate_reply(OP, reply, request)
        for key, wrong in (("expected_instances", 10), ("total_instances", 8), ("feature_id", "f-abc123")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                validate_reply(OP, reply, dict(request, parameters={**request["parameters"], key: wrong}))

    def test_reopened_digest_echo_is_required_only_when_submitted(self):
        request, reply = edit()
        request["parameters"]["reopen_sha256"] = "a"*64
        with self.assertRaisesRegex(ValueError, "digest"):
            validate_reply(OP, reply, request)
        reply["result"]["reopen_sha256"] = "a"*64
        validate_reply(OP, reply, request)
        reply["result"]["reopen_sha256"] = "b"*64
        with self.assertRaisesRegex(ValueError, "digest"):
            validate_reply(OP, reply, request)

    def test_reject_wrong_volume_and_impossible_partial_write(self):
        request, reply = edit()
        result = reply["result"]
        result["before_volume_mm3"] = result["after_volume_mm3"]
        with self.assertRaises(OperationResultInvalid):
            validate_reply(OP, reply, request)
        reply.update(success=False, error=dict(code="Failed", message="verification"))
        result.update(ok=False, error=dict(type="Failed", message="verification"))
        validate_reply(OP, reply, request)
        result["mutation"]["setter_attempted"] = False
        with self.assertRaises(OperationResultInvalid):
            validate_reply(OP, reply, request)
