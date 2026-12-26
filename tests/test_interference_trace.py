"""Source attribution is optional. Unknown ownership cannot become a verified face."""
import copy
import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace as NS
from unittest.mock import patch

import test_scan_solids_api as fixtures
from swcli import PROTOCOL_VERSION, cli
from swcli.assembly_motion_contract import SOLIDS
from swcli.hosts import windows_interference_trace as trace
from swcli.hosts import windows_closest_points as points
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError


def observation():
    return dict(area_mm2=12., assembly_point_mm=[0., 2., -2.], part_point_mm=[0., 2., 3.])


class WitnessTests(unittest.TestCase):
    def setUp(self):
        self.body = object()
        self.feature = NS(Name="凸台-拉伸1", GetTypeName2="ICE", GetTypeName="Boss", GetFaceCount=1)
        self.face = NS(GetBody=self.body, GetArea=12e-6, GetFeature=self.feature,
                       GetClosestPointOn=lambda *xyz: (*xyz, .5, .5))
        self.other = NS(GetClosestPointOn=lambda *xyz: (.01, .02, .03, 0, 0))
        self.feature.GetFaces = (self.face,)
        self.census = [NS(body=self.body, faces=(self.other, self.face))]
        self.item = NS(source=NS(Extension=object()), facts=dict(name="固定件-1", reference_sha256="a"*64,
                       state=dict(configuration="Default", update_stamp=12)))
        self.app = NS(IsSame=lambda a,b: int(a is b))
        self.tracer = trace.SourceTrace(self.app)
        for module, name, fn in (
            (points, "bind_closest_point", lambda face,*args: face),
            (trace, "_dispatch", lambda f: f),
            (trace, "capture_and_resolve", lambda app,ext,obj: (b"a" if obj is self.face else b"b", obj)),
        ):
            p = patch.object(module, name, side_effect=fn)
            p.start()
            self.addCleanup(p.stop)

    def observe(self):
        return self.tracer.observe(0, self.item, self.census, False, observation())

    def test_native_backlink_and_unique_trimmed_witness(self):
        result = self.observe()
        self.assertEqual(result["status"], "source_witness")
        self.assertEqual(result["face_index"], 1)
        self.assertEqual(result["feature_name"], self.feature.Name)
        self.assertEqual(result["underlying_type"], "Boss")
        self.assertNotEqual(result["face_reference_sha256"], result["feature_reference_sha256"])
        self.assertEqual(result["distance_mm"], 0)

    def test_ambiguous_boundary_missing_owner_area_and_budget(self):
        self.face.GetFeature = None
        self.assertEqual(self.observe()["reason"], "no_owner")
        self.face.GetArea *= 2
        self.assertEqual(self.observe()["reason"], "area_mismatch")
        self.other.GetClosestPointOn = self.face.GetClosestPointOn
        self.assertEqual(self.observe()["reason"], "ambiguous")
        self.tracer.remaining = 1
        self.assertEqual(self.observe()["reason"], "projection_limit")

    def test_do_not_substitute_active_configuration_or_unmachined_solid(self):
        self.assertEqual(self.tracer.observe(0,self.item,None,True,observation())["reason"], "assembly_modified_body")
        self.item.facts["instance_configuration"] = "B"
        self.assertEqual(self.tracer.observe(0,self.item,None,False,observation())["reason"], "inactive_configuration")

    def test_identity_errors_do_not_expose_candidate_ids(self):
        with patch.object(trace, 'capture_and_resolve', return_value=(b'bad', object())):
            self.assertEqual(self.observe()["reason"], "source_face")
        self.feature.GetFaces = (self.other,)
        self.assertEqual(self.observe()["reason"], "source_feature")
        self.app.IsSame = lambda a,b: 2
        row = self.observe()
        self.assertEqual(row["status"], "unknown")
        self.assertNotIn("face_index", row)
        self.assertNotIn("feature_name", row)
        self.assertIn("error", row)
        self.other.GetClosestPointOn = lambda *xyz: None
        self.assertEqual(self.observe()["reason"], "projection")


class PublicTraceTests(unittest.TestCase):
    def setUp(self):
        f = self.fixture = fixtures.ScanSolidsApiTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.parameters.update(interference_details=True, interference_faces=True, trace_interference_faces=True)
        self.params, self.context = f.parameters, f.context
        for sample in f.report["samples"]:
            hit = bool(sample["piece_count"])
            row = dict(component="固定件-1", configuration="Default", source_configuration="Default",
                       component_reference_sha256="a"*64, source_update_stamp=12,
                       status="source_witness", reason="unique_point_and_area", face_index=1,
                       face_reference_sha256="c"*64, feature_reference_sha256="d"*64,
                       feature_name="凸台1", feature_type="ICE", underlying_type="Boss",
                       source_point_mm=[0,2,3], distance_mm=0., source_area_mm2=12.)
            faces = [dict(observation(), source_trace=row)] if hit else []
            pieces = [dict(centroid_mm=[0,0,0], volume_mm3=sample["overlap_mm3"])] if hit else []
            sample["interference"] = dict(fixed_face_count=len(faces), moving_face_count=0,
                                          fixed_faces=faces, moving_faces=[], pieces=pieces)

    def test_contract_requires_details_and_explicit_faces(self):
        for key in ("interference_faces","interference_details"):
            with self.assertRaises(ValueError):
                validate_operation_request(SOLIDS, dict(self.params, **{key:False}), **self.context)

    def test_three_transports_and_source_binding(self):
        from scripts.ci.verify_scan_transports import cli_arguments
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertTrue(self.fixture.host.call_args.kwargs["trace_interference_faces"])
        wire = dict(api_version=PROTOCOL_VERSION, request_id="scan", duration_ms=1, success=True, result=result)
        args = ["--session","reader","--request-id","scan",*cli_arguments(self.params,self.context)]
        with patch("swcli.cli.call_daemon", return_value=wire) as command, redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(args), 0)
            self.assertEqual(json.loads(output.getvalue()), dict(result,request_id="scan"))
        client = Client(session_id="reader")
        with patch("swcli.sdk.client.call_daemon", return_value=wire) as sdk:
            self.assertEqual(client.assembly.scan_solids(**self.params, **self.context, request_id="scan").require_result(), result)
        with patch("swcli.mcp.call_daemon", return_value=wire) as mcp:
            self.assertEqual(DaemonBridge(session_id="reader").call("execute",dict(operation=SOLIDS,
                             parameters=self.params, request_id="scan", **self.context)),wire)
        for transport in (command,sdk,mcp):
            self.assertEqual(transport.call_args.args,(SOLIDS,self.params))
        with patch("swcli.sdk.client.call_daemon", return_value=wire), self.assertRaises(ProtocolError):
            client.assembly.scan_solids(**dict(self.params,trace_interference_faces=False),**self.context,request_id="scan")

    def test_assembly_point_alone_cannot_be_replaced_on_any_transport(self):
        from scripts.ci.verify_scan_transports import cli_arguments
        result = self.fixture.run_scan()
        face = next(s["interference"]["fixed_faces"][0] for s in result["samples"] if s["piece_count"])
        face["assembly_point_mm"] = [12345., 67890., 54321.]
        with self.assertRaisesRegex(OperationResultInvalid, "fixed face coordinates"):
            validate_operation_result(SOLIDS, result)
        wire = dict(api_version=PROTOCOL_VERSION, request_id="scan", duration_ms=1, success=True, result=result)
        client = Client(session_id="reader")
        with patch("swcli.sdk.client.call_daemon", return_value=wire), self.assertRaises(ProtocolError):
            client.assembly.scan_solids(**self.params, **self.context, request_id="scan").require_result()
        args = ["--session", "reader", "--request-id", "scan", *cli_arguments(self.params, self.context)]
        with patch("swcli.cli.call_daemon", return_value=wire), redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(args), 1)
            self.assertTrue(json.loads(output.getvalue())["outcome_unknown"])
        with patch("swcli.mcp.call_daemon", return_value=wire):
            response = DaemonBridge(session_id="reader").call("execute", dict(
                operation=SOLIDS, parameters=self.params, request_id="scan", **self.context))
            self.assertTrue(response["outcome_unknown"])

    def coupled_faces(self):
        # Part point (0,2,3). Fixed placement gives (0,2,-2); rotating +90
        # about Z through (1,1,0) then shifting +4 on Z gives (0,0,2).
        self.params.update(follower_axis=[0, 0, 1], follower_pivot_mm=[1, 1, 0], follower_offset_mm=4)
        report = self.fixture.report
        report["follower_offset_mm"] = 4
        detail = next(s["interference"] for s in report["samples"] if s["piece_count"])
        fixed, = detail["fixed_faces"]
        fixed["assembly_point_mm"] = [0, 0, 2]
        # Moving placement gives (-2,0,28); +90 about Y through (-2,0,17)
        # gives (9,0,17), before the final translation in assembly coordinates.
        report["placements"][1]["transform"][:9] = [0, 1, 0, -1, 0, 0, 0, 0, 1]
        moving = copy.deepcopy(fixed)
        moving["assembly_point_mm"] = [10, 2, 20]
        moving["source_trace"].update(component="转子-2", configuration="Other",
                                      source_configuration="Other", component_reference_sha256="b"*64)
        detail.update(moving_face_count=1, moving_faces=[moving])
        return detail

    def test_ratio_phase_offset_and_constant_translation(self):
        self.coupled_faces()
        self.params.update(phase_deg=89, follower_ratio=-2, follower_phase_deg=92, moving_translation_mm=[1, 2, 3])
        report = self.fixture.report
        report.update(moving_translation_mm=[1, 2, 3],
                      follower_angles_deg=[92-2*s["angle_deg"] for s in report["samples"]])
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        for name, value, side in (("follower_offset_mm", -4, "fixed"), ("phase_deg", 88, "moving"),
                                  ("moving_translation_mm", [1, 2, -3], "moving")):
            with self.subTest(name=name), self.assertRaisesRegex(OperationResultInvalid, side+" face coordinates"):
                validate_operation_result(SOLIDS, dict(result, **{name: value}))

    def test_same_angle_distinct_shifts_and_follower_schedule(self):
        from swcli.assembly_motion import scan
        detail = self.coupled_faces()
        shifts = [[1, 2, 3], [-1, 0, 5]]
        self.params.update(phase_deg=90, angles_deg=[0, 0], transition_divisions=1,
                           follower_schedule_deg=[90, -90], moving_translation_schedule_mm=shifts)
        report = self.fixture.report
        report.update(scan([0, 0], lambda angle, i: [2.], volume_limit_mm3=3, indexed=True))
        report.update(follower_angles_deg=[90, -90], moving_translation_schedule_mm=shifts)
        first, second = report["samples"]
        first["interference"] = detail
        second["interference"] = copy.deepcopy(detail)
        second["interference"]["fixed_faces"][0]["assembly_point_mm"] = [2, 2, 2]
        second["interference"]["moving_faces"][0]["assembly_point_mm"] = [8, 0, 22]
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        for side in ("fixed", "moving"):
            bad = copy.deepcopy(result)
            a, b = [s["interference"][side+"_faces"][0] for s in bad["samples"]]
            b["assembly_point_mm"] = a["assembly_point_mm"]
            with self.subTest(side=side), self.assertRaisesRegex(OperationResultInvalid, side+" face coordinates"):
                validate_operation_result(SOLIDS, bad)

    def test_reject_mismatched_witness_or_unknown_with_verified_fields(self):
        original = self.fixture.run_scan()
        for update in (dict(component="wrong"),dict(configuration="wrong"),dict(source_update_stamp=13),
                       dict(source_area_mm2=17.),dict(source_point_mm=[1,2,3]),
                       dict(status="unknown", reason="projection",error=dict(type="E",message="unknown")),
                       dict(status="untraceable",reason="ambiguous"),None):
            bad = copy.deepcopy(original)
            face = next(s["interference"]["fixed_faces"][0] for s in bad["samples"] if s["piece_count"])
            if update:
                face["source_trace"].update(update)
            else:
                del face["source_trace"]
            with self.subTest(update=update), self.assertRaises(OperationResultInvalid):
                validate_operation_result(SOLIDS,bad)

    def test_partial_results_do_not_change_measured_intersections(self):
        result = self.fixture.run_scan()
        face = next(s["interference"]["fixed_faces"][0] for s in result["samples"] if s["piece_count"])
        entry = face["source_trace"]
        context = {key: entry[key] for key in ("component","configuration","component_reference_sha256",
                                              "source_update_stamp","source_configuration")}
        for extra in (dict(status="untraceable", reason="ambiguous"),
                      dict(status="unknown", reason="source_feature", error=dict(type="E",message="not available"))):
            face["source_trace"] = dict(context, **extra)
            validate_operation_result(SOLIDS, result)
        face["source_trace"]["reason"] = "ambiguous"
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(SOLIDS, result)


class TraceFixtureTests(unittest.TestCase):
    def test_block_control_requires_both_sides_and_real_owners(self):
        from scripts.ci.verify_tracefaces_130 import check_scan
        manifest = dict(owners=["A","B"], components=["one","two"])
        placements, faces = [], {}
        for i, (side, x, y, z, h, d, w) in enumerate((("fixed",0,0,0,18,10,20), ("moving",9,6,4,12,8,16))):
            reference = "ab"[i]*64
            placements.append(dict(configuration="Default", reference_sha256=reference,
                                   transform=[1,0,0,0,1,0,0,0,1,x/1000,y/1000,z/1000,1,0,0,0]))
            trace_row = dict(component=manifest["components"][i], feature_name=manifest["owners"][i],
                             status="source_witness", underlying_type="Extrusion", face_index=3,
                             component_reference_sha256=reference, source_configuration="Default",
                             configuration="Default", source_point_mm=[w/2,0,d/2])
            faces[side+"_faces"] = [dict(area_mm2=h*d, source_trace=trace_row)]
        report = dict(placements=placements, samples=[dict(overlap_mm3=9*9*6,interference=faces),
                      dict(overlap_mm3=0,interference=dict(fixed_faces=[],moving_faces=[]))])
        check_scan(report,manifest)
        faces["moving_faces"][0]["source_trace"]["feature_name"] = "A"
        with self.assertRaises(RuntimeError):
            check_scan(report,manifest)
