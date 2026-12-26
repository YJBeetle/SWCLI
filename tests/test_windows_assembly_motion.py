import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts import windows_assembly_motion as motion
from swcli.hosts import windows_assembly_target_observation as targets
from swcli.hosts import windows_closest_points as closest_points
from swcli.hosts import windows_multibody_references as references
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from swcli.volume_diff import transform_point


class MotionHostTests(TestCase):
    def setUp(self):
        self.copies = []
        self.source = self.body(False)
        self.source.Copy = mock.Mock(spec=[], side_effect=self.copy)
        self.census = [SimpleNamespace(body=self.source)]
        self.pair = []
        for matrix in (motion.pose._ANCHOR, motion.pose._START):
            transform = SimpleNamespace(ArrayData=matrix)
            self.pair.append(SimpleNamespace(native=SimpleNamespace(Transform2=transform),
                                             facts=dict(pose=matrix)))

    def body(self, temporary):
        body = SimpleNamespace(IsTemporaryBody=temporary, point=[0., 0., 5.], _FlagAsMethod=lambda _: None)
        body.GetMassProperties = lambda _: (*[x/1000 for x in body.point], math.pi*160e-9, *([0.]*8))

        def apply(transform):
            self.assertTrue(temporary)
            if hasattr(transform, 'ArrayData'):
                transform = dict(translation_mm=[v*1000 for v in transform.ArrayData[9:12]])
            body.point = transform_point(transform, body.point)
            return True

        body.ApplyTransform = mock.Mock(side_effect=apply)
        return body

    def copy(self):
        self.copies.append(self.body(True))
        return self.copies[-1]

    def sample(self, angle):
        with mock.patch.object(motion.volume, '_transform', side_effect=lambda app, params: params):
            return motion._sample(None, None, self.census, motion.volume._mass(self.source, False),
                                  self.pair, angle)

    def test_inconsistent_intersection_reports_position_once(self):
        failure = ValueError("inconsistent interference response")
        with mock.patch.object(motion.volume, "_intersections", side_effect=failure) as check:
            with self.assertRaisesRegex(ValueError, "inconsistent interference response .*travel_deg=-2.25, driver_deg=-2.25"):
                self.sample(-2.25)
        check.assert_called_once()
        self.source.ApplyTransform.assert_not_called()

    def test_fresh_pair_per_pose_and_assembly_pivot(self):
        with mock.patch.object(motion.volume, '_intersections', return_value=[dict(volume_mm3=2.)]):
            self.assertEqual(self.sample(180), [2.])
            self.sample(0)
        self.assertEqual(len(self.copies), 4)
        for body, center in zip(self.copies, [[0, 0, 0], [0, 4, 4], [0, 0, 0], [0, 0, 30]]):
            self.assertLess(math.dist(body.point, center), 1e-10)
        self.source.ApplyTransform.assert_not_called()

    def test_detach_each_component_from_its_own_source(self):
        moving = self.body(False)
        moving.Copy = mock.Mock(spec=[], side_effect=self.copy)
        mass = motion.volume._mass(self.source, False)
        with mock.patch.object(motion.volume, '_intersections', return_value=[]), \
             mock.patch.object(motion.volume, '_transform', side_effect=lambda app, params: params):
            motion._sample(None, None, self.census, mass, self.pair, 90,
                           moving_source=([SimpleNamespace(body=moving)], mass))
        self.source.Copy.assert_called_once_with()
        moving.Copy.assert_called_once_with()
        moving.ApplyTransform.assert_not_called()
        self.source.ApplyTransform.assert_not_called()

    def test_refuse_source_alias_before_transform(self):
        self.source.Copy.side_effect = lambda: self.source
        with self.assertRaisesRegex(ValueError, 'temporary'):
            self.sample(0)
        self.source.ApplyTransform.assert_not_called()

    def test_pose_drift_before_copy(self):
        self.pair[0].native.Transform2.ArrayData = motion.pose._START
        with self.assertRaises(AssemblyTargetObservationError):
            self.sample(0)
        self.source.Copy.assert_not_called()

    def test_intersection_must_preserve_operands(self):
        def disturb(modeler, fixed, moving):
            fixed.point[0] += 1
            return []

        with mock.patch.object(motion.volume, '_intersections', side_effect=disturb):
            with self.assertRaisesRegex(ValueError, 'center of mass'):
                self.sample(0)

    def test_phase_is_applied_once_in_the_assembly_frame(self):
        with mock.patch.object(motion.volume, '_transform', side_effect=lambda app, params: params), \
             mock.patch.object(motion.volume, '_intersections', return_value=[]):
            for angle, expected in ((-15, [0, 0, 30]), (165, [-4, 0, 4])):
                motion._sample(None, None, self.census, motion.volume._mass(self.source, False),
                               self.pair, angle, rotation_axis=[0, 1, 0], pivot_mm=[-2, 0, 17], phase_deg=15)
                self.assertLess(math.dist(self.copies[-1].point, expected), 1e-10)
        self.source.ApplyTransform.assert_not_called()

    def test_gap_requires_real_points_unless_overlapping(self):
        doc = mock.Mock()
        self.assertEqual(motion._gap(doc, None, None, 180, True)["points_mm"], [])
        doc.ClosestDistance.assert_not_called()
        doc.ClosestDistance.return_value = .02
        out = [SimpleNamespace(value=None) for _ in range(3)]
        with mock.patch.object(motion.volume, "_outputs", return_value=out):
            with self.assertRaises(AssemblyTargetObservationError):
                motion._gap(doc, None, None, 0, False)
            out[0].value, out[1].value = (0., 0., .005), (0., 0., .025)
            row = motion._gap(doc, None, None, 0, False)
            self.assertEqual(row, dict(angle_deg=0, gap_mm=20., points_mm=[[0, 0, 5], [0, 0, 25]]))

    def test_named_pair_checks_role_even_when_catalog_reversed(self):
        from pathlib import Path
        source = object()
        names = ["机架-1", "转子-2"]
        for index, item in enumerate(self.pair):
            item.source = source
            item.native.IsSpeedPak = False
            item.native.GetMates = None
            item.facts.update(name=names[index], fixed=index == 0, path="fixture.SLDPRT",
                              state=dict(update_stamp=12))
        self.pair[1].facts["pose"] = motion.pose.pose.profiles.ECCENTRIC.final
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        mates = motion.pose.mates
        args = (app, object(), source, Path("fixture.SLDPRT"), 12)
        with mock.patch.object(mates, "_catalog", return_value=self.pair[::-1]), \
             mock.patch.object(mates, "_component", side_effect=lambda item: item):
            self.assertEqual(motion.pose._named_pair(*args, names), self.pair)
            with self.assertRaises(AssemblyTargetObservationError):
                motion.pose._named_pair(*args, names[::-1])
            with self.assertRaises(AssemblyTargetObservationError):
                motion.pose._pair(*args, names, False)
            self.pair[1].source = object()
            with self.assertRaises(AssemblyTargetObservationError):
                motion.pose._named_pair(*args, names)

            other = self.pair[1]
            other.facts.update(path="driver.SLDPRT", state=dict(update_stamp=13))
            binding = (other.source, Path("driver.SLDPRT"), 13)
            self.assertEqual(motion.pose._named_pair(*args, names, moving_source=binding), self.pair)
            for wrong in [(source, binding[1], 13), (other.source, args[3], 13), (*binding[:2], 12)]:
                with self.assertRaises(AssemblyTargetObservationError):
                    motion.pose._named_pair(*args, names, moving_source=wrong)

    def test_translation_after_rotation_in_assembly_axes(self):
        with mock.patch.object(motion.volume, '_transform', side_effect=lambda app, params: params), \
             mock.patch.object(motion.volume, '_intersections', return_value=[]):
            for angle in (0, 90):
                motion._sample(None, None, self.census, motion.volume._mass(self.source, False),
                               self.pair, angle, rotation_axis=[0, 1, 0], pivot_mm=[0, 0, 0],
                               moving_translation_mm=[-3, 4, 5])
        self.assertLess(math.dist(self.copies[1].point, [-3, 4, 35]), 1e-10)
        self.assertLess(math.dist(self.copies[3].point, [27, 4, 5]), 1e-10)
        self.source.ApplyTransform.assert_not_called()

    def test_two_copies_rotate_independently_from_their_own_initial_pose(self):
        follower = dict(follower_axis=[0, 1, 0], follower_pivot_mm=[6, 0, 17],
                        follower_ratio=-2/3, follower_phase_deg=0)
        with mock.patch.object(motion.volume, '_transform', side_effect=lambda app, params: params), \
             mock.patch.object(motion.volume, '_intersections', return_value=[]):
            motion._sample(None, None, self.census, motion.volume._mass(self.source, False),
                           self.pair, 270, follower=follower, phase_deg=90)
        self.assertLess(math.dist(self.copies[0].point, [12, 0, 34]), 1e-10)
        self.assertLess(math.dist(self.copies[1].point, [0, 0, 30]), 1e-10)
        self.source.ApplyTransform.assert_not_called()

    def test_general_solid_scan_cannot_fall_back_to_cylinder_defaults(self):
        args = dict(stamp=12, part_stamp=13, moving_stamp=14, moving_part=object(),
                    fixed_component="anchor-1", moving_component="driver-1")
        for override in (dict(measure_gap=True), dict(moving_part=None, moving_stamp=None),
                         dict(fixed_component=None), dict(moving_component=None)):
            with self.subTest(override=override), self.assertRaises(AssemblyTargetObservationError):
                motion.scan_solids(None, object(), object(), [0], **dict(args, **override))

    def test_solid_scan_counts_every_face_once_per_observation(self):
        for count in (15, 16, 17, 64, 65, 128, 129, 435, 463, 745, 762, 1001, 1055, 2048, 2049):
            with self.subTest(count=count):
                error, bodies, face_comparisons, sample = self.solid_scan_at_limit(count)
                if count > 2048:
                    self.assertIsInstance(error, AssemblyTargetObservationError)
                    self.assertIn(f"source face count exceeds limit (actual={count}, limit=2048)", str(error))
                    for body in bodies:
                        body.GetFaces.assert_not_called()
                    sample.assert_not_called()
                else:
                    self.assertIsNone(error)
                    for body in bodies:
                        self.assertEqual(body.GetFaces.call_count, 2)
                    self.assertEqual(sample.call_count, 2)
                    if count <= 16:
                        # Per source: two duplicate checks cost n(n-1),
                        # bidirectional census matching costs 2n².
                        self.assertEqual(face_comparisons, 6 * count**2 - 2 * count)
                    else:
                        # Both observations of four bodies, then two source rechecks.
                        # Count comparisons directly so mocks never retain a quadratic log.
                        self.assertEqual(face_comparisons, 20 * count)

    def test_default_target_chain_threshold_is_unchanged_outside_scans(self):
        body = SimpleNamespace(GetFirstFace=None)
        targets._confirm_face_chain(None, body, (object(),) * 128, "source")
        with self.assertRaisesRegex(AssemblyTargetObservationError, "face chain"):
            targets._confirm_face_chain(None, body, (object(),) * 129, "source")

    def test_snapshot_uses_linear_identity_checks_for_each_body_above_16_faces(self):
        for count in (16, 17, 64, 128, 129):
            for flags in ([1, 1], [0, 1], [1, 0], [0, 0]):
                with self.subTest(count=count, flags=flags):
                    error, bodies, comparisons, sample = self.solid_scan_at_limit(count, snapshot=True, flags=flags)
                    self.assertIsNone(error)
                    self.assertEqual(sample.call_count, 2)
                    self.assertEqual([body.GetFaces.call_count for body in bodies], [2] * 4)
                    # Small user bodies also need two independent chain checks.
                    expected = (12 * count**2 - 4 * count + flags.count(0) * 4 * count
                                if count <= 16 else 24 * count)
                    self.assertEqual(comparisons, expected)

    def test_user_body_crosses_scan_threshold_independently_of_source(self):
        for source, instance in ((16, 17), (17, 16)):
            with self.subTest(source=source, instance=instance):
                error, _, comparisons, sample = self.solid_scan_at_limit(
                    source, snapshot=True, flags=[0, 1], user_faces=instance)
                self.assertIsNone(error)
                self.assertEqual(sample.call_count, 2)
                self.assertEqual(len(sample.call_args.args[2][0].faces), instance)
                # Both source parts and the unmodified moving instance share one count.
                standard = 3 * source**2 - source if source <= 16 else 6 * source
                modified = 3 * instance**2 + 3 * instance if instance <= 16 else 6 * instance
                self.assertEqual(comparisons, 3 * standard + modified)

    def test_large_solid_scan_rejects_invalid_chain_before_sampling(self):
        for count in (17, 128, 129):
            for fault in ("duplicate", "missing", "foreign", "short", "cycle", "wrong_order",
                          "component_duplicate", "component_short", "asymmetric", "reverse_asymmetric"):
                with self.subTest(count=count, fault=fault):
                    error, _, _, sample = self.solid_scan_at_limit(count, fault)
                    self.assertIsInstance(error, (AssemblyTargetObservationError,
                                                  references.PersistentReferenceTopologyChanged))
                    sample.assert_not_called()

    def test_snapshot_rejects_broken_component_chain_at_17_faces(self):
        for fault in ("component_duplicate", "component_short", "component_wrong_order", "component_foreign"):
            with self.subTest(fault=fault):
                error, _, _, sample = self.solid_scan_at_limit(17, fault, snapshot=True)
                self.assertIsInstance(error, AssemblyTargetObservationError)
                sample.assert_not_called()

    def test_large_solid_scan_rechecks_identity_after_last_sample(self):
        # The second array and chain agree with each other, but a face changed.
        error, _, _, sample = self.solid_scan_at_limit(129, "replaced")
        self.assertIsInstance(error, (AssemblyTargetObservationError,
                                      references.PersistentReferenceTopologyChanged))
        self.assertEqual(sample.call_count, 2)

    def test_solid_scan_rejects_invalid_native_census(self):
        for fault in ("duplicate", "missing", "foreign", "replaced"):
            with self.subTest(fault=fault):
                error, _, _, sample = self.solid_scan_at_limit(16, fault)
                self.assertIsInstance(error, (AssemblyTargetObservationError,
                                              references.PersistentReferenceTopologyChanged))
                if fault == "replaced":
                    self.assertIn("absent or ambiguous", str(error))
                else:
                    sample.assert_not_called()

    def test_snapshot_samples_component_bodies_and_rechecks_both_contexts(self):
        for count in (6, 16, 17, 65, 128, 129):
            error, bodies, _, sample = self.solid_scan_at_limit(count, snapshot=True)
            self.assertIsNone(error)
            for call in sample.call_args_list:
                self.assertIs(call.args[2][0].body, bodies[1])
                self.assertIs(call.kwargs["moving_source"][0][0].body, bodies[3])
            for fault in ("replaced", "instance_replaced"):
                error, _, _, sample = self.solid_scan_at_limit(count, fault, snapshot=True)
                self.assertIsNotNone(error)
                self.assertEqual(sample.call_count, 2)

    def test_snapshot_rejects_configuration_drift_even_at_same_stamp(self):
        for fault in ("configuration_id", "configuration_names"):
            with self.subTest(fault=fault):
                error, _, _, sample = self.solid_scan_at_limit(6, fault, snapshot=True)
                self.assertIn("component source changed during census", str(error))
                sample.assert_called_once()

    def test_user_body_scan_uses_instance_mass_and_checks_both_topologies(self):
        for flags in ([0, 1], [1, 0], [0, 0]):
            with self.subTest(flags=flags):
                error, bodies, _, sample = self.solid_scan_at_limit(4, snapshot=True, flags=flags)
                self.assertIsNone(error)
                sample_args = sample.call_args
                for index, (rows, mass) in enumerate((sample_args.args[2:4], sample_args.kwargs["moving_source"])):
                    self.assertIs(rows[0].body, bodies[index * 2 + 1])
                    self.assertAlmostEqual(mass["volume_mm3"], math.pi * (160 if flags[index] else 150))
        for fault in ("replaced", "instance_replaced", "flag_drift"):
            with self.subTest(fault=fault):
                error, _, _, sample = self.solid_scan_at_limit(4, fault, snapshot=True, flags=[0, 1])
                self.assertIsNotNone(error)
                self.assertEqual(sample.call_count, 2)

    def test_snapshot_rejects_shared_instance_body_before_and_after_sampling(self):
        for fault, calls in (("alias", 0), ("late_alias", 2)):
            with self.subTest(fault=fault):
                error, _, _, sample = self.solid_scan_at_limit(4, fault, snapshot=True, flags=[0, 0])
                self.assertIn("same instance body", str(error))
                self.assertEqual(sample.call_count, calls)

    def test_distance_scan_reuses_only_request_local_bindings_and_still_checks_final_topology(self):
        hit = mock.Mock(side_effect=lambda x, y, z: (x, y, z, 0., 0.))
        witness = dict(gap_mm=0., points_mm=[[1., 2., 3.]] * 2)
        previous = None
        for fault in (None, "instance_replaced"):
            with mock.patch.object(motion, "_placed", side_effect=lambda _, mass, item: (self.body(True), mass)), \
                 mock.patch.object(motion.volume, "_transform", side_effect=lambda app, params: params), \
                 mock.patch.object(motion.volume, "_intersections", return_value=[]), \
                 mock.patch.object(motion, "_gap", return_value=witness), \
                 mock.patch.object(closest_points, "bind_closest_point",
                                   return_value=SimpleNamespace(GetClosestPointOn=hit)) as bind:
                hit.reset_mock()
                error, bodies, _, sample = self.solid_scan_at_limit(17, fault, snapshot=True, distance=True)
            if fault:
                self.assertIn("source face identity changed", str(error))
            else:
                self.assertIsNone(error)
            self.assertEqual(bind.call_count, 34)
            self.assertEqual(hit.call_count, 34 * 2 * 2)  # two endpoints, two angles
            self.assertEqual([body.GetFaces.call_count for body in bodies], [2] * 4)
            first, last = sample.call_args_list
            cache = first.kwargs["witness_bindings"]
            self.assertIsNot(cache, previous)
            self.assertIs(cache, last.kwargs["witness_bindings"])
            self.assertEqual(cache, {})
            previous = cache
            self.assertEqual([row["state"] for row in last.kwargs["observations"].values()],
                             ["zero_witness", "zero_witness"])

    def test_trace_binds_original_source_faces_and_rechecks_topology(self):
        def interfere(*args, interference, **kwargs):
            interference[args[5]] = dict(fixed_face_count=1, moving_face_count=1,
                                         fixed_faces=[{}], moving_faces=[{}])
            return [1.]

        for fault in (None, "replaced"):
            with mock.patch.object(motion.SourceTrace, "observe", return_value={"status": "unknown"}) as trace:
                error, bodies, _, sample = self.solid_scan_at_limit(17, fault, snapshot=True, trace=interfere)
            self.assertEqual(error is None, fault is None)
            self.assertEqual(trace.call_count, 4)
            for call, role in zip(trace.call_args_list, (0, 1, 0, 1)):
                self.assertEqual(call.args[0], role)
                self.assertIs(call.args[2][0].body, bodies[2*role])
            self.assertEqual(sample.call_count, 2)

    def solid_scan_at_limit(self, count, fault=None, *, snapshot=False, flags=None, user_faces=None,
                            distance=False, trace=None):
        with TemporaryDirectory() as folder:
            assembly = SimpleNamespace(state={"update_stamp": 7})
            face_comparisons = 0

            def identity(a, b):
                nonlocal face_comparisons
                if hasattr(a, "GetBody") and hasattr(b, "GetBody"):
                    face_comparisons += 1
                    if fault == "asymmetric" and a.chain and not b.chain:
                        return 0
                    if fault == "reverse_asymmetric" and b.chain and not a.chain:
                        return 0
                    return int(a.token is b.token)
                return int(a is b)

            def link_faces(solid, faces):
                # GetFaces and GetFirstFace may return distinct COM wrappers.
                following = None
                for face in reversed(faces):
                    following = SimpleNamespace(GetBody=solid, token=face.token,
                                                chain=True, GetNextFace=following)
                solid.GetFirstFace = following

            def replace_last(solid, faces):
                result = (*faces[:-1], SimpleNamespace(GetBody=solid, token=object(), chain=False))
                link_faces(solid, result)
                return result

            app = SimpleNamespace(IsSame=identity, GetModeler=SimpleNamespace(_FlagAsMethod=lambda _: None))
            documents, bodies = [], []
            for index, item in enumerate(self.pair):
                path = Path(folder) / f"source-{index}.SLDPRT"
                path.write_bytes(b"part fixture")
                state = dict(path=str(path), configuration="Default", update_stamp=12 + index)
                if fault in ("configuration_id", "configuration_names"):
                    state.update(configuration_id=1, configuration_names=("Default", "Short"))
                body, mapped = self.body(False), self.body(False)
                flag = flags[index] if flags else 1
                for solid in (body, mapped):
                    size = user_faces if solid is mapped and flag == 0 and user_faces is not None else count
                    faces = [SimpleNamespace(GetBody=solid, token=object(), chain=False) for _ in range(size)]
                    link_faces(solid, faces)
                    solid.GetFaceCount = size
                    solid.GetFaces = mock.Mock(spec=[], return_value=tuple(faces))
                if index == 0:
                    faces = body.GetFaces.return_value
                    if fault == "duplicate":
                        body.GetFaces.return_value = (*faces[:-1], faces[0])
                    elif fault == "missing":
                        body.GetFaces.return_value = faces[:-1]
                    elif fault == "foreign":
                        faces[0].GetBody = mapped
                    elif fault == "replaced":
                        body.GetFaces.side_effect = lambda body=body, faces=faces: (
                            faces if body.GetFaces.call_count == 1 else replace_last(body, faces))
                    elif fault == "instance_replaced":
                        mapped.GetFaces.side_effect = lambda m=mapped, f=mapped.GetFaces.return_value: (
                            f if m.GetFaces.call_count == 1 else replace_last(m, f))
                    elif fault == "short":
                        body.GetFirstFace.GetNextFace = None
                    elif fault == "cycle":
                        last = body.GetFirstFace
                        for _ in range(count - 1):
                            last = last.GetNextFace
                        last.GetNextFace = body.GetFirstFace
                    elif fault == "wrong_order":
                        link_faces(body, (faces[1], faces[0], *faces[2:]))
                    elif fault == "component_duplicate":
                        mapped_faces = mapped.GetFaces.return_value
                        mapped.GetFaces.return_value = (*mapped_faces[:-1], mapped_faces[0])
                    elif fault == "component_short":
                        mapped.GetFirstFace.GetNextFace = None
                    elif fault == "component_wrong_order":
                        link_faces(mapped, mapped.GetFaces.return_value[::-1])
                    elif fault == "component_foreign":
                        mapped.GetFaces.return_value[0].GetBody = body
                source = SimpleNamespace(state=state, GetType=1,
                                         GetBodies2=lambda kind, _, body=body: (body,) if kind == 0 else None)
                documents.append(source)
                bodies.extend((body, mapped))
                item.native.Name2 = f"part-{index}"
                item.native.IsVirtual = False
                item.native.GetSuppression2 = 2
                item.native.IsFixed = index == 0
                item.native.GetModelDoc2 = source
                item.native.GetPathName = str(path)
                item.native.ReferencedConfiguration = state["configuration"]
                item.facts["pose"] = list(item.facts["pose"])
                item.facts.update(name=item.native.Name2, state=state, reference_sha256="fixture")

                if flag == 0:
                    mapped.GetMassProperties = lambda _: (0., 0., .005, math.pi*150e-9, *([0.]*8))

                def get_bodies(kind, info, mapped=mapped, flag=flag):
                    if kind == 1:
                        return None
                    info.value = (1 if fault == "flag_drift" and mapped.GetFaces.call_count else flag,)
                    if mapped is bodies[3] and (fault == "alias" or
                                                (fault == "late_alias" and mapped.GetFaces.call_count)):
                        return (bodies[1],)
                    return (mapped,)

                item.native.GetBodies3 = get_bodies

            modules = {"pythoncom": SimpleNamespace(VT_BYREF=16384, VT_VARIANT=12),
                       "win32com.client": SimpleNamespace(VARIANT=lambda _, value: SimpleNamespace(value=value))}
            with mock.patch.object(targets, "_scan_member", targets.value), \
                 mock.patch.object(motion, "require_snapshot_document", side_effect=lambda doc: doc.state), \
                 mock.patch.object(targets, "require_snapshot_document", side_effect=lambda doc: doc.state), \
                 mock.patch.object(motion.windows_motion_peer, "selected", return_value=self.pair), \
                 mock.patch.dict(sys.modules, modules), \
                 mock.patch.object(motion, "require_clean_readonly", side_effect=lambda doc: doc.state), \
                 mock.patch.object(targets, "require_clean_readonly", side_effect=lambda doc: doc.state), \
                 mock.patch.object(motion.pose, "require_active_assembly"), \
                 mock.patch.object(motion.pose.mates, "_require_idle_edit"), \
                 mock.patch.object(motion.pose, "_named_pair", return_value=self.pair), \
                 mock.patch.object(motion.pose, "_check_refs"), \
                 mock.patch.object(motion, "_sample", side_effect=motion._sample if distance else trace,
                                   return_value=[]) as sample:
                if fault in ("configuration_id", "configuration_names"):
                    def drift(*args, **kwargs):
                        replacement = 2 if fault == "configuration_id" else ("Default", "Long")
                        documents[1].state = {**documents[1].state, fault: replacement}
                        return []
                    sample.side_effect = drift
                error = None
                try:
                    motion.scan_solids(app, assembly, documents[0], [0, 1], stamp=7, part_stamp=12,
                                       moving_part=documents[1], moving_stamp=13,
                                       selected_pair_only=snapshot, snapshot_pose=snapshot, instance_body_info=flags,
                                       interference_details=bool(trace), interference_faces=bool(trace),
                                       trace_interference_faces=bool(trace), observe_distance=distance,
                                       fixed_component="part-0", moving_component="part-1")
                except (AssemblyTargetObservationError, references.PersistentReferenceTopologyChanged) as exc:
                    error = exc
            return error, bodies, face_comparisons, sample

    def test_default_topology_census_still_rejects_65_faces(self):
        self.source.GetFaceCount = 65
        self.source.GetFaces = mock.Mock()
        source = SimpleNamespace(GetBodies2=lambda kind, _: (self.source,) if kind == 0 else None)
        with self.assertRaisesRegex(references.PersistentReferenceUnsupportedScope, "Face census"):
            references.observe_census(None, source, faces_only=True)
        self.source.GetFaces.assert_not_called()
