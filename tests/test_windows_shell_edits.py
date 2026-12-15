"""T18 portable negative controls; these mocks are not native evidence."""

from contextlib import ExitStack
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli import shell_edit as contract
from swcli.hosts import windows_shell_edits as shell
from swcli.hosts.windows_entity_observation import FaceBinding
from test_windows_shells import plane


class Definition:
    def __init__(self):
        self.value = .002
        self.sets = 0
        self.setter_error = None
        self.AccessSelections = Mock(return_value=True)
        self.ReleaseSelectionAccess = Mock(spec=[])

    @property
    def Thickness(self):
        return self.value

    @Thickness.setter
    def Thickness(self, value):
        self.sets += 1
        self.value = value
        if self.setter_error:
            raise self.setter_error


def proof(t=3):
    return dict(thickness_mm=t, direction="inward", removed_faces=1, multiple_thickness_faces=0,
                opening_identity_verified=True, feature_identity_verified=True)


def geometry(t=3):
    return dict(volume_mm3=6288 if t == 3 else 4512, face_count=11, rim_loop_count=2,
                wall_distances_mm=[t] * 5, body_check_faults=0)


class ShellEditLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.definition = Definition()
        self.feature = SimpleNamespace(GetDefinition=lambda: self.definition, ModifyDefinition=Mock(return_value=True))
        self.document = SimpleNamespace(Extension=object(), EditRebuild3=Mock(spec=[], return_value=True),
            SelectionManager=SimpleNamespace(GetSelectedObjectCount2=Mock(return_value=0)))
        self.app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        self.state = dict(configuration="Default", update_stamp=12, modified=False, editing=False, foreground_present=True)
        self.guard = self.stack.enter_context(patch.object(shell, "_guard", side_effect=lambda *a, **k: (dict(self.state), None, self.document)))
        self.stack.enter_context(patch.object(shell, "_state", side_effect=lambda *a: (dict(self.state), None, self.document)))
        self.stack.enter_context(patch.object(shell, "_null_dispatch", return_value=None))
        self.stack.enter_context(patch.object(shell, "capture_verified_reference", return_value=b"original-shell"))
        self.observe = self.stack.enter_context(patch.object(shell, "_definition", side_effect=self.read))
        self.geometry = self.stack.enter_context(patch.object(shell, "geometry", side_effect=lambda a, d, t: geometry(t)))
        self.consume = Mock()
        self.context = Mock()
        self.trace = []
        self.stack.enter_context(patch.object(shell, "_call", side_effect=self.native_call))

    def native_call(self, name, function):
        self.trace.append(name)
        return function()

    def read(self, app, document, definition, feature, feature_ref, opening_ref, thickness):
        if abs(definition.Thickness - thickness / 1000) > 1e-12:
            raise RuntimeError("wrong observed thickness")
        return proof(thickness)

    def call(self, thickness=3):
        return shell.set_shell_thickness(app=self.app, document=self.document, feature=self.feature,
            opening_reference=b"original-opening", thickness_mm=thickness, check_context=self.context, consume=self.consume)

    def test_success_is_exactly_one_setter_and_commit_not_creation(self):
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(self.definition.sets, 1)
        self.feature.ModifyDefinition.assert_called_once_with(self.definition, self.document, None)
        self.consume.assert_called_once()
        # One release belongs to the NEW read scope; edit scope was committed.
        self.definition.ReleaseSelectionAccess.assert_called_once()
        self.assertEqual(self.trace.count("Feature.ModifyDefinition"), 1)
        self.assertNotIn("ReleaseSelectionAccess(abort-before-commit)", self.trace)
        self.assertLess(self.trace.index("Shell.Thickness.set"), self.trace.index("Feature.ModifyDefinition"))
        self.assertEqual(contract.decode_readback(result["readback_reference"]), (b"original-shell", b"original-opening", "Default"))

    def test_invalid_targets_never_access_or_consume(self):
        for value in (True, None, "3", 0, -1, 2, 2.5, 10, 15, 20, 9.99999, float("nan"), float("inf")):
            with self.subTest(value=value):
                result = self.call(value)
                self.assertFalse(result["ok"])
                self.assertFalse(any(result["mutation"].values()))
        self.definition.AccessSelections.assert_not_called()
        self.feature.ModifyDefinition.assert_not_called()
        self.consume.assert_not_called()

    def test_failed_guard_and_context_never_access(self):
        for failure in (self.guard, self.context, self.geometry):
            with self.subTest(failure=failure):
                original = failure.side_effect
                failure.side_effect = RuntimeError("guard failed")
                result = self.call()
                failure.side_effect = original
                self.assertFalse(result["ok"])
        self.definition.AccessSelections.assert_not_called()
        self.consume.assert_not_called()

    def test_get_definition_side_effect_is_detected_before_selection_access(self):
        def changed():
            self.state["update_stamp"] += 1
            return self.definition
        self.feature.GetDefinition = changed
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.consume.assert_not_called()
        self.definition.AccessSelections.assert_not_called()
        self.feature.ModifyDefinition.assert_not_called()

    def test_rollback_observation_stamp_change_is_not_adopted_for_setter(self):
        def changed(*args):
            self.state["update_stamp"] += 1
            return proof(2)
        self.observe.side_effect = changed
        result = self.call()
        self.assertFalse(result["ok"])
        self.consume.assert_called_once()
        self.assertEqual(self.definition.sets, 0)
        self.feature.ModifyDefinition.assert_not_called()
        self.definition.ReleaseSelectionAccess.assert_called_once()

    def test_access_unknown_is_consumed_without_guessed_release(self):
        for value in (False, None, 0, 1):
            with self.subTest(value=value):
                self.definition.AccessSelections.return_value = value
                result = self.call()
                self.assertFalse(result["ok"])
                self.assertTrue(result["mutation"]["may_have_changed"])
                self.assertFalse(result["mutation"]["staging_attempted"])
        self.definition.ReleaseSelectionAccess.assert_not_called()
        self.feature.ModifyDefinition.assert_not_called()

    def test_wrong_identity_before_setter_releases_and_preserves_first_error(self):
        self.observe.side_effect = RuntimeError("wrong original opening")
        self.definition.ReleaseSelectionAccess.side_effect = RuntimeError("release failed")
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["message"], "wrong original opening")
        self.assertEqual(result["cleanup_errors"][0]["stage"], "release-before-commit")
        self.assertEqual(self.definition.sets, 0)
        self.feature.ModifyDefinition.assert_not_called()

    def test_setter_throw_burns_attempt_and_never_commits(self):
        self.definition.setter_error = RuntimeError("setter uncertain")
        result = self.call()
        self.assertEqual(self.definition.sets, 1)
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["staging_attempted"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.feature.ModifyDefinition.assert_not_called()
        self.definition.ReleaseSelectionAccess.assert_called_once()

    def test_staging_identity_or_state_change_stops_commit(self):
        original = self.observe.side_effect
        def read(*args):
            if args[-1] == 3:
                raise RuntimeError("non-thickness parameter changed")
            return original(*args)
        self.observe.side_effect = read
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertEqual(self.definition.sets, 1)
        self.feature.ModifyDefinition.assert_not_called()

    def test_modify_false_unknown_or_exception_never_retry_release_or_rebuild(self):
        for value in (False, None, 1, RuntimeError("commit uncertain")):
            with self.subTest(value=value):
                self.definition.value = .002
                self.feature.ModifyDefinition.reset_mock()
                self.feature.ModifyDefinition.side_effect = value if isinstance(value, Exception) else None
                self.feature.ModifyDefinition.return_value = value
                result = self.call()
                self.assertFalse(result["ok"])
                self.assertTrue(result["mutation"]["commit_attempted"])
                self.assertFalse(result["mutation"]["committed"])
                self.feature.ModifyDefinition.assert_called_once()
        self.definition.ReleaseSelectionAccess.assert_not_called()
        self.document.EditRebuild3.assert_not_called()

    def test_rebuild_failure_retains_committed_status(self):
        self.document.EditRebuild3.return_value = False
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["committed"])
        self.definition.ReleaseSelectionAccess.assert_not_called()

    def test_postflight_identity_and_release_failure_preserve_first_error(self):
        self.observe.side_effect = [proof(2), proof(3), RuntimeError("postflight original face lost")]
        self.definition.ReleaseSelectionAccess.side_effect = RuntimeError("postflight release failed")
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["message"], "postflight original face lost")
        self.assertEqual(result["cleanup_errors"][0]["stage"], "release-read")
        self.assertTrue(result["mutation"]["committed"])

    def test_postflight_release_only_failure_is_not_success(self):
        self.definition.ReleaseSelectionAccess.side_effect = RuntimeError("release failed")
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["cleanup_errors"]), 1)

    def test_postflight_geometry_failure_is_not_success(self):
        self.geometry.side_effect = [geometry(2), RuntimeError("fake 3mm geometry")]
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["committed"])

    def verify(self):
        with patch.object(shell, "resolve_verified_reference", return_value=self.feature):
            return shell.verify_shell_opening(app=self.app, document=self.document, expected_update_stamp=12,
                check_context=self.context, readback_reference=contract.encode_readback(b"f", b"o", "Default"))

    def prepare_read(self):
        from pathlib import Path
        import tempfile
        path = Path(self.stack.enter_context(tempfile.TemporaryDirectory())) / "part.SLDPRT"
        path.write_bytes(b"saved part")
        self.document.GetPathName = str(path)
        self.document.IsOpenedReadOnly = True
        self.document.IsOpenedViewOnly = False
        self.definition.value = .003
        self.definition.AccessSelections.side_effect = lambda *a: self.state.update(update_stamp=13) or True
        self.definition.ReleaseSelectionAccess.side_effect = lambda: self.state.update(update_stamp=14)
        return path

    def test_passive_rejects_without_selection_access(self):
        result = shell.inspect_shell(app=self.app, document=self.document,
            readback_reference=contract.encode_readback(b"f", b"o", "Default"))
        self.assertFalse(result["ok"])
        self.assertFalse(any(result["mutation"].values()))
        self.definition.AccessSelections.assert_not_called()
        self.assertFalse(self.trace)

    def test_verify_opening_exact_boundaries_and_no_write(self):
        self.prepare_read()
        result = self.verify()
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertEqual([call.args[0] for call in self.context.call_args_list], [12, 12, 12, 13, 13, 14, 14])
        self.assertEqual(self.definition.sets, 0)
        self.feature.ModifyDefinition.assert_not_called()
        self.document.EditRebuild3.assert_not_called()
        self.definition.ReleaseSelectionAccess.assert_called_once()
        self.assertEqual(result["final_stamp"], 14)
        self.guard.assert_called_with(self.app, self.document, self.feature, read_only=True)

    def test_scoped_drift_even_if_final_matches(self):
        self.prepare_read()
        self.definition.AccessSelections.side_effect = lambda *a: self.state.update(update_stamp=14) or True
        result = self.verify()
        self.assertFalse(result["ok"])
        self.observe.assert_not_called()
        self.definition.ReleaseSelectionAccess.assert_called_once()

    def test_release_stamp_drift(self):
        self.prepare_read()
        self.definition.ReleaseSelectionAccess.side_effect = lambda: self.state.update(update_stamp=15)
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertEqual(result["cleanup_errors"][0]["stage"], "readback-state")

    def test_lease_lost_inside_scope_still_releases(self):
        self.prepare_read()
        def expire(stamp):
            if stamp == 13:
                raise RuntimeError("lease lost")
        self.context.side_effect = expire
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["message"], "lease lost")
        self.definition.ReleaseSelectionAccess.assert_called_once()

    def test_bytes_drift_refused_even_with_matching_final_stamp(self):
        path = self.prepare_read()
        self.geometry.side_effect = lambda *args: path.write_bytes(b"other") and geometry()
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertIn("bytes", result["error"]["message"])

    def test_dirty_after_release_refused(self):
        self.prepare_read()
        self.definition.ReleaseSelectionAccess.side_effect = lambda: self.state.update(update_stamp=14, modified=True)
        self.assertFalse(self.verify()["ok"])

    def test_preflight_writable_or_view_only_refused(self):
        self.prepare_read()
        for ro, view in ((False, False), (True, True)):
            self.document.IsOpenedReadOnly, self.document.IsOpenedViewOnly = ro, view
            self.assertFalse(self.verify()["ok"])
        self.definition.AccessSelections.assert_not_called()

    def test_failed_scope_does_not_release_unknown_access(self):
        self.prepare_read()
        self.definition.AccessSelections.side_effect = lambda *args: False
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.definition.ReleaseSelectionAccess.assert_not_called()

    def test_wrong_opening_and_release_fault_preserve_first_error(self):
        self.prepare_read()
        self.observe.side_effect = RuntimeError("wrong opening")
        self.definition.ReleaseSelectionAccess.side_effect = RuntimeError("failed release")
        result = self.verify()
        self.assertEqual(result["error"]["message"], "wrong opening")
        self.assertEqual(result["cleanup_errors"][0]["stage"], "release-read")
        self.definition.ReleaseSelectionAccess.assert_called_once()


class ShellGeometryTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.body = SimpleNamespace(IsSheetMetal=False, Visible=True, Check3=SimpleNamespace(Count=0))
        self.rows = [plane(s) for s in contract.AFTER_FACES]
        self.bindings = [FaceBinding(SimpleNamespace(GetLoopCount=2 if i == 10 else 1), self.body, bytes([i])) for i in range(11)]
        self.stack.enter_context(patch.object(shell, "observe_part_faces_with_handles",
            side_effect=lambda *a: ({"ok": True, "faces": self.rows}, self.bindings)))
        self.stack.enter_context(patch.object(shell, "_single_body", return_value=self.body))
        self.volume = self.stack.enter_context(patch.object(shell, "_volume", return_value=6288))

    def test_all_five_distances_and_volume(self):
        self.assertEqual(shell.geometry(None, None, 3), geometry(3))

    def test_each_face_wrong_normal_area_position_rejected(self):
        original = deepcopy(self.rows)
        for index, spec in enumerate(contract.AFTER_FACES):
            for field in ("normal", "area", "position"):
                with self.subTest(index=index, field=field):
                    self.rows = deepcopy(original)
                    row = self.rows[index]
                    if field == "normal":
                        row["surface_geometry"]["plane"]["outward_normal"][spec[0]] *= -1
                    elif field == "area":
                        row["area_mm2"] += 1
                    else:
                        row["surface_geometry"]["plane"]["point_mm"][spec[0]] += .1
                    with self.assertRaises(RuntimeError):
                        shell.geometry(None, None, 3)

    def test_wrong_body_fault_shapes_hidden_and_sheet_metal_refuse(self):
        for faults in (None, SimpleNamespace(Count=False), SimpleNamespace(Count=1), SimpleNamespace(Count=-1)):
            self.body.Check3 = faults
            with self.subTest(faults=faults), self.assertRaises(RuntimeError):
                shell.geometry(None, None, 3)
        self.body.Check3 = SimpleNamespace(Count=0)
        for key in ("Visible", "IsSheetMetal"):
            setattr(self.body, key, not getattr(self.body, key))
            with self.assertRaises(RuntimeError):
                shell.geometry(None, None, 3)
            setattr(self.body, key, not getattr(self.body, key))

    def test_duplicate_face_closed_rim_and_wrong_volume_refuse(self):
        self.rows[-1] = deepcopy(self.rows[0])
        with self.assertRaises(RuntimeError):
            shell.geometry(None, None, 3)
        self.rows = [plane(s) for s in contract.AFTER_FACES]
        self.bindings[-1].face.GetLoopCount = 1
        with self.assertRaises(RuntimeError):
            shell.geometry(None, None, 3)
        self.bindings[-1].face.GetLoopCount = 2
        self.volume.return_value = 4512
        with self.assertRaises(RuntimeError):
            shell.geometry(None, None, 3)


class ShellDefinitionIdentityTests(unittest.TestCase):
    def test_original_face_and_feature_resolve_not_geometry_fallback(self):
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        feature, body = object(), object()
        opening = SimpleNamespace(GetBody=body)
        document = SimpleNamespace(Extension=object())
        definition = SimpleNamespace(Thickness=.002, Direction=False, FacesRemovedCount=1,
            GetMultipleThicknessFacesCount=0, FacesRemoved=[opening])
        rows = [plane(s) for s in shell.BOX_FACES]
        bindings = [FaceBinding(opening if i == 5 else object(), body, bytes([i])) for i in range(6)]
        with patch.object(shell, "observe_part_faces_with_handles", return_value=({"ok": True, "faces": rows}, bindings)), \
                patch.object(shell, "_volume", return_value=12000), \
                patch.object(shell, "resolve_verified_reference", side_effect=[feature, opening]) as resolve:
            self.assertEqual(shell._definition(app, document, definition, feature, b"f", b"o", 2), proof(2))
            self.assertEqual([c.args[1] for c in resolve.call_args_list], [b"f", b"o"])
            for resolved in ([object(), opening], [feature, object()]):
                resolve.side_effect = resolved
                with self.assertRaises(RuntimeError):
                    shell._definition(app, document, definition, feature, b"f", b"o", 2)
            app.IsSame = lambda a, b: True
            resolve.side_effect = [feature, opening]
            with self.assertRaises(RuntimeError):
                shell._definition(app, document, definition, feature, b"f", b"o", 2)


class ShellGuardTests(unittest.TestCase):
    def test_standard_template_requires_exact_suffix_and_controls(self):
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        make = lambda kind: SimpleNamespace(GetTypeName2=kind)
        tree = [make(k) for k in shell._TEMPLATE]
        table = tree[-1]
        table.GetFirstSubFeature = table.GetNextSubFeature = None
        tree[-2].GetFirstSubFeature = table
        shell_obj = make("Shell")
        tree.extend([make("ProfileFeature"), make("Extrusion"), shell_obj])
        doc = SimpleNamespace(Extension=SimpleNamespace(HasDesignTable=False),
                              GetEquationMgr=SimpleNamespace(GetCount=0))
        with patch.object(shell, "_list_features", return_value=tree) as features, patch.object(shell, "_feature_error"):
            self.assertEqual(shell._tree(app, doc, shell_obj), tree)
            for bad in (tree + [make("RefPlane")], tree[:6]+tree[7:], tree[:-1]+[make("Cut"), shell_obj]):
                features.return_value = bad
                with self.assertRaises(RuntimeError):
                    shell._tree(app, doc, shell_obj)
            features.return_value = tree
            for obj, key, value in ((table, "GetNextSubFeature", make("Cut")),
                                    (doc.Extension, "HasDesignTable", True), (doc.GetEquationMgr, "GetCount", 1)):
                with patch.object(obj, key, value), self.assertRaises(RuntimeError):
                    shell._tree(app, doc, shell_obj)

    def test_unknown_downstream_duplicate_or_foreign_shell_refused(self):
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        boss = SimpleNamespace(GetTypeName2="Boss")
        feature = SimpleNamespace(GetTypeName2="Shell")
        extra = SimpleNamespace(GetTypeName2="RefPlane")
        with patch.object(shell, "_list_features", return_value=[extra, boss, feature]) as items, \
                patch.object(shell, "_feature_error"):
            self.assertEqual(shell._tree(app, None, feature), [extra, boss, feature])
            for tree in ([boss, feature, feature], [boss, feature, SimpleNamespace(GetTypeName2="Fillet")],
                         [boss, feature, SimpleNamespace(GetTypeName2="UnknownFolder")], [boss]):
                items.return_value = tree
                with self.assertRaises(RuntimeError):
                    shell._tree(app, None, feature)
            items.return_value = [boss, SimpleNamespace(GetTypeName2="Shell")]
            with self.assertRaises(RuntimeError):
                shell._tree(app, None, feature)

    def test_protected_state_configuration_edit_mode_and_selection_refuse(self):
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        feature = SimpleNamespace(GetTypeName2="Shell")
        doc = SimpleNamespace(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
            SelectionManager=SimpleNamespace(GetSelectedObjectCount2=lambda mark: 0))
        state = dict(configuration="Default", update_stamp=1, modified=False, editing=False)
        good = dict(configurations=["Default"], equation_count=0, has_design_table=False, view_only=False,
                    suppressed=False, frozen=False, rolled_back=False, read_only=False, command=dict(ui_active=False))
        with patch.object(shell, "_state", return_value=(state, None, doc)) as observed, \
                patch.object(shell, "_tree", return_value=[feature]), \
                patch.object(shell, "_controls", return_value=good) as controls, \
                patch.object(shell, "_running_command", return_value=dict(ui_active=False)):
            shell._guard(app, doc, feature)
            for field in ("has_design_table", "view_only", "suppressed", "frozen", "rolled_back", "read_only"):
                controls.return_value = dict(good, **{field: True})
                with self.subTest(field=field), self.assertRaises(RuntimeError):
                    shell._guard(app, doc, feature)
            for field, value in (("equation_count", 1), ("configurations", ["Default", "Other"])):
                controls.return_value = dict(good, **{field: value})
                with self.assertRaises(RuntimeError):
                    shell._guard(app, doc, feature)
            controls.return_value = good
            for field, value in (("GetType", True), ("GetType", 2), ("IsOpenedReadOnly", True), ("IsOpenedViewOnly", True)):
                original = getattr(doc, field)
                setattr(doc, field, value)
                with self.assertRaises(RuntimeError):
                    shell._guard(app, doc, feature)
                setattr(doc, field, original)
            for count in (True, False, 1, None):
                doc.SelectionManager.GetSelectedObjectCount2 = lambda mark: count
                with self.assertRaises(RuntimeError):
                    shell._guard(app, doc, feature)
            doc.SelectionManager.GetSelectedObjectCount2 = lambda mark: 0
            for edited in (object(),):
                observed.return_value = (state, edited, doc)
                with self.assertRaises(RuntimeError):
                    shell._guard(app, doc, feature)


if __name__ == "__main__":
    unittest.main()
