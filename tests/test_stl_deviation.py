"""Public SDK comparison with real daemon page handling and analytic fake faces."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_surface_page as fixtures
from examples import compare_stl as example
from scripts.ci import verify_stl_130 as gate
from swcli import PROTOCOL_VERSION
from swcli.mesh_sample_errors import summarize_mesh_sample_errors
from swcli.sdk import Client
from swcli.sdk.stl_deviation import compare_stl, display_probes


def plane(index):
    axis, positive = divmod(index, 2)
    normal = tuple((2*positive-1) if i == axis else 0 for i in range(3))
    height = gate.BOUNDS[axis][positive]/1000
    origin = tuple(height if i == axis else 0 for i in range(3))

    def closest(*xyz):
        p = [max(lo/1000, min(hi/1000, x)) for x, (lo, hi) in zip(xyz, gate.BOUNDS)]
        p[axis] = height
        return (*p, 0., 0.)

    return normal, SimpleNamespace(IsPlane=True, IsCylinder=False, PlaneParams=normal+origin), closest


class StlDeviationTests(unittest.TestCase):
    def setUp(self):
        f = self.f = fixtures.SurfacePageTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.start_patch("windows_closest_points.bind_closest_point", side_effect=lambda face, *args: face)
        f.large(6)
        for index, face in enumerate(f.bodies[0].faces):
            face.Normal, face.GetSurface, face.GetClosestPointOn = plane(index)
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "patches.stl"
        self.client = Client(session_id="reader")
        self.wire = self.enter_patch("swcli.sdk.client.call_daemon", side_effect=self.respond)
        self.alter = lambda response: None

    def enter_patch(self, name, **kwargs):
        p = patch(name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def respond(self, op, params, **ctx):
        self.assertEqual(op, "entity.surface-page")
        self.assertEqual(ctx["document_id"], self.f.entry.document_id)
        self.assertEqual(ctx["expected_update_stamp"], 12)
        result = self.f.read(**params)
        self.assertTrue(result["ok"], result)
        raw = dict(api_version=PROTOCOL_VERSION, request_id=ctx["request_id"], success=True,
                   result=result, duration_ms=1)
        self.alter(raw)
        return raw

    def compare(self, delta=0, hidden_patch=False, **changes):
        params = dict(document_id=self.f.entry.document_id, expected_update_stamp=12,
                      unit="cm", registration=gate.ALIGN, triangle_regions=gate.make_mesh(self.path, delta, hidden_patch=hidden_patch),
                      samples_per_region=dict.fromkeys(gate.SIDES, 9), face_plan=gate.face_plan,
                      seed=130, probe_limit_mm=1e-5, tolerance_mm=.01, match_limit_mm=.5, page_size=3)
        return compare_stl(self.client, self.path, **dict(params, **changes))

    def test_aligned_centimetre_mesh_and_independent_model_probes(self):
        report = self.compare()
        gate.check(report, 0, False)
        self.assertEqual(report["page_count"], 8)
        self.assertEqual(report["model_coverage"]["0:5"]["probe_count"], 6)
        self.assertAlmostEqual(report["mesh_coverage"]["+z"]["samples_per_mm2"], 9 / (38*28))
        self.assertEqual(len(report["mesh_to_brep"]), 54)
        self.assertEqual(len(report["brep_to_mesh"]), 36)

    def test_local_shift_reports_peak_coordinates_and_face(self):
        report = self.compare(.125)
        gate.check(report, .125, False)
        peak = report["summary"]["mesh_to_brep"]["+z"]["peak"]
        self.assertEqual(peak["target_face_id"], "0:5")
        self.assertIn(peak["source_triangle_id"], (10, 11))
        self.assertAlmostEqual(peak["source_mm"][2], 10.125, places=5)

    def test_tiny_patch_can_escape_both_directions(self):
        report = self.compare(hidden_patch=True)
        gate.check(report, 0, False)
        self.assertEqual(report["mesh_coverage"]["+z"]["uncovered_triangle_count"], 1)
        self.assertNotIn(12, [row["source_triangle_id"] for row in report["mesh_to_brep"]])

    def test_unmatched_regions_never_report_zero_error(self):
        gate.check(self.compare(.125, match_limit_mm=.05), .125, True)

    def test_off_source_and_cross_page_tie(self):
        def plan(row):
            name, probes = gate.face_plan(row)
            if name == "+z":
                probes = [[0, 0, 0], [20, 1, 10], [0, 0, 10.1]]
            return name, probes
        report = self.compare(face_plan=plan)
        row = report["summary"]["brep_to_mesh"]["+z"]
        self.assertEqual(row["unmatched_by_status"], {"off-source": 2, "ambiguous": 1})
        self.assertFalse(row["all_samples_within"])

    def test_cross_region_winner_never_silently_reassigned(self):
        def swap(row):
            name, samples = gate.face_plan(row)
            return {"+z": "-z", "-z": "+z"}.get(name, name), samples
        report = json.loads(json.dumps(self.compare(face_plan=swap)))
        replay = summarize_mesh_sample_errors(
            mesh_to_brep=report["mesh_to_brep"], brep_to_mesh=report["brep_to_mesh"],
            triangle_regions={i: gate.SIDES[i // 2] for i in range(2 * len(gate.SIDES))},
            face_regions={key: face["region"] for key, face in report["model_coverage"].items()},
            coordinate_system="part-model", require_same_region=True,
        )
        for direction in ("mesh_to_brep", "brep_to_mesh"):
            for region, stats in report["summary"][direction].items():
                expected = dict(stats)
                del expected["all_samples_within"]  # only the SDK applies the user's tolerance
                self.assertEqual(replay[direction][region], expected)
            row = report["summary"][direction]["-z"]
            self.assertEqual(row["unmatched_by_status"], {"cross-region": row["sample_count"]})
            self.assertNotIn("rms_mm", row)

    def test_json_example_uses_complete_face_plan(self):
        labels = gate.make_mesh(self.path, 0)
        plan = dict(document_id=self.f.entry.document_id, expected_update_stamp=12, unit="cm",
                    rotation=gate.ALIGN.rotation, translation_mm=gate.ALIGN.translation_mm,
                    triangle_regions=list(labels.values()), samples_per_region=dict.fromkeys(gate.SIDES, 9),
                    seed=130, probe_limit_mm=1e-5, tolerance_mm=.01, match_limit_mm=.5, faces={})
        for i, side in enumerate(gate.SIDES):
            plan["faces"][f"0:{i}"] = dict(region=side, surface_kind="plane",
                                          probes_mm=[gate._point(side, .3, .7)])
        report = example.run(self.client, self.path, json.loads(json.dumps(plan)))
        self.assertTrue(report["summary"]["brep_to_mesh"]["+z"]["all_samples_within"])
        json.dumps(report, allow_nan=False)
        plan["faces"]["0:6"] = plan["faces"]["0:5"]
        with self.assertRaisesRegex(ValueError, "absent"):
            example.run(self.client, self.path, plan)

    def documented_example(self, delta=0):
        docs = Path(__file__).resolve().parents[1] / "docs/verification/stl-deviation.md"
        plan = json.loads(docs.read_text(encoding="utf-8").split("```json", 1)[1].split("```", 1)[0])
        plan.update(document_id=self.f.entry.document_id, expected_update_stamp=12)
        for face, index in zip(self.f.bodies[0].faces, (1, 3, 0, 2, 5, 4)):
            face.Normal, face.GetSurface, face.GetClosestPointOn = plane(index)
        gate.make_mesh(self.path, delta)
        config = self.path.with_name("plan.json")
        argv = ["compare_stl.py", str(self.path), str(config), "--endpoint", "127.0.0.1:32123",
                "--session", "reader"]

        def invoke(expected_exit, text=None):
            config.write_text(json.dumps(plan) if text is None else text, encoding="utf-8")
            with patch("sys.argv", argv), redirect_stdout(StringIO()) as output:
                self.assertEqual(example.main(), expected_exit)
            return json.loads(output.getvalue())["summary"]

        return plan, invoke

    def test_duplicate_plan_keys_are_rejected_before_query(self):
        plan, invoke = self.documented_example(.125)
        self.assertEqual(invoke(1)["mesh_to_brep"]["+z"]["max_mm"], .125)
        self.wire.reset_mock()
        text = json.dumps(plan)
        for key, invalid in (
            ("tolerance_mm", text[:-1] + ', "tolerance_mm": 0.2}'),
            ("0:4", text.replace('"faces": {', '"faces": {"0:4": {}, ')),
            ("region", text.replace('"region":', '"region": "+x", "region":', 1)),
            ("+z", text.replace('"samples_per_region": {', '"samples_per_region": {"+z": 1, ')),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "duplicate JSON key") as exc:
                invoke(0, invalid)
            self.assertIn(repr(key), str(exc.exception))
        for key in ("faces", "samples_per_region"):
            pairs = list(plan[key].items())
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "JSON objects"):
                invoke(0, json.dumps(dict(plan, **{key: pairs + pairs})))
        self.wire.assert_not_called()

    def test_example_rejects_bad_units_and_nonrigid_registration(self):
        plan, invoke = self.documented_example()
        for change, error in (
            (dict(unit="inch"), "STL unit"),
            (dict(rotation=[[1, 0, 0], [0, 1, 0], [0, 0, -1]]), "right-handed"),
            (dict(rotation=[[2, 0, 0], [0, 1, 0], [0, 0, 1]]), "orthogonal"),
            (dict(translation_mm=[1, 2]), "three numeric"),
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, error):
                invoke(0, json.dumps(dict(plan, **change)))
        self.wire.assert_not_called()
        plan["unit"] = "mm"  # valid label, incorrect scale for this cm mesh
        self.assertFalse(invoke(1)["mesh_to_brep"]["+z"]["all_samples_within"])

    def test_documented_example_and_rejected_probes(self):
        plan, invoke = self.documented_example()
        summary = invoke(0)
        for direction, n in (("mesh_to_brep", 9), ("brep_to_mesh", 1)):
            self.assertEqual(set(summary[direction]), set(gate.SIDES))
            self.assertTrue(all(row["matched_count"] == n for row in summary[direction].values()))
        plan["faces"]["0:4"]["probes_mm"] = [[1, 2, 0]]
        failed = invoke(1)["brep_to_mesh"]["+z"]
        self.assertEqual(failed["unmatched_by_status"], {"off-source": 1})
        self.assertFalse({"max_mm", "rms_mm", "p95_mm", "peak"} & failed.keys())

    def test_changed_stl_discards_results(self):
        self.alter = lambda response: self.path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "STL changed"):
            self.compare()

    def test_replay_stops_before_next_request(self):
        self.alter = lambda response: response.update(replayed=True)
        with self.assertRaisesRegex(ValueError, "replay"):
            self.compare()
        self.wire.assert_called_once()

    def test_changed_face_descriptor_across_requests(self):
        def drift(response):
            if self.wire.call_count == 3:
                response["result"]["faces"][0]["face"]["area_mm2"] += 1
        self.alter = drift
        with self.assertRaisesRegex(ValueError, "descriptors"):
            self.compare()

    def test_bad_match_limit_rejected_before_measurement(self):
        with self.assertRaises(ValueError):
            self.compare(match_limit_mm=.001)
        self.wire.assert_not_called()

    def test_display_probes_are_deterministic_and_require_complete_input(self):
        face = dict(status="complete", body_index=0, face_index=0, native_triangle_count=1,
                    triangles_mm=[[[0, 0, 1], [0, 1, 1], [1, 1, 1]]])
        values = display_probes(face, count=6, seed=75)
        self.assertEqual(values, display_probes(face, count=6, seed=75))
        self.assertEqual(len(values), 6)
        for x, y, z in values:
            self.assertTrue(0 <= x <= y <= 1)
            self.assertAlmostEqual(z, 1)
        with self.assertRaises(ValueError):
            display_probes(dict(face, native_triangle_count=2), count=6, seed=75)
        with self.assertRaises(ValueError):
            display_probes(dict(face, status="count-unavailable"), count=6, seed=75)
