"""A snapshot may use an assembly-modified solid only with an exact flag."""
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts import windows_assembly_target_observation as targets


def solid(count):
    body = SimpleNamespace(GetFaceCount=count)
    body.GetFaces = tuple(SimpleNamespace(GetBody=body, GetNextFace=None) for _ in range(count))
    body.GetFirstFace = body.GetFaces[0]
    for face, following in zip(body.GetFaces, body.GetFaces[1:]):
        face.GetNextFace = following
    return body


class InstanceBodyInfoTests(TestCase):
    def setUp(self):
        self.original, self.instance = solid(6), solid(7)
        self.flags, self.solids = (0,), (self.instance,)
        self.sheet_info, self.sheets = (), ()
        configs = {name: SimpleNamespace(Name=name, GetID=i) for i, name in enumerate(("A", "B"), 1)}
        self.source = SimpleNamespace(
            GetType=1, GetPathName="source.SLDPRT", GetConfigurationCount=2,
            GetConfigurationNames=tuple(configs), GetConfigurationByName=configs.get,
            ConfigurationManager=SimpleNamespace(ActiveConfiguration=configs["A"]),
            GetUpdateStamp=8, GetSaveFlag=False, IsOpenedReadOnly=True, IsOpenedViewOnly=False,
            SketchManager=SimpleNamespace(ActiveSketch=None), Extension=SimpleNamespace(NeedsRebuild2=0),
            GetBodies2=mock.Mock(spec=[], side_effect=lambda kind, hidden: () if kind else (self.original,)),
        )
        self.component = SimpleNamespace(
            Name2="target", GetPathName=self.source.GetPathName, GetModelDoc2=self.source,
            IsVirtual=False, GetSuppression2=2, IsFixed=True, ReferencedConfiguration="A",
            GetBodies3=mock.Mock(spec=[], side_effect=self.bodies),
        )
        self.app = SimpleNamespace(IsSame=lambda a, b: int(a is b))

    def bodies(self, kind, info):
        if kind == 0:
            info.value = self.flags
            return self.solids
        self.assertEqual(kind, 1)
        info.value = self.sheet_info
        return self.sheets

    def read(self, *, snapshot_pose=True, **options):
        modules = {
            "pythoncom": SimpleNamespace(VT_VARIANT=1, VT_BYREF=2),
            "win32com.client": SimpleNamespace(VARIANT=lambda flags, initial: SimpleNamespace(value=initial)),
        }
        with mock.patch.dict("sys.modules", modules), mock.patch.object(targets, "_saved_part", return_value=True), \
                mock.patch.object(targets, "transform", return_value=()):
            return targets._component_inputs(self.app, self.component, "target", 2048,
                                             snapshot_pose=snapshot_pose, **options)

    def test_active_user_body_has_its_own_face_count_and_chain(self):
        row = self.read(instance_body_info=0)
        self.assertIs(row["body"], self.instance)
        self.assertIs(row["source_body"], self.original)
        self.assertEqual((len(row["source_faces"]), len(row["body_faces"])), (6, 7))
        self.assertIs(type(row["component_body_info"]), int)
        self.assertEqual(row["component_body_info"], 0)
        self.assertEqual(self.source.GetBodies2.call_args_list, [mock.call(0, False), mock.call(1, False)])
        calls = self.component.GetBodies3.call_args_list
        self.assertEqual([c.args[0] for c in calls], [0, 1])
        self.assertIsNot(calls[0].args[1], calls[1].args[1])

    def test_inactive_user_body_never_reads_active_source_geometry(self):
        self.component.ReferencedConfiguration = "B"
        row = self.read(instance_configuration="B", instance_body_info=0)
        self.source.GetBodies2.assert_not_called()
        self.assertIsNone(row["source_body"])
        self.assertIsNone(row["source_faces"])
        self.assertEqual(row["instance_configuration_id"], 2)
        self.assertEqual(row["component_body_info"], 0)
        self.assertIs(row["body"], self.instance)

    def test_normal_body_and_legacy_still_require_matching_face_counts(self):
        with self.assertRaisesRegex(targets.AssemblyTargetObservationError, "normal component solid required"):
            self.read()
        self.flags = (1,)
        for options in ({}, {"instance_body_info": 1}):
            with self.assertRaisesRegex(targets.AssemblyTargetObservationError, "component face census incomplete"):
                self.read(**options)
        self.solids = (solid(6),)
        self.assertNotIn("component_body_info", self.read())
        self.assertEqual(self.read(instance_body_info=1)["component_body_info"], 1)

    def test_invalid_expected_flags_or_missing_snapshot_stop_before_geometry(self):
        for flag in (True, False, 0.0, 1.0, -1, 2, "0"):
            with self.subTest(flag=flag), self.assertRaises(targets.AssemblyTargetObservationError):
                self.read(instance_body_info=flag)
        for flag in (0, 1):
            with self.assertRaisesRegex(targets.AssemblyTargetObservationError, "requires a snapshot"):
                self.read(snapshot_pose=False, instance_body_info=flag)
        self.source.GetBodies2.assert_not_called()
        self.component.GetBodies3.assert_not_called()

    def test_bad_native_flags_stop_before_instance_face_access(self):
        self.solids = (object(),)
        for expected, self.flags in ((0, (1,)), (1, (0,)), (0, (False,)), (1, (True,)), (0, (0.0,)),
                                     (0, (-1,)), (1, (2,)), (0, ()), (0, (0, 1))):
            with self.subTest(flags=self.flags), self.assertRaises(targets.AssemblyTargetObservationError):
                self.read(instance_body_info=expected)

    def test_user_body_requires_one_solid_and_no_surface_bodies_or_orphan_info(self):
        for self.solids in ((), (self.instance, self.instance)):
            self.flags = (0,) * len(self.solids)
            with self.assertRaisesRegex(targets.AssemblyTargetObservationError, "one component solid"):
                self.read(instance_body_info=0)
        self.flags, self.solids = (0,), (self.instance,)
        for self.sheets, self.sheet_info in (((object(),), (1,)), ((), (0,))):
            with self.assertRaisesRegex(targets.AssemblyTargetObservationError, "no surface bodies"):
                self.read(instance_body_info=0)

    def test_bad_instance_chain_and_foreign_faces_in_either_context_are_rejected(self):
        for body in (self.original, self.instance):
            with mock.patch.object(body.GetFirstFace, "GetBody", object()), \
                    self.assertRaisesRegex(targets.AssemblyTargetObservationError, "membership differs"):
                self.read(instance_body_info=0)
        with mock.patch.object(self.instance.GetFirstFace, "GetNextFace", None), \
                self.assertRaisesRegex(targets.AssemblyTargetObservationError, "face chain"):
            self.read(instance_body_info=0)
        with mock.patch.object(self.instance.GetFaces[-1], "GetNextFace", self.instance.GetFirstFace), \
                self.assertRaisesRegex(targets.AssemblyTargetObservationError, "face chain exceeds"):
            self.read(instance_body_info=0)
