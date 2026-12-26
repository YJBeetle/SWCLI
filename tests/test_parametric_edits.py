import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.cli import build_parser, _typed_operation
from swcli.operation_schemas import validate_operation_request
from swcli.mcp import DaemonBridge
from swcli.parametric_edits import CURVE, ROLLBACK, VARIABLES, LOFT_SCOPE
from swcli.hosts import windows_parametric_edits as edits
from swcli.sdk._generated import DocumentOperations

CTX = dict(document_id="d-123456", expected_update_stamp=8, lease_id="l-123456789012")
CHANGE = dict(name="宽", expected='"宽"=16', value=20)
VARS = dict(configuration="A", scope="all-configurations", changes=[CHANGE])
RING_VARIABLES = dict(VARS, changes=[dict(name="bulge", expected='"bulge"= 2', value=1.5)])
FACTOR = dict(name="齿高", expected='"齿高" = 1.2 * "模数"', expected_coefficient=1.2, value=1.25)
FACTOR_PLAN = dict(VARS, changes=[FACTOR])
PLAN = dict(configuration="A", sketch="草图", segment_id=[1, 2],
            expected_xyz=['"宽"*t', 't^2', '3*t'], xyz=['"宽"*t', 't^2', '7*t'])
BEND = dict(PLAN, expected_xyz=['2.7+"宽"*t*(1-t)', '30*t', '0*t'],
            xyz=['2.7+2*"宽"*t*(1-t)', '30*t', '0*t'])
QUARTIC = dict(BEND, xyz=['2.7+"宽"*t*(1-t)*(1-t*(1-t))', '30*t', '0*t'])
TWELFTH = dict(PLAN, expected_xyz=['2.7+"bulge"*t*(1-t)*(1-t*(1-t))', '30*t', '0*t'],
               xyz=['2.7+"bulge"*t*(1-t)*(1-0.03*(4*t*(1-t))^5)', '30*t', '0*t'])
INTERVAL = dict(PLAN, xyz=PLAN["expected_xyz"], expected_range=[0, 1], parameter_range=[.25, .75])
SCOPE = dict(configuration="A", feature_name="切除-放样1", feature_index=26)
ROLL = dict(configuration="A", before_feature="草图")


class ParametricEdits(unittest.TestCase):
    def test_scale_only_one_fixed_end_bend(self):
        with patch("swcli.mcp.call_daemon", return_value={"success": True, "result": {}}) as send:
            DaemonBridge(session_id="p0").call("execute", dict(operation=CURVE, parameters=BEND, **CTX))
            self.assertEqual(send.call_args.args, (CURVE, BEND))
        validate_operation_request(CURVE, dict(BEND, expected_xyz=BEND["xyz"], xyz=BEND["expected_xyz"]), **CTX)
        for expr in ('2.7+0*"宽"*t*(1-t)', '2.7+11*"宽"*t*(1-t)', '2.7+1*"宽"*t*(1-t)',
                     '2.8+2*"宽"*t*(1-t)', '2.7+2*"长"*t*(1-t)', '2.7+2*"宽"*t*(1+t)'):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                validate_operation_request(CURVE, dict(BEND, xyz=[expr, '30*t', '0*t']), **CTX)
        for change in (dict(restore_before_feature="切除"), dict(xyz=[BEND["xyz"][0], "31*t", "0*t"])):
            with self.assertRaises(ValueError):
                validate_operation_request(CURVE, dict(BEND, **change), **CTX)

    def test_guide_scale_requires_bound_sections_and_actual_interior_change(self):
        def frame(factor):
            curve = dict(xyz=BEND["expected_xyz" if factor == 1 else "xyz"], segment_id=[1, 2],
                         parameter_range=[0., 1.], locked=[False, False], angle_range=False,
                         rotation_and_offsets=[0., 0., 0.], endpoints_m=[[.0027, 0., 0.], [.0027, .03, 0.]],
                         length_m=.04, domain_quartiles_m=[
                             [.0027+.016*factor*t*(1-t), .03*t, 0.] for t in (.2, .5, .8)])
            return dict(features=[dict(index=1, name="草图", kind="3DProfileFeature", rolled_back=False,
                                       suppressed=False, equation_curves=[curve])],
                        equations=[dict(global_variable=True, configuration_option=2,
                                        expression=CHANGE["expected"], value=16)])
        before, after = frame(1), frame(2)
        scale = edits.contract.guide_scale(BEND)
        with patch.object(edits, "bindings", return_value={1: "sections"}) as links:
            edits._guide_proof(None, None, before, BEND, scale)
            edits._guide_proof(None, None, after, BEND, scale, edited=True)
            edits._verify_curve(before, after, BEND)
            links.return_value = {}
            with self.assertRaisesRegex(ValueError, "one guided loft"):
                edits._guide_proof(None, None, before, BEND, scale)
            curve = after["features"][0]["equation_curves"][0]
            curve["domain_quartiles_m"][1][0] += .0001
            with self.assertRaisesRegex(ValueError, "profile differs"):
                edits._guide_proof(None, None, after, BEND, scale, edited=True)
            curve["domain_quartiles_m"] = before["features"][0]["equation_curves"][0]["domain_quartiles_m"]
            with self.assertRaisesRegex(ValueError, "did not move"):
                edits._verify_curve(before, after, BEND)

    def test_coefficient_input_limits(self):
        for changes in ([FACTOR, CHANGE], [dict(FACTOR, name="模数")], [dict(FACTOR, value=1.2)],
                        [dict(FACTOR, expected_coefficient=1.25)], [dict(FACTOR, expected_coefficient=True)],
                        [dict(FACTOR, expected='"齿高" = 1.2 + "模数"')],
                        [dict(FACTOR, expected='"齿高" = 1.2 * sin("模数")')],
                        [dict(FACTOR, expected='"齿高" = 1.2 * "模数" + 2mm')],
                        [dict(FACTOR, expected='"齿高" = 1.2 * "模数" = 3')]):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_operation_request(VARIABLES, dict(VARS, changes=changes), **CTX)

    def test_coefficient_dependency_and_readback(self):
        def row(expr, value):
            return dict(global_variable=True, configuration_option=2, expression=expr, value=value)
        rows = [row('"模数" = 2', 2), row(FACTOR["expected"], 2.4), row('"高" = "齿高" + 1', 3.4)]
        derived = edits._derived_values(rows, [FACTOR])
        after = [rows[0], row('"齿高" = 1.25 * "模数"', 2.5), dict(rows[2], value=3.5)]
        edits._verify(after, FACTOR)
        self.assertEqual(edits._verify_derived(after, derived), {"齿高": (2.4, 2.5), "高": (3.4, 3.5)})
        with self.assertRaises(ValueError):
            edits._verify(rows, FACTOR)
        for bad in (rows, after[:2]+rows[2:], [rows[0], row('"齿高" = 2.5', 2.5), after[2]]):
            with self.assertRaises(ValueError):
                edits._verify_derived(bad, derived)
        for bad in (rows[1:], [rows[0], dict(rows[1], value=2)],
                    [rows[0], rows[1], row('"逆" = 1 / ("齿高" - 2.5)', -10)],
                    [row('"模数" = 0', 0), dict(rows[1], value=0)]):
            with self.assertRaises(ValueError):
                edits._derived_values(bad, [FACTOR])

    def test_context_and_routes(self):
        parser = build_parser()
        for op, plan in [(VARIABLES, VARS), (VARIABLES, RING_VARIABLES), (VARIABLES, FACTOR_PLAN), (VARIABLES, dict(VARS, restore_before_feature="草图")),
                         (CURVE, PLAN), (CURVE, BEND), (CURVE, QUARTIC), (CURVE, TWELFTH), (CURVE, INTERVAL), (CURVE, dict(PLAN, restore_before_feature="草图")),
                         (LOFT_SCOPE, SCOPE), (ROLLBACK, ROLL)]:
            with self.subTest(op=op):
                validate_operation_request(op, plan, **CTX)
                for key in CTX:
                    with self.assertRaises(ValueError):
                        validate_operation_request(op, plan, **dict(CTX, **{key: None}))
                cmd = op.split(".")[1]
                parsed = parser.parse_args(["document", cmd, "--document", CTX["document_id"],
                    "--if-update-stamp", "8", "--lease", CTX["lease_id"], "--plan", json.dumps(plan)])
                self.assertEqual(_typed_operation(parsed), (op, plan, False, *CTX.values()))
                client = Mock()
                getattr(DocumentOperations(client), cmd.replace("-", "_"))(**CTX, **plan)
                client._execute.assert_called_once_with(op, plan, request_id=None, **CTX)

    def test_quartic_variable_mcp_route(self):
        with patch("swcli.mcp.call_daemon", return_value={"success": True, "result": {}}) as send:
            DaemonBridge(session_id="p0").call("execute", dict(operation=VARIABLES, parameters=RING_VARIABLES, **CTX))
            self.assertEqual(send.call_args.args, (VARIABLES, RING_VARIABLES))

    def test_twelfth_mcp_route(self):
        with patch("swcli.mcp.call_daemon", return_value={"success": True, "result": {}}) as send:
            DaemonBridge(session_id="p0").call("execute", dict(operation=CURVE, parameters=TWELFTH, **CTX))
            self.assertEqual(send.call_args.args, (CURVE, TWELFTH))

    def test_quartic_mcp_route(self):
        with patch("swcli.mcp.call_daemon", return_value={"success": True, "result": {}}) as send:
            DaemonBridge(session_id="p0").call("execute", dict(operation=CURVE, parameters=QUARTIC, **CTX))
            self.assertEqual(send.call_args.args, (CURVE, QUARTIC))

    def test_verify_loft_scope_route(self):
        with patch("swcli.mcp.call_daemon", return_value={"success": True, "result": {}}) as send:
            DaemonBridge(session_id="p0").call("execute", dict(operation=LOFT_SCOPE, parameters=SCOPE, **CTX))
            self.assertEqual(send.call_args.args, (LOFT_SCOPE, SCOPE))
        for change in (dict(feature_index=False), dict(feature_index=-1), dict(feature_name=""),
                       dict(auto_select=True), dict(restore_before_feature="切除-放样1")):
            with self.assertRaises(ValueError):
                validate_operation_request(LOFT_SCOPE, dict(SCOPE, **change), **CTX)

    def test_optional_rollback_boundary(self):
        for op, plan in ((VARIABLES, VARS), (VARIABLES, FACTOR_PLAN), (CURVE, PLAN)):
            args = dict(plan, restore_before_feature="草图")
            with patch("swcli.mcp.call_daemon", return_value={"success": True, "result": {}}) as send:
                DaemonBridge(session_id="p0").call("execute", dict(operation=op, parameters=args, **CTX))
                self.assertEqual(send.call_args.args, (op, args))
            for name in ("", True, None, 1):
                with self.assertRaises(ValueError):
                    validate_operation_request(op, dict(plan, restore_before_feature=name), **CTX)
        with self.assertRaises(ValueError):
            validate_operation_request(ROLLBACK, dict(ROLL, restore_before_feature="草图"), **CTX)

    def test_roll_to_end_preserves_first_failure_and_checks_restoration(self):
        for op, params, method in ((VARIABLES, VARS, "_variable_curve_preflight"), (CURVE, PLAN, "_set_curve")):
            for failure in ("preflight", "restore", "changed_tree", "switch"):
                with self.subTest(operation=op, failure=failure):
                    fm = Mock()
                    fm.EditRollback.side_effect = [True, failure != "restore"]
                    doc = SimpleNamespace(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                        SketchManager=SimpleNamespace(ActiveSketch=None), SelectionManager=Mock(),
                        FeatureManager=fm, GetEquationMgr=SimpleNamespace(GetDisabledEquationCount=0, LinkToFile=False))
                    doc.SelectionManager.GetSelectedObjectCount2.return_value = 0
                    entry = SimpleNamespace(document=doc)
                    ctx = SimpleNamespace(app=object(), documents=Mock(), operation=op,
                                          entry=entry, session_id="p0", **CTX)
                    ctx.documents.resolve.return_value = entry
                    ctx.documents.active_lease.return_value = dict(lease_id=ctx.lease_id, session_id=ctx.session_id)
                    feature = dict(name="草图", kind="3DProfileFeature", index=0, rolled_back=True, suppressed=False)
                    row = dict(expression=CHANGE["expected"], value=16, global_variable=True, configuration_option=2)
                    start = dict(configuration="A", update_stamp=8, first_rolled_back_index=0,
                                 scope="rolled_back", features=[feature], equations=[row])
                    end = dict(start, scope="tree_end", first_rolled_back_index=None,
                               features=[dict(feature, rolled_back=False)])
                    restored = dict(start, features=[dict(feature, suppressed=True)]) if failure == "changed_tree" else start
                    replies = [dict(ok=True, parametric=f, diagnostics=dict(truncated=False))
                               for f in (start, end, restored)]

                    def fail(*args, **kwargs):
                        if failure == "switch":
                            ctx.documents.is_active.return_value = False
                        raise ValueError("blocked at tree end")

                    with patch.object(edits, "state", return_value=("A", 8, False)), patch.object(
                            edits, "diagnose_active_windows_document", side_effect=replies), patch.object(
                            edits, method, side_effect=fail):
                        result = edits.edit(ctx, dict(params, restore_before_feature="草图"))
                    self.assertFalse(result["ok"])
                    self.assertTrue(result["may_have_changed"])
                    self.assertEqual(result["completed"], ["roll-to-end"])
                    self.assertEqual(result["error"]["message"], "blocked at tree end")
                    self.assertEqual(result["restored"], failure == "preflight")
                    self.assertEqual(bool(result["cleanup_errors"]), failure != "preflight")
                    self.assertEqual(fm.EditRollback.call_count, 1 if failure == "switch" else 2)

    def test_bad_variable_batches(self):
        for change in [dict(expected='"宽"=2*m'), dict(name="长"), dict(value=True),
                       dict(value=float("inf")), dict(value=16), dict(value=1e11), dict(extra=True)]:
            with self.assertRaises(ValueError):
                validate_operation_request(VARIABLES, dict(VARS, changes=[dict(CHANGE, **change)]), **CTX)
        for plan in [dict(VARS, changes=[]), dict(VARS, changes=[CHANGE, CHANGE]),
                     dict(VARS, scope="current")]:
            with self.assertRaises(ValueError):
                validate_operation_request(VARIABLES, plan, **CTX)

    def test_interval_contract(self):
        with patch("swcli.mcp.call_daemon", return_value={"success": True, "result": {}}) as send:
            DaemonBridge(session_id="p0").call("execute", dict(operation=CURVE, parameters=INTERVAL, **CTX))
            self.assertEqual(send.call_args.args, (CURVE, INTERVAL))
        for key in ("expected_range", "parameter_range"):
            for value in ([0, 0], [.5, .25], [-1, 1], [0, 2], [0], [False, 1], None):
                with self.assertRaises(ValueError):
                    validate_operation_request(CURVE, dict(INTERVAL, **{key: value}), **CTX)
            incomplete = INTERVAL.copy()
            del incomplete[key]
            with self.assertRaises(ValueError):
                validate_operation_request(CURVE, incomplete, **CTX)
        for kwargs in (dict(restore_before_feature="草图"), dict(xyz=PLAN["xyz"]), dict(parameter_range=[0, 1])):
            with self.assertRaises(ValueError):
                validate_operation_request(CURVE, dict(INTERVAL, **kwargs), **CTX)

    def test_interval_geometry(self):
        def frame(lo, hi, width=16):
            curve = dict(segment_id=[1, 2], xyz=INTERVAL["xyz"], parameter_range=[lo, hi],
                         rotation_and_offsets=[0, 0, 0], locked=[False, False], angle_range=False,
                         endpoints_m=[[width*t/1000, t*t/1000, .003*t] for t in (lo, hi)], length_m=.01)
            return dict(features=[dict(name="草图", kind="3DProfileFeature", equation_curves=[curve])],
                        equations=[dict(expression=CHANGE["expected"], value=width, global_variable=True,
                                        configuration_option=2)])
        before, after = frame(0, 1), frame(.25, .75)
        old = edits._curve(before, INTERVAL)
        edits._range_preflight(before, INTERVAL, old)
        edits._verify_curve(before, after, INTERVAL)
        edits._verify_curve(after, before, dict(INTERVAL, expected_range=[.25, .75], parameter_range=[0, 1]))
        edits._verify_direct_links(after, frame(.25, .75, 20), [CHANGE])
        with self.assertRaises(ValueError):
            edits._verify_direct_links(after, after, [CHANGE])
        with self.assertRaises(ValueError):
            edits._verify_curve(before, before, INTERVAL)
        after["features"][0]["equation_curves"][0]["endpoints_m"][0][1] += .001
        with self.assertRaises(ValueError):
            edits._verify_curve(before, after, INTERVAL)
        before["features"].append(dict(kind="BlendCut"))
        with self.assertRaisesRegex(ValueError, "downstream"):
            edits._range_preflight(before, INTERVAL, old)
        for expr in ("sin(t)", '"missing"*t', "3*t+1"):
            with self.assertRaises(ValueError):
                edits._range_points(dict(xyz=[expr, "0*t", "1*t"]), [], [0, 1])

    def test_bad_curve_plans(self):
        for change in [dict(segment_id=[1]), dict(segment_id=[False, 2]), dict(xyz=PLAN["expected_xyz"]),
                       dict(xyz=["0*t", "t^2", "3*t"]), dict(xyz=PLAN["xyz"][:2]+["x*t"])]:
            with self.assertRaises(ValueError):
                validate_operation_request(CURVE, dict(PLAN, **change), **CTX)

    def test_all_rows_checked_before_put(self):
        manager = Mock()
        manager.LinkToFile = False
        manager.GetDisabledEquationCount = 0
        manager._oleobj_.InvokeTypes.return_value = False
        doc = SimpleNamespace(GetEquationMgr=manager)
        before = dict(update_stamp=8, features=[], equations=[dict(index=0, global_variable=True,
                      expression=CHANGE["expected"], value=16, configuration_option=2)])
        result = dict(attempted=False, completed=[])
        with self.assertRaises(ValueError):
            edits._set_variables(doc, [CHANGE, dict(name="长", expected='"长"=1', value=2)],
                                 before, Mock(), result)
        self.assertFalse(result["attempted"])
        self.assertFalse(any(c.args[2] == 4 for c in manager._oleobj_.InvokeTypes.call_args_list))

    def test_bad_scope_and_drift(self):
        for override in [dict(value=8), dict(configuration_option=1), dict(global_variable=False),
                         dict(expression='"宽" =16')]:
            row = dict(value=16, expression=CHANGE["expected"], configuration_option=2, global_variable=True)
            with self.assertRaises(ValueError):
                edits._checked([dict(row, **override)], CHANGE)

    def test_legacy_setter_rechecks_same_count_selection_before_write_and_cleanup(self):
        for swap in ("feature", "segment", "cleanup", None):
            with self.subTest(swap=swap):
                selected = []
                other = object()
                old = dict(xyz=PLAN["expected_xyz"])
                segment = SimpleNamespace(GetType=3, _oleobj_=Mock())
                spline = segment._oleobj_.QueryInterface.return_value
                spline.InvokeTypes.return_value = True
                sketch = SimpleNamespace(_oleobj_=object(), GetSketchSegments=[segment])
                feature = SimpleNamespace(GetSpecificFeature2=sketch)
                manager = SimpleNamespace(ActiveSketch=None)
                selection = SimpleNamespace(GetSelectedObjectCount2=lambda _: len(selected),
                                            GetSelectedObjectType3=lambda *_: selected[0][0],
                                            GetSelectedObject6=lambda *_: selected[0][1],
                                            GetSelectedObjectMark=lambda _: 0)

                def select(kind, obj):
                    selected[:] = [(kind, obj)]
                    return True

                def guard(stamp, *, idle=True):
                    if not idle and (stamp, swap) in ((8, "feature"), (9, "segment")):
                        select(selected[0][0], other)

                def exit_sketch(_):
                    manager.ActiveSketch = None
                    if swap == "cleanup":
                        select(9, other)
                    elif swap is None:
                        selected.clear()

                feature.Select2 = lambda *_: select(9, feature)
                segment.Select4 = lambda *_: select(10, segment)
                manager.Insert3DSketch = exit_sketch
                doc = SimpleNamespace(FeatureByName=lambda _: feature, SketchManager=manager,
                                      SelectionManager=selection, ClearSelection2=lambda _: selected.clear(),
                                      EditSketch=lambda: setattr(manager, "ActiveSketch", sketch))
                result = dict(completed=[], cleanup_errors=[])

                def send():
                    edits._set_curve(doc, PLAN, dict(update_stamp=8), guard, result,
                                     app=SimpleNamespace(IsSame=lambda a, b: int(a is b)))

                with patch.dict("sys.modules", pythoncom=Mock()), patch.object(edits, "_curve", return_value=old), \
                        patch.object(edits, "_free_endpoints"), patch.object(edits, "_null_dispatch"), \
                        patch.object(edits, "state", return_value=("A", 9, True)), \
                        patch.object(edits, "spline_parameters", return_value=old):
                    if swap:
                        with self.assertRaisesRegex(ValueError, "cleanup|selection"):
                            send()
                        self.assertIs(selected[0][1], other)
                        self.assertIn("selection", result["cleanup_errors"][0])
                    else:
                        send()
                        self.assertEqual(selected, [])
                        self.assertFalse(result["cleanup_errors"])
                self.assertIsNone(manager.ActiveSketch)
                self.assertTrue(result["may_have_changed"])
                self.assertEqual(spline.InvokeTypes.call_count, int(swap in ("cleanup", None)))

    def test_curve_cleanup_respects_sketch_ownership(self):
        for scenario in ("select_failed", "other_opened", "edit_raised", "foreign", "residual"):
            with self.subTest(scenario=scenario):
                sketch = SimpleNamespace(_oleobj_=object())
                manager = SimpleNamespace(ActiveSketch=None)
                manager.Insert3DSketch = Mock(side_effect=lambda _: setattr(manager, "ActiveSketch", None))
                feature = SimpleNamespace(GetSpecificFeature2=sketch)
                doc = SimpleNamespace(FeatureByName=lambda _: feature, SketchManager=manager,
                                      SelectionManager=Mock(), ClearSelection2=Mock())
                doc.SelectionManager.GetSelectedObjectCount2.return_value = int(scenario != "select_failed")
                doc.SelectionManager.GetSelectedObjectType3.return_value = 9
                doc.SelectionManager.GetSelectedObjectMark.return_value = 0
                doc.SelectionManager.GetSelectedObject6.return_value = feature
                if scenario != "residual":
                    doc.ClearSelection2.side_effect = lambda _: setattr(
                        doc.SelectionManager.GetSelectedObjectCount2, "return_value", 0)

                def select(*args):
                    if scenario == "other_opened":
                        manager.ActiveSketch = sketch
                    return scenario != "select_failed"

                def open_sketch():
                    manager.ActiveSketch = (SimpleNamespace(_oleobj_=object()) if scenario == "foreign"
                                            else sketch)
                    raise RuntimeError("edit interrupted")

                feature.Select2 = select
                doc.EditSketch = open_sketch
                result = dict(cleanup_errors=[])
                expected = {"select_failed": "sketch selection failed",
                            "other_opened": "sketch opened during selection"}.get(scenario, "edit interrupted")
                with patch.dict("sys.modules", pythoncom=Mock()), patch.object(
                        edits, "_curve", return_value={"xyz": PLAN["expected_xyz"]}), patch.object(
                        edits, "_free_endpoints"), self.assertRaisesRegex((ValueError, RuntimeError), expected):
                    edits._set_curve(doc, PLAN, dict(update_stamp=8), Mock(), result,
                                     app=SimpleNamespace(IsSame=lambda a, b: int(a is b)))
                owned = scenario in ("edit_raised", "residual")
                self.assertEqual(manager.Insert3DSketch.call_count, int(owned))
                self.assertEqual(doc.ClearSelection2.call_count, int(owned))
                self.assertEqual(bool(result["cleanup_errors"]), scenario in ("foreign", "other_opened", "residual"))
                if scenario in ("other_opened", "foreign"):
                    self.assertIsNotNone(manager.ActiveSketch)

    def test_restore_on_failed_rebuild(self):
        for restore, observe in ((True, True), (False, True), (True, False)):
            fm = Mock()
            fm.EditRollback.side_effect = [True, restore]
            doc = SimpleNamespace(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                  SketchManager=SimpleNamespace(ActiveSketch=None), SelectionManager=Mock(),
                  FeatureManager=fm, ForceRebuild3=Mock(return_value=False))
            doc.SelectionManager.GetSelectedObjectCount2.return_value = 0
            entry = SimpleNamespace(document=doc)
            ctx = SimpleNamespace(app=object(), documents=Mock(), operation=ROLLBACK,
                                  entry=entry, session_id="session", **CTX)
            ctx.documents.resolve.return_value = entry
            ctx.documents.active_lease.return_value = dict(lease_id=ctx.lease_id, session_id=ctx.session_id)
            frame = dict(configuration="A", update_stamp=8, first_rolled_back_index=0,
                         features=[dict(name="草图", rolled_back=True)])
            issues = [{"name": "阵列", "code": 71, "severity": "error"}]

            def inspect(**kwargs):
                if kwargs.get("parametric"):
                    return dict(ok=True, parametric=frame, diagnostics=dict(truncated=False))
                self.assertEqual(fm.EditRollback.call_count, 1)
                if not observe:
                    raise RuntimeError("cannot inspect broken feature")
                return dict(ok=True, diagnostics=dict(issues=issues), needs_rebuild=1)

            with patch.object(edits, "state", return_value=("A", 8, False)), patch.object(
                    edits, "diagnose_active_windows_document", side_effect=inspect):
                result = edits.edit(ctx, ROLL)
            if observe:
                self.assertEqual(result["diagnostics"]["issues"], issues)
                self.assertEqual(result["needs_rebuild"], 1)
            else:
                self.assertNotIn("diagnostics", result)
            self.assertFalse(result["ok"])
            self.assertIn("forced rebuild failed", result["error"]["message"])
            self.assertEqual(result["restored"], restore)
            self.assertEqual(bool(result["cleanup_errors"]), not restore)
            self.assertTrue(result["may_have_changed"])
            self.assertEqual(fm.EditRollback.call_count, 2)
            doc.ForceRebuild3.assert_called_once_with(False)

    def test_zero_slope_endpoint_direction_and_scale_for_both_edit_paths(self):
        def frame(expr, end, start=0.):
            curve = dict(xyz=[expr, y, "0*t"], segment_id=[1, 2], parameter_range=[0., 1.],
                         rotation_and_offsets=[0., 0., 0.], locked=[False, False], angle_range=False,
                         endpoints_m=[[start, 0., 0.], [end, height, 0.]], length_m=abs(height))
            row = dict(global_variable=True, expression='"宽"=0', value=0., configuration_option=2)
            return dict(features=[dict(name="草图", equation_curves=[curve])], equations=[row])

        for y, height, scale in (("20*t", .020, .001), ("-20*t", -.200, .01), ("t^2", .0254, .0254)):
            for target in (5, -5):
                with self.subTest(y=y, target=target):
                    doc = SimpleNamespace(GetUserUnit=Mock(return_value=SimpleNamespace(
                        _oleobj_=object(), GetConversionFactor=1 / scale)))
                    plan = dict(PLAN, expected_xyz=["0*t", y, "0*t"], xyz=[f"{target}*t", y, "0*t"])
                    change = dict(CHANGE, expected='"宽"=0', value=target)
                    validate_operation_request(CURVE, plan, **CTX)
                    validate_operation_request(VARIABLES, dict(VARS, changes=[change]), **CTX)
                    for factor, start in ((1, 0.), (-1, 0.), (-1.4, 0.), (1.4, 0.), (1, .001)):
                        end = factor * target * scale
                        for verify, old, new, request in (
                            (edits._verify_curve, "0*t", f"{target}*t", plan),
                            (edits._verify_direct_links, '"宽"*t', '"宽"*t', [change]),
                        ):
                            args = frame(old, 0.), frame(new, end, start), request
                            if factor == 1 and not start:
                                verify(*args, doc=doc)
                            else:
                                with self.assertRaisesRegex(ValueError, "endpoint"):
                                    verify(*args, doc=doc)
                    if y == "t^2":
                        doc.GetUserUnit.assert_called_with(0)
                        doc.GetUserUnit.return_value.GetConversionFactor = float("nan")
                        with self.assertRaisesRegex(ValueError, "length unit"):
                            edits._verify_curve(frame("0*t", 0.), frame(f"{target}*t", target * scale),
                                                plan, doc=doc)
                    else:
                        doc.GetUserUnit.assert_not_called()

    def test_linked_curve_staleness(self):
        def frame(x):
            curve = dict(xyz=['"宽"*t', 't^2', '3*t'], parameter_range=[0., 1.], angle_range=False,
                         rotation_and_offsets=[0., 0., 0.], segment_id=[1, 2],
                         endpoints_m=[[0., 0., 0.], [x, .001, .003]])
            row = dict(index=0, global_variable=True, expression=CHANGE["expected"], value=16,
                       configuration_option=2)
            return dict(features=[dict(name="3D", equation_curves=[curve])], equations=[row])
        edits._verify_direct_links(frame(.016), frame(.020), [CHANGE])
        for x in (.016, .017, -.020):
            with self.assertRaises(ValueError):
                edits._verify_direct_links(frame(.016), frame(x), [CHANGE])

    def test_variable_dependencies_include_transitive_and_cyclic_references(self):
        curve = dict(xyz=['"二级"*t', '0', '0'], locked=[False, False])
        frame = dict(features=[dict(name="引导", equation_curves=[curve])],
                     equations=[dict(expression=e) for e in
                                ('"二级" = "一级"', '"一级" = "宽" + "二级"')])
        with patch.object(edits, "_free_endpoints") as check:
            edits._variable_curve_preflight(Mock(), frame, [dict(name="宽度")])
            check.assert_not_called()
            edits._variable_curve_preflight(Mock(), frame, [CHANGE])
            check.assert_called_once()
        curve["locked"][0] = True
        with self.assertRaisesRegex(ValueError, "locked dependent"):
            edits._variable_curve_preflight(Mock(), frame, [CHANGE])

    def test_derived_value_and_formula_readback_is_order_independent(self):
        def row(expression, value):
            return dict(global_variable=True, expression=expression, value=value, configuration_option=2)
        rows = [row('"span" = "middle" + 2', 34), row(CHANGE["expected"], 16),
                row('"middle" = "宽" * 2', 32), row('"half" = "span" / 2', 17),
                row('"minus" = "half" - 1', 16), row('"constant" = "宽" * 0', 0),
                row('"unrelated" = "外部" / 0', 0)]
        derived = edits._derived_values(rows, [CHANGE])
        after = [dict(r, value=v) for r, v in zip(rows, [42, 20, 40, 21, 20, 0, 0])]
        self.assertEqual(edits._verify_derived(list(reversed(after)), derived), {
            "middle": (32, 40), "span": (34, 42), "half": (17, 21), "minus": (16, 20)})
        for bad in (after[1:], after + [after[0]], [rows[0]] + after[1:],
                    [dict(after[0], expression='"span" = 42')] + after[1:],
                    [dict(after[0], configuration_option=1)] + after[1:]):
            with self.assertRaises(ValueError):
                edits._verify_derived(bad, derived)
        for bad in (row('"v" = "宽" / 0', 1), row('"v" = "宽" * 1e999', 1),
                    row('"v" = "宽" - 1', 123), rows[0]):
            with self.assertRaises(ValueError):
                edits._derived_values(rows + [bad], [CHANGE])

    def test_two_input_chain_rejects_intermediate_division_before_any_write(self):
        other = dict(name="长", expected='"长"=20', value=22)
        rows = [dict(expression=expr, value=value, global_variable=True, configuration_option=2)
                for expr, value in [('"比例"="长"/"差"', 5), ('"差"="长"-"宽"', 4),
                                    (CHANGE["expected"], 16), (other["expected"], 20)]]
        manager = SimpleNamespace(GetDisabledEquationCount=0, LinkToFile=False, _oleobj_=Mock())
        result = dict(attempted=False, completed=[])
        with self.assertRaisesRegex(ValueError, "invalid derived operand"):
            edits._set_variables(SimpleNamespace(GetEquationMgr=manager), [CHANGE, other],
                                 dict(equations=rows, features=[], update_stamp=8), Mock(), result)
        manager._oleobj_.InvokeTypes.assert_not_called()
        self.assertFalse(result["attempted"])
        derived = edits._derived_values(rows, [other, CHANGE])
        self.assertEqual({k: v for k, (_, v) in derived.items()}, {"差": 2, "比例": 11})

    def test_integer_and_float_requests_check_the_same_binary64_prefix(self):
        product = "*".join(['"A"'] * 6)
        rows = [dict(expression=f'"{key}"={v}', value=float(v), configuration_option=2, global_variable=True)
                for key, v in zip("ABC", (2, 2, 0))]
        rows.append(dict(expression=f'"D"=1/({product}+"B"-{product}+"C")', value=.5,
                         configuration_option=2, global_variable=True))
        for number in (int, float):
            with self.subTest(number=number):
                changes = [dict(name=key, expected=rows["ABC".index(key)]["expression"], value=number(v))
                           for key, v in (("B", 1), ("A", 512), ("C", 8))]
                data = validate_operation_request(VARIABLES, dict(VARS, changes=changes), **CTX)
                manager = SimpleNamespace(GetDisabledEquationCount=0, LinkToFile=False, _oleobj_=Mock())
                result = dict(attempted=False, completed=[])
                # 512**6 + 1 rounds to 512**6 before subtraction, while C is still zero.
                with self.assertRaisesRegex(ValueError, "invalid derived operand"):
                    edits._set_variables(SimpleNamespace(GetEquationMgr=manager), data["changes"],
                                         dict(equations=rows, features=[], update_stamp=8), Mock(), result)
                manager._oleobj_.InvokeTypes.assert_not_called()
                self.assertFalse(result["attempted"])
                b, a, c = data["changes"]
                self.assertEqual(edits._derived_values(rows, [b, c, a])["D"][1], 1 / 8)

    def test_compound_arithmetic_preserves_precedence_and_operand_order(self):
        def row(expression, value):
            return dict(global_variable=True, expression=expression, value=value, configuration_option=2)
        rows = [row(CHANGE["expected"], 16), row('"齿高"=1.25*"宽"', 20),
                row('"差" = 50 - 2 * ("齿高" - 1)', 12), row('"比"=48/"差"/2', 2),
                row('"复用"="宽" + "宽" * -1e-1', 14.4)]
        result = edits._derived_values(rows, [CHANGE])
        self.assertEqual({name: target for name, (_, target) in result.items()},
                         {"齿高": 25, "差": 2, "比": 12, "复用": 18})
        for expr in ('1/("宽"-20)', '("宽"*1e308)/1e308', '1e999*"宽"'):
            with self.assertRaises(ValueError):
                edits._derived_values(rows + [row('"错误"='+expr, -0.25)], [CHANGE])
        for expr in ('cos("宽")', '"宽"+2mm', '("宽"', '"宽")', '"宽"+', '"宽"**2',
                     '"宽" "宽"', '2("宽")', '"宽".real', '"宽"+__import__("sys")'):
            self.assertIsNone(edits._formula('"拒绝"='+expr))

    def test_nested_denominator_checks_intermediate_batch_state(self):
        rows = [dict(global_variable=True, expression=e, value=v, configuration_option=2)
                for e, v in [(CHANGE["expected"], 16), ('"长"=20', 20),
                             ('"比"=1.25 * 32 / ("长" - "宽")', 10)]]
        other = dict(name="长", expected='"长"=20', value=22)
        with self.assertRaisesRegex(ValueError, "invalid derived operand"):
            edits._derived_values(rows, [CHANGE, other])
        self.assertEqual(edits._derived_values(rows, [other, CHANGE])["比"][1], 20)

    def test_diamond_and_independent_branch_are_checked_once(self):
        rows = [dict(expression=expr, value=value, global_variable=True, configuration_option=2)
                for expr, value in [('"总"="左"+"右"', 64), ('"左"="宽"*"倍"', 48),
                                    ('"右"="宽"+"偏移"', 16), ('"偏移"="倍"-3', 0),
                                    ('"倍"=3', 3), (CHANGE["expected"], 16)]]
        derived = edits._derived_values(rows, [CHANGE])
        after = [dict(r, value=v) for r, v in zip(rows, [80, 60, 20, 0, 3, 20])]
        self.assertEqual(edits._verify_derived(after, derived),
                         {"总": (64, 80), "左": (48, 60), "右": (16, 20)})
        for expr in ('"倍"="总"+1', '"倍"="不存在"+1', '"倍"=3mm'):
            with self.assertRaises(ValueError):
                edits._derived_values(rows[:4] + [dict(rows[4], expression=expr), rows[5]], [CHANGE])
        with self.assertRaises(ValueError):
            edits._verify_derived(after[:4] + [dict(after[4], value=4)], derived)

    def test_derived_variable_must_propagate_to_curve(self):
        def frame(x):
            curve = dict(xyz=['"span"*t', '0', '0'], parameter_range=[0., 1.], angle_range=False,
                         rotation_and_offsets=[0., 0., 0.], segment_id=[1, 2],
                         endpoints_m=[[0., 0., 0.], [x, 0., 0.]])
            return dict(features=[dict(name="3D", equation_curves=[curve])])
        values = {"span": (20, 24)}
        edits._verify_direct_links(frame(.020), frame(.024), [], values)
        for stale in (.020, .021):
            with self.assertRaises(ValueError):
                edits._verify_direct_links(frame(.020), frame(stale), [], values)

    def test_suppressed_guide_preflight_does_not_activate_or_write(self):
        doc = Mock()
        sketch = SimpleNamespace(GetSketchSegments=None)
        doc.FeatureByName.return_value = SimpleNamespace(IsSuppressed=True, GetTypeName2="3DProfileFeature",
                                                         GetSpecificFeature2=sketch)
        frame = dict(features=[dict(name="引导", kind="3DProfileFeature", suppressed=True)],
                     equations=[dict(expression='"span" = "宽" * 2')])
        with self.assertRaisesRegex(ValueError, "unavailable 3D sketch segments"):
            edits._variable_curve_preflight(doc, frame, [CHANGE])
        curve = dict(xyz=['"span"*t', '0', '0'], locked=[False, False])
        with patch.object(edits, "equation_curves", return_value=[curve]), patch.object(
                edits, "_free_endpoints", side_effect=ValueError("fixed")) as check:
            edits._variable_curve_preflight(doc, frame, [dict(name="无关")])
            check.assert_not_called()
            with self.assertRaisesRegex(ValueError, "fixed"):
                edits._variable_curve_preflight(doc, frame, [CHANGE])
            check.assert_called_once_with(sketch, curve)
        doc.ShowConfiguration2.assert_not_called()
        doc.EditUnsuppress2.assert_not_called()

    def test_free_curve_endpoints_require_two_distinct_unconstrained_points(self):
        def point(x, count=0):
            return SimpleNamespace(_oleobj_=object(), X=x, Y=0., Z=0., GetRelationsCount=count)

        curve = dict(endpoints_m=[[0., 0., 0.], [.01, 0., 0.]])
        sketch = SimpleNamespace(GetSketchPoints2=[point(.01), point(0.)])
        edits._free_endpoints(sketch, curve)
        for raw in (None, [], [point(.01)], [point(.01), point(.01)],
                    [point(0.), point(.02)], [point(0.), point(float("nan"))]):
            sketch.GetSketchPoints2 = raw
            with self.assertRaises(ValueError):
                edits._free_endpoints(sketch, curve)
        for count in (False, 1, -1, None):
            sketch.GetSketchPoints2 = [point(0.), point(.01, count)]
            with self.assertRaisesRegex(ValueError, "constrained or unreadable"):
                edits._free_endpoints(sketch, curve)

    def test_fixed_endpoint_guide_requires_interior_motion(self):
        def frame(x, end=.0027):
            curve = dict(xyz=['2.7+"宽"*t*(1-t)', '30*t', '0*t'], parameter_range=[0., 1.],
                         angle_range=False, rotation_and_offsets=[0., 0., 0.], segment_id=[1, 2],
                         endpoints_m=[[.0027, 0., 0.], [end, .03, 0.]],
                         domain_quartiles_m=[[.0027 + (x - .0027) * 4 * t * (1 - t), .03 * t, 0.]
                                             for t in (.2, .5, .8)])
            row = dict(index=0, global_variable=True, expression=CHANGE["expected"], value=16,
                       configuration_option=2)
            return dict(features=[dict(name="引导", equation_curves=[curve])], equations=[row])

        before = frame(.0067)
        edits._verify_direct_links(before, frame(.0077), [CHANGE])
        missing = frame(.0077)
        del missing["features"][0]["equation_curves"][0]["domain_quartiles_m"]
        distorted = frame(.0077)
        distorted["features"][0]["equation_curves"][0]["domain_quartiles_m"][2][0] += .0001
        reordered = frame(.0077)
        reordered["features"][0]["equation_curves"][0]["domain_quartiles_m"].reverse()
        rotated = frame(.0077)
        rotated["features"][0]["equation_curves"][0]["rotation_and_offsets"][0] = 1.
        collapsed = frame(.0077)
        collapsed["features"][0]["equation_curves"][0]["endpoints_m"][1][1] = 0.
        for invalid in (frame(.0067), frame(.0077, .003), frame(.007), missing, distorted, reordered,
                        rotated, collapsed):
            with self.assertRaises(ValueError):
                edits._verify_direct_links(before, invalid, [CHANGE])

    def test_mid_batch_failure_keeps_first_write(self):
        manager = Mock()
        manager.LinkToFile = False
        manager.GetDisabledEquationCount = 0
        manager._oleobj_.InvokeTypes.return_value = False
        doc = SimpleNamespace(GetEquationMgr=manager)
        changes = [CHANGE, dict(name="长", expected='"长"=1', value=2)]
        rows = [dict(index=i, global_variable=True, expression=c["expected"], value=v,
                     configuration_option=2) for i, (c, v) in enumerate(zip(changes, (16, 1)))]
        later = [dict(rows[0], expression='"宽"=20', value=20), rows[1]]
        result = dict(attempted=False, completed=[])
        guard = Mock(side_effect=[None, ValueError("lease expired")])
        with patch.object(edits, "equations", side_effect=[rows, later, later]), patch.object(
                edits, "state", return_value=("A", 9, True)), self.assertRaisesRegex(ValueError, "expired"):
            edits._set_variables(doc, changes, dict(equations=rows, features=[], update_stamp=8), guard, result)
        self.assertEqual(result["completed"], ["宽"])
        self.assertTrue(result["may_have_changed"])
        self.assertEqual(sum(c.args[2] == 4 for c in manager._oleobj_.InvokeTypes.call_args_list), 1)

    def test_disabled_or_ambiguous_equation_inventory(self):
        for count in (True, False, -1, 1, None):
            with self.assertRaises(ValueError):
                edits._enabled(SimpleNamespace(GetDisabledEquationCount=count, LinkToFile=False))
        with self.assertRaises(ValueError):
            edits._enabled(SimpleNamespace(GetDisabledEquationCount=0, LinkToFile=True))
