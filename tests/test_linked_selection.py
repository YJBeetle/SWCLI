"""Changing selection must not redirect a diameter or edit another sketch."""
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_linked_diameter as host
from swcli.hosts import windows_link_selection as selection


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.feature = Obj(_oleobj_=True)
        self.manager = Obj(ActiveSketch=None)
        self.sketch = Obj(RelationManager=Obj(GetRelationsCount=lambda kind: 0, AddRelation=Mock()))
        self.driver, self.neighbor = (Obj(_oleobj_=True, GetSketch=self.sketch, GetID=(0, i), GetType=1,
                                         GetCenterPoint2=object(), reference=bytes([i]))
                                      for i in (1, 2))
        self.current = []
        self.selection = Obj(GetSelectedObjectCount2=lambda mark: len(self.current),
                             GetSelectedObjectMark=lambda i: 0,
                             GetSelectedObjectType3=lambda i, mark: 9 if self.manager.ActiveSketch is None else 10,
                             GetSelectedObject6=lambda i, mark: self.current[i-1])
        self.prompts = [True]
        self.extension = Obj(GetPersistReference3=lambda obj: obj.reference)
        self.doc = Obj(SelectionManager=self.selection, Extension=self.extension,
                       EditSketch=Mock(spec=[], side_effect=self.enter),
                       ClearSelection2=Mock(), AddDiameterDimension2=Mock(side_effect=RuntimeError("native call")))
        self.app = Obj(ActiveDoc=self.doc, IsSame=lambda a, b: int(a is b),
                       GetUserPreferenceToggle=lambda k: self.prompts[-1],
                       SetUserPreferenceToggle=lambda k, v: self.prompts.append(v))
        self.feature.Select2 = lambda append, mark: self.select(self.feature, append)
        self.driver.Select4 = lambda append, data: self.select(self.driver, append)
        self.manager.InsertSketch = Mock(side_effect=self.leave)
        self.result = dict(added_pairs=0, setter_attempted=False, cleanup_errors=[])
        self.keys = [(1, 0, 1), (1, 0, 2)]
        self.check = Mock()
        self.canonical = {obj.reference: obj for obj in (self.driver, self.neighbor)}
        capture = patch.object(selection, "capture_verified_reference", side_effect=lambda a, e, s: s.reference)
        resolve = patch.object(selection, "resolve_verified_reference", side_effect=lambda e, v: self.canonical[v])
        for stub in (capture, resolve):
            self.addCleanup(stub.stop)
            stub.start()

    def bindings(self):
        return selection.CircleBindings(self.app, self.doc, self.sketch, self.selection,
                                        dict(zip(self.keys, (self.driver, self.neighbor))), self.keys)

    def select(self, obj, append):
        self.assertTrue(append)
        self.current.append(obj)
        return True

    def enter(self):
        self.manager.ActiveSketch = self.sketch
        self.current.clear()

    def leave(self, update):
        self.manager.ActiveSketch = None
        self.current.clear()

    def edit(self):
        indexed = {self.keys[0]: dict(geometry=dict(center_mm=dict(x=1, y=2)))}
        values = dict(mode="create", segment_ids=["a", "b"], from_mm=3., diameter_mm=4.)
        with patch.object(host, "_live", return_value=dict(zip(self.keys, (self.driver, self.neighbor)))), \
             patch.object(host, "_variant", side_effect=lambda kind, value: value), \
             patch.object(host, "_annotation_location", return_value=(0, 0, 0)), \
             patch.object(host, "observe_relations", return_value=[dict(kind="equal_radius", first="a", second="b")]):
            host._edit(self.app, self.doc, self.feature, self.sketch, self.manager, indexed,
                       self.keys, values, self.result, self.check, "Default", None)

    def test_sketch_changed_during_lease_check(self):
        def replace():
            if self.current:
                self.current[:] = [self.neighbor]
        self.check.side_effect = replace
        with self.assertRaisesRegex(ValueError, "identity"):
            self.edit()
        self.doc.EditSketch.assert_not_called()
        self.manager.InsertSketch.assert_not_called()
        self.doc.ClearSelection2.assert_not_called()
        self.assertIs(self.current[0], self.neighbor)
        self.assertTrue(self.result["cleanup_errors"])
        self.assertEqual(self.result["added_pairs"], 0)

    def test_selected_driver_replaced_after_prompt_changes(self):
        def replace(key, value):
            self.prompts.append(value)
            if not value:
                self.current[:] = [self.neighbor]
        self.app.SetUserPreferenceToggle = replace
        with self.assertRaisesRegex(ValueError, "driver selection"):
            self.edit()
        self.assertEqual(self.prompts, [True, False, True])
        self.doc.AddDiameterDimension2.assert_not_called()
        self.doc.ClearSelection2.assert_not_called()
        self.manager.InsertSketch.assert_called_once_with(True)
        self.assertEqual(self.result["added_pairs"], 1)
        self.assertTrue(self.result["may_have_changed"])
        self.assertFalse(self.result["setter_attempted"])

    def test_unmarked_view_cannot_substitute_equal_local_id(self):
        self.current.append(self.driver)
        self.manager.ActiveSketch = self.sketch
        duplicate = Obj(**dict(vars(self.driver), reference=b"substitute"))
        self.canonical[duplicate.reference] = duplicate
        self.selection.GetSelectedObject6 = lambda i, mark: self.driver if mark == -1 else duplicate
        with self.assertRaisesRegex(ValueError, "reference"):
            self.bindings().selected(self.keys[0])

    def test_pair_selected_by_solver_only_clears_both_verified_original_circles(self):
        self.manager.ActiveSketch = self.sketch
        self.doc.ClearSelection2.side_effect = lambda all_marks: self.current.clear()
        self.current[:] = [Obj(**vars(self.driver)), Obj(**vars(self.neighbor))]
        self.assertIsNot(self.current[0], self.driver)
        self.bindings().clear_pair(*self.keys)
        self.doc.ClearSelection2.assert_called_once_with(True)
        self.assertFalse(self.current)

    def test_never_clear_wrong_or_unverified_pair(self):
        self.manager.ActiveSketch = self.sketch
        changed = Obj(**dict(vars(self.driver), GetCenterPoint2=object()))
        for wrong in ([self.driver], [self.driver, self.neighbor, changed],
                      [changed, self.neighbor], [self.neighbor, self.driver], [self.driver, self.driver]):
            self.current[:] = wrong
            with self.subTest(count=len(wrong)), self.assertRaises(ValueError):
                self.bindings().clear_pair(*self.keys)
            self.doc.ClearSelection2.assert_not_called()

    def test_partial_write_and_selected_objects_preserved_on_wrong_relation_pair(self):
        def select_other(pair, kind):
            self.current[:] = [self.neighbor, self.driver]
            return object()
        self.sketch.RelationManager.AddRelation.side_effect = select_other
        with self.assertRaisesRegex(ValueError, "driver selection"):
            self.edit()
        self.assertEqual(self.result["added_pairs"], 1)
        self.doc.AddDiameterDimension2.assert_not_called()
        self.doc.ClearSelection2.assert_not_called()
        self.manager.InsertSketch.assert_called_once_with(True)

    def test_no_unknown_mark_type_or_asymmetric_comparison(self):
        self.current.append(self.feature)
        for attr, value in (("GetSelectedObjectMark", False), ("GetSelectedObjectCount2", True),
                            ("GetSelectedObjectMark", 4), ("GetSelectedObjectType3", 10)):
            with self.subTest(attr=attr), patch.object(self.selection, attr, return_value=value), \
                    self.assertRaises((ValueError, RuntimeError)) as failure:
                selection.selected_sketch(self.app, self.selection, self.feature)
            self.assertIn("selection", str(failure.exception))
        self.app.IsSame = Mock(side_effect=[1, 0])
        with self.assertRaisesRegex(ValueError, "identity"):
            selection.selected_sketch(self.app, self.selection, self.feature)

    def test_same_selection_reaches_native_call_once(self):
        with self.assertRaisesRegex(RuntimeError, "native call"):
            self.edit()
        self.doc.AddDiameterDimension2.assert_called_once_with(0, 0, 0)
        self.manager.InsertSketch.assert_called_once_with(True)
        self.assertEqual(self.result["cleanup_errors"], [])
        self.assertEqual(self.prompts, [True, False, True])
