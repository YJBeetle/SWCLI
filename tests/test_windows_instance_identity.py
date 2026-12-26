"""Bind a component's referenced configuration without changing the active part."""
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts import windows_assembly_mates as mates
from swcli.hosts import windows_assembly_target_observation as targets


class InstanceIdentityTests(TestCase):
    def setUp(self):
        self.active = SimpleNamespace(Name="Default", GetID=17)
        self.referenced = SimpleNamespace(Name="比较", GetID=18)
        self.source = SimpleNamespace(
            GetType=1, GetConfigurationNames=("Default", "比较"), GetConfigurationCount=2,
            ConfigurationManager=SimpleNamespace(ActiveConfiguration=self.active),
            GetConfigurationByName={"Default": self.active, "比较": self.referenced}.get,
            GetPathName="sample.SLDPRT", GetUpdateStamp=42, GetSaveFlag=False,
            IsOpenedReadOnly=True, IsOpenedViewOnly=False, Extension=SimpleNamespace(NeedsRebuild2=0),
            SketchManager=SimpleNamespace(ActiveSketch=None),
            ShowConfiguration2=mock.Mock(spec=[], side_effect=AssertionError("configuration switch")),
            GetBodies2=mock.Mock(spec=[], side_effect=AssertionError("active part body read")),
        )
        self.addCleanup(self.source.ShowConfiguration2.assert_not_called)
        self.addCleanup(self.source.GetBodies2.assert_not_called)
        self.body = SimpleNamespace(GetFaceCount=1)
        self.body.GetFaces = (SimpleNamespace(GetBody=self.body),)
        self.sheets, self.sheet_info = (), ()
        self.component = SimpleNamespace(
            Name2="sample-1", IsVirtual=False, GetSuppression2=2, IsFixed=False,
            GetPathName=self.source.GetPathName, GetModelDoc2=self.source,
            ReferencedConfiguration="比较", GetBodies3=mock.Mock(spec=[], side_effect=self.bodies),
        )
        self.app = SimpleNamespace(IsSame=lambda a, b: int(a is b))

    def bodies(self, kind, info):
        if kind == 0:
            info.value = (1,)
            return (self.body,)
        self.assertEqual(kind, 1)
        info.value = self.sheet_info
        return self.sheets

    def inputs(self):
        modules = {
            "pythoncom": SimpleNamespace(VT_BYREF=1, VT_VARIANT=2),
            "win32com.client": SimpleNamespace(VARIANT=lambda flags, initial: SimpleNamespace(value=initial)),
        }
        with mock.patch.dict("sys.modules", modules), mock.patch.object(targets, "_saved_part", return_value=True), \
                mock.patch.object(targets, "transform", return_value=()):
            return targets._component_inputs(self.app, self.component, "sample-1", 64,
                                             snapshot_pose=True, instance_configuration="比较")

    def test_inactive_configuration_reads_only_the_instance_body(self):
        result = self.inputs()
        self.assertIsNone(result["source_body"])
        self.assertIsNone(result["source_faces"])
        self.assertIs(result["body"], self.body)
        self.assertEqual(result["body_faces"], self.body.GetFaces)
        self.assertEqual(result["instance_configuration_id"], 18)
        self.assertEqual(result["state"]["configuration_id"], 17)
        calls = self.component.GetBodies3.call_args_list
        self.assertEqual([call.args[0] for call in calls], [0, 1])
        self.assertIsNot(calls[0].args[1], calls[1].args[1])

    def test_collision_or_invalid_id_stops_before_body_access(self):
        for invalid in (17, True, 18.0, -1, None):
            with self.subTest(identifier=invalid), self.assertRaises(targets.AssemblyTargetObservationError):
                self.referenced.GetID = invalid
                self.inputs()
        self.component.GetBodies3.assert_not_called()

    def test_reference_name_mismatch_stops_before_body_access(self):
        self.component.ReferencedConfiguration = "Default"
        with self.assertRaises(targets.AssemblyTargetObservationError):
            self.inputs()
        self.component.GetBodies3.assert_not_called()

    def test_configuration_id_drift_during_enumeration_even_at_same_stamp(self):
        def changed(kind, info):
            self.referenced.GetID = 19
            return self.bodies(kind, info)

        self.component.GetBodies3.side_effect = changed
        with self.assertRaisesRegex(targets.AssemblyTargetObservationError, "changed during face enumeration"):
            self.inputs()

    def test_reject_component_body_before_face_access_with_diagnostic(self):
        for flags, error in (((), "component=sample-1, actual=0"), ((1, 1), "component=sample-1, actual=2"),
                             ((False,), "incomplete component body info"), ((0,), "component_body_info=0"),
                             ((2,), "component_body_info=2")):
            def bodies(kind, info):
                self.assertEqual(kind, 0)
                info.value = flags
                return tuple(object() for _ in flags)
            self.component.GetBodies3.side_effect = bodies
            with self.subTest(flags=flags), self.assertRaisesRegex(targets.AssemblyTargetObservationError, error):
                self.inputs()

    def test_rejects_surface_body_or_orphaned_surface_info(self):
        for self.sheets, self.sheet_info in (((object(),), (1,)), ((), (1,))):
            with self.subTest(sheets=self.sheets), self.assertRaisesRegex(
                    targets.AssemblyTargetObservationError, "no surface bodies"):
                self.inputs()

    def test_component_preserves_active_state_separately_from_instance(self):
        for names, expected, identifier in (
            (("Default",), "Default", 17),
            (("Default", "比较"), "Default", 17),
            (("Default", "比较"), "比较", 18),
        ):
            with self.subTest(names=names, expected=expected), mock.patch.object(mates.Path, "is_file", return_value=True), \
                    mock.patch.object(mates, "transform", return_value=()):
                self.source.GetConfigurationNames = names
                self.source.GetConfigurationCount = len(names)
                self.component.ReferencedConfiguration = expected
                before = targets.require_snapshot_document(self.source)
                result = mates._component(self.component, snapshot_pose=True, instance_configuration=expected)
                self.assertEqual(result.facts["instance_configuration"], expected)
                self.assertEqual(result.facts["instance_configuration_id"], identifier)
                self.assertEqual(result.facts["state"], before)

    def test_explicit_configuration_requires_snapshot(self):
        with self.assertRaises(targets.AssemblyTargetObservationError):
            mates._component(self.component, instance_configuration="比较")
        with self.assertRaises(targets.AssemblyTargetObservationError):
            targets._component_inputs(self.app, self.component, "sample-1", 64, instance_configuration="比较")
        self.component.GetBodies3.assert_not_called()
