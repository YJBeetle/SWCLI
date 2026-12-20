"""Offline replay of public SDK envelopes with fresh IDs and independent file guards."""
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from swcli.hole_pitch import grid_plan
from swcli.sdk import Client
from test_disk_grid_sdk import rows as original_rows
from test_flange_chamfer_probe import finished
from test_flange_sections_sdk import response

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_flange_repitch_sdk as case


def rows(stamp, grid):
    result = original_rows(stamp, 3)
    if grid == 12:
        for row in result[:4]:
            center = row["geometry"]["center_mm"]
            for k in "xy":
                center[k] = 14 if center[k] == 15 else 26
    return result


class ReopenTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name)/"flange.SLDPRT"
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
            self.assertEqual(params["anchor_id"], case.grid_references(
                rows(self.stamp, 10), (15, 25), (15, 25), "center")[0])
            if self.timeout:
                raise TimeoutError
            self.stamp += 10
            self.dirty = True
        doc = dict(document_id="d-aaaaaa", active=True, modified=self.dirty,
                   update_stamp=self.stamp, path=str(self.path), type=1)
        flange = dict(sketch_id="s-aaaaaa", absorbed=True)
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
            data.update(count=2, sketches=[other, flange])
        elif op == "sketch.inspect":
            grid = 12 if self.dirty or self.reader else 10
            sketch = flange if params["sketch_id"] == flange["sketch_id"] else other
            data.update(sketch=sketch, geometry_complete=True, editing=False, model_to_sketch_transform=case.FRONT,
                        segments=rows(self.stamp, grid) if sketch is flange or self.duplicate else [{}])
        elif op == "sketch.set-grid":
            data.update(**params, attempted_steps=case.STEPS, completed_steps=case.STEPS,
                        cleanup_errors=[], original_center_mm=[20, 20], drivers=list("abcde"),
                        may_have_changed=True, measured_diameter_mm=3, centers_mm=case.disk.centers(12))
        elif op == "document.measure":
            data.update(metrics=dict(solid_body_count=1, volume_mm3=4157.027332+(self.volume_error if self.dirty else 0)))
        elif op == "entity.list":
            entities = finished()
            entities[-1]["entity_id"] = "e-aaaaaa"
            if self.dirty or self.reader:
                for row, xy in zip(entities[:4], case.disk.centers(12)):
                    row["surface_geometry"]["cylinder"]["axis_point_mm"][:2] = xy
            data.update(entities=entities)
        elif op == "entity.closest-points":
            points = params["points_mm"]
            if len(points) == 20:
                pitch = 12 if self.dirty or self.reader else 10
                self.assertEqual(points[0][:2], list(case.disk.centers(pitch)[0]))
                data.update(observation=dict(unchanged=True), samples=[
                    dict(input_mm=p, distance_mm=d) for p, d in zip(points, [1.5]*12+[.75, 0]*4)])
            else:
                probes, = [items for items in case.sections() if items[0][0] == points[0]]
                data.update(response(probes, "e-aaaaaa" if "face_ids" in params else None))
        elif op == "document.diagnose":
            data.update(diagnostics=dict(healthy=True, truncated=False), needs_rebuild=0)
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

    def run_case(self, sha=None):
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

    def test_plan_keeps_diameter_and_clears_boss_and_bevel(self):
        plan = grid_plan(rows(100, 10), case.EDIT)
        self.assertEqual([r[0] for r in plan], case.STEPS)
        self.assertEqual(list(plan[-1][2]), case.disk.centers(12))
        for _, _, positions, diameter in plan:
            self.assertEqual(diameter, 3)
            for point in positions:
                self.assertTrue(5.5 < math.dist(point, (20, 20)) < 11.5)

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
        with self.assertRaisesRegex(ValueError, "one six"):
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
        with self.assertRaisesRegex(ValueError, "volume"):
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
