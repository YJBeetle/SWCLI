"""Private eccentric-plate trial. No native launch."""
from copy import deepcopy
import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase, mock

import test_component_move as old
from gate_support import asymmetric_move as plate, component_move as move


class PlateTests(TestCase):
    def setUp(self):
        self.original = t = old.MoveTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        fixture = t.fixture
        t.source.GetPathName = str(t.root / "plate.SLDPRT")
        Path(t.source.GetPathName).write_bytes(b"plate" * 200)
        for item in fixture.parts:
            item.GetPathName = t.source.GetPathName
        fixture.moving.Transform2.ArrayData[9:11] = [.040, -.012]
        self.bore = NS(IsCylinder=True, IsPlane=False, CylinderParams=[.004, .005, .1, 0., 0., -1., .003])
        faces = [NS(GetSurface=NS(IsCylinder=False, IsPlane=True)) for _ in range(6)]
        faces.append(NS(GetSurface=self.bore))
        ratio = 9*math.pi / (1200 - 9*math.pi)
        self.mass = [-.004*ratio, -.005*ratio, .005, (1200-9*math.pi)*1e-8] + [0.]*8
        t.source.GetBodies2 = lambda kind, hidden: [NS(GetFaces=faces, GetMassProperties=lambda d: self.mass)]
        fixture.args.update(source_path=t.source.GetPathName)
        previous = None
        for phase in ("initial", "reopen"):
            row = t.case["free"][phase] = {}
            row["result"], previous = old.base.gate.check(
                t.app, t.doc, t.source, "free", fixture.args, row, previous, asymmetric=True)
        self.baseline = previous

    def trial(self):
        t = self.original
        move.move_once(t.app, t.root, lambda _, fn: fn(), t.case, t.live, self.baseline, asymmetric=True)
        return t.case["move"]

    def test_signed_world_bore_and_unchanged_anchor(self):
        frame = self.trial()
        t = self.original
        t.put.assert_called_once()
        t.doc.EditRebuild3.assert_called_once()
        t.save.assert_called_once()
        self.assertEqual([c.kwargs["read_only"] for c in t.open.call_args_list], [True, False, True, True])
        preview = t.case["free"]["reopen"]["result"]
        old.audit.check_motion(preview, frame, asymmetric=True)
        for phase in ("before", "commit", "rebuilt", "saved", "reopen"):
            fixed, floating = frame[phase]["plate"]["world_bores_m"]
            old.audit.vector(fixed, [.004, .005, 0])
            old.audit.vector(floating, [.044, -.007, .030] if phase in ("before", "commit") else [.035, -.008, .030])
            for index, point in ((1, [.045, -.016, .030]), (1, [.007, .044, .030]), (0, [0, 0, 0])):
                changed = deepcopy(frame)
                changed[phase]["plate"]["world_bores_m"][index] = point
                with self.assertRaises(ValueError):
                    old.audit.check_motion(preview, changed, asymmetric=True)
        with self.assertRaisesRegex(old.base.Refusal, "consumed"):
            self.trial()
        t.put.assert_called_once()

    def test_wrong_shape_refused_before_setter(self):
        self.bore.CylinderParams[1] = -.005
        with self.assertRaisesRegex(old.base.Refusal, "unexpected bore"):
            self.trial()
        self.original.put.assert_not_called()

    def test_inconsistent_volume_refused_before_setter(self):
        self.mass[3] *= .5
        with self.assertRaisesRegex(old.base.Refusal, "centroid or volume"):
            self.trial()
        self.original.put.assert_not_called()

    def test_clockwise_plan_refused_before_setter(self):
        t = self.original
        wrong = [0., -1., 0., 1., 0., 0., 0., 0., 1., .040, -.012, .025, 1., 0., 0., 0.]
        t.case["free"]["reopen"]["result"]["proposed_transform"] = wrong
        with mock.patch.object(move, "_propose", return_value=wrong):
            with self.assertRaisesRegex(old.base.Refusal, "unexpected component pose"):
                self.trial()
        t.put.assert_not_called()

    def test_native_bore_projection_wrong_despite_correct_basis(self):
        t = self.original
        multiply = t.fixture.multiply

        def projection(p, matrix):
            if p[:2] == (.004, .005) and matrix[1] > .9:
                return NS(ArrayData=[.045, -.016, .030])
            return multiply(p, matrix)
        t.fixture.multiply = projection
        with self.assertRaisesRegex(old.base.Refusal, "signed bore"):
            self.trial()
        t.put.assert_called_once()
        t.save.assert_not_called()

    def test_fixed_pose_drift_on_reopen(self):
        t = self.original

        def reopen(path, **kwargs):
            if path.endswith("moved.SLDASM"):
                t.fixture.fixed.Transform2.ArrayData[9] += .01
            return t.open_doc(path, **kwargs)
        t.open.side_effect = reopen
        with self.assertRaisesRegex(old.base.Refusal, "anchor moved"):
            self.trial()
        t.put.assert_called_once()
        t.save.assert_called_once()
        self.assertNotIn("success", t.case["move"])

    def test_fixture_and_mated_negative_control(self):
        fixture = self.original.fixture
        fixture.f.part.EditRebuild3 = True
        build = mock.Mock(side_effect=lambda **kw: (dict(ok=True), object()))

        def generate(app, output, constants, plane, reverse, call, case, report, live):
            root = output / "generated"
            root.mkdir()
            with mock.patch.object(sys, "path", [str(old.base.CI), *sys.path]):
                old.base.gate._generate(app, root, call, case, live, asymmetric=True)
            case["success"] = True

        with mock.patch.multiple(plate, create_rectangle_sketch_windows_with_handle=build,
                create_circle_sketch_windows_with_handle=build, extrude_sketch_windows_with_handle=build,
                cut_extrude_sketch_windows_with_handle=build):
            case, saved, opened, mated = fixture.run_scenario(generate)
        self.assertEqual(mated, [0])
        self.assertEqual(saved, ["plate.SLDPRT", "free.SLDASM", "mated.SLDASM"])
        self.assertTrue(case["mated"]["reopen"]["result"]["refused"])
        self.assertEqual(build.call_args_list[3].kwargs["end_condition"], "through-all")
        self.original.put.assert_not_called()

    def test_native_trace_rejects_extra_setter_rebuild_or_missing_geometry(self):
        save, op, detached = "IModelDocExtension.SaveAs3", "SldWorks.OpenDoc7", "detached-preview"
        calls = [save, op, save, op, op, detached, op, op, detached, op, save] + [op]*6
        calls += ["CreateTransform"]*3 + ["MultiplyTransform"]*40
        calls += ["plate-witness.before", "plate-witness.commit", move.SETTER, "EditRebuild3",
                  "plate-witness.rebuilt", save, "plate-witness.saved", op, op, "plate-witness.reopen"]

        def audit(tokens, mass=True):
            events = []

            def record(token):
                sequence = len([row for row in events if row["phase"] == "begin"])
                common = dict(worker_pid=11, event="swcli.native-call", request_id="asymmetric-move",
                              operation="private.asymmetric-move", sequence=sequence, stage="native", call=token)
                events.append(dict(common, phase="begin"))
                if token.startswith("plate-witness."):
                    if mass:
                        record("GetMassProperties")
                    record("CylinderParams")
                    record("MultiplyTransform")
                    record("MultiplyTransform")
                events.append(dict(common, phase="end"))

            for token in tokens:
                record(token)
            return old.audit.check_trace(map(json.dumps, events), 11, asymmetric=True)

        self.assertEqual(audit(calls), len(calls)+20)
        for invalid in (calls + [move.SETTER], calls + ["EditRebuild3"], calls[:-1],
                        ["plate-witness.saved" if c == "plate-witness.commit" else c for c in calls]):
            with self.assertRaises(ValueError):
                audit(invalid)
        with self.assertRaisesRegex(ValueError, "geometry"):
            audit(calls, mass=False)
