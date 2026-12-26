"""Controls for the single-mate feature identity and mutation boundary."""
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli import cli
from swcli.assembly_mate_contracts import CREATE, DELETE, EDIT, TARGETS
from swcli.daemon import server
from swcli.hosts import windows_assembly_mate_mutation as native

import test_assembly_mate_creation as fixture


class AssemblyMateEditDeleteTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.AssemblyMateCreationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.doc, self.app = self.fx.doc, self.fx.app
        for kind, index in (("coincident", 0), ("concentric", 1)):
            created = self.fx.call(CREATE, self.fx.values(kind, index))
            self.assertTrue(created["ok"], created)
            self.doc.GetSaveFlag = False
            self.fx.context["expected_update_stamp"] = created["update_stamp"]
        targets = self.fx.call(TARGETS, {})
        self.prior, self.survivor = targets["mates"]
        self.target, self.other = self.fx.mates.features
        self.values = dict(snapshot_id=targets["snapshot_id"], mate_id=self.prior["mate_id"])
        self.selection = []
        self.doc.SelectionManager.GetSelectedObjectCount2 = lambda mark: len(self.selection)
        self.doc.SelectionManager.GetSelectedObject6 = lambda index, mark: self.selection[index-1]
        self.doc.ClearSelection2 = mock.Mock(side_effect=lambda all_marks: self.selection.clear())

        def select(append, mark):
            self.assertIs(append, True)
            self.assertEqual(mark, 0)
            self.selection.append(self.target)
            return True

        self.target.Select2 = mock.Mock(side_effect=select)
        self.target.GetChildren = None
        self.target.GetFirstSubFeature = None
        self.doc.Extension.DeleteSelection2 = mock.Mock(side_effect=self.delete_native)

    def delete_native(self, flags):
        self.assertEqual(flags, 0)
        self.assertEqual(self.selection, [self.target])
        self.selection.clear()
        self.fx.mates.all_features.remove(self.target)
        self.fx.mates.group.GetFirstSubFeature = self.other
        for component in self.fx.mates.f.components:
            component.GetMates.return_value = component.GetMates.return_value[1:]
        self.doc.GetSaveFlag = True
        self.doc.stamp_reader.return_value += 1
        return True

    def test_delete_preserves_spectator_and_requires_explicit_save(self):
        same = self.app.IsSame.side_effect
        def reject_disposed(a, b):
            if (a is self.target or b is self.target) and self.doc.GetSaveFlag:
                raise RuntimeError("cannot compare disposed IFeature")
            return same(a, b)
        self.app.IsSame.side_effect = reject_disposed
        result = self.fx.call(DELETE, self.values)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["previous_mate"], self.prior)
        self.assertIs(result["deleted"], True)
        self.doc.Extension.DeleteSelection2.assert_called_once_with(0)
        self.doc.Save3.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()
        self.assertEqual(result["cleanup_errors"], [])

    def test_wrong_id_dependents_and_contaminated_selection_refuse(self):
        wrong = self.fx.call(DELETE, dict(self.values, mate_id="am-"+"a"*64))
        self.assertEqual(wrong["error"]["type"], "AssemblyMateNotFound")
        self.target.GetChildren = (self.other,)
        dependent = self.fx.call(DELETE, self.values)
        self.assertEqual(dependent["error"]["type"], "MateDeleteHasDependents")
        self.target.Select2.assert_not_called()
        self.target.GetChildren = None
        self.target.Select2.side_effect = lambda *args: self.selection.extend((self.target,self.other)) or True
        contaminated = self.fx.call(DELETE, self.values)
        self.assertEqual(contaminated["error"]["type"], "MateSelectionChanged")
        self.assertFalse(contaminated["mutation"]["attempted"])
        self.assertEqual(len(contaminated["cleanup_errors"]), 1)
        self.doc.Extension.DeleteSelection2.assert_not_called()
        self.doc.ClearSelection2.assert_not_called()

    def test_native_delete_failure_consumes_snapshot_and_first_error_survives_cleanup(self):
        def fail(_):
            self.selection.append(self.other)
            raise RuntimeError("first native delete fault")
        self.doc.Extension.DeleteSelection2.side_effect = fail
        result = self.fx.call(DELETE, self.values)
        self.assertEqual(result["error"]["message"], "first native delete fault")
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertFalse(result["mutation"]["native_succeeded"])
        self.assertEqual(len(result["cleanup_errors"]), 1)
        self.selection.clear()
        stale = self.fx.call(DELETE, self.values)
        self.assertEqual(stale["error"]["type"], "AssemblyMateStale")
        self.assertFalse(stale["mutation"]["attempted"])
        self.doc.Extension.DeleteSelection2.assert_called_once()
        response = server._error_response("mate-delete", "NativeCommandRestoreFailed", "restore fault")
        server._preserve_mate_mutation_receipt(response, DELETE, result, RuntimeError("restore fault"))
        self.assertEqual(response["error"]["code"], "NativeCommandRestoreFailed")
        self.assertEqual(response["result"]["error"]["message"], "first native delete fault")
        self.assertEqual(response["result"]["cleanup_errors"], result["cleanup_errors"])

    def test_edit_stages_exact_faces_on_original_feature_and_stops_on_native_refusal(self):
        draft = fixture.Draft()
        draft.MateAlignment = 0
        self.target.GetDefinition = draft
        exact_faces = (object(), object())
        self.target.ModifyDefinition = mock.Mock(return_value=False)
        with mock.patch.object(native.common, "_bindings", return_value=exact_faces):
            result = self.fx.call(EDIT, dict(self.values, fixed_face_index=1, floating_face_index=1))
        self.assertEqual(result["error"]["type"], "MateEditFailed")
        self.assertEqual(draft.EntitiesToMate, exact_faces)
        data, document, component = self.target.ModifyDefinition.call_args.args
        self.assertIs(data, draft)
        self.assertIs(document, self.doc)
        self.assertIsNone(component.value)
        self.assertTrue(result["mutation"]["attempted"])
        self.assertFalse(result["mutation"]["native_succeeded"])
        self.target.Select2.assert_not_called()

    def test_delete_focus_lost_stops_before_rebuild(self):
        def lose_focus(flags):
            applied = self.delete_native(flags)
            self.app.ActiveDoc = self.fx.mates.part
            return applied

        self.doc.EditRebuild3.reset_mock()
        self.doc.Extension.DeleteSelection2.side_effect = lose_focus
        result = self.fx.call(DELETE, self.values)
        self.assertEqual(result["error"]["type"], "AssemblyNotActive")
        self.assertTrue(all(result["mutation"].values()))
        self.doc.EditRebuild3.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()

    def test_edit_lease_lost_stops_before_rebuild(self):
        draft = fixture.Draft()
        draft.MateAlignment = 0
        self.target.GetDefinition = draft

        def expire(*args):
            self.fx.documents.release_lease(self.fx.context["lease_id"], session_id="mates")
            return True

        self.doc.EditRebuild3.reset_mock()
        self.target.ModifyDefinition = mock.Mock(side_effect=expire)
        with mock.patch.object(native.common, "_bindings", return_value=(object(), object())):
            result = self.fx.call(EDIT, dict(self.values, fixed_face_index=1, floating_face_index=1))
        self.assertEqual(result["error"]["type"], "DocumentLeaseNotFound")
        self.assertTrue(all(result["mutation"].values()))
        self.doc.EditRebuild3.assert_not_called()

    def test_edit_native_true_without_new_geometry_is_partial_failure(self):
        draft = fixture.Draft()
        draft.MateAlignment = 0
        self.target.GetDefinition = draft

        def native_true(*args):
            self.doc.GetSaveFlag = True
            self.doc.stamp_reader.return_value += 1
            return True

        self.target.ModifyDefinition = mock.Mock(side_effect=native_true)
        with mock.patch.object(native.common, "_bindings", return_value=(object(), object())):
            result = self.fx.call(EDIT, dict(self.values, fixed_face_index=1, floating_face_index=1))
        self.assertEqual(result["error"]["type"], "MateVerificationFailed")
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("mate", result)

    def test_all_feature_guard_rejects_substitution_even_with_same_count(self):
        inventory = NS(features=(("RefPlane", self.other), ("MateCoincident", self.target)))
        changed = NS(features=(("RefPlane", object()), ("MateCoincident", self.target)))
        with self.assertRaisesRegex(Exception, "unrelated native feature"):
            native._all_features(self.app, inventory, changed, None)

    def test_cli_requires_exact_edit_and_delete_context(self):
        doc = self.fx.context["document_id"]
        lease = self.fx.context["lease_id"]
        tokens = [self.values["mate_id"], "--snapshot-id", self.values["snapshot_id"],
                  "--document", doc, "--if-update-stamp", "9", "--lease", lease, "--json"]
        for kind, operation, extra in (("delete", DELETE, []),
                ("edit", EDIT, ["--fixed-face-index","1","--floating-face-index","2"])):
            parsed = cli._typed_operation(cli.build_parser().parse_args(["assembly","mates",kind,*tokens,*extra]))
            self.assertEqual(parsed[0], operation)
            self.assertEqual(parsed[3:], (doc, 9, lease))
            self.assertEqual(parsed[1]["mate_id"], self.values["mate_id"])
