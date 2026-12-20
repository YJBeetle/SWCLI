"""Portable checks of the observer and orchestration, without a CAD host."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_mate_solve_sdk as gate


def sample(part, asm, distance, readonly=False):
    def face(i, kind, **params):
        return dict(index=i, exact_native_owner=True,
                    geometry=dict(surface_kind=kind, surface_geometry={kind: params}))

    components, endpoints = [], []
    for i in range(2):
        name = part.stem+"-"+str(i+1)
        z = 15 if distance is None else -5-distance
        t = [1,0,0,0,1,0,0,0,1] + ([.03,.01,z/1000] if i else [0,0,-.005]) + [1,0,0,0]
        state = dict(path=str(part), configuration="默认", readonly=True, modified=False, view_only=False)
        components.append(dict(name=name, fixed=not i, transform=t, source_state=state, path=str(part),
                               source_face_count=3, component_face_count=3, faces=[
                                   face(0, "plane", outward_normal=[0,0,-1], point_mm=[0,0,0]),
                                   face(1, "plane", outward_normal=[0,0,1], point_mm=[0,0,10]),
                                   face(2, "cylinder", radius_mm=4, axis_direction=[0,0,1])]))
        endpoints.append(dict(component_name=name, face_index=0, surface_kind="plane"))
    mates = [] if distance is None else [dict(name="距离1", kind="distance", alignment="aligned",
                                             endpoints=endpoints, distance_mm=distance,
                                             solved_distance_mm=distance, mate_id="id"+str(distance))]
    state = dict(configuration="默认", path=str(asm), readonly=readonly, modified=False, view_only=False,
                 update_stamp=1 if distance is None else 3 if distance == 10 else 2)
    return dict(census=dict(components=components, assembly=state), mates=mates, snapshot_id="snapshot")


class MateSolveTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.part, self.asm = self.root/gate.PART, self.root/gate.EMPTY
        self.part.write_bytes(b"source")
        self.asm.write_bytes(b"empty")

    def observe(self, sample, distance=7.5):
        return gate.frame(sample["census"], sample["mates"], distance, self.part, self.asm,
                          "默认", False, 1 if distance is None else 2)

    def test_creation_flips_side_and_uses_measured_endpoint_indices(self):
        empty = self.observe(sample(self.part, self.asm, None), None)
        self.assertEqual(empty["signed_gap_mm"], -20)
        solved = self.observe(sample(self.part, self.asm, 7.5))
        self.assertEqual(solved["signed_gap_mm"], 7.5)
        self.assertEqual([r["face_index"] for r in solved["endpoints"]], [0, 0])

    def test_reject_wrong_owner_pose_plane_and_mate(self):
        for fault in (
            lambda c, m: c.update(path=str(self.asm)),
            lambda c, m: c["source_state"].update(configuration="other"),
            lambda c, m: c["source_state"].update(readonly=False),
            lambda c, m: c.update(fixed=True),
            lambda c, m: c["transform"].__setitem__(9, .04),
            lambda c, m: c["transform"].__setitem__(11, .0025),
            lambda c, m: c["transform"].__setitem__(0, -1),
            lambda c, m: c["faces"][0].update(exact_native_owner=False),
            lambda c, m: c["faces"][0]["geometry"]["surface_geometry"]["plane"].update(outward_normal=[0,0,1]),
            lambda c, m: m.update(solved_distance_mm=10),
            lambda c, m: m.update(distance_mm=float("nan")),
            lambda c, m: m["endpoints"][1].update(face_index=1),
        ):
            row = sample(self.part, self.asm, 7.5)
            fault(row["census"]["components"][1], row["mates"][0])
            with self.assertRaises(ValueError):
                self.observe(row)

    def test_compare_independent_frames(self):
        a = self.observe(sample(self.part, self.asm, 7.5))
        b = deepcopy(a)
        b["mate_name"] = "other"
        gate.compare(a, b, same_mate=False)
        with self.assertRaises(ValueError):
            gate.compare(a, b)
        b["points_mm"][0][0] += .01
        with self.assertRaises(ValueError):
            gate.compare(a, b, same_mate=False)

    def test_no_overwrite_and_content_binding(self):
        with self.assertRaises(FileExistsError):
            gate.duplicate(self.part, self.asm, gate.sha(self.part))
        self.assertEqual(self.asm.read_bytes(), b"empty")
        with self.assertRaises(ValueError):
            gate.check_files(self.root, {gate.EMPTY: gate.sha(self.part)})

    def test_writer_and_reader_use_public_methods(self):
        events, calls = [], []
        trial = gate.Trial(gate.Client(), lambda **event: events.append(event), self.root)
        manifest = dict(files={gate.PART: gate.sha(self.part), gate.EMPTY: gate.sha(self.asm)},
                        config="默认", frames={})
        # Simulate API observations below Trial.call. Distinct host evidence
        # and native behavior must be collected separately on Windows.
        def serve(label, method, **kw):
            nonlocal path, target, reading
            calls.append(method.__name__)
            if method == trial.doc.open:
                path = Path(kw["path"])
                reading = kw["read_only"]
                target = gate.CASES.get(path.stem) if reading else None
                return dict(api_errors=0, api_warnings=0, document=doc(),
                            open_mode=dict(actual="resolved", actual_read_only=reading,
                                           matches_request=True, view_only=False))
            if method == trial.doc.lease.acquire:
                return dict(lease=dict(document_id=path.stem, session_id=trial.client.session_id, lease_id="lease"))
            if method in (trial.asm.mates.targets, trial.asm.mates.list, trial.asm.targets.list):
                return sample(self.part, path, target, reading)
            if method in (trial.asm.mates.create, trial.asm.mates.edit):
                old = sample(self.part, path, target)["mates"]
                target = kw["distance_mm"]
                mutation = dict(attempted=True, may_have_changed=True)
                r = dict(mutation=mutation, document=dict(doc(), modified=True),
                         mate=sample(self.part, path, target)["mates"][0], update_stamp=doc()["update_stamp"])
                if method == trial.asm.mates.edit:
                    self.assertEqual(kw["mate_id"], old[0]["mate_id"])
                    mutation["native_succeeded"] = True
                    r.update(previous_mate=old[0], distance_edit=dict(before_signed_gap_mm=7.5, after_signed_gap_mm=10))
                else:
                    mutation["creation_returned"] = True
                return r
            if method == trial.doc.save:
                path.write_bytes(str(target).encode())
                summary = doc()
                del summary["document_id"]
                return dict(document=dict(doc(), modified=True), document_after=summary,
                            api_saved=True, save_errors=0, save_warnings=0)
            if method == trial.doc.inspect:
                return dict(document=doc())
            if method == trial.doc.close:
                self.assertEqual(kw["document_id"], path.stem)
                self.assertFalse(kw["discard"])
                return dict(closed=True, discard=False)
            if method == trial.doc.list:
                return dict(documents=[])
            self.fail(label)

        path, target, reading = None, None, False

        def doc():
            return dict(document_id=path.stem, type=1 if path == self.part else 2,
                        modified=False, path=str(path), update_stamp=1 if target is None else 3 if target == 10 else 2)

        with mock.patch.object(trial, "call", side_effect=serve):
            for case in ("five", "edited", "direct"):
                trial.solve(manifest, case)
            self.assertEqual([calls.count(k) for k in ("create", "edit", "save")], [3, 1, 4])
            self.assertEqual((self.root/"seven.SLDASM").read_bytes(), b"7.5")
            calls.clear()
            frames = {k: trial.read(manifest, k) for k in gate.CASES}
            self.assertFalse(set(calls) & {"create", "edit", "save"})
            gate.compare(frames["edited"], frames["direct"], same_mate=False)
            self.assertEqual(len(events), 11)

    def test_save_summary_cannot_change_registry_document(self):
        doc = dict(document_id="source", modified=True, update_stamp=1)
        raw = dict(document=doc, document_after=dict(modified=False, path=str(self.asm), update_stamp=2),
                   api_saved=True, save_errors=0, save_warnings=0)
        closed = gate.saved(raw, self.asm, doc)
        self.assertEqual((closed["document_id"], closed["update_stamp"]), ("source", 2))
        for invalid in (dict(document=dict(document_id="other")), dict(save_errors=False), dict(save_warnings=1)):
            with self.assertRaises(ValueError):
                gate.saved({**raw, **invalid}, self.asm, doc)

    def test_refuse_unowned_host_before_creating_anything(self):
        runtime = dict(daemon_sw_owned=False, daemon_sw_pid=123, other_sw_running=False, daemon_state="ready")
        with mock.patch.object(gate.Trial, "call", return_value=runtime) as call:
            with self.assertRaisesRegex(ValueError, "exclusive"):
                gate.run("writer", "127.0.0.1:12345", self.root, mock.Mock(), cad_pid=123)
            call.assert_called_once()
        self.assertFalse((self.root/"mate-solve").exists())
