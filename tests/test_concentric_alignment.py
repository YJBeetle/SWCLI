"""Offline replay of the saved-reference, fresh native and public SDK controls."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest import TestCase, mock

from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError as Refusal
from swcli.sdk.runtime import Response
from test_assembly_mate_creation import Draft
import test_concentric_mate_inventory as inventory

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from gate_support import concentric_alignment as gate, concentric_fixture as fixture
    import verify_concentric_sdk as sdk


def invoke(name, fn):
    return fn()


class AlignmentTests(TestCase):
    def setUp(self):
        self.c = inventory.ConcentricTests()
        self.c.setUp()
        self.addCleanup(self.c.doCleanups)
        f = self.c.f
        self.app, self.asm, self.part = f.app, f.asm, f.part
        self.app.GetDocumentCount = 0
        self.app.CloseDoc = mock.Mock()
        self.asm.EditRebuild3 = True
        f.f.binder.bind_dispatch = lambda obj, _: obj
        f.f.modules["pythoncom"].VT_DISPATCH = 9
        f.f.source_faces[1].GetSurface().CylinderParams = (0, 0, 0, 0, 0, 1, .004)
        self.root = f.f.folder.resolve() / "writer"
        self.root.mkdir()
        self.output = f.f.folder / "reader"
        self.output.mkdir()

    def opened(self, path, *, app, mode, read_only):
        self.assertEqual((mode, read_only), ("resolved", True))
        doc = self.part if path.endswith(".SLDPRT") else self.asm
        doc.IsOpenedReadOnly = True
        doc.GetPathName = path
        if doc is self.part:
            for component in self.c.parts:
                component.GetPathName = path
        else:
            self.c.configure(Path(path).stem == "anti-aligned")
        return dict(ok=True, api_errors=0, api_warnings=0, open_mode=dict(
            actual="resolved", matches_request=True, actual_read_only=True, view_only=False)), doc

    def generate(self, *, cad_exit=0):
        case, live, created = {}, {}, []

        def save(path, document):
            Path(path).write_bytes(Path(path).name.encode())
            document.GetPathName = path
            return dict(ok=True, save_errors=0, save_warnings=0)

        def mate(draft):
            created.append(draft.MateAlignment)
            self.assertIs(draft.LockRotation, False)
            self.asm.IsOpenedReadOnly = False
            self.c.configure(draft.MateAlignment == 1)
            return self.c.tree

        with mock.patch.object(self.asm, "CreateMateData", lambda _: Draft()), \
                mock.patch.object(self.asm, "CreateMate", mate), mock.patch.multiple(fixture,
                create_part_windows_with_handle=lambda **kw: (dict(ok=True), self.part),
                create_circle_sketch_windows_with_handle=lambda **kw: (dict(ok=True), object()),
                extrude_sketch_windows_with_handle=lambda **kw: (dict(ok=True), object()),
                create_assembly_windows_with_handle=lambda **kw: (dict(ok=True), self.asm),
                add_part_component_windows=lambda z_mm, **kw: dict(ok=True, component_count_after=1+int(z_mm/30)),
                open_windows_document_with_handle=self.opened, save_as_native_windows=save):
            gate.writer(self.app, self.root, None, None, None, invoke, case, {}, live)
        self.assertEqual(created, [0, 1])
        self.assertIsNone(live["document"])
        self.assertEqual(case["comparison"]["signed_dots"], [1, -1])
        gate.durable(self.root/"exit.json", dict(cad=dict(pid=31), success=True, cad_exit=cad_exit, harness_exit=0))
        gate.durable(self.root/"report.json", dict(success=True, cleanup_errors=[], host=dict(process_id=31), cases=[case]))
        return gate.seal(self.root)

    def read(self, digest, pid=32):
        case, live = {}, {}
        with mock.patch.object(gate, "open_windows_document_with_handle", self.opened):
            gate.reader(self.app, self.output, None, None, None, invoke, case, dict(host=dict(process_id=pid)),
                        live, writer_root=self.root, digest=digest)
        self.assertIsNone(live["document"])
        return case

    def test_new_reader_checks_original_feature_and_two_context_faces(self):
        digest = self.generate()
        self.asm.stamp_reader.return_value = 125
        result = self.read(digest)
        self.assertEqual(result["comparison"]["signed_dots"], [1, -1])
        for label in gate.LABELS:
            row = result[label]
            self.assertTrue(row["result"]["prior_references_checked"])
            self.assertEqual(row["result"]["assembly"]["update_stamp"], 125)
            self.assertEqual(row["host_mates"][0]["alignment"], label)
            self.assertEqual(row["stale"], "stale update stamp")
            self.assertIn("fixed and floating", row["swapped"])

    def test_reject_redirected_historical_reference_even_if_new_reference_works(self):
        digest = self.generate()
        # New bytes still work. Only the original saved bytes now point to the peer.
        ext = self.c.f.f.extension
        original = ext.GetPersistReference3.side_effect
        resolve = ext.GetObjectByPersistReference3.side_effect
        ext.GetPersistReference3.side_effect = lambda obj: b"new"+original(obj)

        def corrupt(ref, seed):
            if ref.value.startswith(b"new"):
                ref.value = ref.value[3:]
            elif ref.value == bytes((1, 2)):
                ref.value = bytes((2, 2))
            return resolve(ref, seed)

        ext.GetObjectByPersistReference3.side_effect = corrupt
        with self.assertRaisesRegex(Refusal, "reopened cylinder identity"):
            self.read(digest)

    def test_accept_changed_reference_encoding_but_reject_changed_mate_identity(self):
        digest = self.generate()
        ext = self.c.f.f.extension
        original = ext.GetPersistReference3.side_effect
        resolve = ext.GetObjectByPersistReference3.side_effect
        ext.GetPersistReference3.side_effect = lambda obj: b"new"+original(obj)

        def remap(ref, seed):
            if ref.value.startswith(b"new"):
                ref.value = ref.value[3:]
            elif ref.value.startswith(b"feature-") and redirect:
                return self.c.f.features[0], 0
            return resolve(ref, seed)

        ext.GetObjectByPersistReference3.side_effect = remap
        redirect = False
        self.assertTrue(self.read(digest)["success"])
        redirect = True
        with self.assertRaisesRegex(Refusal, "reopened mate identity"):
            self.read(digest)

    def test_unclean_writer_never_seals(self):
        with self.assertRaisesRegex(Refusal, "unclean writer"):
            self.generate(cad_exit=1)
        self.assertFalse((self.root/gate.MANIFEST).exists())

    def test_same_pid_wrong_digest_and_tampering_refused_before_open(self):
        digest = self.generate()
        self.app.CloseDoc.reset_mock()
        with self.assertRaisesRegex(Refusal, "expected new CAD"):
            self.read(digest, pid=31)
        with self.assertRaisesRegex(Refusal, "manifest digest"):
            self.read("0"*64)
        for name in ("aligned.SLDASM", "anti-aligned.SLDASM", gate.PART, "saved-references.json", "exit.json"):
            path = self.root/name
            data = path.read_bytes()
            path.write_bytes(data+b"x")
            with self.assertRaisesRegex(Refusal, "writer files changed"):
                self.read(digest)
            path.write_bytes(data)
        self.app.CloseDoc.assert_not_called()

    def sample(self, expected):
        assembly = self.root/(expected["alignment"]+".SLDASM")
        self.opened(str(assembly), app=self.app, mode="resolved", read_only=True)
        observed = gate.mates.observe(self.app, self.asm, document_id="test", expected_update_stamp=7)
        listing = dict(document=dict(document_id=self.c.f.entry.document_id, update_stamp=7),
                       mates=observed.mates, read_gate=dict(assembly=observed.assembly, sources=observed.sources,
                       write_authorized=False, component_relationships_verified=True))
        census = observed.census.value
        # The COM double has one cap. A generated cylinder has two.
        for c in census["components"]:
            c.update(source_face_count=3, component_face_count=3)
            c["faces"].append(dict(c["faces"][0], index=2))
        census["face_count"] = 6
        return listing, census

    def test_public_reader_geometry_and_rejection_controls(self):
        digest = self.generate()
        controls = gate.load_controls(self.root, digest, cad_pid=32)
        for i, label in enumerate(gate.LABELS):
            expected = controls[label]
            asm = self.root/(label+".SLDASM")
            listing, census = self.sample(expected)
            def check(current, faces):
                return sdk.frame(expected, current, faces, listing["document"], self.root/gate.PART, asm)
            self.assertEqual(check(listing, census)["signed_dot"], 1-2*i)
            for fault in (
                lambda mate, c: mate.update(name="different"),
                lambda mate, c: mate.update(alignment="wrong"),
                lambda mate, c: mate["endpoints"][0].update(face_index=0),
                lambda mate, c: c.update(fixed=True),
                lambda mate, c: c["source_state"].update(configuration="peer"),
                lambda mate, c: c["faces"][1].update(exact_native_owner=False),
                lambda mate, c: c["transform"].__setitem__(9, .001),
                lambda mate, c: c["transform"].__setitem__(11, .001),
                lambda mate, c: c["transform"].__setitem__(8, -(1-2*i)),
            ):
                current, faces = deepcopy(listing), deepcopy(census)
                fault(current["mates"][0], faces["components"][1])
                with self.assertRaises((ValueError, Refusal)):
                    check(current, faces)

    def test_sdk_rejects_wrong_or_partial_stale_refusal(self):
        def submit(**kw):
            return Response(dict(request_id=kw["request_id"], success=False, error=dict(code=code), result=payload))

        trial = NS(asm=NS(mates=NS(list=submit)), record=mock.Mock())
        for code, payload in (("SomeOtherError", None), ("DocumentUpdateConflict", dict(mates=[]))):
            with self.assertRaisesRegex(ValueError, "stale stamp"):
                sdk._stale(trial, dict(document_id="asm", update_stamp=7), "lease")

    def test_sdk_reader_uses_only_public_bound_reads(self):
        digest = self.generate()
        controls = gate.load_controls(self.root, digest, cad_pid=32)
        events, calls, stale = [], [], []

        def serve(trial, label, method, **kw):
            nonlocal path, doc
            calls.append(label)
            if method == trial.client.daemon.runtime_status:
                return dict(daemon_sw_owned=True, daemon_sw_pid=32, other_sw_running=False, daemon_state="ready")
            if method == trial.doc.list:
                return dict(documents=[])
            if method == trial.doc.open:
                path = Path(kw["path"])
                self.assertTrue(kw["read_only"])
                doc = dict(document_id=self.c.f.entry.document_id if path != trial.part else "source",
                           path=str(path), update_stamp=7, type=1 if path == trial.part else 2, modified=False)
                return dict(document=doc, api_errors=0, api_warnings=0,
                            open_mode=dict(actual="resolved", actual_read_only=True, matches_request=True, view_only=False))
            if method == trial.doc.lease.acquire:
                return dict(lease=dict(document_id=doc["document_id"], session_id=trial.client.session_id,
                                       lease_id="lease"))
            if label.startswith(("mates-", "faces-")):
                self.assertEqual((kw["lease_id"], kw["expected_update_stamp"]), ("lease", 7))
                listing, census = self.sample(controls[path.stem])
                if label.startswith("mates-"):
                    return listing
                return dict(census=census, document=doc, read_gate=dict(write_authorized=False))
            if method == trial.doc.inspect:
                return dict(document=doc)
            if method == trial.doc.close:
                self.assertFalse(kw["discard"])
                return dict(closed=True, discard=False)
            self.fail(label)

        def refuse(**kw):
            stale.append(kw["expected_update_stamp"])
            return Response(dict(request_id=kw["request_id"], success=False, error=dict(code="DocumentUpdateConflict")))

        path, doc = None, None
        client = sdk.Client()
        with mock.patch.object(sdk, "Client", return_value=client), \
                mock.patch.object(client.assembly.mates, "list", side_effect=refuse), \
                mock.patch.object(sdk.Trial, "call", serve):
            frames = sdk.run("127.0.0.1:12345", lambda **event: events.append(event), cad_pid=32,
                             writer_root=self.root, manifest_sha256=digest)
        self.assertEqual(stale, [8, 8])
        self.assertEqual([frames[label]["signed_dot"] for label in gate.LABELS], [1, -1])
        self.assertEqual(calls.count("close"), 2)
        json.dumps(events, allow_nan=False)
