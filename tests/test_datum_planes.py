"""Datum frame and native transaction controls, independent of COM availability."""
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from swcli import datum_planes as c
from swcli.hosts import windows_datum_planes as h
from swcli.hosts import windows_reference_planes as legacy
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result

CONTEXT = dict(document_id="d-abcdef", expected_update_stamp=12, lease_id="l-abcdefghjkmn")
FRONT = [1., 0, 0, 0, 1., 0, 0, 0, 1., 0, 0, 0, 1., 0, 0, 0]
TOP = [1., 0, 0, 0, 0, -1., 0, 1., 0, 0, 0, 0, 1., 0, 0, 0]
RIGHT = [0, 0, -1., 0, 1., 0, 1., 0, 0, 0, 0, 0, 1., 0, 0, 0]


def shifted(x):
    return RIGHT[:9] + [x / 1000] + RIGHT[10:]


class DatumTests(TestCase):
    def setUp(self):
        self.all = []
        self.doc = doc = NS(GetType=1, GetConfigurationCount=1, GetSaveFlag=False, GetUpdateStamp=12,
                            SketchManager=NS(ActiveSketch=None), IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                            ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")),
                            GetEquationMgr=NS(GetCount=0), Extension=NS(HasDesignTable=False))
        doc.FirstFeature = lambda: self.all[0]
        self.app = NS(RevisionNumber="33.5.0", ActiveDoc=doc, IsSame=lambda a, b: int(a is b))
        self.selected = []
        sel = doc.SelectionManager = NS(
            GetSelectedObjectCount2=lambda m: len(self.selected),
            GetSelectedObjectMark=lambda i: i-1,
            GetSelectedObject6=lambda i, m: self.selected[i-1],
            GetSelectedObjectType3=lambda i, m: 4)
        sel.DeSelect2 = Mock(side_effect=lambda i, m: self.selected.pop(i-1))
        self.features = {}
        self.front, self.top, self.right = [self.add(item) for item in (FRONT, TOP, RIGHT)]
        self.add(None)
        doc.FeatureManager = NS(InsertRefPlane=Mock(side_effect=self.insert))
        doc.EditRebuild3 = Mock(spec=[], return_value=True)
        for module, name, value in [
                (legacy, "_native_windows", lambda: True),
                (legacy, "_running_command", lambda a: {"ui_active": False}),
                (h, "as_plane", lambda x: x), (h, "_null_dispatch", lambda: None),
                (h, "_diagnose_features", lambda d, n: {"healthy": True, "truncated": False})]:
            replacement = patch.object(module, name, value)
            replacement.start()
            self.addCleanup(replacement.stop)

    def add(self, values):
        index = len(self.all)
        item = NS(GetTypeName2="RefPlane" if values else "OriginProfileFeature", Name=f"feature{index}",
                  IsSuppressed=False, IsRolledBack=False, IsFrozen=False, GetOwnerFeature=None, GetChildren=())
        item.GetNextFeature = lambda: self.all[index+1] if index+1 < len(self.all) else None
        item.GetSpecificFeature2 = NS(Transform=NS(ArrayData=values))
        item.Select2 = Mock(side_effect=lambda append, mark: self.selected.append(item) or True)
        self.all.append(item)
        self.features["f-%06d" % index] = item
        return item

    def definition(self, offset):
        ref = [self.right, None, None] if offset is not None else [self.right, self.all[4], None]
        data = NS(offset=offset, Reference=lambda i: ref[i])
        data.AccessSelections = Mock(return_value=True)
        data.ReleaseSelectionAccess = Mock(spec=[], return_value=None)
        data.Constraint = lambda i: ([128, 128, 0] if data.offset is None else
                                     [264 if data.offset < 0 else 8, 0, 0])[i]
        data.AngleOrDistance = lambda i: abs(data.offset or 0) / 1000
        data.ReversedReferenceDirection = lambda i: (data.offset or 0) < 0
        return data

    def insert(self, *args):
        self.args = args
        x = None if args[0] == 128 else (-1 if args[0] == 264 else 1) * args[1] * 1000
        self.target = target = self.add(shifted(11.5 if x is None else x))
        target.GetDefinition = self.definition(x)

        def commit(data, doc, component):
            doc.GetUpdateStamp += 1
            target.GetSpecificFeature2.Transform.ArrayData = shifted(data.offset)
            return True
        target.ModifyDefinition = Mock(side_effect=commit)
        self.doc.GetSaveFlag = True
        self.doc.GetUpdateStamp += 1
        return target.GetSpecificFeature2

    def register(self, item):
        return next(key for key, feature in self.features.items() if item is feature)

    def invoke(self, op, params, live=lambda stamp: None):
        stamp = self.doc.GetUpdateStamp
        result = h.run(self.app, self.doc, op, params, stamp, live, self.features.__getitem__, self.register)
        result.update(document=dict(type=1, active=True, modified=self.doc.GetSaveFlag, update_stamp=self.doc.GetUpdateStamp,
                                    document_id="d-abcdef", title="part", path="", current=True), session_id="test")
        validate_operation_result(op, result)
        if result["ok"]:
            c.correlate(op, result, params, stamp)
        return result

    def offset(self):
        return self.invoke(c.CREATE, dict(base_id=self.register(self.right), signed_offset_mm=-17))

    def edit(self, old=-17):
        return self.invoke(c.EDIT, dict(feature_id=self.register(self.target), base_id=self.register(self.right),
                                        expected_offset_mm=old, signed_offset_mm=23))

    def test_lease_conflict_is_preflight_and_lost_receipt_is_uncertain(self):
        from swcli.daemon.documents import DocumentLeaseConflict
        from swcli.daemon.operations import execute_operation
        from swcli.daemon.reference_plane_operations import preserve_failure
        documents = Mock()
        documents.resolve.return_value = NS(subtract_ticket=None)
        documents.describe.return_value = {"update_stamp": 12}
        documents.require_lease.side_effect = DocumentLeaseConflict("lease required")
        out = execute_operation(self.app, c.LIST, {}, documents=documents, **dict(CONTEXT, lease_id=None))
        self.assertEqual(out["error"]["type"], "DocumentLeaseConflict")
        self.assertFalse(any(out["mutation"].values()))
        validate_operation_result(c.LIST, out)
        uncertain = preserve_failure(c.LIST, None, RuntimeError("no receipt"))
        self.assertTrue(uncertain["mutation"]["may_have_changed"])
        validate_operation_result(c.LIST, uncertain)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(c.LIST, {"ok": False, **uncertain,
                                      "mutation": dict(uncertain["mutation"], attempted=True)})

    def test_signed_flip_then_midplane(self):
        self.doc.IsOpenedReadOnly = True
        self.assertEqual([p["primary"] for p in self.invoke(c.LIST, {})["planes"]], list(c.PRIMARY))
        self.assertFalse(self.offset()["mutation"]["attempted"])
        self.doc.IsOpenedReadOnly = False
        first = self.offset()
        self.assertEqual(self.args, (264, 0.017, 0, 0., 0, 0.))
        self.assertEqual(first["plane"]["plane_to_model"], shifted(-17))
        with patch.object(h, "_put", side_effect=lambda data, x: setattr(data, "offset", x)) as put:
            changed = self.edit()
            put.assert_called_once()
        self.assertEqual(changed["constraints"], [8, 0, 0])
        self.assertEqual(changed["plane"]["feature_id"], first["plane"]["feature_id"])
        self.target.ModifyDefinition.assert_called_once()
        self.assertEqual(self.target.GetDefinition.ReleaseSelectionAccess.call_count, 2)
        result = self.invoke(c.CREATE, dict(base_id=self.register(self.right), second_id=self.register(self.target)))
        self.assertEqual(result["signed_offset_mm"], 11.5)
        self.assertEqual(self.args, (128, 0., 128, 0., 0, 0.))
        self.assertEqual(self.selected, [])
        for field, wrong in (("signed_offset_mm", 12), ("constraints", [8, 0, 0]), ("second", result["base"])):
            with self.subTest(field=field), self.assertRaises(OperationResultInvalid):
                validate_operation_result(c.CREATE, dict(result, **{field: wrong}))

    def test_incompatible_refs_and_stale_or_dependent_edit(self):
        self.assertFalse(self.invoke(c.CREATE, dict(base_id=self.register(self.right),
                                                  second_id=self.register(self.top)))["mutation"]["attempted"])
        self.doc.FeatureManager.InsertRefPlane.assert_not_called()
        self.offset()
        self.assertFalse(self.edit(-8)["mutation"]["attempted"])
        self.target.GetChildren = [object()]
        self.assertFalse(self.edit()["mutation"]["attempted"])
        self.target.ModifyDefinition.assert_not_called()

    def test_release_on_failure_no_second_attempt(self):
        self.offset()
        definition = self.target.GetDefinition
        definition.ReleaseSelectionAccess.side_effect = RuntimeError("release refused")
        with patch.object(h, "_put", side_effect=ValueError("distance not writable")):
            reply = self.edit()
        self.assertTrue(reply["mutation"]["may_have_changed"])
        self.assertFalse(reply["mutation"]["creation_returned"])
        self.assertEqual(reply["error"]["message"], "distance not writable")
        self.assertEqual(reply["cleanup_errors"][0]["error"], "release refused")
        self.assertEqual(definition.ReleaseSelectionAccess.call_count, 2)
        self.target.ModifyDefinition.assert_not_called()

    def test_reject_other_selection_and_response_identity(self):
        self.selected.append(self.front)
        self.assertFalse(self.offset()["mutation"]["attempted"])
        self.doc.SelectionManager.DeSelect2.assert_not_called()
        self.selected.clear()
        done = self.offset()
        corrupted = deepcopy(done)
        corrupted["base"]["feature_id"] = "f-abcdef"
        with self.assertRaisesRegex(ValueError, "reference differs"):
            c.correlate(c.CREATE, corrupted, {"base_id": self.register(self.right)}, 12)
        self.doc.SelectionManager.GetSelectedObject6 = lambda i, mark: self.top
        self.doc.SelectionManager.DeSelect2.reset_mock()
        self.assertFalse(self.offset()["mutation"]["attempted"])
        self.doc.SelectionManager.DeSelect2.assert_not_called()

    def test_reject_rebound_lease_before_insert_and_unknown_return(self):
        def revoked(stamp):
            if self.selected:
                raise ValueError("lost lease")
        result = self.invoke(c.CREATE, dict(base_id=self.register(self.right), signed_offset_mm=10), revoked)
        self.assertEqual(result["error"]["message"], "lost lease")
        self.assertFalse(result["mutation"]["attempted"])
        self.assertFalse(self.selected)
        self.doc.FeatureManager.InsertRefPlane.side_effect = RuntimeError("RPC failed")
        result = self.offset()
        self.doc.FeatureManager.InsertRefPlane.assert_called_once()
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertFalse(result["mutation"]["creation_returned"])

    def test_ambiguous_params_and_frames(self):
        a, b = self.register(self.right), self.register(self.top)
        validate_operation_request(c.CREATE, dict(base_id=a, signed_offset_mm=-1.25), **CONTEXT)
        for invalid in (dict(second_id=a), dict(second_id=b, signed_offset_mm=2), {},
                        *(dict(signed_offset_mm=v) for v in [True, 0, 1e-9, float("inf"), 1e6])):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_operation_request(c.CREATE, dict(base_id=a, **invalid), **CONTEXT)
        for invalid in ([0]*16, RIGHT[:6]+[-1.]+RIGHT[7:], RIGHT[:12]+[2., 0, 0, 0]):
            with self.assertRaises(ValueError):
                c.check_frame(invalid)
