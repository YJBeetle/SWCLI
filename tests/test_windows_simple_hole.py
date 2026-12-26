"""Portable negative controls. Synthetic fixtures are NOT real native evidence."""
import copy
import math
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_simple_holes as native
from swcli.hosts import windows_simple_hole_geometry as geometry
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.simple_hole import CREATE, INSPECT
from simple_hole_fakes import Fixture, PARAMS


class NativeTests(unittest.TestCase):
    def test_definition_uses_installed_iid_without_makepy_or_fallback(self):
        raw, dispatch = object(), object()
        query = Mock(return_value=raw)
        data = NS(_oleobj_=NS(QueryInterface=query))
        typed = NS(_FlagAsMethod=Mock())
        wrap = Mock(return_value=typed)
        with patch.dict(sys.modules, {
            "pythoncom": NS(IID_IDispatch=dispatch),
            "pywintypes": NS(IID=lambda name: name),
            "win32com.client.dynamic": NS(DumbDispatch=wrap),
        }):
            self.assertIs(native._cast_definition(data), typed)
            query.assert_called_once_with("{D98E9F26-73DB-4BD2-A967-31BF7EF35B5B}", dispatch)
            typed._FlagAsMethod.assert_called_once_with("AccessSelections")
            query.return_value = None
            with self.assertRaises(ValueError):
                native._cast_definition(data)
            query.side_effect = RuntimeError("E_NOINTERFACE")
            with self.assertRaisesRegex(RuntimeError, "E_NOINTERFACE"):
                native._cast_definition(data)
            wrap.assert_called_once_with(raw)

    def test_exact_single_call_and_true_auto_scope(self):
        f = Fixture()
        with f.patches():
            result, handle = f.create_hole()
        self.assertTrue(result["ok"], result)
        self.assertIs(handle, f.feature)
        self.assertEqual(f.calls, [native.NATIVE_ARGUMENTS])
        self.assertEqual(len(f.calls[0]), 23)
        self.assertIs(f.calls[0][18], False)
        self.assertIs(result["definition"]["feature_scope"], True)
        self.assertEqual(result["definition"]["scope_mode"], "auto-all-bodies")
        self.assertEqual(result["geometry"]["entry_center_mm"], [7,-4,0])
        validate_operation_result(CREATE, f.public(result))

    def _scoped_creation(self, fault=None):
        f = Fixture()
        original = f.body
        create = f.create

        def insert(*args):
            feature = create(*args)
            f.definition.AutoSelect = False
            f.definition.GetFeatureScopeBodiesCount = -1
            return feature

        def access(doc, component):
            self.assertIs(doc, f.document)
            self.assertIsNone(component)
            f.document.GetUpdateStamp += 1
            f.definition.GetFeatureScopeBodiesCount = 2 if fault == "count" else 1
            return True

        def release():
            f.document.GetUpdateStamp += 1
            f.definition.GetFeatureScopeBodiesCount = -1
            if fault == "release":
                raise RuntimeError("release error")
            if fault == "dirty":
                f.document.GetSaveFlag = False

        f.document.FeatureManager.SimpleHole2 = insert
        f.definition.AccessSelections = Mock(side_effect=access)
        f.definition.ReleaseSelectionAccess = Mock(spec=release, side_effect=release)
        f.app.IsSame = lambda a, b: int(a is b or (a is original and b is f.body)
                                      or (fault != "identity" and a is f.body and b is original))
        with f.patches(), patch.object(native, "_null_dispatch", return_value=None):
            result, _ = f.create_hole()
        f.definition.AccessSelections.assert_called_once()
        f.definition.ReleaseSelectionAccess.assert_called_once()
        self.assertEqual(len(f.calls), 1)
        return f, result

    def test_scoped_write_keeps_passive_count_and_requires_fresh_identity_proof(self):
        f, result = self._scoped_creation()
        self.assertTrue(result["ok"], result)
        valid = f.public(result)
        validate_operation_result(CREATE, valid)
        evidence = valid["native_evidence"]
        self.assertEqual(evidence["definition_readback"]["GetFeatureScopeBodiesCount"]["value"], -1)
        self.assertEqual(evidence["scope_access"]["count"], 1)
        for key, value in (("count", True), ("released", False), ("identity_verified", False),
                           ("stamp_after", 9), ("passive_count", 1)):
            altered = copy.deepcopy(valid)
            altered["native_evidence"]["scope_access"][key] = value
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(CREATE, altered)
        del evidence["scope_access"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(CREATE, valid)

    def test_access_failure_never_recreates_and_always_releases_after_entry(self):
        for fault in ("count", "identity", "release", "dirty"):
            with self.subTest(fault=fault):
                _, result = self._scoped_creation(fault)
                self.assertFalse(result["ok"])
                self.assertTrue(result["mutation"]["may_have_changed"])
                if fault == "release":
                    self.assertEqual(result["cleanup_errors"][0]["stage"], "scope-release")

    def test_real_stock_tree_and_prewrite_refusals(self):
        # c256 SDK writer r2, ZIP SHA-256 1aa0603f23b28503f2adf3fc52f170ed3b4b933b2a5592a93a4be9feac19ba4a
        types = """FavoriteFolder HistoryFolder SelectionSetFolder SensorFolder DocsFolder DetailCabinet NotesAreaFtrFolder AnnotationViewFeat FtrFolder InkMarkupFolder EnvFolder AmbientLight DirectionLight DirectionLight DirectionLight DirectionLight SolidBodyFolder SurfaceBodyFolder CommentsFolder EqnFolder MaterialFolder RefPlane RefPlane RefPlane OriginProfileFeature ConfigTableFolder NativeConfigurationTableFeature ProfileFeature Extrusion""".split()
        for fault in (None, "equation", "table", "child", "extra", "replace", "order", "cut"):
            with self.subTest(fault=fault):
                f = Fixture()
                nodes = [NS(GetTypeName2=k) for k in types[:-1]] + [f.boss]
                nodes[-4].GetFirstSubFeature = nodes[-3]
                nodes[-3].GetNextSubFeature = object() if fault == "child" else None
                nodes[-3].GetFirstSubFeature = None
                f.document.Extension.HasDesignTable = fault == "table"
                f.document.GetEquationMgr = NS(GetCount=int(fault == "equation"))
                if fault == "extra":
                    nodes.append(NS(GetTypeName2="FtrFolder"))
                if fault == "replace":
                    nodes[4].GetTypeName2 = "UnknownFolder"
                if fault == "order":
                    nodes[5], nodes[6] = nodes[6], nodes[5]
                if fault == "cut":
                    nodes.append(NS(GetTypeName2="ICE"))
                with f.patches(), patch.object(native, "_list_features",
                        lambda *a: nodes + ([f.feature] if f.hole else [])):
                    result, _ = f.create_hole()
                self.assertEqual(result["ok"], fault is None, result)
                self.assertEqual(len(f.calls), int(fault is None))
                if fault:
                    self.assertFalse(result["mutation"]["attempted"])

    def test_scope_branches_and_no_access_selections(self):
        for scope, auto, mode in ((False,None,"all-bodies"),(True,True,"auto-all-bodies"),(True,False,"explicit-single-body")):
            with self.subTest(mode=mode):
                f=Fixture(True)
                f.definition.FeatureScope, f.definition.AutoSelect = scope, auto
                f.definition.AccessSelections = Mock(side_effect=AssertionError("never rollback"))
                with f.patches(): result,_=f.inspect()
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["definition"]["scope_mode"],mode)
                f.definition.AccessSelections.assert_not_called()
                self.assertEqual(f.clear_count,0)
                validate_operation_result(INSPECT,f.public(result))

    def test_invalid_scope_count_stops_before_array_read(self):
        for count in (-1, 0, 2):
            with self.subTest(count=count):
                f = Fixture(True)
                f.definition.FeatureScope, f.definition.AutoSelect = True, False
                f.definition.GetFeatureScopeBodiesCount = count
                with f.patches(), patch.object(native, "read", wraps=native.read) as read:
                    result, _ = f.inspect()
                self.assertFalse(result["ok"])
                raw = result["native_evidence"]["definition_readback"]
                self.assertEqual(raw["GetFeatureScopeBodiesCount"]["value"], count)
                self.assertFalse(any(c.args[1] == "FeatureScopeBodies" for c in read.call_args_list))

    def test_explicit_scope_requires_consistent_raw_count(self):
        f = Fixture(True)
        f.definition.FeatureScope, f.definition.AutoSelect = True, False
        with f.patches():
            result, _ = f.inspect()
        valid = f.public(result)
        validate_operation_result(INSPECT, valid)
        for value, label in ((-1, "int"), (0, "int"), (2, "int"), (True, "bool"),
                             (1.0, "float"), (1, "bool"), (None, None)):
            with self.subTest(value=value, label=label):
                candidate = copy.deepcopy(valid)
                raw = candidate["native_evidence"]["definition_readback"]
                if label is None:
                    del raw["GetFeatureScopeBodiesCount"]
                else:
                    raw["GetFeatureScopeBodiesCount"] = dict(value=value, python_type=label)
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(INSPECT, candidate)

    def test_scope_rejects_contradictory_raw_evidence(self):
        for scope, auto, key, value, label in (
            (False, None, "AutoSelect", True, "bool"),
            (False, None, "GetFeatureScopeBodiesCount", 1, "int"),
            (True, True, "GetFeatureScopeBodiesCount", -1, "int"),
            (True, True, "AutoSelect", True, "int"),
            (True, False, "AutoSelect", False, "str"),
        ):
            with self.subTest(scope=scope, auto=auto, key=key):
                f = Fixture(True)
                f.definition.FeatureScope, f.definition.AutoSelect = scope, auto
                with f.patches():
                    result, _ = f.inspect()
                candidate = f.public(result)
                validate_operation_result(INSPECT, candidate)
                raw = candidate["native_evidence"]["definition_readback"]
                raw[key] = dict(value=value, python_type=label)
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(INSPECT, candidate)

    def test_unknown_scope_refuses(self):
        cases = [dict(FeatureScope=1),dict(FeatureScope=None),dict(AutoSelect=None),dict(AutoSelect=1),
                 dict(AutoSelect=False,GetFeatureScopeBodiesCount=0,FeatureScopeBodies=[]),
                 dict(AutoSelect=False,GetFeatureScopeBodiesCount=True),
                 dict(AutoSelect=False,GetFeatureScopeBodiesCount=2),
                 dict(AutoSelect=False,FeatureScopeBodies=[object()])]
        for fields in cases:
            with self.subTest(fields=fields):
                f=Fixture(True)
                for k,v in fields.items(): setattr(f.definition,k,v)
                with f.patches(): result,_=f.inspect()
                self.assertFalse(result["ok"])
                self.assertFalse(result["mutation"]["may_have_changed"])
                self.assertEqual(f.clear_count,0)

    def test_definition_negative_controls(self):
        for fields in (dict(Diameter=.005),dict(Diameter=True),dict(Diameter=float("nan")),dict(Type=0),
                       dict(Type=9),dict(Type=True),dict(Type=1.0),dict(DraftWhileExtruding=True),
                       dict(DraftAngle=.01),dict(ReverseDirection=1)):
            with self.subTest(fields=fields):
                f=Fixture(True)
                for k,v in fields.items(): setattr(f.definition,k,v)
                with f.patches(): result,_=f.inspect()
                self.assertFalse(result["ok"],result)
        for kind in ("Cut","HoleWzd","ICE","CutThin","Imported"):
            f=Fixture(True)
            f.feature.GetTypeName2=kind
            with f.patches(): result,_=f.inspect()
            self.assertFalse(result["ok"])

    def test_preflight_zero_writes_and_no_selection_consumption(self):
        mutations = [lambda f:setattr(f.document,"GetUpdateStamp",3),lambda f:setattr(f,"count",1),
            lambda f:setattr(f.document,"IsOpenedReadOnly",True),lambda f:setattr(f.document,"IsOpenedViewOnly",True),
            lambda f:setattr(f.document,"GetPathName","existing.SLDPRT"),lambda f:setattr(f.app,"Visible",True),
            lambda f:setattr(f.app,"GetDocumentCount",2),lambda f:setattr(f.app,"RevisionNumber","33.4.0"),
            lambda f:setattr(f.document,"GetConfigurationCount",2),lambda f:setattr(f.document.SketchManager,"ActiveSketch",object()),
            lambda f:setattr(f.document.Extension,"NeedsRebuild2",1),
            lambda f:setattr(f.document,"GetBodies2",lambda *args:[f.body,object()]),
            lambda f:setattr(f.body,"GetType",1),lambda f:setattr(f.body,"IsSheetMetal",True),
            lambda f:setattr(f.body,"GetFaceCount",5),lambda f:setattr(f,"binding",NS(face=f.exit,body=f.body)),
            lambda f:setattr(f,"closest_raw",(.007,-.004,.001,-.007,-.004))]
        for change in mutations:
            f=Fixture(); change(f); count=f.count
            with f.patches(): result,_=f.create_hole()
            self.assertFalse(result["ok"],result)
            self.assertEqual(f.calls,[])
            self.assertEqual((f.select_count,f.clear_count,f.count),(0,0,count))
            self.assertEqual(result["mutation"],dict(attempted=False,creation_returned=False,may_have_changed=False))

    def test_no_write_for_stale_callback_before_or_after_selection(self):
        for call_index in (1,2):
            f=Fixture(); count=0
            def check(stamp):
                nonlocal count
                count+=1
                if count==call_index: raise RuntimeError("lease expired")
            with f.patches(): result,_=f.create_hole(check=check)
            self.assertFalse(result["ok"])
            self.assertEqual(f.calls,[])
            self.assertEqual(f.clear_count,call_index-1)

    def test_wrong_selection_never_mutates_model(self):
        for member, fn in (("GetSelectedObjectType3",lambda *a:1),("GetSelectedObjectMark",lambda *a:1),
                           ("GetSelectedObject6",lambda *a:object()),("GetSelectionPoint2",lambda *a:[.007,.004,0])):
            f=Fixture(); setattr(f.selection,member,fn)
            with f.patches(): result,_=f.create_hole()
            self.assertFalse(result["ok"])
            self.assertEqual(f.calls,[])
            self.assertEqual(f.clear_count,0)
            self.assertTrue(result["cleanup_errors"])

    def test_final_guard_rejects_replaced_face_point_or_count_without_clearing(self):
        for attr, replacement in (("point", [.007,.004,0]), ("selected_face", object()), ("count", 2)):
            with self.subTest(attr=attr):
                f = Fixture()
                def change(stamp):
                    if f.select_count:
                        setattr(f, attr, replacement)
                with f.patches():
                    result, handle = f.create_hole(check=change)
                self.assertFalse(result["ok"])
                self.assertFalse(result.get("selection_verified"))
                self.assertFalse(any(result["mutation"].values()))
                self.assertIsNone(handle)
                self.assertEqual(f.calls, [])
                self.assertEqual(f.clear_count, 0)
                self.assertTrue(result["cleanup_errors"])

    def test_replaced_selection_after_creation_preserves_handle_without_clear(self):
        f = Fixture()
        def create(*args):
            feature = f.create(*args)
            f.selected_face = object()
            return feature
        f.document.FeatureManager.SimpleHole2 = create
        with f.patches():
            result, handle = f.create_hole()
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertIs(handle, f.feature)
        self.assertEqual(len(f.calls), 1)
        self.assertEqual(f.clear_count, 0)
        self.assertTrue(result["cleanup_errors"])

    def test_null_exception_wrong_kind_never_retries_or_falls_back(self):
        for outcome in (None,RuntimeError("native first error"),NS(GetTypeName2="Cut")):
            f=Fixture(); factory=Mock(side_effect=outcome) if isinstance(outcome,Exception) else Mock(return_value=outcome)
            f.document.FeatureManager.SimpleHole2=factory
            f.document.FeatureManager.FeatureCut4=Mock(side_effect=AssertionError("forbidden fallback"))
            with f.patches(): result,handle=f.create_hole()
            self.assertFalse(result["ok"])
            self.assertTrue(result["mutation"]["may_have_changed"])
            self.assertTrue(result["mutation"]["attempted"])
            factory.assert_called_once()
            f.document.FeatureManager.FeatureCut4.assert_not_called()
            self.assertIs(handle,None if isinstance(outcome,Exception) else outcome)

    def test_cleanup_preserves_first_error(self):
        f=Fixture()
        f.document.FeatureManager.SimpleHole2=Mock(side_effect=RuntimeError("FIRST"))
        f.document.ClearSelection2=Mock(side_effect=RuntimeError("CLEANUP"))
        with f.patches(): result,_=f.create_hole()
        self.assertIn("FIRST",result["error"]["message"])
        self.assertTrue(result["cleanup_errors"])
        self.assertTrue(result["mutation"]["may_have_changed"])

    def test_post_write_failure_keeps_handle_and_mutation(self):
        for modify in (lambda f:setattr(f.definition,"Type",0), lambda f:setattr(f.document,"EditRebuild3",False)):
            f=Fixture(); modify(f)
            with f.patches(): result,handle=f.create_hole()
            self.assertFalse(result["ok"])
            self.assertIs(handle,f.feature)
            self.assertTrue(result["mutation"]["creation_returned"])
            self.assertEqual(len(f.calls),1)

    def test_typed_definition_unavailable_is_failure(self):
        f=Fixture(True)
        with f.patches(), patch.object(native,"_cast_definition",side_effect=RuntimeError("QI missing")):
            result,_=f.inspect()
        self.assertFalse(result["ok"])
        self.assertIn("QI missing",result["error"]["message"])

    def test_readonly_growth_25_and_observation_drift(self):
        f=Fixture(True,25); f.document.IsOpenedReadOnly=True; f.document.GetPathName="grown.SLDPRT"; f.document.GetSaveFlag=False
        with f.patches(): result,_=f.inspect()
        self.assertTrue(result["ok"],result)
        self.assertEqual(result["geometry"]["exit_center_mm"],[7,-4,25])
        validate_operation_result(INSPECT,f.public(result))
        self.assertEqual(f.calls,[])
        self.assertEqual(f.clear_count,0)
        original=native.read_definition
        def drift(*args):
            data=original(*args); f.document.GetUpdateStamp+=1; return data
        with f.patches(),patch.object(native,"read_definition",side_effect=drift): result,_=f.inspect()
        self.assertFalse(result["ok"])


class GeometryTests(unittest.TestCase):
    def test_geometry_negative_controls(self):
        changes = [lambda f:setattr(f.wall,"GetFeature",object()),
            lambda f:setattr(f.wall,"GetArea",.00001),
            lambda f:setattr(f.wall.GetSurface,"CylinderParams",[.008,-.004,0,0,0,1,.003]),
            lambda f:setattr(f.wall.GetSurface,"CylinderParams",[.007,.004,0,0,0,1,.003]),
            lambda f:setattr(f.wall.GetSurface,"CylinderParams",[.007,-.004,0,0,1,0,.003]),
            lambda f:setattr(f.circles[1].GetCurve,"CircleParams",[.007,-.004,.020,0,0,1,.003]),
            lambda f:setattr(f.circles[0].GetCurveParams3,"UMaxValue",math.pi),
            lambda f:setattr(f.circles[0],"GetTwoAdjacentFaces2",[f.entry,f.exit]),
            lambda f:setattr(f.entry.GetLoops[1],"GetEdges",[f.circles[1]]),
            lambda f:setattr(f.body,"GetFaces",f.faces+[f.wall]),
            lambda f:setattr(f.body,"GetEdges",f.edges[:-1]),
            lambda f:setattr(f.body,"GetMassProperties",lambda d:[True]*12),
            lambda f:setattr(f.body,"GetMassProperties",lambda d:[float("nan")]*12)]
        for change in changes:
            f=Fixture(True);change(f)
            with self.subTest(change=change),self.assertRaises((ValueError,RuntimeError)):
                geometry.inspect_geometry(f.app,f.document,feature=f.feature)

    def test_one_body_does_not_excuse_wrong_scope_or_cut_receipt(self):
        f=Fixture(True)
        with f.patches(): result,_=f.inspect()
        public=f.public(result)
        for mutate in (lambda r:r.update(feature_type="Cut"), lambda r:r["definition"].update(end_condition=0),
            lambda r:r["definition"].update(feature_scope=False),lambda r:r["definition"].update(auto_select=None),
            lambda r:r["geometry"].update(entry_center_mm=[-7,-4,0]),
            lambda r:r["geometry"].update(exit_center_mm=[7,-4,20]),lambda r:r["geometry"].update(wall_owned_by_feature=False),
            lambda r:r["document"].update(update_stamp=5),lambda r:r.update(native_acceptance="passed")):
            candidate=copy.deepcopy(public);mutate(candidate)
            with self.assertRaises(OperationResultInvalid):validate_operation_result(INSPECT,candidate)
