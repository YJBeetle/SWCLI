"""Portable controls for the bounded sweep and its failure receipts."""

import math
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.hosts import windows_sweeps as native
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result
from swcli.sweep_geometry import verify_sweep_metrics

PARAMETERS = {"sketch_id": "s-circle", "path_sketch_id": "s-linexx"}


def make_host(test):
    def replace(name, value):
        test.enter_patch(patch.object(native, name, value))

    profile = Mock()
    path = Mock()
    selected = {1: profile, 4: path}
    selected_count = iter((0, 2, 0))
    selection = SimpleNamespace(
        GetSelectedObjectCount2=lambda mark: next(selected_count) if mark == -1 else 1,
        GetSelectedObject6=lambda index, mark: selected[mark],
    )
    feature = SimpleNamespace(GetTypeName2=lambda: "Sweep", Name="Boss")
    manager = SimpleNamespace(CreateDefinition=Mock(return_value=SimpleNamespace()),
                              CreateFeature=Mock(return_value=feature))
    document = SimpleNamespace(
        GetType=lambda: 1, IsOpenedReadOnly=lambda: False, IsOpenedViewOnly=lambda: False,
        GetConfigurationCount=lambda: 1, SelectionManager=selection, GetBodies2=Mock(return_value=None),
        FeatureManager=manager, ClearSelection2=Mock(),
    )
    profile.Select2.return_value = path.Select2.return_value = True
    replace("_native_sweep_id", lambda app: 77)
    replace("_state", lambda app, doc: (
        dict(configuration="Default", editing=False, update_stamp=1), None, document))
    replace("_same", lambda app, left, right: left is right)
    replace("_is_source", lambda app, left, right: left is right)
    replace("_running_command", lambda app: dict(ui_active=False))
    replace("_unabsorbed_profile", lambda app, doc, feature: feature)
    replace("verify_sweep_source_geometry", lambda app, doc, source, role: 30 if role == "path" else None)
    return SimpleNamespace(document=document, profile=profile, path=path, manager=manager, feature=feature)


class SweepTests(unittest.TestCase):
    def enter_patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sweep_cli_catalog_and_cas(self):
        args = build_parser().parse_args([
            "feature", "sweep", "s-circle", "s-linexx", "--document", "d-target",
            "--if-update-stamp", "12", "--lease", "l-abcdefghjkmn", "--json",
        ])
        assert _typed_operation(args) == (
            "feature.sweep", PARAMETERS, True, "d-target", 12, "l-abcdefghjkmn",
        )
        assert OPERATION_CATALOG["feature.sweep"].lease_guarded
        with self.assertRaisesRegex(ValueError, "expected_update_stamp"):
            validate_operation_request("feature.sweep", PARAMETERS, document_id="d-target")


    def test_path_schema_describes_only_the_bounded_runtime_geometry(self):
        schema = OPERATION_CATALOG["feature.sweep"].parameters["properties"]["path_sketch_id"]
        self.assertEqual({key: value for key, value in schema.items() if key != "description"},
                         {"type": "string", "pattern": "^s-[a-z0-9]{6}$"})
        for constraint in (
            "Exact unabsorbed 2D sketch", "front origin frame", "one non-construction segment",
            "30 or 40 mm +Y line", "from (0,0,0) to (0,30,0) or (0,40,0) mm",
            "90 degree minor quarter arc", "radius 30 mm", "center (30,0,0) mm",
            "start (0,0,0) mm and end (30,30,0) mm", "tangent to +Y at the origin",
            "length 15*pi mm", "No other path geometry is supported",
        ):
            with self.subTest(constraint=constraint):
                self.assertIn(constraint, schema["description"])

    def test_path_description_is_published_without_starting_a_native_worker(self):
        from swcli.daemon.server import WorkerManager
        from swcli.operation_schemas import operation_schemas

        expected = OPERATION_CATALOG["feature.sweep"].parameters
        with patch.object(WorkerManager, "_start_worker") as start:
            manager = WorkerManager()
            start.reset_mock()  # Ignore mocked initialization; discovery must not start COM work.
            for query in ({"operation": "feature.sweep"}, {"include_schemas": True}):
                with self.subTest(query=query):
                    capabilities = manager.capabilities(**query)
                    validate_operation_result("daemon.capabilities", capabilities)
                    self.assertEqual(capabilities["operation_schemas"]["feature.sweep"], expected)
            self.assertEqual(operation_schemas()["feature.sweep"], expected)
            start.assert_not_called()

    def test_cylinder_oracle(self):
        metrics = dict(solid_body_count=1, volume_mm3=750 * math.pi,
                       surface_area_mm2=350 * math.pi, centroid_mm=dict(x=0, y=15, z=0))
        verify_sweep_metrics(metrics)
        with self.assertRaisesRegex(ValueError, "centroid"):
            verify_sweep_metrics(dict(metrics, centroid_mm=dict(x=0, y=0, z=15)))


    def test_40_mm_path_and_cylinder(self):
        sketch = dict(ok=True, model_to_sketch_transform=(1, 0, 0, 0, 1, 0, 0, 0, 1,
                                                        0, 0, 0, 1, 0, 0, 0),
                      segments=[dict(construction=False, geometry=dict(
                          kind="line", start_mm=dict(x=0, y=0, z=0), end_mm=dict(x=0, y=40, z=0)))])
        with patch.object(native, "inspect_sketch_windows", return_value=sketch):
            length = native.verify_sweep_source_geometry(None, None, None, "path")
            self.assertEqual(length, 40)
            sketch["segments"][0]["geometry"]["end_mm"]["y"] = 35
            with self.assertRaisesRegex(native._FeatureError, "30 or 40 mm"):
                native.verify_sweep_source_geometry(None, None, None, "path")
        metrics = dict(solid_body_count=1, volume_mm3=1000 * math.pi,
                       surface_area_mm2=450 * math.pi, centroid_mm=dict(x=0, y=20, z=0))
        verify_sweep_metrics(metrics, length)
        with self.assertRaisesRegex(ValueError, "volume"):
            verify_sweep_metrics(metrics)

    def test_existing_body_rejects_before_selection_or_creation(self):
        host = make_host(self)
        host.document.GetBodies2.return_value = (object(),)
        result, feature = native.create_sweep_windows_with_handle(
            app=object(), document=host.document, profile=host.profile, path=host.path, expected_update_stamp=1)
        assert feature is None
        assert result["error"]["type"] == "SweepBodyConflict"
        assert not any(result["mutation"].values())
        host.profile.Select2.assert_not_called()
        host.manager.CreateDefinition.assert_not_called()
        validate_operation_result("feature.sweep", dict(result, **PARAMETERS))


    def test_definition_first_failure_retains_created_feature_and_cleanup(self):
        host = make_host(self)
        def fail(*args):
            raise RuntimeError("first native readback error")

        self.enter_patch(patch.object(native, "observe_sweep_definition", fail))
        host.document.ClearSelection2.side_effect = (None, RuntimeError("cleanup error"))
        result, feature = native.create_sweep_windows_with_handle(
            app=object(), document=host.document, profile=host.profile, path=host.path, expected_update_stamp=1)
        host.profile.Select2.assert_called_once_with(False, 1)
        host.path.Select2.assert_called_once_with(True, 4)
        host.manager.CreateDefinition.assert_called_once_with(77)
        assert feature is host.feature
        assert result["error"]["message"] == "first native readback error"
        assert result["error"]["stage"] == "read-definition"
        assert all(result["mutation"].values()) and len(result["cleanup_errors"]) == 1
        validate_operation_result("feature.sweep", dict(result, **PARAMETERS))


    def test_stamp_is_rechecked_in_the_activated_part(self):
        host = make_host(self)
        result, feature = native.create_sweep_windows_with_handle(
            app=object(), document=host.document, profile=host.profile, path=host.path,
            expected_update_stamp=2)
        assert feature is None
        assert result["error"]["type"] == "DocumentUpdateConflict"
        assert not any(result["mutation"].values())
        host.profile.Select2.assert_not_called()


    def test_native_endpoint_direction_preserves_observed_sentinel(self):
        profile, path = object(), object()
        for direction, accepted in ((-1, True), (0, True), (1, False), (2, False), (False, False)):
            with self.subTest(direction=direction), patch.object(native, "_null_dispatch", return_value=None), \
                    patch.object(native, "_is_source", side_effect=lambda app, got, want: got is want):
                releases = []
                definition = SimpleNamespace(
                    AccessSelections=lambda *args: True,
                    ReleaseSelectionAccess=lambda: releases.append(True),
                    Profile=profile, Path=path, CircularProfile=False, ThinFeature=False,
                    Direction=direction, GetGuideCurvesCount=0,
                )
                feature = SimpleNamespace(GetDefinition=definition)
                evidence = {}
                sources = {"profile": profile, "path": path}

                def observe():
                    native.observe_sweep_definition(
                        None, None, feature, sources, evidence, lambda stage, call: call())

                if accepted:
                    observe()
                    self.assertEqual(evidence["Direction"], direction)
                else:
                    with self.assertRaisesRegex(native._FeatureError, "unexpected endpoint sweep Direction"):
                        observe()
                self.assertEqual(releases, [True])


class SweepWorkerReceiptTests(unittest.TestCase):
    def test_real_worker_postflight_validation_and_wire_keep_mutation(self):
        import io
        import json

        from swcli import PROTOCOL_VERSION
        from swcli.daemon import server

        request = dict(api_version=PROTOCOL_VERSION, request_id="sweep-postflight", operation="feature.sweep",
                       parameters=PARAMETERS, document_id="d-target", expected_update_stamp=12)
        mutation = dict(attempted=True, creation_returned=True, may_have_changed=True)
        first_error = dict(type="NativeSweepFailure", message="first native error", stage="read-definition")
        cases = (
            ("non-finite metric", {"metrics": {"volume_mm3": math.nan}}, False),
            ("non-JSON observation", {"metrics": {"observation": object()}}, False),
            ("schema-only failure", {"metrics": {"solid_body_count": 2}}, False),
            ("invalid success can retain safe feature metadata", {"ok": True}, True),
        )
        for name, fields, checked_full in cases:
            with self.subTest(case=name):
                result = dict(ok=False, action="feature.sweep", mutation=mutation, error=first_error,
                              cleanup_errors=[], feature={"name": "Sweep1", "type": "Sweep"}, **PARAMETERS)
                result.update(fields)
                responses, lifecycle = Mock(), Mock()
                com = Mock()
                app = SimpleNamespace(GetProcessID=1234, RevisionNumber="33.5.0")
                with patch.dict("sys.modules", {"pythoncom": Mock(), "win32com": Mock(client=com),
                                                "win32com.client": com}), \
                        patch.object(server, "acquire_resident_app", return_value=(app, False)), \
                        patch.object(server, "wait_windows_host_ready", return_value=0), \
                        patch.object(server, "DocumentRegistry"), \
                        patch.object(server, "_describe_app", return_value={"process_id": 1234}), \
                        patch.object(server, "_wait_for_worker_request", side_effect=[request, None]), \
                        patch.object(server, "execute_operation", return_value=result) as execute:
                    server._worker_main(Mock(), responses, lifecycle, False, 120, True)
                execute.assert_called_once()
                responses.put.assert_called_once()
                worker_response = responses.put.call_args.args[0]
                self.assertEqual(worker_response["error"]["code"], "OperationResultInvalid")

                handler = object.__new__(server.SwclidRequestHandler)
                handler.rfile = io.BytesIO(json.dumps(request).encode() + b"\n")
                handler.wfile = io.BytesIO()
                handler.connection = Mock()
                handler.server = Mock()
                handler.server.security = server.ServerSecurity()
                handler.server.workspace = None
                handler.server.manager.call.return_value = worker_response
                handler.handle()
                response = json.loads(handler.wfile.getvalue())
                self.assertEqual(response["error"]["code"], "OperationResultInvalid")
                partial = response["result"]
                self.assertEqual(partial["mutation"], mutation)
                self.assertEqual(partial["cleanup_errors"][0]["stage"], "worker-postflight")
                if checked_full:
                    self.assertEqual(partial["feature"], result["feature"])
                    self.assertEqual(partial["error"]["type"], "SweepFinalizationFailed")
                else:
                    self.assertNotIn("metrics", partial)
                    self.assertNotIn("feature", partial)
                    self.assertEqual(partial["error"], first_error)
                validate_operation_result("feature.sweep", partial)


def sweep_success(length):
    return dict(
        ok=True, action="feature.sweep", **PARAMETERS,
        document=dict(title="Part", path="", type=1, modified=True, update_stamp=14),
        mutation=dict(attempted=True, creation_returned=True, may_have_changed=True),
        cleanup_errors=[],
        feature=dict(name="Sweep1", type="Sweep", feature_id="f-native"),
        definition=dict(profile_matches=True, path_matches=True, CircularProfile=False,
                        ThinFeature=False, Direction=-1, guide_count=0),
        diagnostics=dict(healthy=True, issues=[], issue_count=0, scanned_feature_count=22,
                         truncated=False, limit=500),
        metrics=dict(solid_body_count=1, volume_mm3=25 * length * math.pi,
                     surface_area_mm2=(50 + 10 * length) * math.pi,
                     centroid_mm=dict(x=0, y=length / 2, z=0)),
    )


class SweepSuccessReceiptTests(unittest.TestCase):
    def test_operation_result_accepts_only_coherent_straight_sweep_metrics(self):
        from swcli.result_schemas import OperationResultInvalid

        for length in (30, 40):
            with self.subTest(length=length):
                result = sweep_success(length)
                validate_operation_result("feature.sweep", result)
                other_metrics = sweep_success(70 - length)["metrics"]
                for field in ("volume_mm3", "surface_area_mm2", "centroid_mm"):
                    with self.subTest(mismatched_field=field):
                        mixed = dict(result, metrics=dict(result["metrics"], **{field: other_metrics[field]}))
                        with self.assertRaisesRegex(OperationResultInvalid, "must match one supported path"):
                            validate_operation_result("feature.sweep", mixed)

    def test_sdk_validates_straight_sweep_success_receipts(self):
        from swcli import PROTOCOL_VERSION
        from swcli.sdk import Client, ProtocolError

        for length in (30, 40):
            with self.subTest(length=length):
                result = sweep_success(length)
                envelope = dict(api_version=PROTOCOL_VERSION, request_id="sweep", duration_ms=1,
                                success=True, result=result)
                with patch("swcli.sdk.client.call_daemon", return_value=envelope):
                    client = Client()
                    context = dict(document_id="d-target", expected_update_stamp=12, request_id="sweep")
                    self.assertEqual(client.feature.sweep(**PARAMETERS, **context).result, result)
                    result["metrics"]["centroid_mm"] = sweep_success(70 - length)["metrics"]["centroid_mm"]
                    with self.assertRaises(ProtocolError):
                        client.feature.sweep(**PARAMETERS, **context)


class QuarterArcSweepTests(unittest.TestCase):
    def test_native_path_geometry_distinguishes_the_minor_arc(self):
        from swcli.sweep_geometry import SWEEP_QUARTER_ARC

        arc = dict(kind="arc", complete_circle=False, radius_mm=30,
                   center_mm=dict(x=30, y=0, z=0), start_mm=dict(x=0, y=0, z=0),
                   end_mm=dict(x=30, y=30, z=0))
        transform = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
        read_length = Mock(return_value=0.03 * math.pi / 2)
        native_segment = SimpleNamespace(GetLength=lambda: read_length())
        feature = SimpleNamespace(GetSpecificFeature2=SimpleNamespace(GetSketchSegments=[native_segment]))
        segment = dict(construction=False, geometry=arc)
        inspection = dict(ok=True, segments=[segment], model_to_sketch_transform=transform)

        with patch.object(native, "inspect_sketch_windows", return_value=inspection), \
                patch.object(native, "_dispatch", side_effect=lambda obj: obj):
            self.assertEqual(native.verify_sweep_source_geometry(None, None, feature, "path"), SWEEP_QUARTER_ARC)
            read_length.return_value *= 3
            with self.assertRaisesRegex(native._FeatureError, "90 degree minor arc"):
                native.verify_sweep_source_geometry(None, None, feature, "path")
            read_length.reset_mock()
            for field, value in (
                ("complete_circle", True), ("radius_mm", 31),
                ("center_mm", dict(x=-30, y=0, z=0)), ("start_mm", arc["end_mm"]),
                ("end_mm", dict(x=30, y=30, z=1)),
            ):
                with self.subTest(field=field):
                    segment["geometry"] = dict(arc, **{field: value})
                    with self.assertRaisesRegex(native._FeatureError, "supported origin-tangent quarter arc"):
                        native.verify_sweep_source_geometry(None, None, feature, "path")
            segment["geometry"] = arc
            segment["construction"] = True
            with self.assertRaisesRegex(native._FeatureError, "construction flag"):
                native.verify_sweep_source_geometry(None, None, feature, "path")
            read_length.assert_not_called()

    def test_quarter_arc_receipt_rejects_mixed_and_centerline_centroids(self):
        from swcli.result_schemas import OperationResultInvalid
        from swcli.sweep_geometry import SWEEP_QUARTER_ARC

        receipt = sweep_success(30)
        receipt["metrics"] = dict(
            solid_body_count=1, volume_mm3=375 * math.pi ** 2,
            surface_area_mm2=150 * math.pi ** 2 + 50 * math.pi,
            centroid_mm=dict(x=10.7687777097, y=19.2312222903, z=0),
        )
        verify_sweep_metrics(receipt["metrics"], SWEEP_QUARTER_ARC)
        validate_operation_result("feature.sweep", receipt)
        for centroid in (sweep_success(40)["metrics"]["centroid_mm"],
                         dict(x=30 - 60 / math.pi, y=60 / math.pi, z=0)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.sweep",
                                          dict(receipt, metrics=dict(receipt["metrics"], centroid_mm=centroid)))
