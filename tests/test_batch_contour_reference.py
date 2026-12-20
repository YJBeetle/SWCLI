"""Portable capsule reference checks, including the real CLI over the wire observer."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import math
from pathlib import Path
import runpy
import socketserver
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from swcli.cli import main
from swcli.mcp import DaemonBridge
from swcli.sdk import Client, check_batch, parse_batch_plan
from test_batch_model_references import CONTEXT, DOC, SID, REREAD, response
from test_batch_inspect_preflight import cli as check_cli
from test_contour_operation import receipt
from test_sdk import document, envelope

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "scripts/ci/verify-batch-contour-reference.py"
with patch.object(sys, "path", sys.path.copy()):
    gate = runpy.run_path(str(ENTRY))
model = gate["host"].batch_model_references
capsule = gate["batch_contour_reference"]
PLAN = [capsule.SKETCH, *model.PLAN[1:]]


def reply(req, path="part.SLDPRT"):
    if req["operation"] != "sketch.contour":
        return response(req, path)
    result = receipt()
    result["sketch"]["sketch_id"] = SID
    result.update(document=dict(document(11), path=path, modified=True), session_id=req["session_id"])
    return envelope(result, request_id=req["request_id"])


class ContourBatchTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"SWCLI_TLS": "0", "SWCLI_TLS_CA_FILE": "", "SWCLI_TLS_SERVER_NAME": "",
                                        "SWCLI_AUTH_TOKEN_FILE": "", "SWCLI_PATH_TRANSLATE_CMD": ""})
        env.start()
        self.addCleanup(env.stop)
        self.requests = []

    def execute(self, plan, alter=None):
        self.requests.clear()

        def send(operation, parameters, **context):
            req = dict(operation=operation, parameters=parameters, **context)
            self.requests.append(req)
            raw = reply(req)
            if alter:
                alter(len(self.requests), raw)
            return raw

        with patch("swcli.sdk.client.call_daemon", side_effect=send):
            return Client(session_id="test").execute_batch(parse_batch_plan(plan), **CONTEXT)

    def test_offline_cli_sdk_mcp_agree(self):
        page = (ROOT / "docs/design/batch-contour.md").read_text(encoding="utf-8")
        self.assertEqual(json.loads(page.split("```json", 1)[1].split("```", 1)[0]), PLAN)
        with patch("socket.socket", side_effect=AssertionError("unexpected connection")):
            for plan in (PLAN[:2], PLAN):
                checked = check_batch(parse_batch_plan(plan))
                self.assertEqual(checked["steps"][1]["bindings"],
                                 [dict(parameter="sketch_id", step=1, field="sketch.sketch_id")])
                self.assertFalse(checked["executed"])
                self.assertEqual(check_cli(plan), (0, checked))
                self.assertEqual(DaemonBridge().call("batch_check", dict(plan=plan))["result"], checked)

    def test_chained_context_with_or_without_save(self):
        for n in (2, 3):
            self.assertEqual([r.status for r in self.execute(PLAN[:n])], ["succeeded"]*n)
            self.assertEqual([r["expected_update_stamp"] for r in self.requests], [10,11,13][:n])
            self.assertEqual(self.requests[1]["parameters"], dict(sketch_id=SID, depth_mm=10))
            for req in self.requests:
                self.assertEqual((req["document_id"],req["lease_id"],req["session_id"]),
                                 (DOC,CONTEXT["lease_id"],"test"))

    def test_preflight_refuses_before_any_call(self):
        # Plans without a reference remain ordinary batches at execution.
        for literal in (PLAN[:1], [PLAN[0], dict(operation="feature.extrude",
                                             parameters=dict(sketch_id=SID, depth_mm=10))]):
            with self.assertRaises(ValueError):
                check_batch(parse_batch_plan(literal))
        bad = [PLAN + PLAN[-1:], PLAN[:2] + [model.FEATURE_PLAN[2]], [PLAN[0], PLAN[2], PLAN[1]]]
        for mutate in (lambda p: p[0]["parameters"].update(profile="unsupported"),
                       lambda p: p[0]["parameters"].update(holes=[]),
                       lambda p: p[0]["parameters"].update(plane="right"),
                       lambda p: p[0]["parameters"]["segments"][1].update(direction="cw"),
                       lambda p: p[0]["parameters"]["segments"][3]["end_mm"].update(x=-12),
                       lambda p: p[0]["parameters"]["segments"][1]["center_mm"].update(x=9),
                       lambda p: p[0]["parameters"]["start_mm"].update(x=float("nan")),
                       lambda p: p[1]["parameters"].update(depth_mm=0),
                       lambda p: p[1]["parameters"].update(depth_mm=True),
                       lambda p: p[1]["parameters"].update(reverse=True),
                       lambda p: p[1]["parameters"]["sketch_id"]["$ref"].update(step=True),
                       lambda p: p[1]["parameters"]["sketch_id"]["$ref"].update(field="sketch.name"),
                       lambda p: p[1].update(expected_update_stamp=11),
                       lambda p: p[2].update(parameters={"path": "other.SLDPRT"})):
            plan = deepcopy(PLAN)
            mutate(plan)
            bad.append(plan)
        for plan in bad:
            with self.subTest(plan=plan):
                with self.assertRaises(ValueError):
                    check_batch(parse_batch_plan(plan))
                with self.assertRaises(ValueError):
                    self.execute(plan)
                self.assertFalse(self.requests)

    def test_wrong_source_blocks_extrusion(self):
        # An internally consistent, translated profile still belongs to another request.
        def shifted(result):
            d = result["dimensions"]
            d["start_mm"]["x"] += 1
            for edge in d["segments"]:
                edge["end_mm"]["x"] += 1
                if "center_mm" in edge:
                    edge["center_mm"]["x"] += 1
            for edge in result["geometry_verification"]["segments"]:
                for k in ("start_mm", "end_mm", "center_mm"):
                    if k in edge:
                        edge[k][0] += 1

        def perforated(result):
            dims = result["dimensions"]
            dims.update(profile="mixed", holes=[dict(center_mm=dict(x=0, y=0), radius_mm=1)])
            dims["signed_area_mm2"] -= math.pi
            dims["perimeter_mm"] += math.tau
            result["geometry_verification"]["holes"] = [dict(center_mm=[0, 0], radius_mm=1)]

        for change in (shifted, perforated, lambda r: r.update(session_id="wrong"),
                       lambda r: r["document"].update(document_id=REREAD),
                       lambda r: r["sketch"].update(name=" "),
                       lambda r: r["geometry_verification"]["segments"][1].update(rotation=1),
                       lambda r: r["geometry_verification"].update(native_closed=False)):
            with self.subTest(change=change):
                receipts = self.execute(PLAN, lambda n,r: change(r["result"]) if n == 1 else None)
                self.assertEqual(len(self.requests), 1)
                self.assertEqual([r.status for r in receipts[1:]], ["not_executed"]*2)

    def test_invalid_boss_or_save_never_claims_success(self):
        for mutate in (lambda r: r.update(sketch_id="s-fake00"),
                       lambda r: r["geometry_verification"].update(actual_depth_mm=12)):
            def alter(n, r):
                if n == 2:
                    mutate(r["result"])
            self.assertEqual(self.execute(PLAN, alter)[-1].status, "not_executed")
            self.assertEqual(len(self.requests), 2)
            self.assertEqual(self.execute(PLAN[:2], alter)[-1].status, "outcome_unknown")
        for mutate in (lambda r: r["document_after"].update(modified=True),
                       lambda r: r.update(api_saved=False), lambda r: r.update(session_id="wrong")):
            result = self.execute(PLAN, lambda n,r: mutate(r["result"]) if n == 3 else None)
            self.assertEqual(result[-1].status, "outcome_unknown")

    def test_cli_over_observed_wire_and_reopen(self):
        requests = []

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                req = json.loads(self.rfile.readline())
                requests.append(req)
                if req["expected_update_stamp"] == 11 and req["operation"] == "sketch.contour":
                    raw = envelope(success=False, request_id=req["request_id"],
                                   error=dict(code="DocumentUpdateConflict", message="stale"))
                else:
                    raw = reply(req, str(part))
                self.wfile.write(json.dumps(raw).encode()+b"\n")

        with tempfile.TemporaryDirectory() as tmp, socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
            root = Path(tmp)
            part = root / "batch.SLDPRT"
            fresh = dict(document(13), document_id=REREAD, path=str(part))
            owner = dict(name="Boss1", type="Boss")
            sketch = dict(name="Sketch1", sketch_id="s-new123", absorbed=True, owner=owner)
            boss = dict(owner, kind="boss-extrude", feature_id="f-new123")
            definition = response(dict(operation="feature.inspect", request_id="test",
                                       session_id="test"))["result"]["definition"]
            metrics = dict(solid_body_count=1, volume_mm3=2000+250*math.pi,
                           surface_area_mm2=800+150*math.pi, centroid_mm=dict(x=0,y=0,z=5))
            edges = []
            start = PLAN[0]["parameters"]["start_mm"]
            for edge in PLAN[0]["parameters"]["segments"]:
                g = dict(kind=edge["kind"], start_mm=dict(start, z=0), end_mm=dict(edge["end_mm"], z=0))
                if edge["kind"] == "arc":
                    g.update(center_mm=dict(edge["center_mm"], z=0), radius_mm=5, complete_circle=False)
                edges.append(dict(geometry=g, construction=False))
                start = edge["end_mm"]
            profile = dict(sketch=sketch, document=fresh, geometry_complete=True,
                           model_to_sketch_transform=receipt()["model_to_sketch_transform"],
                           editing=False, segment_count=4, profile_segment_count=4, segments=edges)

            def cli(label, *args, address=None, expected=0):
                if label in ("batch", "stale", "check"):
                    with redirect_stdout(io.StringIO()) as out:
                        code = main(["--session","test","--endpoint",address or "%s:%s"%server.server_address,
                                     *args, "--json"])
                    self.assertEqual(code, expected, out.getvalue())
                    if label == "batch":
                        part.write_bytes(b"persisted"*100)
                    return json.loads(out.getvalue())
                if label == "fixture":
                    part.write_bytes(b"fixture")
                if label == "definition":
                    return dict(document=fresh, feature=boss, definition=definition)
                if label == "profile":
                    return profile
                if label.startswith("retired-"):
                    return dict(error=dict(type="FeatureNotFound" if args[0]=="feature" else "SketchNotFound"))
                return dict(document=fresh if label in ("reopen", "metrics", "model-health") else
                            dict(document(10), path="" if label=="create" else str(part)),
                            count=0, closed=True, api_errors=0, api_warnings=0,
                            lease=dict(lease_id=CONTEXT["lease_id"], document_id=DOC, session_id="test"),
                            open_mode=dict(actual_read_only=True, actual="resolved", matches_request=True, view_only=False),
                            features=[boss], sketches=[sketch], metrics=metrics,
                            diagnostics=dict(healthy=True, truncated=False), needs_rebuild=0)

            thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
            thread.start()
            try:
                business = gate["scenario"](root, server.server_address, "test", cli)
            finally:
                server.shutdown()
                thread.join()
            self.assertEqual(business["sent"], [r["request_id"] for r in requests[1:]])
            self.assertEqual([r["expected_update_stamp"] for r in requests], [11,10,11,13])
            self.assertEqual(requests[2]["parameters"]["sketch_id"], SID)
            self.assertTrue(business["persisted"])
            reread = dict(document=fresh, feature=boss, definition=definition)
            with self.assertRaises(RuntimeError):
                capsule.verify_reader(sketch, boss, profile, reread, dict(metrics, volume_mm3=10),
                                      fresh, [reply(r) for r in requests[1:]])
