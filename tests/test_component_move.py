"""Private single-write trial, including failures with observable side effects."""
from copy import deepcopy
import importlib.util
import json
import zipfile
from pathlib import Path
from unittest import TestCase, mock

import test_component_transform as base
from gate_support import component_move as move


spec = importlib.util.spec_from_file_location("audit_move", base.CI / "audit-component-move.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)
put_once = move._put


class MoveTests(TestCase):
    def setUp(self):
        self.fixture = f = base.TransformTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.app, self.doc, self.source = f.f.app, f.f.asm, f.f.part
        self.root = f.f.f.folder.resolve()
        self.app.GetDocumentCount = 0
        self.app.CloseDoc = mock.Mock()
        self.doc.EditRebuild3 = mock.Mock(return_value=True, spec=[])
        self.doc.GetPathName = str(self.root / "free.SLDASM")
        self.source.GetPathName = str(self.root / "cylinder.SLDPRT")
        for item in f.parts:
            item.GetPathName = self.source.GetPathName
        f.fixed.Transform2.ArrayData[11] = -.005
        f.moving.Transform2.ArrayData[9:12] = [0, 0, .025]
        for doc in (self.doc, self.source):
            Path(doc.GetPathName).write_bytes(doc.GetPathName.encode() * 20)
        f.args.update(assembly_path=self.doc.GetPathName, source_path=self.source.GetPathName)
        _, first = f.observe()
        preview, self.baseline = f.observe(previous=first)
        self.case = dict(free=dict(names=f.f.f.names, reopen=dict(result=preview)),
                         mated=dict(reopen=dict(result=dict(refused=True))))
        self.live = {}
        self.put = mock.Mock(side_effect=self.apply)
        self.save = mock.Mock(side_effect=self.save_to)
        self.open = mock.Mock(side_effect=self.open_doc)
        patch = mock.patch.multiple(move, _put=self.put, save_as_native_windows=self.save,
                                    open_windows_document_with_handle=self.open)
        patch.start()
        self.addCleanup(patch.stop)

    def open_doc(self, path, *, app, read_only, mode):
        doc = self.doc if path.endswith(".SLDASM") else self.source
        doc.GetPathName = path
        doc.IsOpenedReadOnly = read_only
        return dict(ok=True, api_errors=0, read_only=read_only, document=dict(
            path=path, modified=False, update_stamp=7), open_mode=dict(
                actual=mode, actual_read_only=read_only, view_only=False, resolved_count=2,
                suppressed_count=0, lightweight_count=0)), doc

    def apply(self, instance, value):
        self.assertIs(instance, self.fixture.moving)
        self.assertFalse(self.doc.IsOpenedReadOnly)
        self.assertTrue(self.source.IsOpenedReadOnly)
        put_once(instance, value)
        self.doc.GetSaveFlag = True

    def save_to(self, path, *, document):
        self.assertTrue(document.GetSaveFlag)
        Path(path).write_bytes(b"new pose" * 100)
        document.GetSaveFlag = False
        document.GetPathName = path
        return dict(ok=True, api_saved=True, save_errors=0, save_warnings=0)

    def trial(self):
        move.move_once(self.app, self.root, lambda _, fn: fn(), self.case, self.live, self.baseline)

    def test_one_write_new_save_and_readonly_reopen(self):
        self.trial()
        result = self.case["move"]
        self.assertEqual(result["writer"]["fixed"], "fixed target")
        self.assertEqual(result["writer"]["stale"], "stale writer stamp")
        self.assertTrue(result["reopen"]["assembly"]["readonly"])
        self.assertEqual(result["reopen"]["points_m"], result["candidate_points_m"])
        self.assertTrue(result["reopen"]["previous_resolved"])
        self.assertTrue(result["success"])
        self.assertTrue((self.root / "move.json").is_file())
        self.assertIsNone(self.live["document"])
        self.assertEqual([c.kwargs["read_only"] for c in self.open.call_args_list], [True, False, True, True])
        with self.assertRaisesRegex(base.Refusal, "consumed"):
            self.trial()
        self.put.assert_called_once()
        self.doc.EditRebuild3.assert_called_once()
        self.save.assert_called_once_with(str(self.root / "moved.SLDASM"), document=self.doc)

    def test_mated_writer_rejects_before_detached_math(self):
        self.fixture.f.all_features = self.fixture.f.top + self.fixture.f.features
        self.fixture.f.group.GetFirstSubFeature = self.fixture.f.features[0]
        self.fixture.math.CreateTransform.reset_mock()
        with self.assertRaisesRegex(base.Refusal, "mated assembly"):
            self.trial()
        self.fixture.math.CreateTransform.assert_not_called()
        self.put.assert_not_called()

    def test_stale_writer_stamp_after_planning(self):
        def invalidate(values):
            self.doc.stamp_reader.return_value = 9
            return base.NS(ArrayData=values.value)
        self.fixture.math.CreateTransform.side_effect = invalidate
        with self.assertRaisesRegex(base.Refusal, "stale writer stamp"):
            self.trial()
        self.put.assert_not_called()
        self.save.assert_not_called()

    def test_rebuild_refusal_preserves_move_and_aborts_save(self):
        self.doc.EditRebuild3.return_value = False
        with self.assertRaisesRegex(base.Refusal, "rebuild failed"):
            self.trial()
        self.put.assert_called_once()
        self.assertIs(self.case["move"]["rebuild"], False)
        self.save.assert_not_called()

    def test_wrong_reference_rejected_before_write(self):
        self.baseline = self.baseline._replace(references=self.baseline.references[::-1])
        with self.assertRaisesRegex(base.Refusal, "wrong persistent"):
            self.trial()
        self.put.assert_not_called()

    def test_mate_arrives_after_candidate_before_write(self):
        def mutate(values):
            self.fixture.moving.GetMates.return_value = (object(),)
            return base.NS(ArrayData=values.value)
        self.fixture.math.CreateTransform.side_effect = mutate
        with self.assertRaisesRegex(base.Refusal, "component has mates"):
            self.trial()
        self.put.assert_not_called()

    def test_input_changed(self):
        Path(self.doc.GetPathName).write_bytes(b"changed")
        with self.assertRaisesRegex(base.Refusal, "input changed"):
            self.trial()
        self.open.assert_not_called()
        self.put.assert_not_called()

    def test_existing_output_rejected(self):
        (self.root / "moved.SLDASM").write_bytes(b"other")
        with self.assertRaisesRegex(base.Refusal, "occupied"):
            self.trial()
        self.put.assert_not_called()

    def test_pose_drift(self):
        self.fixture.moving.Transform2.ArrayData[9] += .002
        with self.assertRaisesRegex(base.Refusal, "unexpected component pose"):
            self.trial()
        self.put.assert_not_called()

    def test_setter_failed_after_observable_effect_never_retries(self):
        def fail(*args):
            self.apply(*args)
            raise RuntimeError("write exception")
        self.put.side_effect = fail
        with self.assertRaisesRegex(RuntimeError, "write exception"):
            self.trial()
        self.assertTrue(self.case["move"]["attempted"])
        self.assertNotIn("returned", self.case["move"])
        self.put.assert_called_once()
        self.save.assert_not_called()
        self.doc.EditRebuild3.assert_not_called()

    def test_no_effect_refused(self):
        self.put.side_effect = None
        with self.assertRaisesRegex(base.Refusal, "unexpected component pose"):
            self.trial()
        self.put.assert_called_once()
        self.save.assert_not_called()

    def test_anchor_drift_after_rebuild_refuses_save(self):
        def drift():
            self.fixture.fixed.Transform2.ArrayData[9] += .001
            return True
        self.doc.EditRebuild3.side_effect = drift
        with self.assertRaisesRegex(base.Refusal, "anchor moved"):
            self.trial()
        self.put.assert_called_once()
        self.save.assert_not_called()

    def test_native_save_failure_retained(self):
        self.save.side_effect = lambda *a, **kw: dict(ok=False, api_saved=False, save_errors=1, save_warnings=0)
        with self.assertRaisesRegex(base.Refusal, "move save failed"):
            self.trial()
        self.assertEqual(self.case["move"]["save"]["save_errors"], 1)
        self.put.assert_called_once()
        self.save.assert_called_once()
        self.assertNotIn("reopen", self.case["move"])

    def test_no_persisted_motion(self):
        original = deepcopy(self.fixture.moving.Transform2.ArrayData)

        def reopen(path, **kwargs):
            if path.endswith("moved.SLDASM"):
                self.fixture.moving.Transform2.ArrayData = original
            return self.open_doc(path, **kwargs)
        self.open.side_effect = reopen
        with self.assertRaisesRegex(base.Refusal, "unexpected component pose"):
            self.trial()
        self.assertNotIn("success", self.case["move"])
        self.put.assert_called_once()
        self.save.assert_called_once()

    def test_independent_audit_accepts_simulation_then_rejects_changed_receipts(self):
        self.trial()
        frame = self.case["move"]
        preview = self.case["free"]["reopen"]["result"]
        model_names = ("cylinder.SLDPRT", "free.SLDASM", "mated.SLDASM", "moved.SLDASM")
        (self.root / model_names[2]).write_bytes(b"mated" * 150)
        for parent, name in zip((self.case, self.case["free"], self.case["mated"], frame), model_names):
            item = self.root / name
            parent["save"] = dict(ok=True, save_attempted=True, api_saved=True, save_errors=0, save_warnings=0,
                                  artifact=dict(path=str(item), size_bytes=item.stat().st_size))

        def dump(name, value):
            (self.root / name).write_text(json.dumps(value))

        for phase in ("initial", "reopen"):
            free = self.case["free"][phase] = dict(
                stale="stale update stamp", fixed="fixed target",
                swapped="expected fixed and floating instances in that order",
                result=dict(preview, prior_references_checked=phase == "reopen"))
            mated = self.case["mated"][phase] = dict(mated="mated assembly", result=dict(refused=True))
            dump("free-" + phase + ".json", free)
            dump("mated-" + phase + ".json", mated)
        self.case["success"] = True
        report = dict(success=True, cleanup_errors=[], cases=[self.case],
                      host=dict(process_id=10, revision="33.5.0"))
        dump("report.json", report)
        dump("move.json", frame)
        dump("exit.json", dict(success=True, worker_pid=11, cad=dict(pid=10), worker_session=1,
                               cad_session=1, harness_exit=0, cad_exit=0))
        save, opened, preview_event = "IModelDocExtension.SaveAs3", "SldWorks.OpenDoc7", "detached-preview"
        calls = [save, opened, save, opened, opened, preview_event, opened, opened, preview_event, opened, save]
        calls += [opened]*6 + ["CreateTransform"]*3 + ["MultiplyTransform"]*40
        calls += [move.SETTER, "EditRebuild3", save, opened, opened]

        def trace(entries):
            rows = [json.dumps(dict(worker_pid=11, event="swcli.native-call", request_id="component-transform",
                                    operation="private.component-transform", sequence=i, stage="sample",
                                    call=call, phase=phase))
                    for i, call in enumerate(entries) for phase in ("begin", "end")]
            (self.root / "native-call.jsonl").write_text("\n".join(rows))
        trace(calls)
        self.assertEqual(audit.verify(self.root)["moves"], 1)
        archive = self.root / "original.zip"
        with zipfile.ZipFile(archive, "x") as z:
            for item in self.root.iterdir():
                if item != archive:
                    z.writestr("receipt\\output\\" + item.name, item.read_bytes())
        self.assertEqual(audit.verify(archive), audit.verify(self.root))
        for wrong in (calls + [move.SETTER], calls[:-1], [c for c in calls if c != "EditRebuild3"]):
            trace(wrong)
            with self.assertRaises(ValueError):
                audit.verify(self.root)
        trace(calls)
        old = deepcopy(frame)
        for phase, owner in (("saved", 0), ("commit", 1), ("reopen", 1)):
            changed = deepcopy(old)
            changed[phase]["components"][owner]["pose"][9] += .001
            with self.assertRaises(ValueError):
                audit.check_motion(preview, changed)
        (self.root / "moved.SLDASM").write_bytes(b"bad pose" * 100)
        with self.assertRaisesRegex(ValueError, "saved bytes"):
            audit.verify(self.root)
