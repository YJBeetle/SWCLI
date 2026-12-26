import copy
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from scripts.ci.verify_constraints_130 import geometry
from swcli import cli, point_distance as pd
from swcli.daemon import point_distances
from swcli.hosts import windows_point_distance as host
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError
from test_sketch_constraints import CTX, P, envelope, receipt, pt

PARAM = dict(dimension_id="m-abc123", from_distance_mm=7., value_mm=8.)


def result():
    return dict(ok=True, action=pd.OP, session_id="test", document=receipt()["document"],
                value_mm=8., native_status=0, rebuilt=True, needs_rebuild=0, sketch_id=P["sketch_id"],
                point_distance=dict(dimension_id=PARAM["dimension_id"], from_distance_mm=7.,
                                    before_update_stamp=12, attempted=True, may_have_changed=True, axis="x",
                                    before_mm=[[3, 0], [10, 3]], after_mm=[[2.5, 0], [10.5, 3]],
                                    actual_mm=8., radii_mm=[1., 1.], after_radii_mm=[1., 1.],
                                    verified_others=5, driver_name="D1@草图1"))


def sheet():
    points = [pt(-1, -4), pt(21, -4), pt(21, 10), pt(-1, 10)]
    rows = {i: dict(construction=False, geometry=dict(kind="line", start_mm=a, end_mm=b))
            for i, (a, b) in enumerate(zip(points, points[1:]+points[:1]))}
    for i, pair in enumerate([(3, 0), (10, 3), (17, 6)], 4):
        rows[i] = dict(construction=False, geometry=dict(kind="arc", complete_circle=True,
                                                        center_mm=pt(*pair), radius_mm=1.))
    return rows


class DistanceContract(unittest.TestCase):
    def test_clients(self):
        args = cli.build_parser().parse_args(["dimension", "set", PARAM["dimension_id"], "--value-mm", "8",
            "--from-distance-mm", "7", "--document", CTX["document_id"], "--if-update-stamp", "12",
            "--lease", CTX["lease_id"], "--json"])
        self.assertEqual(cli._typed_operation(args), (pd.OP, PARAM, True, *CTX.values()))
        with patch("swcli.sdk.client.call_daemon", return_value=envelope(result())) as sdk, \
             patch("swcli.mcp.call_daemon", return_value=envelope(result())) as mcp:
            Client(session_id="test").dimension.set(**PARAM, **CTX, request_id="link-1").require_result()
            DaemonBridge(session_id="test").call("execute", dict(operation=pd.OP, parameters=PARAM,
                                                                 request_id="link-1", **CTX))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (pd.OP, PARAM))

    def test_reject_invalid_context(self):
        for key in CTX:
            with self.assertRaises(ValueError):
                validate_operation_request(pd.OP, PARAM, **dict(CTX, **{key: None}))
        for change in (dict(height_anchor="bottom"), dict(value_mm=7), dict(dimension_id="invalid"),
                       dict(from_distance_mm=float("nan")), dict(from_distance_mm=True), dict(value_mm=10001)):
            with self.assertRaises(ValueError):
                validate_operation_request(pd.OP, dict(PARAM, **change), **CTX)

    def test_binding(self):
        validate_operation_request("sketch.constrain", dict(P, bind_driver=True), **CTX)
        for diff in (dict(segment_references=True), dict(relation="tangent")):
            with self.assertRaises(ValueError):
                validate_operation_request("sketch.constrain", dict(P, bind_driver=True, **diff), **CTX)
        r = dict(receipt(), bind_driver=True)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("sketch.constrain", r)
        validate_operation_result("sketch.constrain", dict(r, dimension_id=PARAM["dimension_id"]))

    def test_motion_and_legacy_isolation(self):
        for delta in (dict(axis="y"), dict(after_mm=[[2., 1], [10., 3]]), dict(attempted=False),
                      dict(after_mm=[[2., 0], [-6., 3]]), dict(after_mm=[[5., 0], [13., 3]]),
                      dict(actual_mm=7.), dict(verified_others=0)):
            r = result()
            r["point_distance"].update(delta)
            with self.subTest(delta=delta), self.assertRaises(OperationResultInvalid):
                validate_operation_result(pd.OP, r)
        for extra in (dict(dimension={"kind": "width"}), dict(native_status=1), dict(rebuilt=False)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(pd.OP, dict(result(), **extra))

    def test_foreign_binding_response(self):
        for args in (dict(PARAM, dimension_id="m-zzz123"), dict(value_mm=8., dimension_id=PARAM["dimension_id"])):
            with patch("swcli.sdk.client.call_daemon", return_value=envelope(result())), self.assertRaises(ProtocolError):
                Client(session_id="test").dimension.set(**args, **CTX, request_id="link-1")

    def test_clearance(self):
        for axis in (0, 1):
            self.assertEqual(pd.plan(sheet(), [4, 5], axis, 1), ([[3, 0], [10, 3]], [1., 1.]))
            with self.assertRaisesRegex(ValueError, "boundary clearance"):
                pd.plan(sheet(), [4, 5], axis, 20)
        rows = sheet()
        rows[6]["geometry"]["center_mm"] = pt(12.5, 3)
        with self.assertRaisesRegex(ValueError, "circle clearance"):
            pd.plan(rows, [4, 5], 0, 1)
        rows = sheet()
        rows[0]["geometry"]["end_mm"] = pt(6, 4)
        with self.assertRaisesRegex(ValueError, "rectangle"):
            pd.plan(rows, [4, 5], 0, 1)

    def test_verify_stage(self):
        for axis in (0, 1):
            rows = sheet()
            rows[4]["geometry"]["center_mm"]["xy"[axis]] -= .5
            rows[5]["geometry"]["center_mm"]["xy"[axis]] += .5
            geometry(list(rows.values()), False, axis)
            rows[6]["geometry"]["center_mm"]["x"] += .01
            with self.assertRaises(RuntimeError):
                geometry(list(rows.values()), False, axis)

    def test_geometry_preservation(self):
        before = NS(rows=sheet(), membership={}, frame=[])
        for key in (4, 6):
            after = copy.deepcopy(before)
            after.rows[key]["geometry"]["radius_mm"] += .001
            with self.assertRaises(ValueError):
                host.verify_others(before, after, [4, 5])

    def test_fixed_geometry_roundoff_and_rejected_changes(self):
        before = NS(rows=sheet(), frame=[], membership={})
        before.rows[5]["geometry"]["radius_mm"] = .9999999999999991
        before.rows[0]["length_mm"] = 22.
        after = copy.deepcopy(before)
        after.rows[5]["geometry"]["radius_mm"] = 1.
        after.rows[6]["geometry"]["radius_mm"] += 1e-12
        after.rows[6]["geometry"]["center_mm"]["y"] += 1e-12
        after.rows[0]["geometry"]["start_mm"]["y"] += 1e-12
        after.rows[0]["length_mm"] += 1e-12
        pd.plan(after.rows, [4, 5], 0, 0)
        host.verify_others(before, after, [4, 5])
        for key, path in ((4, ("geometry", "radius_mm")), (6, ("geometry", "radius_mm")),
                          (6, ("geometry", "center_mm", "y")), (0, ("geometry", "end_mm", "x")),
                          (0, ("length_mm",))):
            drift = copy.deepcopy(after)
            target = drift.rows[key]
            for name in path[:-1]:
                target = target[name]
            target[path[-1]] += 2*pd.FIXED_TOL
            with self.assertRaisesRegex(ValueError, "before_mm=.*after_mm=.*delta_mm=.*tolerance_mm="):
                host.verify_others(before, drift, [4, 5])
        after.membership["unexpected"] = 1
        with self.assertRaisesRegex(ValueError, "topology"):
            host.verify_others(before, after, [4, 5])

    def test_ambiguous_or_repeated_frame_corner(self):
        rows = sheet()
        rows[1] = rows[2]
        with self.assertRaisesRegex(ValueError, "rectangle"):
            pd.plan(rows, [4, 5], 0, 0)
        rows = sheet()
        for row in list(rows.values())[:4]:
            for p in ("start_mm", "end_mm"):
                if row["geometry"][p]["x"] > 0:
                    row["geometry"][p]["x"] = -1+pd.FIXED_TOL/2
        with self.assertRaisesRegex(ValueError, r"matches=\[0, 1\]"):
            pd.plan(rows, [4, 5], 0, 0)

    def test_shape_and_solver_drift_remain_failures(self):
        for axis in (0, 1):
            before = [[3., 0.], [10., 3.]]
            old = (7., 3.)[axis]
            after = copy.deepcopy(before)
            after[1][axis] += 1.
            pd.verify_motion(before, after, axis, old, old+1)
            after[0][1-axis] += 2*pd.TOL
            with self.assertRaisesRegex(ValueError, "off-axis.*before_mm=.*after_mm="):
                pd.verify_motion(before, after, axis, old, old+1)
        scaled = [[coord*(8/7) for coord in center] for center in before]
        with self.assertRaises(ValueError):
            pd.verify_motion(before, scaled, 0, 7, 8)
        reply = result()
        reply["point_distance"]["after_radii_mm"] = [1., .9999999999999991]
        validate_operation_result(pd.OP, reply)
        reply["point_distance"]["after_radii_mm"] = [8/7, 8/7]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(pd.OP, reply)

    def test_post_setter_failure_retains_radius_and_centers(self):
        dim = NS(SetSystemValue3=Mock(return_value=0))
        previous = NS(rows=sheet(), frame=[], membership={}, fingerprint=lambda: "expected")
        current = copy.deepcopy(previous)
        current.rows[4]["geometry"]["center_mm"]["x"] = 2.
        current.rows[5]["geometry"]["radius_mm"] = 1.012
        b = NS(axis=0, old=7., stamp=12, snapshot="expected")
        doc = NS(GetUpdateStamp=12, Extension=NS(NeedsRebuild2=0), EditRebuild3=True)
        r = dict(point_distance={})
        with patch.object(host, "_observe", side_effect=[(previous, [4, 5], dim, ("D", 7.)),
                                                         (current, [4, 5], dim, ("D", 8.))]), \
             patch.object(host, "_variant", return_value=None), patch.object(host, "_health"), \
             patch.object(host, "_check"), patch.object(host, "force_verified_edit") as force:
            with self.assertRaisesRegex(ValueError, "target hole radius changed.*index=1.*after_mm=1.012"):
                host.edit(None, doc, b, (12,), 8., Mock(), r)
        self.assertEqual(r["point_distance"]["after_radii_mm"], [1., 1.012])
        self.assertEqual(r["point_distance"]["after_mm"], [[2., 0.], [10., 3.]])
        self.assertNotIn("verified_others", r["point_distance"])
        dim.SetSystemValue3.assert_called_once()
        force.assert_not_called()

    def test_failure_before_setter(self):
        driver = NS(profile_kind="center-pair", distance_binding=NS(consumed=True))
        context = NS(documents=None, entry=None, expected_update_stamp=12)
        with patch.object(point_distances, "edit") as edit:
            r = point_distances.set_distance(context, driver, PARAM, Mock())
            self.assertFalse(r["ok"] or r["point_distance"]["may_have_changed"])
            edit.assert_not_called()
            validate_operation_result(pd.OP, r)

    def test_unknown_write_consumes_binding(self):
        b = NS(consumed=False, relation="horizontal-distance", dimension=object(), session="test",
               lease="l-abc123abc123", stamp=12, old=7)
        driver = NS(profile_kind="center-pair", distance_binding=b, dimension=b.dimension,
                    kind=b.relation, sketch_id=P["sketch_id"])
        ctx = NS(documents=Mock(), entry=Mock(), session_id="test", app=Mock(), **CTX)

        def fail(*args):
            args[-1]["point_distance"].update(attempted=True, may_have_changed=True)
            raise RuntimeError("setter failed")

        with patch.object(point_distances, "edit", side_effect=fail) as native:
            r = point_distances.set_distance(ctx, driver, PARAM, Mock())
            self.assertTrue(b.consumed and r["point_distance"]["may_have_changed"])
            self.assertFalse(point_distances.set_distance(ctx, driver, PARAM, Mock())["ok"])
            native.assert_called_once()

    def test_one_distance_setter_with_same_stamp(self):
        dim = NS(SetSystemValue3=Mock(return_value=0))
        previous = NS(rows=sheet(), frame=[], membership={}, fingerprint=lambda: "expected")
        current = copy.deepcopy(previous)
        current.rows[4]["geometry"]["center_mm"]["y"] = -1.
        b = NS(axis=1, old=3., stamp=12, snapshot="expected")
        doc = NS(GetUpdateStamp=12, Extension=NS(NeedsRebuild2=0), EditRebuild3=True)
        r = dict(point_distance={})

        def force(app, document, *, stamp, result, **kwargs):
            self.assertEqual(stamp, 12)
            document.GetUpdateStamp = 15
            result.update(force_rebuild_attempted=True, force_rebuilt=True, ordinary_update_stamp=stamp)

        observe = [(previous, [4, 5], dim, ("D", 3.))] + [(current, [4, 5], dim, ("D", 4.))]*2
        with patch.object(host, "_observe", side_effect=observe) as seen, patch.object(host, "_check"), \
             patch.object(host, "_variant", return_value=None), patch.object(host, "_health"), \
             patch.object(host, "force_verified_edit", side_effect=force) as full:
            self.assertEqual(host.edit(None, doc, b, (12,), 4., Mock(), r), 15)
        self.assertEqual(seen.call_count, 3)
        self.assertTrue(r["point_distance"]["force_rebuilt"])
        dim.SetSystemValue3.assert_called_once()
        full.assert_called_once()
        data = result()
        data["point_distance"].update(force_rebuild_attempted=True, force_rebuilt=True, ordinary_update_stamp=12)
        validate_operation_result(pd.OP, data)
        data["point_distance"]["force_rebuilt"] = False
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(pd.OP, data)

    def test_single_native_setter_and_rebuild(self):
        for code in (0, 1):
            dim = NS(SetSystemValue3=Mock(return_value=code))
            previous = NS(rows=sheet(), frame=[], membership={}, fingerprint=lambda: "expected")
            current = copy.deepcopy(previous)
            current.rows[4]["geometry"]["center_mm"]["x"] = 2.
            b = NS(axis=0, old=7., stamp=12, snapshot="expected")
            doc = NS(GetUpdateStamp=15, Extension=NS(NeedsRebuild2=0), EditRebuild3=Mock(spec=lambda: True, return_value=True))
            r = dict(point_distance={})
            with patch.object(host, "_observe", side_effect=[(previous, [4, 5], dim, ("D", 7.)),
                                                             (current, [4, 5], dim, ("D", 8.))]), \
                 patch.object(host, "_variant", return_value=None), patch.object(host, "_health"), \
                 patch.object(host, "_check"):
                if code:
                    with self.assertRaisesRegex(ValueError, "setter failed"):
                        host.edit(None, doc, b, (12,), 8., Mock(), r)
                    doc.EditRebuild3.assert_not_called()
                else:
                    self.assertEqual(host.edit(None, doc, b, (12,), 8., Mock(), r), 15)
                    doc.EditRebuild3.assert_called_once()
                    self.assertEqual(r["point_distance"]["verified_others"], 5)
            dim.SetSystemValue3.assert_called_once()
            self.assertEqual(dim.SetSystemValue3.call_args.args[0], .008)
            self.assertTrue(r["point_distance"]["may_have_changed"])


class RegistryRefresh(unittest.TestCase):
    """Exercise a real sketch registry refresh between driver capture and the CAS requests."""

    def prepare(self, relation="horizontal-distance", old=7.):
        from swcli.daemon.documents import DocumentRegistry
        from test_dimension_registry import Document

        doc = Document("Part1")
        self.now = 0.
        app = NS(GetDocuments=lambda: [doc], IsSame=lambda a, b: int(a.identity is b.identity))
        self.registry = DocumentRegistry(app, clock=lambda: self.now)
        self.entry = self.registry.register(doc)
        self.original = NS(identity=object(), GetID=42, GetSpecificFeature2=NS(identity=object()))
        sid = self.registry.register_sketch(self.entry, self.original)
        lease = self.registry.acquire_lease(self.entry, session_id="test", ttl_seconds=420)
        self.context = NS(app=app, documents=self.registry, entry=self.entry, session_id="test",
                          lease_id=lease["lease_id"], document_id=self.entry.document_id, expected_update_stamp=154)
        self.binding = NS(stamp=154, consumed=False, relation=relation, dimension=object(),
                          old=old, feature=self.original, sketch=self.original.GetSpecificFeature2)

        def dispatch(context, values, run):
            return run(app, doc, self.original, (), values, lambda: None)

        def capture(*args, bindings):
            bindings.append(self.binding)
            return dict(ok=True)

        with patch.object(point_distances, "constrain", side_effect=capture), \
             patch.object(self.registry, "describe", return_value={"update_stamp": 154}):
            result = point_distances.register(self.context, {"sketch_id": sid}, dispatch)
        self.assertTrue(result["ok"], result)
        self.token = result["dimension_id"]
        self.driver = self.registry.resolve_dimension(self.entry, self.token)
        self.current = NS(identity=self.original.identity, GetID=42,
                          GetSpecificFeature2=NS(identity=self.binding.sketch.identity))
        self.assertEqual(self.registry.register_sketch(self.entry, self.current), sid)
        self.assertIsNot(self.registry.resolve_sketch(self.entry, sid), self.binding.feature)

    def request(self, old=7., new=27.):
        def simulate(app, doc, binding, scope, value, guard, output):
            guard()
            pd.plan(sheet(), [4, 5], int(binding.relation == "vertical-distance"), value-binding.old)
            guard()
            output["point_distance"].update(attempted=True, may_have_changed=True)
            return 168

        def attach(result, *args, **kwargs):
            result.update(document=dict(active=True, modified=True, update_stamp=168))

        with patch.object(point_distances, "edit", side_effect=simulate):
            return point_distances.set_distance(self.context, self.driver,
                dict(dimension_id=self.token, from_distance_mm=old, value_mm=new), attach)

    def test_wrong_old_then_clearance_then_edit(self):
        self.prepare()
        for r, error in ((self.request(7.5, 8.), "expected fresh bound driver"),
                         (self.request(), "boundary clearance")):
            self.assertIn(error, r["error"]["message"])
            self.assertFalse(self.binding.consumed or r["point_distance"]["attempted"])
        self.assertTrue(self.request(new=8.)["ok"])
        self.assertTrue(self.binding.consumed)
        self.assertFalse(self.request(new=8.)["ok"])

    def test_vertical_refresh_and_negative(self):
        self.prepare("vertical-distance", 3.)
        self.assertIn("boundary clearance", self.request(3., 23.)["error"]["message"])
        self.assertFalse(self.binding.consumed)
        self.assertTrue(self.request(3., 4.)["ok"])

    def test_unverified_refresh(self):
        self.prepare()
        for field, new in (("identity", object()), ("GetID", 43), ("GetSpecificFeature2", NS(identity=object()))):
            with patch.object(self.current, field, new):
                r = self.request(new=8.)
                self.assertFalse(r["ok"] or r["point_distance"]["attempted"])
        for result in (0, 2, True):
            with patch.object(self.context.app, "IsSame", lambda a, b: result if a is self.original else 1):
                r = self.request(new=8.)
                self.assertFalse(r["ok"] or r["point_distance"]["attempted"])
        self.now = 421.
        r = self.request(new=8.)
        self.assertIn("expired", r["error"]["message"])
        self.assertFalse(self.binding.consumed or r["point_distance"]["attempted"])
