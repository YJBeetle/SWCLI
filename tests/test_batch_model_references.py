"""Offline typed reference controls and CLI over the actual hosted wire observer."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import runpy
import sys
import socketserver
import tempfile
import threading
import unittest
from unittest.mock import patch

from swcli.cli import main
from swcli.sdk import BatchStep, Client, ProtocolError
from swcli.polygon_geometry import validate_polygon
from test_batch_reference_wire import CONTEXT, DOC, cli_plan
from test_cli_batch_native_gate import gate
from test_sdk import document, envelope

model = gate["batch_model_references"]
PLAN = [BatchStep(**s) for s in model.PLAN]
FEATURE_PLAN = [BatchStep(**s) for s in model.FEATURE_PLAN]
POLYGON_PLAN = [BatchStep(**s) for s in model.POLYGON_PLAN]
SAVING_PLANS = (PLAN, FEATURE_PLAN, POLYGON_PLAN)
SID, FID = "s-abc123", "f-def456"
REREAD = "d-zzzzzz"


def response(req, path="box.SLDPRT"):
    action = req["operation"]
    doc = dict(document(11 if action.startswith("sketch.") else 13), path=path, modified=True)
    result = dict(action=action, ok=True, session_id=req["session_id"], document=doc)
    if action == "sketch.rectangle":
        result.update(plane="front", coordinate_system="sketch-local", editing=False,
            model_to_sketch_transform=[1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0],
            dimensions=dict(unit="millimeter", width=40, height=30, center_x=0, center_y=0),
            sketch=dict(sketch_id=SID, name="Sketch1", type="ProfileFeature",
                        constraint_status=1, dimensions_created=False),
            geometry_verification=dict(passed=True, method="sketch-local-line-bounds", segment_count=6,
                profile_segment_count=4, actual_bounds_mm=dict(min_x=-20, max_x=20, min_y=-15, max_y=15),
                absolute_tolerance_mm=1e-6))
    elif action == "sketch.polygon":
        vertices = deepcopy(req["parameters"]["vertices_mm"])
        geometry = validate_polygon(vertices)
        result.update(plane="front", coordinate_system="sketch-local", editing=False,
            model_to_sketch_transform=[1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0],
            dimensions=dict(unit="millimeter", vertices_mm=vertices),
            sketch=dict(sketch_id=SID, name="Sketch1", type="ProfileFeature",
                        constraint_status=1, dimensions_created=False),
            geometry_verification=dict(passed=True, method="sketch-local-polygon-edge-cycle",
                native_closed=True, contour_count=1, vertex_count=len(vertices), segment_count=len(vertices),
                actual_vertices_mm=deepcopy(vertices), signed_area_mm2=geometry.signed_area_mm2,
                perimeter_mm=geometry.perimeter_mm, centroid_mm=dict(zip("xy", geometry.centroid_mm)),
                absolute_tolerance_mm=1e-6))
    elif action == "feature.extrude":
        result.update(sketch_id=SID, depth_mm=10, merge=True, reverse=False, rebuilt=True,
            feature=dict(feature_id=FID, name="Boss1", type="Boss"),
            diagnostics=dict(healthy=True, issues=[], issue_count=0, scanned_feature_count=10, truncated=False, limit=500),
            bodies=dict(applicable=True, count=1, items=[dict(name="Boss1", type=dict(name="solid", code=0),
                visible=True, face_count=6, edge_count=12, approximate_bounding_box=None)]),
            geometry_verification=dict(passed=True, method="native-extrusion-definition", actual_depth_mm=10,
                actual_reverse=False, actual_merge=True, end_condition=0, both_directions=False,
                solid_body_count=1, absolute_tolerance_mm=1e-6))
    elif action == "feature.inspect":
        state = dict(configuration="Default", update_stamp=13, modified=True, editing=False, foreground_present=True)
        result.update(feature=dict(feature_id=FID, name="Boss1", type="Boss", native_type="Boss", kind="boss-extrude"),
                      definition=dict(depth_mm=10, end_condition=0, from_type=0, both_directions=False,
                                      thin=False, reverse_direction=False, merge=True,
                                      forward_draft=False, reverse_draft=False),
                      observation=dict(before=state, after=dict(state), unchanged=True))
    else:
        after = {k: doc[k] for k in ("title", "type", "path", "update_stamp")}
        result.update(document_after=dict(after, modified=False), api_saved=True, save_errors=0,
                      save_warnings=0, save_error_names=[], save_warning_names=[])
    return envelope(result, request_id=req["request_id"])


def measure(label, state, metrics):
    body = {k: deepcopy(metrics[k]) for k in ("volume_mm3", "surface_area_mm2", "centroid_mm")}
    return dict(action="document.measure", ok=True, request_id=label, session_id="test",
                scope="sum-of-solid-bodies", coordinate_system="part-model", method="native-body-mass-properties",
                document=state, metrics=deepcopy(metrics), bodies=[dict(body, index=0)])


class ModelBatchTests(unittest.TestCase):
    def setUp(self):
        settings = patch.dict("os.environ", {"SWCLI_TLS": "0", "SWCLI_TLS_CA_FILE": "", "SWCLI_TLS_SERVER_NAME": "",
                                              "SWCLI_AUTH_TOKEN_FILE": "", "SWCLI_PATH_TRANSLATE_CMD": ""})
        settings.start()
        self.addCleanup(settings.stop)
        self.client = Client(session_id="test")
        self.requests = []
        self.replies = []
        self.alter = lambda i, reply: None

    def send(self, op, params, **context):
        req = dict(operation=op, parameters=params, **context)
        self.requests.append(req)
        result = response(req)
        self.alter(len(self.requests), result)
        self.replies.append(result)
        return result

    def run_plan(self, plan=PLAN):
        self.requests.clear()
        self.replies.clear()
        with patch("swcli.sdk.client.call_daemon", side_effect=self.send):
            return self.client.execute_batch(plan, **CONTEXT)

    def test_exact_binding_and_chained_cas(self):
        for count in (2, 3):
            result = self.run_plan(PLAN[:count])
            self.assertEqual([r.status for r in result], ["succeeded"]*count)
            self.assertEqual([r["expected_update_stamp"] for r in self.requests], [10,11,13][:count])
            self.assertEqual(self.requests[1]["parameters"], dict(sketch_id=SID, depth_mm=10))
            self.assertEqual(len({r.request_id for r in result}), count)
            for req in self.requests:
                self.assertEqual((req["session_id"], req["document_id"], req["lease_id"]),
                                 ("test", DOC, CONTEXT["lease_id"]))
            self.assertIn("$ref", PLAN[1].parameters["sketch_id"])

    def test_unnamed_part_stops_after_sketch_only_when_save_is_planned(self):
        self.alter = lambda i, reply: reply["result"]["document"].update(path="")
        for plan in SAVING_PLANS:
            with self.subTest(plan=plan):
                receipts = self.run_plan(plan)
                self.assertEqual(len(self.requests), 1)
                self.assertEqual(receipts[0].response.raw, self.replies[0])
                self.assertEqual([r.status for r in receipts], ["succeeded"] + ["not_executed"] * (len(plan) - 1))
                self.assertIn("existing path", str(receipts[1].error))
                self.assertIsNone(receipts[-1].error)
                self.assertEqual([r.status for r in self.run_plan(plan[:-1])], ["succeeded"] * (len(plan) - 1))

    def test_document_identity_drift_blocks_inspection_and_save(self):
        for plan in SAVING_PLANS:
            for field in ("path", "title"):
                with self.subTest(plan=plan, field=field):
                    def change(i, reply):
                        if i == 2:
                            reply["result"]["document"][field] = "other.SLDPRT"
                    self.alter = change
                    receipts = self.run_plan(plan)
                    self.assertEqual(len(self.requests), 2)
                    self.assertEqual(receipts[1].response.raw, self.replies[1])
                    self.assertIn("referenced sketch", str(receipts[2].error))
                    self.assertEqual([r.status for r in receipts[2:]], ["not_executed"] * (len(plan) - 2))
                    self.assertEqual(self.run_plan(plan[:2])[-1].status, "outcome_unknown")

    def test_save_checks_the_pre_save_identity_and_stamp_even_after_inspection(self):
        for plan in SAVING_PLANS:
            for field in ("path", "title", "update_stamp"):
                with self.subTest(plan=plan, field=field):
                    def change(i, reply):
                        if i == len(plan):
                            result = reply["result"]
                            if field == "update_stamp":
                                result["document"][field] += 1
                            else:
                                for snapshot in ("document", "document_after"):
                                    result[snapshot][field] = "other.SLDPRT"
                    self.alter = change
                    final = self.run_plan(plan)[-1]
                    self.assertEqual(final.status, "outcome_unknown")
                    self.assertIsInstance(final.error, ProtocolError)
                    self.assertEqual(final.response.raw, self.replies[-1])
                    self.assertEqual(len(self.requests), len(plan))
                    self.requests.clear()
                    with patch("swcli.sdk.client.call_daemon", side_effect=self.send):
                        rc, report = cli_plan(("127.0.0.1", 3333), plan)
                    self.assertEqual((rc, report["ok"], report["error"]["step"]), (1, False, len(plan)))
                    self.assertEqual(report["receipts"][-1]["status"], "outcome_unknown")
                    self.assertEqual(report["receipts"][-1]["response"], self.replies[-1])

    def test_unchanged_sketch_stamp_and_changed_after_save_stamp_are_valid(self):
        def change(i, reply):
            result = reply["result"]
            if i == 1:
                result["document"]["update_stamp"] = CONTEXT["expected_update_stamp"]
            if result["action"] == "document.save":
                result["document_after"]["update_stamp"] = 17
        self.alter = change
        for plan in SAVING_PLANS:
            with self.subTest(plan=plan):
                self.assertEqual([r.status for r in self.run_plan(plan)], ["succeeded"] * len(plan))
                self.assertEqual([r["expected_update_stamp"] for r in self.requests],
                                 [10, 10, 13, 13][:len(plan)])

    def test_wrong_plan_rejected_before_first_write(self):
        for n in (True, 1., 0, 2, -1, "1"):
            with self.subTest(step=n), self.assertRaises(ValueError):
                self.run_plan([PLAN[0], BatchStep("feature.extrude", dict(depth_mm=10,
                    sketch_id={"$ref":dict(step=n, field="sketch.sketch_id")}))])
            self.assertFalse(self.requests)
        for field in ("document.document_id", "session_id", "sketch", "feature.feature_id", "sketch.name",
                      "sketch.sketch_id.x", "property.evaluated_value", "lease_id"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.run_plan([PLAN[0], BatchStep("feature.extrude", dict(depth_mm=10,
                    sketch_id={"$ref":dict(step=1, field=field)}))])
            self.assertFalse(self.requests)
        for plan in ([PLAN[0], BatchStep("feature.extrude", PLAN[1].parameters, 11)],
                     [PLAN[0], BatchStep("feature.extrude", dict(PLAN[1].parameters, depth_mm=0))],
                     [PLAN[0], BatchStep("feature.extrude", dict(PLAN[1].parameters, merge=False))],
                     [PLAN[0], BatchStep("feature.extrude", dict(PLAN[1].parameters, depth_mm=10**400))],
                     [PLAN[0], BatchStep("feature.cut-extrude", PLAN[1].parameters)],
                     [PLAN[0], PLAN[1], BatchStep("document.save", {}, 20)],
                     [PLAN[0], PLAN[1], BatchStep("document.save", {"document_id":DOC})],
                     [BatchStep("sketch.rectangle", dict(PLAN[0].parameters, plane="top")), PLAN[1]],
                     [PLAN[0], PLAN[0], PLAN[1]], [*PLAN, PLAN[1]]):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                self.run_plan(plan)
            self.assertFalse(self.requests)

    def test_invalid_source_does_not_send_boss(self):
        for alter in (lambda r: r.update(replayed=True), lambda r: r["result"].pop("session_id"),
                      lambda r: r["result"].update(session_id="other"),
                      lambda r: r["result"]["document"].update(document_id=REREAD),
                      lambda r: r["result"]["document"].update(update_stamp=None),
                      lambda r: r["result"]["document"].update(type=2),
                      lambda r: r["result"]["sketch"].update(sketch_id=FID),
                      lambda r: r["result"]["dimensions"].update(width=41),
                      lambda r: r["result"]["geometry_verification"]["actual_bounds_mm"].update(max_x=19)):
            self.alter = lambda i, r: alter(r)
            with self.subTest(alter=alter):
                result = self.run_plan()
                self.assertEqual(len(self.requests), 1)
                self.assertEqual([r.status for r in result[1:]], ["not_executed"]*2)

    def test_invalid_boss_cannot_authorize_save_or_terminal_success(self):
        for alter in (lambda r: r.update(sketch_id="s-bad123"), lambda r: r["feature"].update(type="Cut"),
                      lambda r: r["geometry_verification"].update(actual_depth_mm=9),
                      lambda r: r["geometry_verification"].update(actual_depth_mm=10**400),
                      lambda r: r["bodies"].update(items=[]),
                      lambda r: r["geometry_verification"].update(actual_merge=False)):
            self.alter = lambda i, r: alter(r["result"]) if i == 2 else None
            self.assertEqual(self.run_plan()[-1].status, "not_executed")
            self.assertEqual(len(self.requests), 2)
            self.assertEqual(self.run_plan(PLAN[:2])[-1].status, "outcome_unknown")

    def test_contradictory_extrusion_proof_blocks_followup(self):
        issue = dict(index=1, name="Boss1", type="Boss", code=1, severity="error")
        changes = {
            "healthy_with_issue": lambda r: r["diagnostics"].update(issue_count=1, issues=[issue]),
            "nonzero_count": lambda r: r["diagnostics"].update(issue_count=1),
            "unreported_issue": lambda r: r["diagnostics"].update(issues=[issue]),
            "sheet_named_solid": lambda r: r["bodies"]["items"][0]["type"].update(code=1),
        }
        for name, alter in changes.items():
            self.alter = lambda i, reply: alter(reply["result"]) if i == 2 else None
            for plan in SAVING_PLANS:
                with self.subTest(change=name, plan=plan):
                    receipts = self.run_plan(plan)
                    self.assertEqual(len(self.requests), 2)
                    self.assertEqual(receipts[1].response.raw, self.replies[1])
                    self.assertEqual([r.status for r in receipts[2:]], ["not_executed"] * (len(plan) - 2))
                    self.assertEqual(self.run_plan(plan[:2])[-1].status, "outcome_unknown")

    def test_lease_refusal_stops_before_save(self):
        def refuse(i, reply):
            if i == 2:
                reply.clear()
                reply.update(envelope(success=False, request_id=self.requests[-1]["request_id"],
                                      error=dict(code="DocumentLeaseNotFound", message="expired")))
        self.alter = refuse
        result = self.run_plan()
        self.assertEqual([r.status for r in result], ["succeeded", "failed", "not_executed"])
        self.assertEqual(len(self.requests), 2)

    def test_cli_invalid_field_has_no_io(self):
        bad = BatchStep("feature.extrude", dict(depth_mm=10, sketch_id={"$ref": dict(step=1, field="lease_id")}))
        with patch("swcli.sdk.client.call_daemon") as send:
            code, reply = cli_plan(("127.0.0.1", 3333), [PLAN[0], bad])
        self.assertEqual((code, reply["receipts"]), (2, []))
        send.assert_not_called()

    def test_feature_entrypoint_uses_public_host(self):
        self.check_entrypoint("feature")

    def test_polygon_entrypoint_uses_public_host(self):
        self.check_entrypoint("polygon")

    def check_entrypoint(self, kind):
        script = Path(__file__).resolve().parents[1] / f"scripts/ci/verify-batch-{kind}-reference.py"
        main_entry = runpy.run_path(str(script))["main"]
        with patch.object(sys, "argv", [str(script), "--output", "evidence"]), \
                patch.object(runpy, "run_path", return_value=gate) as load, \
                patch.dict(gate, run_host=unittest.mock.Mock(return_value=1)):
            self.assertEqual(main_entry(), 1)
            load.assert_called_once_with(str(script.with_name("verify-cli-batch.py")))
            gate["run_host"].assert_called_once_with(Path("evidence"), gate[f"drive_{kind}_references"], "batch")

    def test_inspection_with_and_without_save(self):
        for length in (3, 4):
            receipts = self.run_plan(FEATURE_PLAN[:length])
            self.assertEqual([r.status for r in receipts], ["succeeded"] * length)
            self.assertEqual(self.requests[2]["parameters"], {"feature_id": FID})
            self.assertEqual([r["expected_update_stamp"] for r in self.requests], [10, 11, 13, 13][:length])
            self.assertEqual([r["lease_id"] for r in self.requests],
                             [CONTEXT["lease_id"], CONTEXT["lease_id"], None, CONTEXT["lease_id"]][:length])

    def test_inspection_preflight_cannot_address_arbitrary_feature(self):
        check = FEATURE_PLAN[2]
        literal = BatchStep("feature.inspect", {"feature_id": FID})
        for bad in ({"step": 2, "field": "feature.name"}, {"step": 2, "field": "sketch.sketch_id"},
                    {"step": 2, "field": "feature.feature_id", "path": "x"},
                    *({"step": i, "field": "feature.feature_id"} for i in (True, 2., 1, 3, "2"))):
            wrong = BatchStep("feature.inspect", {"feature_id": {"$ref": bad}})
            with self.subTest(ref=bad), self.assertRaises(ValueError):
                self.run_plan([*PLAN[:2], wrong])
            self.assertFalse(self.requests)
        for plan in ([literal], [*PLAN[:2], literal], [*PLAN, check], [*FEATURE_PLAN[:3], check],
                     [*PLAN[:2], BatchStep("feature.inspect", check.parameters, 13)],
                     [*PLAN[:2], BatchStep("feature.inspect", dict(check.parameters, depth_mm=10))],
                     [*PLAN[:2], BatchStep("feature.set-depth", dict(check.parameters, depth_mm=15))]):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                self.run_plan(plan)
            self.assertFalse(self.requests)
        with patch("swcli.sdk.client.call_daemon") as send:
            code, reply = cli_plan(("127.0.0.1", 3333), [*PLAN[:2], literal])
        self.assertEqual((code, reply["receipts"]), (2, []))
        send.assert_not_called()

    def test_instant3d_display_requires_the_exact_created_underlying_type(self):
        for underlying in ("Boss", "Extrusion", "ICE", "Cut"):
            self.alter = lambda i, raw: raw["result"]["feature"].update(
                type="ICE", native_type=underlying) if i == 3 else None
            with self.subTest(underlying=underlying):
                receipts = self.run_plan(FEATURE_PLAN)
                if underlying == "Boss":
                    self.assertEqual([r.status for r in receipts], ["succeeded"] * 4)
                else:
                    self.assertEqual(receipts[-1].status, "not_executed")
                    self.assertEqual(len(self.requests), 3)

    def test_inspection_checks_observed_identity_stamp_and_definition(self):
        def drift(r):
            r["document"]["update_stamp"] = 14
            for when in ("before", "after"):
                r["observation"][when]["update_stamp"] = 14
        changes = [drift, lambda r: r.pop("session_id"), lambda r: r.update(session_id="foreign"),
                   lambda r: r["document"].update(document_id=REREAD),
                   lambda r: r["document"].update(path="other.SLDPRT"),
                   lambda r: r["feature"].update(feature_id="f-bad123"),
                   lambda r: r["feature"].update(name="Boss2"),
                   lambda r: r["feature"].update(type="BaseBody", native_type="BaseBody")]
        for key, value in dict(depth_mm=11, end_condition=1, from_type=1, merge=False, thin=True,
                               forward_draft=True, reverse_draft=True, both_directions=True,
                               reverse_direction=True).items():
            changes.append(lambda r, k=key, v=value: r["definition"].update({k: v}))
        for change in changes:
            self.alter = lambda i, r: change(r["result"]) if i == 3 else None
            with self.subTest(change=change):
                self.assertEqual(self.run_plan(FEATURE_PLAN)[-1].status, "not_executed")
                self.assertEqual(len(self.requests), 3)
                self.assertEqual(self.run_plan(FEATURE_PLAN[:3])[-1].status, "outcome_unknown")
        self.alter = lambda i, r: r.update(replayed=True) if i == 2 else None
        self.assertEqual([r.status for r in self.run_plan(FEATURE_PLAN)[2:]], ["not_executed"]*2)
        self.assertEqual(len(self.requests), 2)

    def test_hosted_scenario_actual_cli_and_wire_replay(self):
        self.hosted(False)

    def test_hosted_feature_reference_actual_cli_and_wire_replay(self):
        self.hosted(True)

    def test_hosted_polygon_reference_actual_cli_and_wire_replay(self):
        self.hosted(False, polygon=True)

    def test_saved_measure_rejects_wrong_session_target_stale_stamp_or_body(self):
        state = dict(document(13), path="batch.SLDPRT")
        metrics = dict(volume_mm3=1500, surface_area_mm2=1000, solid_body_count=1,
                       centroid_mm=dict(x=-2.5, y=0, z=5))
        original = measure("writer", state, metrics)

        def verify(row):
            return model.verify_measurement(row, state, "test", {"prior"}, polygon=True)

        self.assertEqual(verify(original), "writer")
        for change in (lambda r: r.update(request_id="prior"), lambda r: r.update(session_id="other"),
                       lambda r: r["document"].update(document_id=REREAD),
                       lambda r: r["document"].update(path="other.SLDPRT"),
                       lambda r: r["document"].update(modified=True),
                       lambda r: r["document"].update(update_stamp=14),
                       lambda r: r["metrics"].update(solid_body_count=True),
                       lambda r: r["bodies"].append(r["bodies"][0]),
                       lambda r: r["bodies"][0].update(volume_mm3=1499),
                       lambda r: r["metrics"].update(surface_area_mm2=999),
                       lambda r: r["metrics"]["centroid_mm"].update(x=2.5)):
            bad = deepcopy(original)
            change(bad)
            with self.assertRaises(RuntimeError):
                verify(bad)

    def test_parameterized_scad_uses_saved_measurement(self):
        self.hosted(False, scad=True)

    def hosted(self, inspect_feature, *, polygon=False, scad=False):
        requests, replies = [], []

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                req = json.loads(self.rfile.readline())
                requests.append(req)
                reply = response(req, str(part))
                replies.append(reply)
                self.wfile.write(json.dumps(reply).encode() + b"\n")

        with tempfile.TemporaryDirectory() as tmp, socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
            root = Path(tmp)
            part = root / "batch.SLDPRT"
            # The outer host captures daemon status before invoking this scenario.
            (root / "health.json").write_text("daemon status")
            owner = dict(name="Boss1", type="Boss")
            boss = dict(owner, native_type="Boss", kind="boss-extrude", feature_id="f-new123")
            sketch = dict(sketch_id="s-new123", name="Sketch1", absorbed=True, owner=owner)
            corners = model.ELL if polygon else [(-20,-15),(20,-15),(20,15),(-20,15)]
            points = [dict(x=x,y=y,z=0) for x,y in corners]
            edges = [dict(construction=False, geometry=dict(kind="line", start_mm=a, end_mm=b))
                     for a,b in zip(points, points[1:] + points[:1])]
            profile = dict(sketch=sketch, document=dict(document_id=REREAD), geometry_complete=True,
                           editing=False, profile_segment_count=len(edges), segment_count=len(edges), segments=edges)
            metrics = dict(volume_mm3=12000, surface_area_mm2=3800, solid_body_count=1,
                           centroid_mm=dict(x=0, y=0, z=5))
            if polygon:
                metrics.update(volume_mm3=1500, surface_area_mm2=1000, centroid_mm=dict(x=-2.5, y=0, z=5))
            definition = dict(depth_mm=10, end_condition=0, reverse_direction=False,
                              both_directions=False, merge=True, thin=False, from_type=0,
                              forward_draft=False, reverse_draft=False)
            batch = {}
            labels = []
            fresh = dict(document(13), document_id=REREAD, path=str(part))

            def cli(label, *args, address=None, expected=0):
                labels.append(label)
                (root / (label+".json")).touch(exist_ok=False)
                if label == "fixture":
                    part.write_bytes(b"fixture")
                if label == "batch":
                    with contextlib.redirect_stdout(io.StringIO()) as out:
                        code = main(["--session", "test", "--endpoint", address, *args, "--json"])
                    self.assertEqual(code, expected, out.getvalue())
                    batch.update(json.loads(out.getvalue()))
                    if scad:
                        (root / "batch.intent.json").write_text(json.dumps([*args, "--json"]))
                    part.write_bytes(b"persisted")
                    return batch
                if label in ("writer-metrics", "metrics"):
                    state = fresh if label == "metrics" else dict(document(13), path=str(part))
                    self.assertEqual(args, ("document", "measure", "--document", state["document_id"]))
                    self.assertIsNone(address)
                    return measure(label, state, metrics)
                if label == "definition":
                    return dict(document=dict(document_id=REREAD), feature=boss, definition=definition)
                if label == "profile":
                    return profile
                if label.startswith("retired-"):
                    self.assertEqual(expected, 1)
                    return dict(error=dict(type="FeatureNotFound" if args[0] == "feature" else "SketchNotFound"))
                return dict(document=fresh if label == "reopen" else
                            dict(document(10), path="" if label == "create" else str(part)),
                            count=0, closed=True, api_errors=0, api_warnings=0,
                            lease=dict(lease_id=CONTEXT["lease_id"], document_id=DOC, session_id="test"),
                            open_mode=dict(actual_read_only=True, actual="resolved", matches_request=True, view_only=False),
                            features=[boss], sketches=[sketch], definition=definition, metrics=metrics,
                            diagnostics=dict(healthy=True,truncated=False), needs_rebuild=0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                scenario = "drive_feature_references" if inspect_feature else "drive_model_references"
                if polygon:
                    scenario = "drive_polygon_references"
                if scad:
                    path = Path(__file__).resolve().parents[1] / "scripts/ci/verify-scad-rectangle.py"
                    with patch.object(sys, "path", sys.path.copy()):
                        result = runpy.run_path(str(path))["scenario"](
                            root, server.server_address, "test", cli, parameterized=True)
                else:
                    result = gate[scenario](root, server.server_address, "test", cli)
            finally:
                server.shutdown()
                thread.join()
            self.assertEqual((root / "health.json").read_text(), "daemon status")
            self.assertTrue((root / "model-health.json").exists())
            self.assertEqual((result["sketch_id"], result["feature_id"]), (SID,FID))
            self.assertEqual(len(result["sent"]), 4 if inspect_feature else 3)
            if inspect_feature:
                self.assertNotIn("writer-metrics", labels)
            else:
                self.assertEqual(labels.count("writer-metrics"), 1)
                self.assertEqual(labels[labels.index("batch"):labels.index("close")+1],
                                 ["batch", "writer-metrics", "close"])
            self.assertLess(labels.index("reopen"), labels.index("metrics"))
            context = dict(session_id="test", lease_id=CONTEXT["lease_id"], document_id=DOC)
            if inspect_feature:
                self.assertNotIn("lease_id", requests[2])
                self.assertEqual(result["inspected_definition"], definition)
                for key, wrong in (("parameters", dict(feature_id="f-bad123")), ("lease_id", CONTEXT["lease_id"]),
                                   ("expected_update_stamp", 14), ("session_id", "other")):
                    invalid = deepcopy(requests)
                    invalid[2][key] = wrong
                    with self.assertRaises(RuntimeError):
                        model.verify_wire(invalid[:3], replies[:2], context, 10, inspect_feature=True)
                invalid = deepcopy(replies)
                invalid[2]["result"]["definition"]["depth_mm"] = 11
                with self.assertRaises(RuntimeError):
                    model.verify_wire(requests, invalid[:3], context, 10, inspect_feature=True)
            for key, wrong in (("document_id", REREAD), ("session_id","other"), ("lease_id","other"),
                               ("expected_update_stamp",12), ("parameters",dict(depth_mm=10,sketch_id="s-wrong1"))):
                invalid = deepcopy(requests)
                invalid[1][key] = wrong
                with self.assertRaises(RuntimeError):
                    model.verify_wire(invalid[:2], replies[:1], context, 10, polygon=polygon)
            if polygon:
                self.assertEqual(requests[1]["parameters"], dict(sketch_id=SID, depth_mm=10))
                invalid = deepcopy(replies)
                invalid[0]["result"]["geometry_verification"]["actual_vertices_mm"][0]["x"] += 1
                with self.assertRaises(RuntimeError):
                    model.verify_wire(requests[:2], invalid[:1], context, 10, polygon=True)
                for wrong in (dict(surface_area_mm2=999), dict(centroid_mm=dict(x=2.5, y=0, z=5))):
                    with self.assertRaises(RuntimeError):
                        model.verify_reopen(sketch,boss,profile,definition,dict(metrics,**wrong),REREAD,polygon=True)
            with self.assertRaises(RuntimeError):
                model.verify_reopen(sketch,boss,profile,definition,dict(metrics,volume_mm3=11999),REREAD,polygon=polygon)
            edges[-1] = edges[0]
            with self.assertRaises(RuntimeError):
                model.verify_reopen(sketch,boss,profile,definition,metrics,REREAD,polygon=polygon)
