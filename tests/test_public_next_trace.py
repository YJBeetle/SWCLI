import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from gate_support.public_next_trace import planned, verify_edits


class TraceTests(unittest.TestCase):
    def test_pairs_and_wrong_owner(self):
        for scenario, count in (("circle", 4), ("contour", 12), ("drawing", 2)):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                stage, plan = planned(scenario)
                records = []
                for index, (label, method) in enumerate(plan):
                    (root / (label + ".json")).write_text(json.dumps(dict(request_id=label)))
                    for phase in ("begin", "end"):
                        records.append(dict(event="swcli.native-call", request_id=label, phase=phase,
                                            sequence=index, worker_pid=2, stage=stage, call=method))

                def check(rows):
                    (root / "daemon.stderr").write_text("".join(json.dumps(r) + "\n" for r in rows))
                    return verify_edits(root, scenario)

                self.assertEqual(check(records)["calls"], count)
                for invalid in (records[:-1], records + records[-2:],
                                [dict(records[0], request_id="refused"), *records[1:]],
                                [dict(records[0], worker_pid=1), *records[1:]]):
                    with self.assertRaises(RuntimeError):
                        check(invalid)
