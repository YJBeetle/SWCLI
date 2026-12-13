"""Regression replay of the limited r4/04 original, not a native pass.

Source ZIP SHA256:
  private-writer-r4: 8747c35a875fd51f4ae5cfb88f1e05b325db0b2232610e14e16d96b6ece56d7e
  writer-04-original: 1a088d9cd19d8d7ebf28c2e739c130633547e21fdcb9863191e28785ab97ddf3
The original stops BEFORE rebuild, geometry, growth and save. AutoSelect and
scope body identities were NOT observed. Do not synthesize those as evidence.
"""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from swcli.hosts import windows_simple_holes as native
from swcli.hosts.windows_simple_hole_dispatch import IFACE2_IID
from swcli.hosts.windows_sketch_inspection import _list_features
from simple_hole_fakes import Fixture

ORIGINAL_ARGUMENTS = (.006, True, False, False, 1, 0, 0.0, 0.0, False, False, False,
                      False, 0.0, 0.0, False, False, False, False, False, True, False, False, False)
ORIGINAL_DEFINITION = dict(Diameter=.006, Type=1, ReverseDirection=False,
                          DraftWhileExtruding=False, DraftAngle=0.0, FeatureScope=True)


class OriginalRegressionTests(unittest.TestCase):
    def test_full_23_arguments_match_original_by_value_and_type(self):
        self.assertEqual([(type(x),x) for x in native.NATIVE_ARGUMENTS],[(type(x),x) for x in ORIGINAL_ARGUMENTS])
        f=Fixture()
        with f.patches():result,_=f.create_hole()
        self.assertTrue(result["ok"],result)  # synthetic additional readback only
        self.assertEqual(f.calls,[ORIGINAL_ARGUMENTS])

    def test_explicit_qi_method_dispatch_and_five_values_not_three(self):
        f=Fixture(); original_face=f.entry
        with f.patches():result,_=f.create_hole()
        self.assertTrue(result["ok"],result)
        self.assertEqual(f.dispatch_events,[("QI",IFACE2_IID,"IDispatch"),("method","GetClosestPointOn"),("closest",(.007,-.004,0.))])
        original_face.GetClosestPointOn.assert_not_called()
        self.assertEqual(result["native_evidence"]["closest_point_xyz_m_uv_native"],[.007,-.004,0.,-.007,-.004])
        self.assertEqual(result["geometry"]["entry_center_mm"],[7.,-4.,0.])

    def test_qi_and_shape_fail_without_selection_or_write(self):
        for raw in ((.007,-.004,0.),(.007,-.004,0.,-.007),(.007,-.004,0.,True,-.004),
                    (.007,-.004,0.,float("nan"),-.004),(.007,-.004,1.,-.007,-.004)):
            f=Fixture();f.closest_raw=raw
            with f.patches():result,_=f.create_hole()
            self.assertFalse(result["ok"],result)
            self.assertEqual((f.calls,f.select_count,f.clear_count),([],0,0))
        f=Fixture();f.qi_error=RuntimeError("E_NOINTERFACE")
        with f.patches():result,_=f.create_hole()
        self.assertFalse(result["ok"])
        self.assertIn("E_NOINTERFACE",result["error"]["message"])
        self.assertEqual((f.calls,f.select_count,f.clear_count),([],0,0))

    def test_actual_definition_without_autoselect_cannot_be_promoted_to_pass(self):
        f=Fixture(True)
        f.definition=NS(**ORIGINAL_DEFINITION)
        f.feature.GetDefinition=f.definition
        with f.patches():result,_=f.inspect()
        self.assertFalse(result["ok"],result)
        self.assertIn("AutoSelect",result["error"]["message"])
        self.assertEqual({k:v["value"] for k,v in result["native_evidence"]["definition_readback"].items()},ORIGINAL_DEFINITION)
        self.assertIs(result["native_evidence"]["definition_readback"]["FeatureScope"]["value"],True)
        self.assertNotIn("geometry",result)
        self.assertEqual(f.calls,[])

    def test_full_tree_enumeration_identity_not_mocked_hole_label(self):
        f=Fixture(True)
        profile=NS(GetTypeName2="ProfileFeature",GetNextSubFeature=None,GetFirstSubFeature=None)
        f.boss.GetFirstSubFeature=profile
        f.boss.GetNextFeature=f.feature
        f.feature.GetFirstSubFeature=None
        f.feature.GetNextFeature=None
        f.document.FirstFeature=f.boss
        for index, item in enumerate((f.boss,profile,f.feature)):
            item.GetID=index+1
        evidence={}
        with f.patches(),patch.object(native,"_list_features",_list_features):
            actual=native._stock(f.app,f.document,hole=True,evidence=evidence)
        self.assertIs(actual,f.feature)
        self.assertEqual(evidence["feature_tree_types"],["Extrusion","ProfileFeature","SketchHole"])
        self.assertEqual(evidence["enumerated_hole_count"],1)
        impostor=NS(GetTypeName2="SketchHole")
        with f.patches():
            with self.assertRaisesRegex(ValueError,"identity changed"):
                native.observe(f.app,f.document,expected_feature=impostor,evidence={})
