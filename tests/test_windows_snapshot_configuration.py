"""A detached snapshot can read the active part configuration without switching it."""
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts.windows_assembly_target_observation import (
    AssemblyTargetObservationError, require_clean_readonly, require_snapshot_document,
)


class SnapshotConfigurationTests(TestCase):
    def document(self, names=("比较", "Default"), kind=1):
        active = SimpleNamespace(Name="Default", GetID=17)
        lookup = mock.Mock(spec=[], return_value=SimpleNamespace(Name="Default", GetID=17))
        switch = mock.Mock(spec=[], side_effect=AssertionError("must not switch configurations"))
        self.addCleanup(switch.assert_not_called)
        return SimpleNamespace(
            GetType=kind, GetConfigurationNames=names, GetConfigurationCount=len(names),
            ConfigurationManager=SimpleNamespace(ActiveConfiguration=active),
            GetConfigurationByName=lookup, ShowConfiguration2=switch,
            GetPathName="sample.SLDPRT" if kind == 1 else "sample.SLDASM", GetUpdateStamp=42,
            GetSaveFlag=False, IsOpenedReadOnly=True, IsOpenedViewOnly=False,
            SketchManager=SimpleNamespace(ActiveSketch=None), Extension=SimpleNamespace(NeedsRebuild2=0),
        )

    def test_reads_only_active_configuration_and_preserves_native_order(self):
        for count in (2, 3, 256):
            with self.subTest(count=count):
                names = ["比较", "Default", *(f"variant-{i}" for i in range(count - 2))]
                doc = self.document(names)
                state = require_snapshot_document(doc)
                self.assertEqual(state["configuration"], "Default")
                self.assertEqual(state["configuration_id"], 17)
                self.assertEqual(state["configuration_names"], tuple(names))
                self.assertEqual(state["update_stamp"], 42)
                self.assertEqual(state["path"], "sample.SLDPRT")
                self.assertTrue(state["readonly"])
                self.assertFalse(state["modified"])
                self.assertFalse(state["view_only"])
                self.assertTrue(doc.GetConfigurationByName.called)
                for call in doc.GetConfigurationByName.call_args_list:
                    self.assertEqual(call.args, ("Default",))

    def test_rejects_missing_duplicate_case_alias_or_over_limit_names(self):
        for names in ((), ("Default", ""), ("Default", None), ("Default", " "),
                      ("Default", "Default"), ("Default", "default"), ("A", "a", "Default"),
                      ("A", "B"), ("A", "default"), ("Default", *map(str, range(256)))):
            with self.subTest(names=names[:3], count=len(names)), self.assertRaises(AssemblyTargetObservationError):
                require_snapshot_document(self.document(names))

    def test_requires_exact_native_configuration_count(self):
        for count in (0, 1, 3, 2.0, True, None):
            doc = self.document()
            doc.GetConfigurationCount = count
            with self.subTest(count=count), self.assertRaises(AssemblyTargetObservationError):
                require_snapshot_document(doc)

    def test_rejects_missing_configuration_or_disagreement_with_lookup(self):
        for missing in ("manager", "active", "lookup"):
            doc = self.document()
            if missing == "manager":
                doc.ConfigurationManager = None
            elif missing == "active":
                doc.ConfigurationManager.ActiveConfiguration = None
            else:
                doc.GetConfigurationByName.return_value = None
            with self.subTest(missing=missing), self.assertRaises(AssemblyTargetObservationError):
                require_snapshot_document(doc)
        for field, invalid in (("Name", ("", "default", "比较", None)), ("GetID", (18, -1, 17.0, True, None))):
            for value in invalid:
                for role in ("active", "lookup"):
                    doc = self.document()
                    obj = (doc.ConfigurationManager.ActiveConfiguration if role == "active"
                           else doc.GetConfigurationByName.return_value)
                    setattr(obj, field, value)
                    with self.subTest(role=role, field=field, value=value), self.assertRaises(AssemblyTargetObservationError):
                        require_snapshot_document(doc)

    def test_rechecks_active_name_id_and_count_after_native_resolution(self):
        for field, value in (("Name", "比较"), ("GetID", 18), ("GetConfigurationCount", 3)):
            doc = self.document()

            def resolve(name):
                target = doc if field == "GetConfigurationCount" else doc.ConfigurationManager.ActiveConfiguration
                setattr(target, field, value)
                return SimpleNamespace(Name=name, GetID=17)

            doc.GetConfigurationByName = resolve
            with self.subTest(field=field), self.assertRaises(AssemblyTargetObservationError):
                require_snapshot_document(doc)

    def test_snapshot_stamp_alone_cannot_hide_a_configuration_change(self):
        doc = self.document()
        initial = require_snapshot_document(doc)
        doc.GetConfigurationNames = ("Default", "比较")
        self.assertNotEqual(require_snapshot_document(doc), initial)
        doc.GetConfigurationNames = ("比较", "Default")
        doc.ConfigurationManager.ActiveConfiguration.GetID = doc.GetConfigurationByName.return_value.GetID = 18
        changed = require_snapshot_document(doc)
        self.assertEqual(changed["update_stamp"], initial["update_stamp"])
        self.assertNotEqual(changed, initial)

    def test_legacy_reads_and_assembly_snapshots_still_require_one_configuration(self):
        for guard, kind in ((require_clean_readonly, 1), (require_clean_readonly, 2), (require_snapshot_document, 2)):
            with self.subTest(guard=guard.__name__, kind=kind):
                with self.assertRaises(AssemblyTargetObservationError):
                    guard(self.document(kind=kind))
                self.assertEqual(guard(self.document(("Default",), kind))["configuration"], "Default")

    def test_part_snapshot_keeps_document_guards(self):
        for field in ("GetSaveFlag", "IsOpenedViewOnly"):
            doc = self.document()
            setattr(doc, field, True)
            with self.subTest(field=field), self.assertRaises(AssemblyTargetObservationError):
                require_snapshot_document(doc)
        doc = self.document()
        doc.Extension.NeedsRebuild2 = 1
        with self.assertRaises(AssemblyTargetObservationError):
            require_snapshot_document(doc)
        doc = self.document()
        doc.SketchManager.ActiveSketch = object()
        with self.assertRaises(AssemblyTargetObservationError):
            require_snapshot_document(doc)
