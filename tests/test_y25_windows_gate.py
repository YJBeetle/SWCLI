"""Portable negative controls for the Windows gate; never launch its host."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("y25_gate", ROOT / "scripts/ci/verify-y25-property-guard.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def event(call, phase, stage="document-properties", sequence=0):
    return dict(event="swcli.native-call", request_id="y25", stage=stage, phase=phase, call=call, sequence=sequence)


class WindowsGateTests(unittest.TestCase):
    def test_trace_requires_actual_observation_and_no_setter_or_dirty_mark(self):
        records = [event("document.property-set", "begin", "operation"),
                   event("ICustomPropertyManager.Get6", "begin", sequence=1),
                   event("ICustomPropertyManager.Get6", "end", sequence=1),
                   event("ICustomPropertyManager.GetType2", "begin", sequence=2),
                   event("ICustomPropertyManager.GetType2", "end", sequence=2),
                   event("document.property-set", "end", "operation")]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.jsonl"

            def write(rows):
                path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")

            write(records)
            self.assertEqual(gate.verify_trace(path, "y25", setters=0)["setter_count"], 0)
            invalid = [[], records[:-1], records[1:], [r for r in records if "GetType2" not in r["call"]]]
            for call in ("ICustomPropertyManager.Set2", "ICustomPropertyManager.Add3",
                         "ICustomPropertyManager.Delete2", "IModelDoc2.SetSaveFlag"):
                invalid.append(records[:-1] + [event(call, "begin", sequence=3),
                                               event(call, "end", sequence=3)] + records[-1:])
            invalid.append(records[:2] + records[3:])
            for rows in invalid:
                write(rows)
                with self.assertRaises(RuntimeError):
                    gate.verify_trace(path, "y25", setters=0)
            write(records[:-1] + [event("ICustomPropertyManager.Set2", "begin", sequence=3),
                                  event("ICustomPropertyManager.Set2", "end", sequence=3)] + records[-1:])
            self.assertEqual(gate.verify_trace(path, "y25", setters=1)["setter_count"], 1)
            with self.assertRaises(RuntimeError):
                gate.verify_trace(path, "another-request", setters=0)

    def test_no_native_execution_without_explicit_admission(self):
        with patch("sys.argv", ["gate", "--output", "not-created", "--wheel", "not-opened.whl",
                                "--product-sha", "a" * 40]), \
                patch.object(gate, "verify_installed_wheel", side_effect=AssertionError("wheel touched")):
            with self.assertRaises(RuntimeError):
                gate.main()


if __name__ == "__main__":
    unittest.main()
