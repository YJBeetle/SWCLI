"""Offline plan and native receipt comparison without a private artifact."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

from test_plate_circle_spacing import profile
from test_plan_plate import READBACK, trial

DEV = Path(__file__).resolve().parents[1] / "scripts/dev"
with patch.object(sys, "path", sys.path.copy()):
    tool = runpy.run_path(str(DEV / "compare-plate.py"))


def fixture(route):
    geometry = profile(route, reverse=True)
    params = trial.cases()[route]
    plan = tool["checked_plan"](json.dumps(params).encode())
    depth, volume, area, centroid = READBACK[route]
    body = dict(volume_mm3=volume, surface_area_mm2=area, centroid_mm=dict(zip("xyz", centroid)))
    summary = dict(body, solid_body_count=1)
    doc = dict(document_id="d-fresh", update_stamp=161)
    feature = dict(feature_id="f-new")
    shared = dict(ok=True, session_id="test", document=doc)
    records = {
        "inspect": dict(geometry, **shared),
        "bosses": dict(action="feature.list", features=[feature], **shared),
        "definition": dict(action="feature.inspect", feature=feature, **shared,
                           definition=dict(depth_mm=depth, end_condition=0, reverse_direction=False,
                                           both_directions=False, forward_draft=False,
                                           reverse_draft=False, thin=False)),
        "metrics": dict(action="document.measure", **shared, scope="sum-of-solid-bodies",
                        method="native-body-mass-properties", coordinate_system="part-model",
                        bodies=[deepcopy(dict(body, index=0))], metrics=deepcopy(summary)),
        "metrics.exit": 0, "definition.exit": 0, "bosses.exit": 0,
    }

    def raw(name):
        return json.dumps(records[name[len("reader-"):-len(".json")]]).encode()

    def replay():
        circles = tool["spacing"].measure(geometry)
        return tool["phase_report"](raw, "reader-", "test", plan, summary, circles)

    return replay, records, plan


class ComparePlateTests(unittest.TestCase):
    def test_compare_native_metrics_and_reordered_sketch(self):
        for route in READBACK:
            replay, records, plan = fixture(route)
            result = replay()
            self.assertEqual(result["measured"]["volume_mm3"], READBACK[route][1])
            self.assertAlmostEqual(result["volume_over_depth_mm2"], plan["estimate"]["section_area_mm2"])
            derived = result["derived_from_sketch"]
            # Independent distance calculations can differ by one ULP on Windows 3.9.
            self.assertAlmostEqual(derived["hole_wall_gap_mm"], plan["estimate"]["hole_wall_gap_mm"],
                                   delta=1e-12)
            self.assertEqual(derived["hole_edge_clearances_mm"], plan["estimate"]["hole_edge_clearances_mm"])
            self.assertNotIn("mass_kg", result["measured"])

    def test_reject_incomplete_mixed_or_drifted_measurements(self):
        for mutate in (
                lambda r: r["metrics"]["bodies"][0]["centroid_mm"].pop("x"),
                lambda r: r["metrics"]["metrics"].pop("surface_area_mm2"),
                lambda r: r["metrics"]["metrics"].update(volume_mm3=0),
                lambda r: r["metrics"]["metrics"].update(solid_body_count=True),
                lambda r: r["metrics"]["bodies"][0].update(volume_mm3=float("nan")),
                lambda r: r["metrics"]["bodies"][0]["centroid_mm"].update(z=0),
                lambda r: r["metrics"].update(method="estimate"),
                lambda r: r["metrics"].update(document=dict(document_id="other")),
                lambda r: r["metrics"].update(session_id="other"),
                lambda r: r["definition"].update(feature=dict(feature_id="stale")),
                lambda r: r["definition"]["definition"].update(depth_mm=1.01),
                lambda r: r["definition"]["definition"].update(thin=True),
                lambda r: r.update({"metrics.exit": False})):
            replay, records, _ = fixture("cli")
            mutate(records)
            with self.subTest(mutation=mutate), self.assertRaises((RuntimeError, KeyError, ValueError)):
                replay()

    def test_does_not_copy_clearances_from_plan(self):
        for key in ("edge", "gap", "diameter"):
            replay, records, plan = fixture("sdk")
            if key == "edge":
                plan["estimate"]["hole_edge_clearances_mm"][0]["left"] += .001
            elif key == "gap":
                plan["estimate"]["hole_wall_gap_mm"] += .001
            else:
                plan["parameters"]["holes"][1]["radius_mm"] += .001
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                replay()

    def test_archived_scad_must_match_executed_arguments(self):
        def encode(value):
            return json.dumps(value).encode()

        source = (DEV / "scad-plate.scad").read_bytes()
        params = tool["compile_plate"](source, unit="mm")
        plan = tool["checked_plan"](encode(params))
        files = {"plate.scad": source, "scad-output.json": encode(params), "scad-plan.json": encode(plan),
                 "plate-cli-create-plate.json": encode(dict(request_id="create"))}
        digest = tool["digest"]
        hashes = {key: digest(files[name]) for key, name in (
            ("source", "plate.scad"), ("scad", "scad-output.json"), ("plan", "scad-plan.json"))}

        def replay(args):
            intent = encode([*args, "--document", "doc"])
            files["plate-cli-create-plate.intent.json"] = intent
            request = dict(request_id="create", label="plate-cli-create-plate", exit_code=0,
                           intent_sha256=digest(intent), receipt_sha256=digest(files["plate-cli-create-plate.json"]))
            files["scad-audit.json"] = encode(dict(hashes=hashes, part_sha256="part", requests=[request]))
            business = dict(scad_audit_sha256=digest(files["scad-audit.json"]),
                            native_edits=dict(requests={"plate-cli-create-plate": "create"}))
            return tool["scad_plan"](files.__getitem__, business, dict(sha256="part"))

        self.assertEqual(replay(plan["cli_args"]), plan)
        with self.assertRaisesRegex(RuntimeError, "executed CLI"):
            replay([*plan["cli_args"][:-1], "50"])

    def test_cli_no_partial_report_for_wrong_digest(self):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err, \
                self.assertRaises(SystemExit) as exc:
            tool["main"]([__file__, "--root", "scad-plate", "--sha256", "0"*64])
        self.assertEqual(exc.exception.code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("digest mismatch", err.getvalue())
