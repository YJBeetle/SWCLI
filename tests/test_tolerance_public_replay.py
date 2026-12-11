"""Check the offline auditor's receipt and native trace correlation."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

scripts = Path(__file__).resolve().parents[1] / "scripts" / "ci"
with patch.object(sys, "path", [str(scripts), *sys.path]):
    spec = importlib.util.spec_from_file_location("_tolerance_public_replay", scripts / "audit-tolerance-public.py")
    replay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(replay)


def trace(operation, *calls):
    rows = [dict(sequence=0, phase="begin", call=operation, operation=operation)]
    for sequence, call in enumerate(calls, 1):
        rows.extend(dict(sequence=sequence, phase=phase, call=call, operation=operation)
                    for phase in ("begin", "end"))
    rows.append(dict(sequence=0, phase="end", call=operation, operation=operation))
    return rows


class ToleranceReplayTests(unittest.TestCase):
    def test_native_order_must_match_successful_write(self):
        receipt = dict(ok=True, changed=True, mutation=dict(attempted=True, may_have_changed=True))
        get, set_value, dirty = replay.GET, replay.SET, replay.DIRTY
        sequence = trace(replay.WRITE, get, get, set_value, get, get, dirty, get, get)
        self.assertEqual(replay.verify_request(sequence, replay.WRITE, receipt), {get: 6, set_value: 1, dirty: 1})

        wrong_order = trace(replay.WRITE, get, get, set_value, dirty, get, get, get, get)
        with self.assertRaisesRegex(ValueError, "preference call sequence differs"):
            replay.verify_request(wrong_order, replay.WRITE, receipt)

    def test_noop_and_refusals_reject_actual_setter(self):
        sequence = trace(replay.WRITE, replay.GET, replay.GET, replay.SET)
        for receipt in (dict(ok=True, changed=False, mutation=replay.NO_MUTATION),
                        dict(ok=False), dict(ok=False, before={})):
            with self.subTest(receipt=receipt), self.assertRaisesRegex(ValueError, "preference call sequence differs"):
                replay.verify_request(sequence, replay.WRITE, receipt)

    def test_incomplete_native_call_rejected(self):
        sequence = trace(replay.READ, replay.GET, replay.GET)
        del sequence[-2]
        with self.assertRaisesRegex(ValueError, "incomplete native call"):
            replay.verify_request(sequence, replay.READ, dict(ok=True))
