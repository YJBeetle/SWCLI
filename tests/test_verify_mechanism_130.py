"""Portable SDK orchestration replay. No native evidence."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from test_verify_mate_solve_sdk import sample
with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_mechanism_130 as gate
    import verify_concentric_130 as reverse_gate


class SliderGate(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.part = self.root/gate.PART
        self.asm = self.root/gate.ASSEMBLY
        self.part.write_bytes(b"cylinder")
        (self.root/gate.EMPTY).write_bytes(b"empty")
        self.stamp = 1
        self.gap = None
        self.guided = self.readonly = False
        self.saved = []

    def doc(self):
        return dict(document_id=self.path.stem, path=str(self.path), active=True, modified=False,
                    update_stamp=self.stamp, type=1 if self.path == self.part else 2)

    def targets(self):
        data = sample(self.part, self.asm, self.gap, self.readonly)
        data["census"]["assembly"]["update_stamp"] = self.stamp
        components = data["census"]["components"]
        for c in components:
            c["faces"][2]["geometry"]["surface_geometry"]["cylinder"]["axis_point_mm"] = [0,0,0]
        if self.guided:
            components[1]["transform"][9:11] = [0., 0.]
            data["mates"].append(dict(kind="concentric", name="同心", alignment="aligned",
                                      mate_id=str(self.stamp), endpoints=gate.cylinders(data["census"])))
        return data

    def serve(self, label, method, **params):
        trial = self.trial
        if method == trial.doc.open:
            self.path, self.readonly = Path(params["path"]), params["read_only"]
            return dict(api_errors=0, api_warnings=0, document=self.doc(),
                        open_mode=dict(actual="resolved", actual_read_only=self.readonly,
                                       matches_request=True, view_only=False))
        if method == trial.doc.lease.acquire:
            return dict(lease=dict(document_id=self.path.stem, session_id=trial.client.session_id, lease_id="lease"))
        if method in (trial.asm.mates.targets, trial.asm.mates.list, trial.asm.targets.list):
            return self.targets()
        if method in (trial.asm.mates.create, trial.asm.mates.edit):
            self.assertFalse(self.readonly)
            old = self.targets()["mates"]
            self.stamp += 1
            if params.get("kind") == "concentric":
                self.assertEqual(params["alignment"], "aligned")
                self.guided = True
            else:
                self.gap = params["distance_mm"]
            rows = self.targets()["mates"]
            r = dict(document=dict(self.doc(), modified=True), update_stamp=self.stamp,
                     mutation=dict(attempted=True), mate=rows[-1 if params.get("kind")=="concentric" else 0])
            if method == trial.asm.mates.edit:
                distance = old[0]["distance_mm"]
                self.assertEqual(params["expected_distance_mm"], distance)
                self.assertEqual(params["guide_mate_id"], old[1]["mate_id"])
                r.update(previous_mate=old[0], distance_edit=dict(before_signed_gap_mm=distance,
                         after_signed_gap_mm=self.gap), drive=dict(previous_guide=old[1], guide=rows[1],
                         translation_mm=[0,0,distance-self.gap], root_normal=[0,0,-1]))
            return r
        if method == trial.doc.save:
            self.assertFalse(self.readonly)
            self.saved.append(self.gap)
            self.asm.write_bytes(str(self.stamp).encode())
            return dict(document=dict(self.doc(), modified=True), document_after=self.doc(),
                        api_saved=True, save_errors=0, save_warnings=0)
        if method == trial.doc.close:
            self.assertFalse(params["discard"])
            return dict(closed=True, discard=False)
        if method == trial.doc.list:
            return dict(documents=[])
        if method == trial.doc.inspect:
            return dict(document=self.doc())
        self.fail(label)

    def test_both_writers_use_the_default_part_template(self):
        self.assertIs(reverse_gate.Trial, gate.Trial)
        trial = reverse_gate.Trial(gate.Client(), mock.Mock(), self.root)
        with mock.patch.object(trial, "call", side_effect=RuntimeError("stop after first request")) as invoke:
            with self.assertRaisesRegex(RuntimeError, "stop after first request"):
                trial.fixture(None)
        invoke.assert_called_once_with("new-part", trial.doc.create, type="part")

    def test_roundtrip_and_copy_integrity(self):
        def rejection(**kw):
            result = dict(action="assembly.mates.edit", ok=False, error=dict(type="UnsupportedAssemblyMateScope"),
                          cleanup_errors=[], mutation=dict(attempted=False, native_succeeded=False, may_have_changed=False))
            return SimpleNamespace(raw=dict(result=result), ok=False, replayed=False, request_id=kw["request_id"])
        def reverse(**kw):
            self.assertEqual(kw["alignment"], "anti-aligned")
            result = dict(action="assembly.mates.create", ok=False,
                          error=dict(type="UnsupportedAssemblyMateScope", message="requires an empty MateGroup"),
                          mutation=dict(attempted=False, creation_returned=False, may_have_changed=False))
            return SimpleNamespace(raw=dict(result=result), ok=False, replayed=False, request_id=kw["request_id"])
        self.trial = gate.Trial(gate.Client(session_id="one"), mock.Mock(), self.root)
        self.trial.call = self.serve
        with mock.patch.object(self.trial, "fixture", return_value="默认"), mock.patch.object(
                self.trial.asm.mates, "edit", side_effect=rejection) as reject, mock.patch.object(
                self.trial.asm.mates, "create", side_effect=reverse) as wrong_direction:
            gate.write(self.trial, 11)
            reject.assert_called_once()
            wrong_direction.assert_called_once()
        self.trial = gate.Trial(gate.Client(session_id="two"), mock.Mock(), self.root)
        self.trial.call = self.serve
        gate.read(self.trial, 12)
        self.assertEqual(self.saved, [gate.STOPS[0], *gate.STOPS])
        with self.assertRaises(ValueError):
            gate.read(self.trial, 11)
        self.part.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            gate.read(self.trial, 12)
