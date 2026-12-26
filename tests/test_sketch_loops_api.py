"""Public sketch.loops contracts over simulated replies, without a CAD host."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import inspect
from io import StringIO
import json
import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator, ValidationError

import test_daemon
from swcli import cli
from swcli.daemon import operations, server
from swcli.daemon.documents import DocumentLeaseNotFound, DocumentRegistry
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, operation_result_schema, validate_operation_result
from swcli.sdk import Client, ProtocolError
from test_contour_geometry import arc, line, point
from test_sdk import document, envelope


OP = "sketch.loops"
SESSION, REQUEST = "loop-owner", "loop-request"
CTX = dict(document_id="d-ab12cd", lease_id="l-ab12cd34ef56", expected_update_stamp=41)
HOST = "swcli.hosts.windows_sketch_loops.create_loops_sketch_windows_with_handle"
FRAMES = {
    "front": [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0],
    "top": [1, 0, 0, 0, 0, 1, 0, -1, 0, 0, 0, 0, 1, 0, 0, 0],
    "right": [0, 0, 1, 0, 1, 0, -1, 0, 0, 0, 0, 0, 1, 0, 0, 0],
}


def hole(x, y, radius):
    return dict(center_mm=point(x, y), radius_mm=radius)


def box(x=0):
    return dict(start_mm=point(x, 0), segments=[
        line(x + 10, 0), line(x + 10, 8), line(x, 8), line(x, 0)])


def parameters(single=False):
    if single:
        return dict(plane="front", loops=[box()])
    # The clockwise D and the counterclockwise rectangle have distinct holes.
    return dict(plane="front", loops=[
        dict(box(), holes=[hole(2, 2, .5), hole(7, 5, 1)]),
        dict(start_mm=point(14, 5), segments=[
            line(24, 5), dict(kind="arc3", through_mm=point(19, 0), end_mm=point(14, 5))],
            holes=[hole(19, 3, .75)])])


def receipt(single=False):
    """Independent area, perimeter and zero-based row maps in request order."""
    rows = [
        dict(kind=0, start_mm=[10, 0], end_mm=[10, 8], length_mm=8),
        dict(kind=0, start_mm=[10, 0], end_mm=[0, 0], length_mm=10),
        dict(kind=0, start_mm=[0, 8], end_mm=[0, 0], length_mm=8),
        dict(kind=0, start_mm=[10, 8], end_mm=[0, 8], length_mm=10)]
    area, perimeter = 80, 36
    circles = []
    mapping = [dict(segment_indices=[1, 0, 3, 2], hole_indices=[])]
    if not single:
        # Native enumeration interleaves loops and reverses the semicircle.
        rows.insert(0, dict(kind=1, start_mm=[14, 5], end_mm=[24, 5], length_mm=5 * math.pi,
                            center_mm=[19, 5], radius_mm=5, rotation=1))
        rows.insert(3, dict(kind=0, start_mm=[14, 5], end_mm=[24, 5], length_mm=10))
        circles = [dict(center_mm=[7, 5], radius_mm=1), dict(center_mm=[19, 3], radius_mm=.75),
                   dict(center_mm=[2, 2], radius_mm=.5)]
        mapping = [dict(segment_indices=[2, 1, 5, 4], hole_indices=[2, 0]),
                   dict(segment_indices=[3, 0], hole_indices=[1])]
        area += (12.5 - .5**2 - 1 - .75**2) * math.pi
        perimeter += 10 + 5 * math.pi + (.5 + 1 + .75) * math.tau
    return dict(action=OP, ok=True, session_id=SESSION, document=dict(document(42), modified=True),
                plane="front", coordinate_system="sketch-local", editing=False,
                model_to_sketch_transform=FRAMES["front"][:],
                sketch=dict(sketch_id="s-ab12cd", name="草图1", type="ProfileFeature",
                            constraint_status=2, dimensions_created=False),
                dimensions=dict(unit="millimeter", loops=parameters(single)["loops"],
                                area_mm2=area, perimeter_mm=perimeter),
                geometry_verification=dict(passed=True, native_closed=True, absolute_tolerance_mm=1e-6,
                                           segments=rows, holes=circles, loops=mapping))


def argv(params, context=CTX):
    args = ["--session", SESSION, "--request-id", REQUEST, "sketch", "loops", "--plane", params["plane"],
            "--loops", json.dumps(params["loops"]), "--json"]
    for key, option in (("document_id", "--document"), ("expected_update_stamp", "--if-update-stamp"),
                        ("lease_id", "--lease")):
        if key in context:
            args.extend((option, str(context[key])))
    return args


class SketchLoopsApiTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.client = Client(session_id=SESSION)
        self.bridge = DaemonBridge(session_id=SESSION)

    def sdk(self, params, context=CTX):
        return self.client.sketch.loops(**params, **context, request_id=REQUEST)

    def mcp(self, params, context=CTX):
        return self.bridge.call("execute", dict(operation=OP, parameters=params, request_id=REQUEST, **context))

    def test_named_support_is_matched_not_guessed_from_transform(self):
        for kind, token in (("face", "e-123abc"), ("reference", "f-123abc")):
            params = dict(parameters(), plane=kind, support_id=token)
            result = dict(receipt(), plane=kind, support_id=token, support_verified=True)
            result["model_to_sketch_transform"][11] = -.03
            raw = envelope(result, request_id=REQUEST)
            with patch("swcli.cli.call_daemon", return_value=deepcopy(raw)) as command, redirect_stdout(StringIO()):
                self.assertEqual(cli.main(argv(params)+["--support-id", token]), 0)
            with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)) as sdk:
                self.assertEqual(self.sdk(params).require_result(), result)
            with patch("swcli.mcp.call_daemon", return_value=deepcopy(raw)) as mcp:
                self.assertEqual(self.mcp(params), raw)
            for sent in (command, sdk, mcp):
                self.assertEqual(sent.call_args.args, (OP, params))
            with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)), self.assertRaises(ProtocolError):
                self.sdk(dict(params, support_id=token[:2]+"000000"))
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, support_verified=False))
            for bad in (dict(parameters(), plane=kind), dict(params, plane="front"),
                        dict(params, support_id="s-123456")):
                with self.assertRaises(ValueError):
                    validate_operation_request(OP, bad, **CTX)

    def test_three_entries_forward_exact_loops_and_context_and_keep_measured_rows(self):
        signature = inspect.signature(self.client.sketch.loops)
        self.assertEqual(set(signature.parameters), {"plane", "loops", "support_id", *CTX, "request_id"})
        for key in ("plane", "loops", *CTX):
            self.assertIs(signature.parameters[key].kind, inspect.Parameter.KEYWORD_ONLY)
            self.assertIs(signature.parameters[key].default, inspect.Parameter.empty)
        for plane, single in (("front", False), ("top", True), ("right", False)):
            params, result = parameters(single), receipt(single)
            params["plane"] = result["plane"] = plane
            result["model_to_sketch_transform"] = FRAMES[plane][:]
            if plane == "right":
                params["loops"][1]["segments"][1] = arc(14, 5, 19, 5, "cw")
                result["dimensions"]["loops"] = deepcopy(params["loops"])
                result["sketch"]["constraint_status"] = 3
                result["document"]["update_stamp"] = CTX["expected_update_stamp"]
            sent = deepcopy(params)
            raw = envelope(result, request_id=REQUEST)
            with self.subTest(plane=plane, single=single):
                Draft202012Validator(OPERATION_CATALOG[OP].parameters).validate(params)
                Draft202012Validator(operation_result_schema(OP)).validate(result)
                validate_operation_result(OP, result)
                with patch("swcli.cli.call_daemon", return_value=deepcopy(raw)) as command, \
                        redirect_stdout(StringIO()) as output:
                    self.assertEqual(cli.main(argv(params)), 0, output.getvalue())
                    self.assertEqual(json.loads(output.getvalue()), dict(result, request_id=REQUEST))
                with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)) as sdk:
                    self.assertEqual(self.sdk(params).require_result(), result)
                with patch("swcli.mcp.call_daemon", return_value=deepcopy(raw)) as mcp:
                    self.assertEqual(self.mcp(params), raw)
                for transport in (command, sdk, mcp):
                    transport.assert_called_once()
                    self.assertEqual(transport.call_args.args, (OP, sent))
                    for key, value in dict(CTX, session_id=SESSION, request_id=REQUEST).items():
                        self.assertEqual(transport.call_args.kwargs[key], value)
                self.assertEqual(params, sent)

    def assert_no_request(self, params, context=CTX):
        with self.assertRaises(ValueError):
            validate_operation_request(OP, params, **context)
        with patch("swcli.cli.call_daemon") as command, redirect_stderr(StringIO()), \
                self.assertRaises(SystemExit) as err:
            cli.main(argv(params, context))
        self.assertEqual(err.exception.code, 2)
        with patch("swcli.sdk.client.call_daemon") as sdk, self.assertRaises((TypeError, ValueError, ValidationError)):
            self.sdk(params, context)
        with patch("swcli.mcp.call_daemon") as mcp:
            failure = self.mcp(params, context)
            self.assertFalse(failure["success"])
            self.assertFalse(failure["outcome_unknown"])
        for transport in (command, sdk, mcp):
            transport.assert_not_called()

    def test_invalid_or_missing_document_lease_and_stamp_never_reach_transport(self):
        for key, value in (("document_id", "active"), ("lease_id", "l-bad"), ("expected_update_stamp", -1)):
            with self.subTest(key=key):
                self.assert_no_request(parameters(), {k: v for k, v in CTX.items() if k != key})
                self.assert_no_request(parameters(), dict(CTX, **{key: value}))
        with self.assertRaises(ValueError):
            validate_operation_request(OP, parameters(), **dict(CTX, expected_update_stamp=True))

    def test_reject_wrong_hole_owner_and_invalid_or_touching_loops_before_dispatch(self):
        self.assert_no_request(dict(parameters(), plane="back"))
        inner = dict(start_mm=point(3, 3), segments=[line(4, 3), line(4, 4), line(3, 4), line(3, 3)])
        for label, loops in {
            "none": [],
            "one edge": [dict(box(), segments=[line(0, 0)])],
            "open": [dict(box(), segments=box()["segments"][:-1])],
            "touch": [box(), box(10)],
            "cross": [box(), box(8)],
            "nested": [box(), inner],
            "island in hole": [dict(box(), holes=[hole(3.5, 3.5, 2)]), inner],
            "foreign hole": [dict(box(), holes=[hole(15, 4, 1)]), box(12)],
            "empty holes": [dict(box(), holes=[])],
            "tangent hole": [dict(box(), holes=[hole(2, 1, 1)])],
            "duplicate": [box(), box()],
            "unexpected flag": [dict(box(), profile="mixed")],
        }.items():
            with self.subTest(case=label):
                self.assert_no_request(dict(plane="front", loops=loops))

    def test_exact_limits_and_aggregate_count_including_holes(self):
        def regular(n):
            points = [(10 * math.cos(i * math.tau / n), 10 * math.sin(i * math.tau / n)) for i in range(n)]
            return dict(start_mm=point(*points[0]), segments=[line(*p) for p in points[1:] + points[:1]])

        loops = [dict(box(x), holes=[hole(x + i, j, .4) for j in (2, 4, 6) for i in (2, 4, 6, 8)])
                 for x in range(0, 320, 20)]
        perforated = dict(box(), holes=[hole(x, y, .25) for x in (2, 4, 6, 8) for y in (1, 3, 5, 7)])
        for valid in ([regular(64)], [perforated], loops):
            params = dict(plane="front", loops=valid)
            Draft202012Validator(OPERATION_CATALOG[OP].parameters).validate(params)
            validate_operation_request(OP, params, **CTX)
        loops[0]["holes"].append(hole(1, 1, .25))
        perforated["holes"].append(hole(1, 1, .25))
        for invalid in ([regular(65)], [perforated], [box(x) for x in range(0, 340, 20)], loops):
            with self.subTest(n=len(invalid)):
                self.assert_no_request(dict(plane="front", loops=invalid))

    def test_cli_rejects_duplicate_keys_and_nonfinite_loop_coordinates(self):
        for token in ('"x":0,"x":0', '"x":NaN', '"x":1e500'):
            args = argv(parameters())
            args[args.index("--loops") + 1] = json.dumps(parameters()["loops"]).replace('"x": 0', token, 1)
            with self.subTest(token=token), patch("swcli.cli.call_daemon") as command, \
                    redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                cli.main(args)
            command.assert_not_called()

    def test_proof_requires_a_complete_and_ordered_map_of_unordered_native_rows(self):
        for label, change in {
            "loops swapped": lambda p: p["loops"].reverse(),
            "missing loop": lambda p: p["loops"].pop(),
            "within-loop order": lambda p: p["loops"][0]["segment_indices"].reverse(),
            "hole order": lambda p: p["loops"][0]["hole_indices"].reverse(),
            "duplicate": lambda p: p["loops"][0].update(segment_indices=[2, 1, 2, 4]),
            "missing index": lambda p: p["loops"][0]["segment_indices"].pop(),
            "stolen hole": lambda p: p["loops"][0].update(hole_indices=[2, 1]),
            "bad hole range": lambda p: p["loops"][1].update(hole_indices=[3]),
            "bool not int": lambda p: p["loops"][1].update(hole_indices=[True]),
            "float not int": lambda p: p["loops"][1].update(hole_indices=[1.0]),
            "noninteger index": lambda p: p["loops"][1].update(segment_indices=[3, .5]),
            "extra row": lambda p: p["segments"].append(p["segments"][0]),
            "missing circle": lambda p: p["holes"].pop(),
            "no circle array": lambda p: p.pop("holes"),
            "wrong coordinates": lambda p: p["holes"][0].update(center_mm=[6, 5]),
            "wrong radius": lambda p: p["holes"][0].update(radius_mm=.9),
            "reversed arc": lambda p: p["segments"][0].update(rotation=-1),
            "unclosed": lambda p: p.update(native_closed=False),
            "not verified": lambda p: p.update(passed=False),
            "widened tolerance": lambda p: p.update(absolute_tolerance_mm=.1),
        }.items():
            result = receipt()
            change(result["geometry_verification"])
            with self.subTest(case=label), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, result)

    def test_forged_summary_and_sketch_state_are_not_successes(self):
        translated = FRAMES["front"][:]
        translated[9] = .001
        for label, change in {
            "area excludes no holes": lambda r: r["dimensions"].update(area_mm2=80 + 12.5 * math.pi),
            "perimeter misses holes": lambda r: r["dimensions"].update(perimeter_mm=46 + 5 * math.pi),
            "not finite": lambda r: r["dimensions"].update(area_mm2=math.inf),
            "overflow": lambda r: r["dimensions"].update(perimeter_mm=10**400),
            "wrong units": lambda r: r["dimensions"].update(unit="meter"),
            "still editing": lambda r: r.update(editing=True),
            "wrong frame": lambda r: r.update(model_to_sketch_transform=FRAMES["top"]),
            "translated frame": lambda r: r.update(model_to_sketch_transform=translated),
            "invalid dimensions": lambda r: r["sketch"].update(dimensions_created=True),
            "wrong sketch type": lambda r: r["sketch"].update(type="3DProfileFeature"),
            "invalid solver": lambda r: r["sketch"].update(constraint_status=4),
            "float solver": lambda r: r["sketch"].update(constraint_status=2.0),
            "not a sketch": lambda r: r["sketch"].update(sketch_id="f-ab12cd"),
            "blank name": lambda r: r["sketch"].update(name="  "),
            "assembly": lambda r: r["document"].update(type=2),
            "float document type": lambda r: r["document"].update(type=1.0),
            "float stamp": lambda r: r["document"].update(update_stamp=41.0),
        }.items():
            result = receipt()
            change(result)
            with self.subTest(case=label), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, result)

    def assert_untrusted_reply(self, raw):
        params = parameters()
        with patch("swcli.cli.call_daemon", return_value=deepcopy(raw)) as command, redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(argv(params)), 1)
            result = json.loads(out.getvalue())
            self.assertTrue(result["outcome_unknown"])
            self.assertEqual(result["error"]["type"], "ProtocolError")
            self.assertEqual(result["request_id"], REQUEST)
        with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)) as sdk, \
                self.assertRaises(ProtocolError) as error:
            self.sdk(params)
        self.assertEqual(error.exception.request_id, REQUEST)
        self.assertEqual(error.exception.raw, raw)
        with patch("swcli.mcp.call_daemon", return_value=deepcopy(raw)) as mcp:
            failed = self.mcp(params)
            self.assertFalse(failed["success"])
            self.assertTrue(failed["outcome_unknown"])
            self.assertEqual(failed["request_id"], REQUEST)
        for transport in (command, sdk, mcp):
            transport.assert_called_once()

    def test_three_entries_reject_individually_valid_receipts_for_a_different_request(self):
        def swap_loops(row):
            row["dimensions"]["loops"].reverse()
            row["geometry_verification"]["loops"].reverse()

        def swap_holes(row):
            row["dimensions"]["loops"][0]["holes"].reverse()
            row["geometry_verification"]["loops"][0]["hole_indices"].reverse()

        def move_hole(row):
            row["dimensions"]["loops"][0]["holes"][0]["center_mm"]["x"] += .5
            row["geometry_verification"]["holes"][2]["center_mm"][0] += .5

        def same_arc(row):
            row["dimensions"]["loops"][1]["segments"][1]["through_mm"] = point(22, 1)

        def other_plane(row):
            row.update(plane="top", model_to_sketch_transform=FRAMES["top"])

        for change in (swap_loops, swap_holes, move_hole, same_arc, other_plane,
                       lambda r: r.update(session_id="other"),
                       lambda r: r["document"].update(document_id="d-888888")):
            with self.subTest(change=change):
                row = receipt()
                change(row)
                validate_operation_result(OP, row)
                self.assert_untrusted_reply(envelope(row, request_id=REQUEST))

    def test_three_entries_reject_a_clean_inactive_or_stale_success(self):
        for change in (dict(active=False), dict(modified=False), dict(update_stamp=40)):
            with self.subTest(change=change):
                row = receipt()
                row["document"].update(change)
                self.assert_untrusted_reply(envelope(row, request_id=REQUEST))

    def test_three_entries_reject_wrong_request_id_status_or_member_proof_without_retry(self):
        self.assert_untrusted_reply(envelope(receipt(), request_id="different"))
        conflict = envelope(success=False, error=dict(code="Failure", message="failed"), request_id=REQUEST)
        self.assert_untrusted_reply(dict(conflict, result=receipt()))
        row = receipt()
        row["geometry_verification"]["loops"][1]["hole_indices"] = [2]
        self.assert_untrusted_reply(envelope(row, request_id=REQUEST))

    def test_partial_native_failure_retains_the_inspectable_sketch_handle(self):
        failed = dict(action=OP, ok=False, session_id=SESSION, document=dict(document(42), modified=True),
                      sketch=dict(sketch_id="s-ab12cd"), error=dict(type="SketchVerificationFailed", message="open"))
        validate_operation_result(OP, failed)
        raw = dict(envelope(success=False, request_id=REQUEST,
                            error=dict(code="SketchVerificationFailed", message="open")), result=failed)
        with patch("swcli.sdk.client.call_daemon", return_value=raw):
            response = self.sdk(parameters())
            self.assertFalse(response.ok)
            self.assertEqual(response.result, failed)
        with patch("swcli.cli.call_daemon", return_value=raw), redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(argv(parameters())), 1)
            self.assertEqual(json.loads(out.getvalue()), dict(failed, request_id=REQUEST))
        with patch("swcli.mcp.call_daemon", return_value=raw):
            self.assertEqual(self.mcp(parameters()), raw)


class SketchLoopsDispatcherTests(unittest.TestCase):
    def setUp(self):
        self.doc = test_daemon.DaemonProtocolTests.FakeDocument("Part1", "")
        self.doc.GetUpdateStamp = lambda: 41
        self.app = test_daemon.DaemonProtocolTests.FakeApp([self.doc], self.doc)
        self.docs = DocumentRegistry(self.app)
        self.entry = self.docs.register(self.doc)
        self.docs.set_current(self.entry, session_id=SESSION)
        lease = self.docs.acquire_lease(self.entry, session_id=SESSION, ttl_seconds=60)
        self.context = dict(document_id=self.entry.document_id, expected_update_stamp=41, lease_id=lease["lease_id"])

    def test_stale_stamp_and_released_lease_are_rejected_before_creation(self):
        def transport(operation, params, **kwargs):
            try:
                operations.execute_operation(self.app, operation, params, documents=self.docs,
                                             **{k: kwargs[k] for k in (*CTX, "session_id")})
            except (operations.DocumentUpdateConflict, DocumentLeaseNotFound) as exc:
                return server._error_response(kwargs["request_id"], type(exc).__name__, str(exc))
            self.fail("invalid context reached creation")

        client = Client(session_id=SESSION)
        with patch(HOST) as create, patch("swcli.sdk.client.call_daemon", side_effect=transport) as wire:
            stale = client.sketch.loops(**parameters(), **dict(self.context, expected_update_stamp=40))
            self.assertEqual(stale.error.code, "DocumentUpdateConflict")
            self.docs.release_lease(self.context["lease_id"], session_id=SESSION)
            expired = client.sketch.loops(**parameters(), **self.context)
            self.assertEqual(expired.error.code, "DocumentLeaseNotFound")
            self.assertEqual(wire.call_count, 2)
            create.assert_not_called()

    def test_registry_owns_the_exact_success_or_partial_feature(self):
        for succeeded in (True, False):
            feature = SimpleNamespace(GetID=20 + int(succeeded))
            row = receipt() if succeeded else dict(
                action=OP, ok=False, error=dict(type="SketchVerificationFailed", message="open"))
            row.pop("session_id", None)
            row.pop("document", None)
            if succeeded:
                row["sketch"].pop("sketch_id")

            def create(**kwargs):
                kwargs["check_target"]()
                self.doc.GetSaveFlag = lambda: True
                return row, feature

            with self.subTest(success=succeeded), patch(HOST, side_effect=create) as host:
                result = operations.execute_operation(self.app, OP, parameters(), documents=self.docs,
                                                      session_id=SESSION, **self.context)
                host.assert_called_once()
                self.assertIs(host.call_args.kwargs["document"], self.doc)
                self.assertEqual(host.call_args.kwargs["loops"], parameters()["loops"])
                self.assertEqual(host.call_args.kwargs["expected_stamp"], 41)
                self.assertEqual(result["ok"], succeeded)
                self.assertEqual(result["document"]["document_id"], self.entry.document_id)
                self.assertEqual(result["session_id"], SESSION)
                self.assertIs(self.docs.resolve_sketch(self.entry, result["sketch"]["sketch_id"]), feature)
                validate_operation_result(OP, result)
