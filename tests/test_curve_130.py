import math
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from scripts.ci import recover_curve_130 as recover, verify_curve_130 as stage
from swcli import equation_curve as curve
from swcli.hosts import windows_equation_curve as host, windows_parametric_edits as edits
from swcli.operation_schemas import validate_operation_request
from swcli.parametric_chamfer_replies import validate_reply
from swcli.parametric_edits import CURVE
import test_parametric_flange_api as api


PLAN = dict(configuration="A", sketch="草图", segment_id=[1, 2], expected_xyz=stage.INITIAL,
            xyz=stage.UPDATED, expected_range=[0, 1], parameter_range=[0, 1],
            expected_locked=[False, False], locked=[False, False])


def validate(**changes):
    return validate_operation_request(CURVE, dict(PLAN, **changes), **api.CTX)


def sample(plan=PLAN, edited=True):
    result = api.success_receipts()[0][2]
    frame = result["parametric"]
    frame["equations"][0].update(expression='"rise"=3', value=3)
    row = frame["features"][0]
    row.update(index=0, name=plan["sketch"])
    item, = row["equation_curves"]
    item.update(xyz=plan["xyz" if edited else "expected_xyz"],
                locked=plan["locked" if edited else "expected_locked"],
                parameter_range=plan["parameter_range" if edited else "expected_range"])
    equation = curve.Equation(item["xyz"], item["parameter_range"], frame["equations"])
    item.update(endpoints_m=equation.ends, domain_quartiles_m=equation.stations[4:16:4])
    return result


class CurveTests(unittest.TestCase):
    def test_transport_and_replies(self):
        for plan in (PLAN, dict(PLAN, xyz=stage.INITIAL, parameter_range=[-.01, 1]),
                     dict(PLAN, xyz=stage.INITIAL, locked=[True, False])):
            validate(**plan)
            result = sample(plan)
            api.ParametricFlangeApiTests().call_all(CURVE, plan, dict(return_value=api.response(result)), result)

    def test_forged_success(self):
        request = dict(api.CTX, request_id=api.REQUEST, session_id=api.SESSION, parameters=PLAN)
        for field, value in (("locked", [True, True]), ("segment_id", [2, 3]), ("xyz", stage.INITIAL),
                             ("parameter_range", [-.01, 1]), ("domain_quartiles_m", [[0., 0., 0.]]*3)):
            reply = sample()
            reply["parametric"]["features"][0]["equation_curves"][0][field] = value
            with self.assertRaises(ValueError):
                validate_reply(CURVE, api.response(reply), request)

    def test_refuse_invalid_intent(self):
        for changes in (dict(locked=[True, False]), dict(parameter_range=[-.01, 1]),
                        dict(xyz=stage.INITIAL), dict(expected_locked=[0, 1]), dict(locked=[False]),
                        dict(restore_before_feature="X"), dict(xyz=stage.INITIAL, parameter_range=[1, 0]),
                        dict(xyz=stage.INITIAL, parameter_range=[-.01, 1],
                             expected_locked=[True, False], locked=[True, False])):
            with self.assertRaises(ValueError):
                validate(**changes)
        for field in ("expected_locked", "locked", "expected_range", "parameter_range"):
            with self.assertRaises(ValueError):
                validate_operation_request(CURVE, {k: v for k, v in PLAN.items() if k != field}, **api.CTX)

    def test_reject_unsupported_grammar(self):
        for expr in ('"other"*t', 'cos(t)', '"rise"/(t-0.5)', '"rise"+tan(t)', '"rise"+open(t)',
                     '"rise"+t^17', '"rise"+1**t', '"rise"+t;1', '"rise"+t.__class__',
                     '"rise"+t^0.3', '"rise"+(1,2)', '"rise"+'+('1+'*100)+'1', '"rise"+sin(t,t)'):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                validate(xyz=[expr, "2*t", "0"])
        with self.assertRaises(ValueError):
            validate(xyz=['"rise"*t^2', '2*t^3', '3*sin(t)'])

    def test_three_nonlinear_coordinates_and_turning_points(self):
        eq = curve.Equation(["sin(t)", "cos(t)", "(1+t)^4"], [-.01, 1], [])
        self.assertEqual(eq.axes, [0, 2])
        eq.check(dict(endpoints_m=eq.ends, domain_quartiles_m=eq.stations[4:16:4], length_m=.016))
        for expression in ("sin(t)", "cos(t)", "t^4"):
            with self.assertRaisesRegex(ValueError, "monotone"):
                curve.Equation([expression, "0", "0"], [-2, 3], [])
        reverse = curve.Equation(["cos(t)", "0", "0"], [0, 1], [])
        self.assertAlmostEqual(reverse.parameter(0, math.cos(.5)/1000), .5)

    def test_variable_arithmetic_and_sampling(self):
        row = dict(global_variable=True, value=2, configuration_option=2, expression='"升程"= 2')
        xyz = ['0.62+0.2*t+0.5*t^4+3.55*t^12', '"升程"*(t+2)/2', 'sin(t)+cos(t)']
        eq = curve.Equation(xyz, [-.01, 1], [row])
        self.assertAlmostEqual(eq.parameter(1, .002), 0)
        self.assertAlmostEqual(eq.ends[1][0], .00487)
        self.assertAlmostEqual(eq.ends[1][2], (math.sin(1)+math.cos(1))/1000)
        for rows in ([], [row, row], [dict(row, configuration_option=1)], [dict(row, value=0)]):
            with self.assertRaises(ValueError):
                curve.Equation(xyz, [-.01, 1], rows)
        for expr in ('t/0', 't/(2-2)', 't^16*999999999'):
            with self.assertRaises(ValueError):
                curve.Equation([expr, '2*t', '0'], [0, 1000], [])

    def test_unknown_stale_or_invalid_curve_state(self):
        for change in (dict(segment_id=[0, 0]), dict(expected_range=[-.1, 1]),
                       dict(expected_locked=[True, False]), dict(expected_xyz=stage.UPDATED)):
            with self.assertRaises(ValueError):
                curve.observe(sample(edited=False)["parametric"], dict(PLAN, **change), edited=False)

    def test_intersections_can_be_interior_but_must_stay_on_sections(self):
        eq = curve.Equation(stage.GUIDE, [0, 1], [])
        extended = curve.Equation(stage.GUIDE, [-.01, 1], [])
        circles = {i: (2+.8*t*(1-t), 30*t, 0., .7) for i, t in enumerate([0, .5, 1])}
        native = Obj(Evaluate2=lambda u, _: eq.point(u))
        def hit(modeler, obj, bounds, y):
            return eq.point(y/.03), y/.03
        with patch.object(host, "_native_guide", return_value=(None, native, -.01, 1)), patch.object(
                host, "_intersect", side_effect=hit):
            hits = host._intersections(None, None, dict(endpoints_m=extended.ends), circles, extended, eq)
            self.assertEqual(len(hits), 3)
            self.assertNotEqual(hits[0], extended.ends[0])
            for bad in (curve.Equation(stage.GUIDE, [.01, 1], []),
                        curve.Equation(["2.7", "30*t", "0"], [0, 1], [])):
                with self.assertRaises(ValueError):
                    host._intersections(None, None, dict(endpoints_m=eq.ends), circles, eq, bad)

    def test_lock_only_geometry_and_stale_interior(self):
        before = sample(edited=False)["parametric"]
        before["update_stamp"] = 8
        old = before["features"][0]["equation_curves"][0]
        app = Obj(IsSame=lambda a, b: int(a is b))
        target = Obj(Name="草图")
        for locks in ([True, False], [False, False]):
            after = sample(dict(PLAN, xyz=stage.INITIAL, locked=locks))["parametric"]
            new = after["features"][0]["equation_curves"][0]
            if locks[0]:
                new["domain_quartiles_m"][0][0] += 1e-6
            with self.assertRaises(ValueError):
                host.verify(app, before, after, (target, 7, (), {}, old), (target, 7, (), {}, new))

    def test_actual_host_entry_and_postconditions(self):
        for scenario in ("normal", "stale", "failure", "bad_sibling", "old_stamp"):
            with self.subTest(scenario=scenario):
                old, new = sample(edited=False), sample()
                before = old["parametric"]
                before["update_stamp"] = 8
                if scenario == "bad_sibling":
                    new["parametric"]["equations"][0]["value"] = 4
                if scenario == "old_stamp":
                    new["parametric"]["update_stamp"] = 8
                manager = Obj(GetDisabledEquationCount=0, LinkToFile=False)
                doc = Obj(IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetType=1,
                          SketchManager=Obj(ActiveSketch=None), GetEquationMgr=manager,
                          SelectionManager=Obj(GetSelectedObjectCount2=lambda _: 0))
                doc.ForceRebuild3 = Mock(return_value=scenario != "failure")
                registry = Mock()
                entry = Obj(document=doc)
                registry.resolve.return_value = entry
                app = Obj(IsSame=lambda a, b: int(a is b))
                ctx = Obj(operation=CURVE, app=app, entry=entry, documents=registry, session_id=api.SESSION,
                          **api.CTX)
                feature = Obj(Name="草图", GetSpecificFeature2=Obj())
                def evidence(app, doc, frame, data, *, edited=False):
                    actual, _ = curve.observe(frame, data, edited=edited)
                    return host.Evidence(feature, 7, (), {}, actual)
                def state(_):
                    return "A", 12 if doc.ForceRebuild3.called else 8, doc.ForceRebuild3.called
                def write(doc, plan, frame, actual, guard, result, **kwargs):
                    edits._mark(result)
                    result["completed"].append("SetEquationParameters2")
                with patch.object(edits, "state", side_effect=state), patch.object(
                        edits, "diagnose_active_windows_document", side_effect=[old, new]), patch.object(
                        host, "inspect_curve", side_effect=evidence), patch.object(edits, "_free_endpoints"), patch.object(
                        edits, "_write_curve", side_effect=write) as setter:
                    result = edits.edit(ctx, dict(PLAN, expected_xyz=stage.UPDATED) if scenario == "stale" else PLAN)
                self.assertEqual(result["ok"], scenario == "normal", result)
                self.assertEqual(result["attempted"], scenario != "stale")
                self.assertEqual(setter.call_count, int(scenario != "stale"))
                self.assertEqual(doc.ForceRebuild3.call_count, int(scenario != "stale"))

    def test_native_setter_lock_arguments_and_selection_guard(self):
        for foreign in (False, True):
            plan = dict(PLAN, xyz=stage.INITIAL, locked=[True, False])
            old = sample(plan, False)["parametric"]["features"][0]["equation_curves"][0]
            selected = []
            spline = Mock()
            spline.InvokeTypes.return_value = True
            segment = Obj(GetType=3, _oleobj_=Mock())
            segment._oleobj_.QueryInterface.return_value = spline
            sketch = Obj(_oleobj_=object(), GetSketchSegments=[segment])
            feature = Obj(GetSpecificFeature2=sketch, Select2=lambda *_: not selected.append((9, feature)))
            segment.Select4 = lambda *_: not selected.append((10, object() if foreign else segment))
            manager = Obj(ActiveSketch=None)
            selection = Obj(GetSelectedObjectCount2=lambda _: len(selected), GetSelectedObjectMark=lambda _: 0,
                            GetSelectedObject6=lambda *_: selected[0][1],
                            GetSelectedObjectType3=lambda *_: selected[0][0])
            def exit_sketch(_):
                manager.ActiveSketch = None
                selected.clear()
            manager.Insert3DSketch = exit_sketch
            doc = Obj(FeatureByName=lambda _: feature, SketchManager=manager, SelectionManager=selection,
                      EditSketch=lambda: setattr(manager, "ActiveSketch", sketch), ClearSelection2=lambda _: selected.clear())
            result = dict(completed=[], cleanup_errors=[])
            with patch.dict("sys.modules", pythoncom=Mock()), patch.object(edits, "_free_endpoints"), patch.object(
                    edits, "state", return_value=("A", 9, True)), patch.object(edits, "_null_dispatch"), patch.object(
                    edits, "spline_parameters", return_value=old):
                def send():
                    edits._write_curve(doc, plan, dict(update_stamp=8), old, Mock(), result,
                                       app=Obj(IsSame=lambda a, b: int(a is b)), expected_feature=feature)
                if foreign:
                    with self.assertRaisesRegex(ValueError, "selection"):
                        send()
                    spline.InvokeTypes.assert_not_called()
                else:
                    send()
                    spline.InvokeTypes.assert_called_once()
                    self.assertEqual(spline.InvokeTypes.call_args.args[-2:], (True, False))
            self.assertIsNone(manager.ActiveSketch)

    def test_script_expected_geometry(self):
        for plan in (PLAN, dict(PLAN, parameter_range=[-.01, 1], locked=[True, False])):
            result = sample(plan)
            check = lambda: stage.check(result["parametric"], False, plan["xyz"], plan["parameter_range"], plan["locked"])
            self.assertEqual(check(), (plan["sketch"], plan["segment_id"]))
            result["parametric"]["features"][0]["equation_curves"][0]["domain_quartiles_m"][1][0] += 1e-5
            with self.assertRaises(ValueError):
                check()


class SaveRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.path = r"C:\fixture\curve.SLDPRT"
        self.ctx = dict(api.CTX)
        self.doc = dict(document_id=self.ctx["document_id"], title="curve.SLDPRT",
                        type=1, active=True, modified=True, path=self.path, update_stamp=8)
        self.after = {k: self.doc[k] for k in ("title", "path", "type", "update_stamp")}
        self.after["modified"] = False
        self.saved = dict(document=self.doc, document_after=self.after, api_saved=True,
                          save_errors=0, save_warnings=0)

    def test_native_snapshot_without_id(self):
        self.assertEqual(stage.saved_stamp(self.saved, self.ctx, self.path), 8)
        self.after["update_stamp"] = 9
        self.assertEqual(stage.saved_stamp(self.saved, self.ctx, self.path), 9)

    def test_foreign_or_dirty_snapshot_rejected(self):
        for field, edits in (
                ("document", dict(document_id="d-wwwwww", active=False, update_stamp=7,
                                  modified=False, path="other")),
                ("document_after", dict(document_id="d-wwwwww", modified=True, update_stamp=7,
                                        type=2, title="other", path="other"))):
            for key, value in edits.items():
                bad = dict(self.saved, **{field: dict(self.saved[field], **{key: value})})
                with self.subTest(field=field, key=key), self.assertRaises(ValueError):
                    stage.saved_stamp(bad, self.ctx, self.path)
        for edit in (dict(api_saved=False), dict(save_warnings=1), dict(save_errors=1)):
            with self.assertRaises(ValueError):
                stage.saved_stamp(dict(self.saved, **edit), self.ctx, self.path)

    def test_reopen_requires_matching_length_and_samples(self):
        evidence = stage.geometry(sample()["parametric"], PLAN["sketch"])
        stage.compare_geometry(evidence, evidence)
        for edit in (dict(length_m=0), dict(domain_quartiles_m=[]),
                     dict(endpoints_m=evidence["endpoints_m"][::-1])):
            with self.assertRaises(ValueError):
                stage.compare_geometry(evidence, dict(evidence, **edit))

    def test_recovery_rejects_duplicate_save_or_missing_steps(self):
        for methods in (("save",), ("list", "open", "diagnose", "acquire",
                                     "set_curve", "set_curve", "set_curve", "save", "save")):
            with self.assertRaisesRegex(ValueError, "sequence"):
                recover.replay([dict(method=m) for m in methods])
