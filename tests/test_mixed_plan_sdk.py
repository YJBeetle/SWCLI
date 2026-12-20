"""Run the mixed-plan stages with synthetic SDK responses and no native host."""
import hashlib
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swcli.contour_geometry import validate_public_contour
from swcli.sdk import Client, ProtocolError, RemoteError, Response, TransportError
from test_batch_model_references import response as model_reply
from test_disk_grid_sdk import rows
from test_sdk import document, envelope

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_mixed_plan_sdk as case


def observation(major, pitch, diameter):
    profile = validate_public_contour(**case.disk.profile(True))
    area = profile.signed_area_mm2 if major else math.pi*(225-diameter**2)
    perimeter = profile.perimeter_mm if major else math.pi*(30+4*diameter)
    metrics = dict(solid_body_count=1, volume_mm3=area*6, surface_area_mm2=area*2+perimeter*6,
                   centroid_mm=dict(x=20, y=20 + (486/area if major else 0), z=3))

    def cylinder(x, y, r, width):
        return dict(surface_kind="cylinder", area_mm2=6*width, surface_geometry=dict(
            cylinder=dict(radius_mm=r, axis_point_mm=[x, y, 0], axis_direction=[0, 0, 1])))

    def plane(amount, point, normal):
        return dict(surface_kind="plane", area_mm2=amount,
                    surface_geometry=dict(plane=dict(point_mm=point, outward_normal=normal)))

    faces = [cylinder(x, y, diameter/2, diameter*math.pi)
             for x in (20-pitch/2, 20+pitch/2) for y in (20-pitch/2, 20+pitch/2)]
    rim = profile.segments[1].length if major else math.tau*15
    faces.extend([cylinder(20, 20, 15, rim/2), cylinder(20, 20, 15, rim/2),
                  plane(area, [20, 20, 0], [0, 0, -1]), plane(area, [20, 20, 6], [0, 0, 1])])
    if major:
        faces.append(plane(108, [20, 8, 0], [0, -1, 0]))
    return metrics, faces


def contour(params, sid):
    shape = validate_public_contour(**params)
    segments = []
    for edge in shape.segments:
        row = dict(kind=int(edge.center is not None), start_mm=list(edge.start),
                   end_mm=list(edge.end), length_mm=edge.length)
        if edge.center:
            row.update(center_mm=list(edge.center), radius_mm=edge.radius, rotation=1)
        segments.append(row)
    proof = dict(passed=True, native_closed=True, absolute_tolerance_mm=1e-6, segments=segments)
    if shape.holes:
        proof["holes"] = [dict(center_mm=list(p), radius_mm=r) for p, r in shape.holes]
    dims = dict(params, unit="millimeter", signed_area_mm2=shape.signed_area_mm2, perimeter_mm=shape.perimeter_mm)
    return dict(plane=dims.pop("plane"), dimensions=dims, geometry_verification=proof, editing=False,
                coordinate_system="sketch-local", model_to_sketch_transform=[1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0],
                sketch=dict(sketch_id=sid, name="Sketch"+sid, type="ProfileFeature",
                            constraint_status=2, dimensions_created=False))


class MixedPlanTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"disk.SLDPRT"
        self.requests, self.log = [], []
        self.stamp, self.bosses, self.pitch, self.diameter = 10, 0, 10, 2
        self.fault = None
        tls = patch.dict("os.environ", {"SWCLI_TLS": "0", "SWCLI_TLS_CA_FILE": "", "SWCLI_TLS_SERVER_NAME": "",
                                         "SWCLI_AUTH_TOKEN_FILE": ""})
        tls.start()
        self.addCleanup(tls.stop)

    def record(self, **data):
        self.log.append(json.loads(json.dumps(data, allow_nan=False)))

    def run_stage(self, digest=None):
        self.reader = digest is not None
        if self.reader:
            self.stamp, self.bosses, self.pitch, self.diameter = 100, 2, 12, 4
        client = Client(session_id="reader" if self.reader else "writer")
        with patch.object(client, "_dispatch", side_effect=self.dispatch):
            return case.run_stage(client, self.path, digest, self.record)

    def calls(self):
        return [r["operation"] for r in self.requests]

    def batches(self):
        return [r["batch"] for r in self.log if "batch" in r]

    def dispatch(self, req, transport=None):
        self.requests.append(req)
        op, p, uid = req["operation"], req["parameters"], req["request_id"]
        if "expected_update_stamp" in req:
            self.assertEqual(req["expected_update_stamp"], self.stamp)
            self.assertEqual(req["document_id"], "d-123456" if self.reader else "d-ab12cd")
        if self.reader:
            self.assertNotIn("lease_id", req)
        if op in ("sketch.contour", "feature.extrude", "sketch.link-diameter", "sketch.dimension-pitch",
                  "sketch.set-grid", "document.rebuild", "document.save-as"):
            self.assertEqual(req["lease_id"], "l-ab12cd345678")
            # Both sketches in the original disk run kept the current stamp.
            if op != "sketch.contour":
                self.stamp += 2 if op == "feature.extrude" else 1
        doc = dict(document(self.stamp), modified=not self.reader)
        if self.reader:
            doc.update(document_id="d-123456", path=str(self.path))
        data = dict(ok=True, action=op, document=doc, session_id=req["session_id"])
        if op == "document.list":
            data.update(count=1 if self.fault == "busy" else 0)
        elif op == "document.create":
            self.assertEqual(p, {"type": "part"})
        elif op == "document.lease.acquire":
            data.update(lease=dict(lease_id="l-ab12cd345678"))
        elif op == "document.open":
            self.assertEqual(p, dict(path=str(self.path), mode="resolved", read_only=True, configuration=""))
            data.update(open_mode=dict(actual="resolved", actual_read_only=self.fault != "writable", view_only=False))
        elif op == "sketch.contour":
            self.assertIsNotNone(transport)
            self.assertEqual(p, case.disk.profile(not self.bosses))
            if self.fault == "refused":
                return Response(envelope(success=False, request_id=uid, error=dict(code="DocumentUpdateConflict",
                                                                                    message="stale")))
            data.update(**contour(p, "s-bbbbbb" if self.bosses else "s-aaaaaa"))
        elif op == "feature.extrude":
            self.assertIsNotNone(transport)
            self.assertEqual(p, dict(depth_mm=6, sketch_id="s-bbbbbb" if self.bosses else "s-aaaaaa"))
            self.bosses += 1
            if self.fault == "timeout":
                raise TransportError(op, uid, TimeoutError("reply lost"))
            data = model_reply(req, path="")["result"]
            data.update(sketch_id=p["sketch_id"], depth_mm=6, document=doc)
            data["feature"].update(feature_id=f"f-{self.bosses:06d}", type="Extrusion" if self.bosses == 1 else "Boss")
            data["geometry_verification"]["actual_depth_mm"] = 6
            if self.fault == "bad proof" and self.bosses == 2:
                data["sketch_id"] = "s-aaaaaa"
            if self.fault == "unresolved ICE" and self.bosses == 2:
                data["feature"]["type"] = "ICE"
        elif op == "document.measure":
            metrics, _ = observation(self.bosses == 1, self.pitch, self.diameter)
            if self.fault == "delta" and self.bosses == 2:
                metrics["volume_mm3"] += .002
            data.update(metrics=metrics)
        elif op == "entity.list":
            _, faces = observation(self.bosses == 1, self.pitch, self.diameter)
            if self.fault == "major hole":
                faces[0]["surface_geometry"]["cylinder"]["radius_mm"] = 2
            data.update(entities=faces)
        elif op == "entity.closest-points":
            data.update(samples=[dict(input_mm=q, distance_mm=self.diameter/2) for q in p["points_mm"]])
        elif op == "document.diagnose":
            data.update(diagnostics=dict(healthy=True, truncated=False), needs_rebuild=0)
        elif op == "sketch.inspect":
            self.assertEqual(p, dict(sketch_id="s-aaaaaa", references=True))
            data.update(segments=rows(self.stamp, self.diameter), geometry_complete=True, editing=False,
                        sketch=dict(sketch_id=p["sketch_id"], absorbed=True))
        elif op in ("sketch.link-diameter", "sketch.dimension-pitch", "sketch.set-grid"):
            self.assertEqual(p["sketch_id"], "s-aaaaaa")
            refs = rows(self.stamp-1, self.diameter)
            data.update(**p, cleanup_errors=[])
            if op == "sketch.link-diameter":
                self.assertEqual(p["segment_ids"], case.grid_references(refs, (15, 25), (15, 25), "segment"))
                self.diameter = p["diameter_mm"]
                data.update(added_pairs=3, native_name="D1", rebuilt=True)
            else:
                self.assertEqual(p["anchor_id"], case.grid_references(refs, (15, 25), (15, 25), "center")[0])
                if op == "sketch.dimension-pitch":
                    data.update(added_alignments=4, added_dimensions=4, drivers=["D4", "D5"])
                else:
                    self.pitch, self.diameter = p["pitch_x_mm"], p["diameter_mm"]
                    steps = ["width", "center_x", "height", "center_y", "diameter"]
                    data.update(attempted_steps=steps, completed_steps=steps, original_center_mm=[20, 20],
                                drivers=["D4", "D2", "D5", "D3", "D1"])
        elif op == "document.rebuild":
            self.assertEqual(p, dict(force=True, top_only=False))
            data.update(**p, rebuilt=True, needs_rebuild_after=0,
                        diagnostics=dict(healthy=self.fault != "unhealthy", truncated=False))
        elif op == "document.save-as":
            self.assertEqual(p["output"], str(self.path))
            self.path.write_bytes(b"synthetic")
            doc.update(path=str(self.path), modified=False)
            data.update(api_saved=True, save_errors=0, save_warnings=int(self.fault == "save warning"))
        elif op == "document.close":
            self.assertFalse(p.get("discard"))
            data.update(closed=True)
            if self.fault == "changed":
                self.path.write_bytes(b"changed")
        else:
            self.fail(op)
        return Response(envelope(data, request_id=uid))

    def test_two_real_sdk_plans_then_edit_save_and_independent_read(self):
        sha = self.run_stage()
        self.assertEqual(sha, hashlib.sha256(b"synthetic").hexdigest())
        self.assertEqual(len([x for x in self.log if "batch_check" in x]), 2)
        for plan, major in zip(self.log[:2], (True, False)):
            self.assertEqual(plan["plan"], case.plan(major))
        first, second = self.batches()
        self.assertEqual([b["context"]["expected_update_stamp"] for b in (first, second)], [10, 12])
        self.assertEqual([s["status"] for b in (first, second) for s in b["steps"]], ["succeeded"]*4)
        self.assertEqual(len({s["request_id"] for b in (first, second) for s in b["steps"]}), 4)
        volumes, = [x["volumes_mm3"] for x in self.log if "volumes_mm3" in x]
        self.assertAlmostEqual(volumes["merged"], 1326*math.pi)
        self.assertAlmostEqual(volumes["added"], validate_public_contour(**case.disk.profile(False)).signed_area_mm2*6)
        self.assertEqual([op for op in self.calls() if op in ("sketch.set-grid", "document.rebuild", "document.save-as")],
                         ["sketch.set-grid", "document.rebuild", "document.save-as"])
        self.requests.clear()
        self.assertEqual(self.run_stage(sha), sha)
        self.assertEqual(self.calls(), ["document.list", "document.open", "document.measure", "entity.list",
                                        "entity.closest-points", "document.diagnose", "document.close", "document.list"])

    def test_bad_second_plan_before_document_creation(self):
        with patch.object(case, "plan", side_effect=[case.plan(True), case.plan(False)[:1]]):
            with self.assertRaises(ValueError):
                self.run_stage()
        self.assertEqual(self.log[0]["plan"], case.plan(True))
        self.assertIn("batch_check", self.log[0])
        self.assertEqual(self.log[1]["plan"], case.plan(False)[:1])
        self.assertEqual(self.log[1]["batch_check_error"]["type"], "ValueError")
        self.assertEqual(self.requests, [])

    def test_context_failure_without_receipts(self):
        with patch.object(Client, "execute_batch", side_effect=ValueError("lease conflict")):
            with self.assertRaisesRegex(ValueError, "lease conflict"):
                self.run_stage()
        batch, = self.batches()
        self.assertEqual(batch["context"], dict(session_id="writer", document_id="d-ab12cd",
                                                lease_id="l-ab12cd345678", expected_update_stamp=10))
        self.assertEqual(batch["error"]["message"], "lease conflict")
        self.assertEqual(self.calls()[-1], "document.lease.acquire")

    def test_first_refusal_and_unexecuted_step_recorded(self):
        self.fault = "refused"
        with self.assertRaises(RemoteError):
            self.run_stage()
        batch, = self.batches()
        self.assertEqual(batch["failed_step"], 1)
        first, second = batch["steps"]
        self.assertEqual(first["response"]["error"]["message"], "stale")
        self.assertEqual((second["status"], second["response"]), ("not_executed", None))
        self.assertEqual(self.calls()[-1], "sketch.contour")

    def test_ambiguous_extrusion_no_retry_save_or_discard(self):
        self.fault = "timeout"
        with self.assertRaises(TransportError):
            self.run_stage()
        batch, = self.batches()
        second = batch["steps"][1]
        self.assertEqual(second["status"], "outcome_unknown")
        self.assertEqual(second["error"]["request_id"], second["request_id"])
        self.assertEqual(self.calls().count("feature.extrude"), 1)
        self.assertEqual(self.calls()[-1], "feature.extrude")

    def test_second_plan_preserves_successful_raw_response_on_failed_proof(self):
        self.fault = "bad proof"
        with self.assertRaises(ProtocolError):
            self.run_stage()
        batch = self.batches()[1]
        second = batch["steps"][1]
        self.assertEqual((batch["failed_step"], second["status"]), (2, "outcome_unknown"))
        self.assertTrue(second["response"]["success"])
        self.assertEqual(second["error"]["raw"], second["response"])
        self.assertEqual(self.calls()[-1], "feature.extrude")

    def test_unresolved_second_feature_type_is_not_coerced_into_a_boss(self):
        self.fault = "unresolved ICE"
        with self.assertRaises(ProtocolError):
            self.run_stage()
        second = self.batches()[1]["steps"][1]
        self.assertEqual(second["status"], "outcome_unknown")
        self.assertEqual(second["response"]["result"]["feature"]["type"], "ICE")
        self.assertEqual(self.calls()[-1], "feature.extrude")

    def test_split_major_rim_body_count_and_wall_geometry(self):
        case.check_major(*observation(True, 10, 2))
        for missing in range(9):
            metrics, faces = observation(True, 10, 2)
            del faces[missing]
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                case.check_major(metrics, faces)
        metrics, faces = observation(True, 10, 2)
        for change in (dict(solid_body_count=2), dict(volume_mm3=metrics["volume_mm3"]+1)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "mass"):
                case.check_major(dict(metrics, **change), faces)
        faces[0]["surface_geometry"]["cylinder"]["axis_point_mm"][1] += .1
        with self.assertRaises(ValueError):
            case.check_major(metrics, faces)

    def test_wrong_major_hole_stops_before_second_plan(self):
        self.fault = "major hole"
        with self.assertRaisesRegex(ValueError, "radius"):
            self.run_stage()
        self.assertEqual(len(self.batches()), 1)
        self.assertEqual(self.calls()[-1], "entity.list")

    def test_delta_verified_before_edits(self):
        self.fault = "delta"
        with self.assertRaisesRegex(ValueError, "complementary"):
            self.run_stage()
        self.assertNotIn("sketch.link-diameter", self.calls())
        self.assertNotIn("document.close", self.calls())

    def test_failed_rebuild_never_saves(self):
        self.fault = "unhealthy"
        with self.assertRaisesRegex(ValueError, "rebuild"):
            self.run_stage()
        self.assertEqual(self.calls()[-1], "document.rebuild")

    def test_warning_never_retries_or_discards(self):
        self.fault = "save warning"
        with self.assertRaisesRegex(ValueError, "save verification"):
            self.run_stage()
        self.assertEqual(self.calls()[-1], "document.save-as")

    def test_busy_or_existing_destination_never_creates(self):
        self.fault = "busy"
        with self.assertRaisesRegex(ValueError, "empty"):
            self.run_stage()
        self.fault = None
        self.path.write_bytes(b"existing")
        with self.assertRaisesRegex(ValueError, "new output"):
            self.run_stage()
        self.assertEqual(self.calls(), ["document.list"]*2)

    def test_reader_guards(self):
        self.path.write_bytes(b"saved")
        sha = hashlib.sha256(b"saved").hexdigest()
        with self.assertRaisesRegex(ValueError, "digest"):
            self.run_stage("0"*64)
        self.assertNotIn("document.open", self.calls())
        self.fault = "writable"
        with self.assertRaisesRegex(ValueError, "open mode"):
            self.run_stage(sha)
        self.assertNotIn("document.measure", self.calls())
        self.fault = "changed"
        with self.assertRaisesRegex(ValueError, "final state"):
            self.run_stage(sha)
