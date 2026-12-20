"""Protocol, CLI and native boundary checks for sketch.contour."""
import contextlib
import importlib.util
import io
import json
import math
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest import mock

import test_daemon
from test_contour_native import fixture, native
from swcli import cli
from swcli.contour_geometry import validate_public_contour
from swcli.daemon import operations, server
from swcli.daemon.documents import DocumentRegistry
from swcli.hosts import windows_contours as adapter
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid

spec = importlib.util.spec_from_file_location(
    "public_contour", Path(__file__).resolve().parents[1] / "scripts/ci/gate_support/public_contour.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

OP = "sketch.contour"
CTX = dict(document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")


def parameters():
    return gate.request(0, 0, 20, 5)


def receipt():
    params = parameters()
    shape = validate_public_contour(**params)
    return dict(action=OP, ok=True, plane=params.pop("plane"), coordinate_system="sketch-local",
                model_to_sketch_transform=[1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0],
                dimensions=dict(unit="millimeter", **params, signed_area_mm2=shape.signed_area_mm2,
                                perimeter_mm=shape.perimeter_mm),
                sketch=dict(sketch_id="s-ab12cd", name="Sketch1", type="ProfileFeature",
                            constraint_status=2, dimensions_created=False), editing=False,
                geometry_verification=adapter.observe_contour(fixture(), shape),
                document=dict(title="Part1", path="", type=1, modified=True, update_stamp=1,
                              document_id=CTX["document_id"], active=True, current=True))


def argv(params, document_id=CTX["document_id"], stamp=0, lease=CTX["lease_id"]):
    return ["sketch", "contour", "--plane", params["plane"], "--start-mm", json.dumps(params["start_mm"]),
            "--segments", json.dumps(params["segments"]), "--document", document_id, "--lease", lease,
            "--if-update-stamp", str(stamp), "--json"]


class ContourOperationTests(unittest.TestCase):
    def test_multiple_holes_match_in_request_order_and_validate_proof(self):
        from test_contour_native import point

        holes = [dict(center_mm=dict(x=x, y=0), radius_mm=1) for x in (-12, 12)]
        params = dict(parameters(), profile="mixed", holes=holes)
        command = argv(params) + ["--profile", "mixed", "--holes", json.dumps(holes)]
        self.assertEqual(cli._typed_operation(cli.build_parser().parse_args(command))[1], params)
        expected = validate_public_contour(**params)
        shape = fixture()
        for x in (12, -12):
            shape.GetSketchContours.append(NS(_oleobj_=True, IsClosed=True))
            shape.GetSketchSegments.append(NS(_oleobj_=True, GetType=1, IsCircle=1,
                ConstructionGeometry=False, GetCenterPoint2=point(x, 0), GetRadius=.001))
        result = receipt()
        result["geometry_verification"] = adapter.observe_contour(shape, expected)
        dims = result["dimensions"]
        dims.update(profile="mixed", holes=holes)
        dims["signed_area_mm2"] -= 2 * math.pi
        dims["perimeter_mm"] += 4 * math.pi
        validate_operation_result(OP, result)
        proof = result["geometry_verification"]
        self.assertEqual(proof["holes"][0]["center_mm"], [-12, 0])
        proof["holes"].reverse()
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)
        del proof["holes"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)
        shape.GetSketchContours[-1].IsClosed = False
        with self.assertRaises(ValueError):
            adapter.observe_contour(shape, expected)
        shape.GetSketchContours[-1].IsClosed = True
        shape.GetSketchSegments[-1].GetCenterPoint2 = point(12, 0)
        with self.assertRaises(ValueError):
            adapter.observe_contour(shape, expected)

    def test_invalid_holes_rejected_before_dispatch(self):
        def hole(x, y=0, r=1):
            return dict(center_mm=dict(x=x, y=y), radius_mm=r)

        for holes in ([], [hole(16.5)], [hole(14)], [hole(0, 4)], [hole(0, r=True)],
                      [hole(0, r=0)], [hole(0), hole(2)], [hole(0, r=3), hole(1)],
                      [hole(0)] * 17):
            with self.subTest(holes=holes), self.assertRaises(ValueError):
                validate_public_contour(**parameters(), profile="mixed", holes=holes)
        with self.assertRaises(ValueError):
            validate_public_contour(**parameters(), holes=[hole(0)])

    def test_concave_arc_excludes_notch_and_clockwise_net_area(self):
        def p(x, y):
            return dict(x=x, y=y)

        for y in (-10, 10):
            segments = [dict(kind="line", end_mm=p(12, 0)), dict(kind="line", end_mm=p(12, y)),
                        dict(kind="line", end_mm=p(10, y)),
                        dict(kind="arc3", through_mm=p(5, y / 2), end_mm=p(0, y)),
                        dict(kind="line", end_mm=p(-2, y)), dict(kind="line", end_mm=p(-2, 0))]
            for fraction in (.8, .4, .2):
                holes = [dict(center_mm=p(5, y * fraction), radius_mm=1)]
                if fraction == .2:
                    shape = validate_public_contour("top", p(-2, 0), segments, profile="mixed", holes=holes)
                    self.assertAlmostEqual(shape.signed_area_mm2, math.copysign(140 - 13.5 * math.pi, y))
                else:
                    with self.assertRaises(ValueError):
                        validate_public_contour("top", p(-2, 0), segments, profile="mixed", holes=holes)

    def test_cli_stale_actual_handler_and_envelope(self):
        doc = test_daemon.DaemonProtocolTests.FakeDocument("Part1", "")
        doc.GetUpdateStamp = lambda: 0
        app = test_daemon.DaemonProtocolTests.FakeApp([doc], doc)
        registry = DocumentRegistry(app)
        entry = registry.register(doc)
        lease = registry.acquire_lease(entry, session_id="agent", ttl_seconds=60)

        def transport(name, values, **options):
            try:
                operations.execute_operation(app, name, values, documents=registry,
                    **{key: options[key] for key in (*CTX, "session_id")})
            except operations.DocumentUpdateConflict as exc:
                return server._error_response("stale", type(exc).__name__, str(exc))
            self.fail("stale operation accepted")

        output = io.StringIO()
        with mock.patch("swcli.cli.call_daemon", transport), contextlib.redirect_stdout(output), \
             mock.patch.object(adapter, "_create_profile") as create:
            code = cli.main(["--session", "agent", *argv(parameters(), entry.document_id, 1, lease["lease_id"])])
        create.assert_not_called()
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output.getvalue())["error"]["type"], "DocumentUpdateConflict")

    def test_geometry_and_context_required_before_transport(self):
        valid = parameters()
        self.assertEqual(validate_operation_request(OP, valid, **CTX), valid)
        self.assertEqual(cli._typed_operation(cli.build_parser().parse_args(argv(valid))),
                         (OP, valid, True, *CTX.values()))
        for key, value in (("document_id", "active"), ("expected_update_stamp", None), ("lease_id", None)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(OP, valid, **{**CTX, key: value})
        for mutate in (lambda p: p.update(plane="top"), lambda p: p["start_mm"].update(x=True),
                       lambda p: p["segments"][1].update(direction="cw"),
                       lambda p: p["segments"][1].update(extra=True),
                       lambda p: p["segments"][-1]["end_mm"].update(y=-4),
                       lambda p: p["segments"][0]["end_mm"].update(x=math.inf),
                       lambda p: p["segments"].reverse(), lambda p: p["segments"].pop()):
            params = parameters()
            mutate(params)
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_operation_request(OP, params, **CTX)
            with contextlib.redirect_stderr(io.StringIO()), mock.patch("swcli.cli.call_daemon") as transport, \
                 self.assertRaises(SystemExit):
                cli.main(argv(params))
            transport.assert_not_called()

    def test_mixed_loop_opt_in_and_transport(self):
        from swcli.sdk import Client
        from swcli.mcp import DaemonBridge
        from test_contour_geometry import point, line, arc
        params = dict(plane="front", start_mm=point(-5, 0),
                      segments=[line(5, 0), arc(-5, 0, 0, 0, "cw")])
        with self.assertRaises(ValueError):
            validate_operation_request(OP, params, **CTX)
        args = argv(params) + ["--profile", "mixed"]
        params["profile"] = "mixed"
        self.assertEqual(cli._typed_operation(cli.build_parser().parse_args(args)), (OP, params, True, *CTX.values()))
        shape = validate_public_contour(**params)
        self.assertLess(shape.signed_area_mm2, 0)
        result = receipt()
        result["dimensions"].update(start_mm=params["start_mm"], segments=params["segments"], profile="mixed",
                                    signed_area_mm2=shape.signed_area_mm2, perimeter_mm=shape.perimeter_mm)
        result["geometry_verification"]["segments"] = [
            dict(kind=0, start_mm=[-5, 0], end_mm=[5, 0], length_mm=10),
            dict(kind=1, start_mm=[5, 0], end_mm=[-5, 0], length_mm=5*math.pi,
                 center_mm=[0, 0], radius_mm=5, rotation=-1)]
        validate_operation_result(OP, result)
        envelope = dict(api_version="swcli/v1", request_id="mixed-1", duration_ms=10, success=True, result=result)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=envelope) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=envelope) as mcp:
            Client(session_id="agent").sketch.contour(**params, **CTX, request_id="mixed-1")
            DaemonBridge(session_id="agent").call("execute", dict(operation=OP, parameters=params,
                                                                  request_id="mixed-1", **CTX))
        for wire in (sdk, mcp):
            self.assertEqual(wire.call_args.args, (OP, params))
        result["dimensions"].pop("profile")
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)

    def test_arc3_standard_planes_and_branch_selection(self):
        from test_contour_geometry import point, line
        for plane in ("front", "top", "right"):
            for mid, sweep in ((point(3, 4), math.pi/2), (point(-5, 0), -3*math.pi/2)):
                params = dict(plane=plane, profile="mixed", start_mm=point(5, 0),
                              segments=[dict(kind="arc3", through_mm=mid, end_mm=point(0, 5)), line(5, 0)])
                validate_operation_request(OP, params, **CTX)
                args = cli.build_parser().parse_args(argv(params) + ["--profile", "mixed"])
                self.assertEqual(cli._typed_operation(args)[1], params)
                edge = validate_public_contour(**params).segments[0]
                self.assertEqual(edge.center, (0, 0))
                self.assertAlmostEqual(edge.sweep, sweep)
                self.assertAlmostEqual(edge.distance(tuple(mid.values())), 0)

    def test_arc3_ambiguous_inputs_and_legacy_capsule(self):
        from test_contour_geometry import point, line
        for through in (point(-5, 0), point(5, 0), point(0, 0), point(0, 1e-9),
                        point(True, 1), point(0, math.inf), None):
            params = dict(plane="top", profile="mixed", start_mm=point(-5, 0),
                          segments=[line(5, 0), dict(kind="arc3", through_mm=through, end_mm=point(-5, 0))])
            with self.assertRaises(ValueError):
                validate_operation_request(OP, params, **CTX)
        capsule = parameters()
        capsule["segments"][1] = dict(kind="arc3", through_mm=point(15, 0), end_mm=point(10, 5))
        validate_operation_request(OP, dict(capsule, profile="mixed"), **CTX)
        with self.assertRaises(ValueError):
            validate_operation_request(OP, capsule, **CTX)

    def test_mixed_loop_rejects_invalid_before_write(self):
        from test_contour_geometry import point, line, arc
        for segments in ([line(5, 0), arc(-4, 0, 0, 0)], [line(5, 0), line(-5, 0)],
                         [line(5, 0), arc(-5, 0, 0, 1e6)],
                         [line(5, 0), arc(-5, 0, 0, 0)] * 33):
            params = dict(plane="front", profile="mixed", start_mm=point(-5, 0), segments=segments)
            with self.assertRaises(ValueError):
                validate_operation_request(OP, params, **CTX)
            with mock.patch.object(adapter, "_create_profile") as create:
                result, _ = adapter.create_contour_sketch_windows_with_handle(
                    app=None, document=None, expected_stamp=0, check_target=mock.Mock(), **params)
                self.assertFalse(result["ok"])
                create.assert_not_called()

    def test_solved_proof_checked(self):
        validate_operation_result(OP, receipt())
        for mutate in (lambda r: r["geometry_verification"]["segments"][1].update(rotation=1),
                       lambda r: r["geometry_verification"]["segments"][1].update(radius_mm=6),
                       lambda r: r["geometry_verification"].update(native_closed=False),
                       lambda r: r["dimensions"].update(signed_area_mm2=1),
                       lambda r: r["dimensions"].update(perimeter_mm=1),
                       lambda r: r["sketch"].pop("name"), lambda r: r.update(editing=True)):
            result = receipt()
            mutate(result)
            with self.subTest(mutate=mutate), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, result)
        validate_operation_result(OP, dict(action=OP, ok=False, error=dict(type="NativeFailure", message="arc"),
                                           sketch=dict(sketch_id="s-ab12cd")))

    def test_before_first_mutation_after_activation(self):
        for change in (dict(IsOpenedReadOnly=True), dict(IsOpenedViewOnly=True), dict(GetType=2),
                       dict(GetUpdateStamp=1), dict(GetUpdateStamp=False)):
            doc = NS(**{**dict(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetUpdateStamp=0),
                        **change})
            app = NS(ActiveDoc=doc, IsSame=lambda a, b: int(a is b))
            with mock.patch.object(adapter, "_create_profile") as create:
                result, feature = adapter.create_contour_sketch_windows_with_handle(
                    app=app, document=doc, expected_stamp=0, check_target=mock.Mock(), **parameters())
            create.assert_not_called()
            self.assertFalse(result["ok"])
            self.assertIsNone(feature)

    def test_sdk_and_mcp_forward_id_lease_stamp_and_native_receipt(self):
        from swcli.sdk import Client
        from swcli.mcp import DaemonBridge
        envelope = dict(api_version="swcli/v1", request_id="contour-1", duration_ms=100,
                        success=True, result=receipt())
        with mock.patch("swcli.sdk.client.call_daemon", return_value=envelope) as sdk:
            result = Client(session_id="agent").sketch.contour(
                **parameters(), **CTX, request_id="contour-1")
            self.assertEqual(result.result, receipt())
        with mock.patch("swcli.mcp.call_daemon", return_value=envelope) as mcp:
            result = DaemonBridge(session_id="agent").call(
                "execute", dict(operation=OP, parameters=parameters(), request_id="contour-1", **CTX))
            self.assertEqual(result, envelope)
        for wire in (sdk, mcp):
            wire.assert_called_once()
            self.assertEqual(wire.call_args.args, (OP, parameters()))
            for key, value in dict(session_id="agent", **CTX).items():
                self.assertEqual(wire.call_args.kwargs[key], value)

    def test_lease_loss_before_select_or_before_insert(self):
        from test_windows_sketches import Document
        from swcli.daemon.documents import DocumentLeaseNotFound
        for selected in (False, True):
            doc = Document()
            doc.IsOpenedReadOnly = doc.IsOpenedViewOnly = False
            doc.GetUpdateStamp = 0
            app = NS(ActiveDoc=doc, IsSame=lambda a, b: int(a is b))
            registry = mock.Mock()
            context = NS(app=app, entry=NS(document=doc), documents=registry, session_id="agent", **CTX)
            registry.resolve.return_value = context.entry
            registry.describe.return_value = dict(active=True, update_stamp=0)
            registry.require_lease.side_effect = ([{}] if selected else []) + [DocumentLeaseNotFound("expired")]
            result = operations.sketch_contour(context, parameters())
            self.assertEqual(result["error"]["type"], "DocumentLeaseNotFound")
            doc.SketchManager.InsertSketch.assert_not_called()
            self.assertEqual(doc.ClearSelection2.call_count, 2 if selected else 0)
            registry.register_sketch.assert_not_called()

    def test_exact_handle_survives_native_partial_failure(self):
        from test_windows_sketches import Document
        for success in (True, False):
            doc = Document()
            doc.IsOpenedReadOnly = doc.IsOpenedViewOnly = False
            doc.GetUpdateStamp = 0
            app = NS(ActiveDoc=doc, IsSame=lambda a, b: int(a is b))
            manager = doc.SketchManager
            manager.CreateLine = mock.Mock(return_value=object())
            manager.CreateArc = mock.Mock(return_value=object() if success else None)
            manager.on_close = lambda: vars(manager.ActiveSketch).update(vars(fixture()))
            registry = mock.Mock()
            registry.register_sketch.return_value = "s-ab12cd"
            context = NS(app=app, entry=NS(document=doc), documents=registry, session_id="agent", **CTX)
            registry.resolve.return_value = context.entry
            registry.describe.return_value = dict(active=True, update_stamp=0)
            result = operations.sketch_contour(context, parameters())
            self.assertEqual(result["ok"], success, result)
            self.assertEqual(result["sketch"]["sketch_id"], "s-ab12cd")
            registry.register_sketch.assert_called_once_with(context.entry, doc.features[-1])
            self.assertFalse(manager.AddToDB)
            self.assertIsNone(manager.ActiveSketch)
            self.assertEqual(manager.CreateArc.call_count, 2 if success else 1)
            self.assertEqual(manager.CreateLine.call_count, 2 if success else 1)
            result["document"] = receipt()["document"]
            validate_operation_result(OP, result)


class PublicContourGateTests(unittest.TestCase):
    def test_gate_arguments_and_oracles(self):
        import tempfile
        parser = cli.build_parser()
        labels = set()
        cut = False
        state = {}

        def profile(label, operation, params, **context):
            nonlocal cut
            self.assertEqual(operation, OP)
            self.assertEqual(context, CTX)
            cut = "sdk" in label
            shape = validate_public_contour(**params)
            made = receipt()
            made["dimensions"].update(start_mm=params["start_mm"], segments=params["segments"],
                                      perimeter_mm=shape.perimeter_mm, signed_area_mm2=shape.signed_area_mm2)
            rows, observations = [], []
            for edge in shape.segments:
                row = dict(kind=int(edge.center is not None), length_mm=edge.length,
                           start_mm=list(edge.start), end_mm=list(edge.end))
                g = dict(kind="line", start_mm=dict(x=edge.start[0], y=edge.start[1], z=0),
                         end_mm=dict(x=edge.end[0], y=edge.end[1], z=0))
                if edge.center:
                    radius = math.dist(edge.center, edge.start)
                    row.update(center_mm=list(edge.center), rotation=1, radius_mm=radius)
                    g.update(kind="arc", complete_circle=False, radius_mm=radius,
                             center_mm=dict(x=edge.center[0], y=edge.center[1], z=0))
                rows.append(row)
                observations.append(dict(geometry=g, construction=False))
            made["geometry_verification"]["segments"] = rows
            state["inspection"] = dict(geometry_complete=True, editing=False, segment_count=4,
                                       profile_segment_count=4, segments=observations)
            a, p = shape.signed_area_mm2, shape.perimeter_mm
            cx, cy = (3, 2) if "mcp" in label else (0, 0)
            state["metrics"] = dict(solid_body_count=1, volume_mm3=(12000 - 5*a if cut else 10*a),
                                    surface_area_mm2=(3800 + 5*p if cut else 2*a + 10*p),
                                    centroid_mm=dict(x=cx, y=cy, z=(60000-12.5*a)/(12000-5*a) if cut else 5))
            return made

        def command(label, *args, expected=0):
            self.assertNotIn(label, labels)
            labels.add(label)
            name, params, _, *context = cli._typed_operation(parser.parse_args([*args, "--json"]))
            doc = dict(type=1, path="", document_id=CTX["document_id"], modified=False, update_stamp=0)
            if name == OP:
                if expected == 1:
                    self.assertEqual(context[1], 1)
                    return dict(error=dict(type="DocumentUpdateConflict"))
                return profile(label, name, params, **dict(zip(CTX, context)))
            if name == "document.lease.acquire":
                return dict(lease=dict(document_id=doc["document_id"], session_id="agent", lease_id=CTX["lease_id"]))
            if name == "document.save-as":
                Path(args[2]).write_bytes(bytes(1024))
                return dict(api_saved=True, save_errors=0, save_warnings=0, document=doc)
            if name == "document.open":
                doc.update(document_id="d-222222", path=args[2])
                return dict(api_errors=0, api_warnings=2, document=doc, open_mode=dict(actual_read_only=True, actual="resolved",
                                                                      matches_request=True, view_only=False))
            owner = dict(name="Reopened", type="ICE" if cut else "Extrusion")
            if name == "sketch.inspect":
                persisted = label.endswith("-persisted")
                sketch = dict(sketch_id=args[2], absorbed=persisted, owner=owner if persisted else None)
                return dict(**state["inspection"], sketch=sketch, document=dict(document_id=context[0]),
                            model_to_sketch_transform=receipt()["model_to_sketch_transform"])
            if name == "document.measure":
                return dict(metrics=state["metrics"])
            if name == "feature.inspect":
                return dict(definition=dict(depth_mm=5 if cut else 10, end_condition=0,
                                            reverse_direction=cut, both_directions=False, thin=False))
            if name == "feature.list":
                features = [dict(feature_id="f-111111", kind="boss-extrude")]
                if cut:
                    features.append(dict(feature_id="f-222222", kind="cut-extrude"))
                features[-1].update(owner)
                return dict(features=features, count=len(features))
            return dict(document=doc, count=0, needs_rebuild=0, closed=True, rebuilt=True,
                        diagnostics=dict(healthy=True, truncated=False), sketch=dict(sketch_id="s-111111"),
                        sketch_id="s-ab12cd", feature=dict(feature_id="f-ab12cd"),
                        sketches=[dict(name="Renamed", sketch_id="s-222222", absorbed=True, owner=owner)])

        with tempfile.TemporaryDirectory() as tmp:
            report = gate.run(NS(cli=command, sdk=profile, mcp=profile, session="agent"), Path(tmp))
            self.assertEqual([case["route"] for case in report["cases"]], ["cli", "sdk", "mcp"])
            self.assertEqual([case["reopen_warnings"] for case in report["cases"]], [2, 2, 2])

        def faulty(label, *args, expected=0):
            if label.endswith("-cleanup"):
                cleanups.append(args)
                raise RuntimeError("secondary failure")
            result = command(label, *args, expected=expected)
            if label == "contour-cli-" + stage:
                if stage == "raw":
                    result["sketch"]["sketch_id"] = "s-333333"
                elif stage == "close":
                    (Path(tmp) / "contour-cli.SLDPRT").write_bytes(bytes(1025))
                elif stage == "open":
                    result["api_warnings"] = 4
                elif stage == "profiles":
                    result["sketches"][0]["absorbed"] = False
                elif stage == "persisted":
                    result["model_to_sketch_transform"][9] += 0.1
                elif stage == "health":
                    result["diagnostics"]["truncated"] = True
                elif stage == "finish":
                    raise RuntimeError("reader close error")
            return result

        for stage, message in (("raw", "handle"), ("close", "writer close changed"),
                               ("open", "read-only check"), ("profiles", "owned profile"),
                               ("persisted", "transform"), ("health", "unhealthy"),
                               ("finish", "reader close error")):
            labels.clear()
            cleanups = []
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp, \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(RuntimeError, message):
                gate.run(NS(cli=faulty, session="agent"), Path(tmp))
            if stage in ("close", "finish"):
                self.assertEqual(cleanups, [])
            elif stage == "raw":
                self.assertEqual(cleanups, [("document", "close", "--document", CTX["document_id"],
                                             "--lease", CTX["lease_id"], "--discard")])
            else:
                self.assertEqual(cleanups, [("document", "close", "--document", "d-222222", "--discard")])

        state["metrics"]["centroid_mm"]["x"] = -3
        with self.assertRaises(RuntimeError):
            gate.verify_metrics(state["metrics"], False, 0, 0, 20, 5)
        state["inspection"]["segments"][1]["geometry"]["complete_circle"] = True
        with self.assertRaises(RuntimeError):
            gate.verify_sketch(state["inspection"], parameters())
