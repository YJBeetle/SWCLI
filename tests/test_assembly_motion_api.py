from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from unittest import mock

from swcli.assembly_motion import scan
from swcli.assembly_motion_contract import OP
from swcli.cli import _print_action_result, _typed_operation, build_parser
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from test_multibody_references import MultibodyFixture


class ScanApiTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.foreground.GetType = lambda: 2
        self.assembly = self.registry.register(self.foreground)
        self.ctx = dict(document_id=self.assembly.document_id, expected_update_stamp=12)
        self.params = dict(part_document_id=self.entry.document_id, part_update_stamp=12,
                           angles_deg=[0, 1, 2], transition_divisions=2)
        self.report = scan([0, 1, 2], lambda a: [2.] if a == 1 else [],
                           volume_limit_mm3=3., transition_divisions=2)
        self.host = self.start_patch("windows_assembly_motion.scan_cylinders", return_value=self.report)

    def run_scan(self, **ctx):
        result = execute_operation(self.app, OP, self.params, documents=self.registry,
                                   session_id="reader", **dict(self.ctx, **ctx))
        validate_operation_result(OP, result)
        return result

    def test_dispatch(self):
        result = self.run_scan()
        self.assertTrue(result["ok"], result)
        self.host.assert_called_once_with(self.app, self.foreground, self.doc, [0, 1, 2],
                                          stamp=12, part_stamp=12, transition_divisions=2, measure_gap=False)
        self.app.ActivateDoc3.assert_not_called()
        with redirect_stdout(StringIO()) as out:
            _print_action_result(result, False)
        self.assertIn("peak (mm^3): 2.0 at (deg): 1", out.getvalue())

    def test_request(self):
        for fields in (dict(angles_deg=[1, 1]), dict(angles_deg=[True]), dict(angles_deg=[1, 0, 3]),
                       dict(angles_deg=[3601]), dict(transition_divisions=0), dict(part_update_stamp=-1),
                       dict(part_document_id=self.ctx["document_id"]), dict(angles_deg=[])):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **fields), **self.ctx)
        with self.assertRaises(DocumentUpdateConflict):
            self.run_scan(expected_update_stamp=11)
        self.host.assert_not_called()

    def test_failure_cannot_report_overlap(self):
        self.host.side_effect = RuntimeError("part stamp changed")
        refusal = self.run_scan()
        self.assertFalse(refusal["ok"])
        self.assertIn("part stamp", refusal["error"]["message"])
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(refusal, samples=self.report["samples"]))

    def test_inconsistent_receipts(self):
        result = self.run_scan()
        for key, value in (("peak_index", 0), ("first_hit_index", None), ("added_sample_count", 1),
                           ("hit_runs", []), ("assembly_update_stamp", 11), ("transition_divisions", 3),
                           ("part_document_id", self.ctx["document_id"]), ("angles_deg", [2, 1, 0])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **{key: value}))
        for key, value in (("angle_deg", 1.25), ("piece_count", 0), ("overlap_mm3", 503)):
            bad = deepcopy(result)
            bad["samples"][2][key] = value
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_clients(self):
        self.params.update(rotation_axis=[0, 1, 0], pivot_mm=[-2, 0, 17], phase_deg=15)
        args = ["assembly", "scan-cylinders", "--document", self.assembly.document_id,
                "--if-update-stamp", "12", "--part-document", self.entry.document_id,
                "--part-update-stamp", "12", "--angles-deg", "[0,1,2]", "--transition-divisions", "2", "--json",
                "--rotation-axis", "[0,1,0]", "--pivot-mm", "[-2,0,17]", "--phase-deg", "15"]
        self.assertEqual(_typed_operation(build_parser().parse_args(args)),
                         (OP, self.params, True, *self.ctx.values(), None))
        response = dict(api_version="swcli/v1", request_id="scan", duration_ms=1, success=True,
                        result=self.run_scan())
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="reader").assembly.scan_cylinders(**self.params, **self.ctx, request_id="scan")
            DaemonBridge(session_id="reader").call("execute", dict(operation=OP, parameters=self.params,
                                                                    request_id="scan", **self.ctx))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, self.params))
            self.assertEqual(transport.call_args.kwargs["expected_update_stamp"], 12)

    def test_axis_phase_and_defaults(self):
        from swcli.assembly_motion_contract import CUSTOM
        self.params.update(phase_deg=15)
        result = self.run_scan()
        self.assertEqual(result["profile"], CUSTOM)
        self.assertEqual(result["rotation_axis"], [1, 0, 0])
        self.assertEqual(result["pivot_mm"], [0, 2, 17])
        self.assertEqual(self.host.call_args.kwargs["phase_deg"], 15)
        for field in ("phase_deg", "rotation_axis", "pivot_mm"):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, {k: v for k, v in result.items() if k != field})
        self.params.update(rotation_axis=[0, 1, 0], pivot_mm=[-2, 0, 17])
        result = self.run_scan()
        self.assertEqual(result["pivot_mm"], [-2, 0, 17])
        self.assertEqual(self.host.call_args.kwargs["rotation_axis"], [0, 1, 0])

    def test_reject_partial_axis_and_bad_values(self):
        axis = dict(rotation_axis=[0, 1, 0], pivot_mm=[-2, 0, 17])
        for invalid in (dict(rotation_axis=[0, 1, 0]), dict(pivot_mm=[-2, 0, 17]),
                        dict(axis, rotation_axis=[0, 0, 0]), dict(axis, rotation_axis=[1, 1, 0]),
                        dict(axis, pivot_mm=[1, 2, 1001]), dict(phase_deg=361),
                        dict(phase_deg=True), dict(phase_deg=float("nan"))):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **invalid), **self.ctx)

    def test_min_gap_validates_order_witness_and_minimum(self):
        self.params.update(rotation_axis=[0, 1, 0], pivot_mm=[-6, 0, 15],
                           angles_deg=[0, 180], measure_gap=True)
        self.host.return_value = dict(scan([0, 180], lambda _: [], volume_limit_mm3=503),
                                      min_gap_index=1, gaps=[
            dict(angle_deg=0, gap_mm=20., points_mm=[[0., 0., 5.], [0., 0., 25.]]),
            dict(angle_deg=180, gap_mm=4., points_mm=[[-4., 0., 0.], [-8., 0., 0.]])])
        result = self.run_scan()
        self.assertTrue(self.host.call_args.kwargs["measure_gap"])
        for invalid in (dict(min_gap_index=0), dict(gaps=result["gaps"][::-1]),
                        dict(gaps=[]), dict(measure_gap=False)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **invalid))
        for distance, points in [(25., [[0, 0, 5], [0, 0, 25]]), (20., [[0, 0, 4], [0, 0, 24]]),
                                 (30., [[0, 0, -5], [0, 0, 25]]), (20., [])]:
            bad = deepcopy(result)
            bad["gaps"][0].update(gap_mm=distance, points_mm=points)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_gap_overlap_and_ties(self):
        self.params.update(angles_deg=[165, 180], measure_gap=True)
        self.host.return_value = dict(scan([165, 180], lambda _: [1.], volume_limit_mm3=503),
                                      min_gap_index=0, gaps=[
            dict(angle_deg=a, gap_mm=0., points_mm=[]) for a in (165, 180)])
        result = self.run_scan()
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(result, min_gap_index=1))
        result["gaps"][0]["gap_mm"] = 1.
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)

    def test_explicit_component_names_are_paired_and_distinct(self):
        for anchor, moving in [(None, "A"), ("A", None), ("A", "a"), ("A", "A"),
                               ("A", " B"), ("A", "B/C"), ("A", "B\\C"), (" ", "B")]:
            roles = {k: v for k, v in (("fixed_component", anchor), ("moving_component", moving)) if v}
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **roles), **self.ctx)
        self.host.assert_not_called()

    def test_explicit_roles_verify_restored_pose_and_gap(self):
        from swcli.assembly_pose_profiles import ECCENTRIC
        from swcli.hosts.windows_assembly_pose import _ANCHOR
        from swcli.assembly_motion_contract import NAMED
        self.params.update(fixed_component="固定件-1", moving_component="转子-2", angles_deg=[90],
                           measure_gap=True)
        self.host.return_value = dict(scan([90], lambda _: [], volume_limit_mm3=503),
            placements=[dict(name=name, configuration="默认", transform=list(matrix), reference_sha256=digit*64)
                        for name, matrix, digit in (("固定件-1", _ANCHOR, "a"), ("转子-2", ECCENTRIC.final, "b"))])
        self.params.update(rotation_axis=[1, 0, 0], pivot_mm=[0, 17, 23])
        from math import hypot
        length = hypot(1, 17)
        x, y = 4/length, 68/length
        self.host.return_value.update(
            gaps=[dict(angle_deg=90, gap_mm=hypot(length-8, 8), points_mm=[[x, y, 5], [1-x, 17-y, 13]])],
            min_gap_index=0)
        result = self.run_scan()
        self.assertEqual(result["profile"], NAMED)
        self.assertEqual(self.host.call_args.kwargs["moving_component"], "转子-2")
        for override in (dict(name="其他"), dict(configuration="其他"), dict(reference_sha256="a"*64),
                         dict(transform=list(_ANCHOR)), dict(transform=[0.]*16)):
            bad = deepcopy(result)
            bad["placements"][1].update(override)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)
        del result["placements"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)

    def test_follower_requires_complete_axis_and_named_pair(self):
        roles = dict(fixed_component="a", moving_component="b")
        follower = dict(follower_axis=[0, 1, 0], follower_pivot_mm=[6, 0, 17], follower_ratio=-2/3)
        for options in [follower, dict(roles, follower_phase_deg=10),
                        dict(roles, **dict(follower, follower_axis=[1, 1, 0])),
                        *(dict(roles, **dict(follower, follower_ratio=r)) for r in (0, 1e-6, 101, True)),
                        *(dict(roles, **{k: v for k, v in follower.items() if k != key}) for key in follower)]:
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **options), **self.ctx)

    def test_follower_uses_input_angles_including_refinement(self):
        from swcli.hosts.windows_assembly_pose import _ANCHOR, _START
        self.params.update(fixed_component="a", moving_component="b", phase_deg=20, follower_phase_deg=5,
                           follower_axis=[0, 1, 0], follower_pivot_mm=[6, 0, 17], follower_ratio=-2/3)
        angles = [5 - row["angle_deg"]*(2/3) for row in self.report["samples"]]
        self.host.return_value.update(follower_angles_deg=angles, placements=[
            dict(name=n, transform=list(m), configuration="default", reference_sha256=n*64)
            for n, m in (("a", _ANCHOR), ("b", _START))])
        result = self.run_scan()
        self.assertEqual(self.host.call_args.kwargs["follower"]["follower_phase_deg"], 5)
        for bad in (angles[::-1], angles[:-1], [v+20 for v in angles]):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, follower_angles_deg=bad))

    def test_separate_source_requires_distinct_paired_context(self):
        roles = dict(fixed_component="固定件-1", moving_component="转子-2")
        other = self.entry.document_id
        distinct = next(value for value in ("d-zzzzzz", "d-yyyyyy")
                        if value not in (other, self.ctx["document_id"]))
        for fields in (dict(roles, moving_part_document_id=distinct), dict(roles, moving_part_update_stamp=12),
                       dict(moving_part_document_id=distinct, moving_part_update_stamp=12),
                       dict(roles, moving_part_document_id=self.ctx["document_id"], moving_part_update_stamp=12),
                       dict(roles, moving_part_document_id=other, moving_part_update_stamp=12),
                       dict(roles, moving_part_document_id=distinct, moving_part_update_stamp=True),
                       dict(roles, moving_part_document_id=distinct, moving_part_update_stamp=-1)):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **fields), **self.ctx)
        self.host.assert_not_called()

    def test_separate_source_dispatch_and_clients(self):
        from swcli.hosts.windows_assembly_pose import _ANCHOR, _START
        from swcli.assembly_motion_contract import NAMED
        from test_edge_operations import EdgeOperationTests

        moving_doc = EdgeOperationTests.document("Moving")
        moving_doc.GetPathName = lambda: r"C:\models\moving.SLDPRT"
        self.app.GetDocuments = lambda: (self.doc, self.foreground, moving_doc)
        moving = self.registry.register(moving_doc)
        self.params.update(fixed_component="固定件-1", moving_component="转子-2",
                           moving_part_document_id=moving.document_id, moving_part_update_stamp=12)
        self.host.return_value = dict(self.report, placements=[
            dict(name=name, configuration=config, transform=list(matrix), reference_sha256=digit * 64)
            for name, config, matrix, digit in (("固定件-1", "Default", _ANCHOR, "a"),
                                                ("转子-2", "Other", _START, "b"))])
        result = self.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["profile"], NAMED)
        self.assertIs(self.host.call_args.kwargs["moving_part"], moving_doc)
        self.assertEqual(self.host.call_args.kwargs["moving_stamp"], 12)
        self.assertEqual(result["moving_part_document_id"], moving.document_id)
        args = ["assembly", "scan-cylinders", "--document", self.assembly.document_id,
                "--if-update-stamp", "12", "--part-document", self.entry.document_id,
                "--part-update-stamp", "12", "--angles-deg", "[0,1,2]", "--transition-divisions", "2",
                "--fixed-component", "固定件-1", "--moving-component", "转子-2",
                "--moving-part-document", moving.document_id, "--moving-part-update-stamp", "12"]
        self.assertEqual(_typed_operation(build_parser().parse_args(args)),
                         (OP, self.params, False, *self.ctx.values(), None))
        response = dict(api_version="swcli/v1", request_id="scan", duration_ms=1, success=True, result=result)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="reader").assembly.scan_cylinders(**self.params, **self.ctx, request_id="scan")
            DaemonBridge(session_id="reader").call("execute", dict(operation=OP, parameters=self.params,
                                                                    request_id="scan", **self.ctx))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, self.params))
