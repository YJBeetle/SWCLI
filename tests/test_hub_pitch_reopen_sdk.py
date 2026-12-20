"""Offline replay of public SDK envelopes with fresh IDs and independent file guards."""
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from swcli.hole_pitch import grid_plan
from swcli.sdk import Client
from test_hub_pitch_sdk import segments

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_hub_pitch_reopen_sdk as case


def rows(stamp, grid):
    xs, ys, diameter = grid
    result = segments(stamp, diameter)
    for row, (x, y) in zip(result, [(x, y) for x in xs for y in ys]):
        row["geometry"]["center_mm"].update(x=x, y=y)
    return result


class ReopenTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name)/"lug.SLDPRT"
        self.source.write_bytes(b"original")
        self.path = Path(folder.name)/"copy.SLDPRT"
        self.source_sha = case.digest(self.source)
        original = patch.object(case, "SOURCE", self.source_sha)
        original.start()
        self.addCleanup(original.stop)
        self.client = Client()
        self.calls = []
        self.dispatch = patch.object(self.client, "_dispatch", side_effect=self.reply)
        self.dispatch.start()
        self.addCleanup(self.dispatch.stop)
        self.reader = self.dirty = self.duplicate = self.timeout = self.bad_save = False
        self.volume_error = 0
        self.stamp = 100

    def reply(self, request):
        self.calls.append(request)
        op = request["operation"]
        params = request["parameters"]
        if "expected_update_stamp" in request:
            self.assertEqual(request["expected_update_stamp"], self.stamp)
        if op == "sketch.set-grid":
            self.assertFalse(self.reader)
            self.assertEqual(request["lease_id"], "l-aaaaaaaaaaaa")
            self.assertEqual(params["sketch_id"], "s-aaaaaa")
            self.assertEqual(params["anchor_id"], rows(self.stamp, case.lug.FINAL)[0]["references"]["center"])
            if self.timeout:
                raise TimeoutError
            self.stamp += 10
            self.dirty = True
        doc = dict(document_id="d-aaaaaa", active=True, modified=self.dirty,
                   update_stamp=self.stamp, path=str(self.path), type=1)
        lug = dict(sketch_id="s-aaaaaa", absorbed=True)
        other = dict(sketch_id="s-bbbbbb", absorbed=True)
        data = dict(document=doc, action=op)
        if op == "document.list":
            data.update(count=0)
        elif op == "document.open":
            self.assertEqual(params["read_only"], self.reader)
            self.assertEqual(params["path"], str(self.path))
            data.update(open_mode=dict(actual="resolved", actual_read_only=self.reader, view_only=False))
        elif op == "document.lease.acquire":
            data.update(lease=dict(lease_id="l-aaaaaaaaaaaa"))
        elif op == "sketch.list":
            data.update(count=2, sketches=[other, lug])
        elif op == "sketch.inspect":
            grid = case.lug.INITIAL if self.dirty or self.reader else case.lug.FINAL
            sketch = lug if params["sketch_id"] == lug["sketch_id"] else other
            data.update(sketch=sketch, geometry_complete=True, editing=False,
                        segments=rows(self.stamp, grid) if sketch is lug or self.duplicate else [{}])
        elif op == "sketch.set-grid":
            data.update(**params, attempted_steps=case.STEPS, completed_steps=case.STEPS,
                        cleanup_errors=[], original_center_mm=[15, 3], drivers=list("abcde"))
        elif op == "document.save":
            self.path.write_bytes(b"saved")
            self.stamp += 1
            data.update(document_after=dict(path=str(self.path), modified=self.bad_save, update_stamp=self.stamp),
                        api_saved=True, save_errors=0, save_warnings=0)
        elif op == "document.close":
            data.update(closed=True)
        else:
            self.fail(op)
        reply = Mock()
        reply.require_result.return_value = data
        return reply

    def measure(self, client, ctx, observe, grid, *, reader):
        self.assertEqual(reader, not self.dirty)
        volume = 2209.593649
        if grid == case.lug.INITIAL:
            volume += 2.88*math.pi + self.volume_error
        for result in (dict(action="document.measure", metrics=dict(volume_mm3=volume)),
                       dict(action="document.diagnose", needs_rebuild=0)):
            reply = Mock()
            reply.require_result.return_value = result
            observe(reply)

    def run_case(self, sha=None):
        with patch.object(case.lug, "verify", side_effect=self.measure):
            return case.run_stage(self.client, self.path, sha or self.source_sha, Mock(),
                                  source=None if self.reader else self.source)

    def actions(self):
        return [r["operation"] for r in self.calls]

    def test_public_requests_and_clean_reader(self):
        sha = self.run_case()
        self.assertEqual(self.actions().count("sketch.set-grid"), 1)
        self.assertEqual(self.actions().count("document.save"), 1)
        self.assertEqual(self.source_sha, case.digest(self.source))
        self.assertEqual(sha, case.digest(self.path))
        self.calls.clear()
        self.reader, self.dirty, self.stamp = True, False, 500
        self.assertEqual(self.run_case(sha), sha)
        self.assertNotIn("document.lease.acquire", self.actions())
        self.assertNotIn("sketch.set-grid", self.actions())
        self.assertNotIn("document.save", self.actions())

    def test_plan_shrinks_diameter_first(self):
        plan = grid_plan(rows(100, case.lug.FINAL), case.REVERSE)
        self.assertEqual([r[0] for r in plan], case.STEPS)
        self.assertEqual(plan[-1][2], ((12, 1), (12, 5), (18, 1), (18, 5)))

    def test_existing_destination_or_changed_source(self):
        self.path.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            self.run_case()
        self.source.write_bytes(b"different")
        with self.assertRaisesRegex(ValueError, "original"):
            self.run_case()
        self.assertNotIn("document.open", self.actions())
        self.assertEqual(self.path.read_bytes(), b"keep")

    def test_nonunique_profile_stops_before_edit(self):
        self.duplicate = True
        with self.assertRaisesRegex(ValueError, "one eight"):
            self.run_case()
        self.assertNotIn("sketch.set-grid", self.actions())

    def test_partial_timeout_never_retried(self):
        self.timeout = True
        with self.assertRaises(TimeoutError):
            self.run_case()
        self.assertEqual(self.actions().count("sketch.set-grid"), 1)
        self.assertNotIn("document.save", self.actions())
        self.assertNotIn("document.close", self.actions())

    def test_volume_mismatch_blocks_save(self):
        self.volume_error = .01
        with self.assertRaisesRegex(ValueError, "volume gain"):
            self.run_case()
        self.assertNotIn("document.save", self.actions())

    def test_dirty_after_save_stops_before_close(self):
        self.bad_save = True
        with self.assertRaisesRegex(ValueError, "save failed"):
            self.run_case()
        self.assertNotIn("document.close", self.actions())
        self.assertEqual(self.actions().count("document.save"), 1)

    def test_reader_rejects_wrong_hash(self):
        self.reader = True
        self.path.write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "input mismatch"):
            self.run_case("0"*64)
        self.assertNotIn("document.open", self.actions())
