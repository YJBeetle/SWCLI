"""Portable CI/timeout/type-library guard tests; never native proof."""

import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT/"scripts/ci"/(name+".py"))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module

calibration = load("verify-topology-calibration")
runner = load("run-topology-targeted")
multibody = load("verify-topology-multibody")


class TopologyCalibrationTests(unittest.TestCase):
    def test_notch_only_cli_runs_only_the_owned_fixture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            swconst = root / "swconst.tlb"
            swconst.touch()
            swconst.with_name("sldworks.tlb").touch()
            with mock.patch.object(calibration.harness, "run", return_value=0) as run, \
                    mock.patch.object(calibration, "TYPE_LIBRARY_PATH"), \
                    mock.patch.object(calibration.harness, "read_constants"):
                self.assertEqual(calibration.main([
                    "--swconst", str(swconst), "--output-dir", str(root / "out"), "--notch-only",
                ]), 0)
            self.assertEqual(run.call_args.kwargs["case_plan"], [("notch", "front", False)])

    def test_official_enumerations_are_complete_and_exact(self):
        from collections import namedtuple
        descriptor = namedtuple("Descriptor", "memid value")
        enums = list(calibration.ENUMS.items())
        info = SimpleNamespace(GetTypeAttr=lambda: SimpleNamespace(typekind=0, cVars=len(enums)),
            GetVarDesc=lambda n: descriptor(n, enums[n][1]), GetDocumentation=lambda n: (enums[n][0],))
        library = SimpleNamespace(GetTypeInfoCount=lambda: 1, GetTypeInfo=lambda n: info)
        com = SimpleNamespace(TKIND_ENUM=0, LoadTypeLib=mock.Mock(return_value=library))
        self.assertEqual(calibration.read_constants(com, Path("official.tlb")), calibration.ENUMS)
        enums[0] = (enums[0][0], 999)
        with self.assertRaisesRegex(RuntimeError, "differs"):
            calibration.read_constants(com, Path("official.tlb"))

    def test_actual_typelib_signatures_are_checked_before_native_fixture_writes(self):
        wanted = [("GetPersistReference3", 1), ("GetObjectByPersistReference3", 2), ("DeleteSelection2", 1)]
        info = SimpleNamespace(GetDocumentation=lambda n: ("IModelDocExtension",),
            GetTypeAttr=lambda: SimpleNamespace(cFuncs=len(wanted)),
            GetFuncDesc=lambda n: (n, None, ["argument"] * wanted[n][1]),
            GetNames=lambda n: (wanted[n][0],))
        library = SimpleNamespace(GetTypeInfoCount=lambda: 1, GetTypeInfo=lambda n: info,
            GetDocumentation=lambda n: ("official SOLIDWORKS",), GetLibAttr=lambda: ("test-guid",))
        com = SimpleNamespace(LoadTypeLib=mock.Mock(return_value=library))
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict("sys.modules", {"pythoncom": com}):
            path = Path(temporary)/"sldworks.tlb"
            path.write_bytes(b"owned official type library fixture")
            result = calibration.type_library_evidence(path)
            self.assertEqual(set(result["methods"]), {name for name, _ in wanted})
            self.assertEqual(result["path"], str(path))
            self.assertEqual(len(result["sha256"]), 64)
            com.LoadTypeLib.assert_called_once_with(str(path))
            wanted[1] = (wanted[1][0], 1)
            with self.assertRaisesRegex(RuntimeError, "signatures differ"):
                calibration.type_library_evidence(path)

    def test_missing_official_sldworks_library_fails_before_any_owned_host(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            constants = root/"swconst.tlb"; constants.write_bytes(b"test placeholder")
            with mock.patch.object(calibration.harness, "run") as run:
                with self.assertRaisesRegex(RuntimeError, "sldworks.tlb is required"):
                    calibration.main(["--swconst", str(constants), "--output-dir", str(root/"new")])
                run.assert_not_called()
            self.assertFalse((root/"new").exists())

    def test_owned_fixture_save_never_attaches_or_reinitializes_the_sta(self):
        com = SimpleNamespace(VT_BYREF=0x4000, VT_I4=3,
            CoInitialize=mock.Mock(side_effect=AssertionError("unowned COM initialization")),
            CoUninitialize=mock.Mock(side_effect=AssertionError("unowned COM teardown")))
        client = SimpleNamespace(VARIANT=lambda kind, value: SimpleNamespace(value=value),
            GetActiveObject=mock.Mock(side_effect=AssertionError("unowned ROT attachment")))
        package = SimpleNamespace(client=client)
        app = object()
        document = SimpleNamespace(GetTitle=lambda: "owned", GetPathName=lambda: r"C:\owned.SLDPRT",
            GetType=lambda: 1, GetSaveFlag=lambda: False, GetUpdateStamp=lambda: 12,
            Save3=mock.Mock(return_value=True))
        with mock.patch.dict("sys.modules", {"pythoncom": com, "win32com": package, "win32com.client": client}), \
             mock.patch("sys.platform", "win32"):
            saved = calibration.save_owned_document(app, document)
        self.assertTrue(saved["ok"], saved)
        self.assertTrue(saved["api_saved"])
        self.assertEqual(document.Save3.call_count, 1)
        client.GetActiveObject.assert_not_called()
        com.CoInitialize.assert_not_called(); com.CoUninitialize.assert_not_called()

    def test_deleted_owned_fixture_requires_exact_observed_invalid_null_state(self):
        calibration.verify_deleted_fixture_state(None, 1, calibration.ENUMS)
        for entity, status in ((object(), 1), (None, 0), (None, 2), (None, 4), (None, 3),
                               (None, 5), (None, 7), (None, True), (None, 1.0), (None, None)):
            with self.subTest(entity_present=entity is not None, status=status), \
                 self.assertRaisesRegex(RuntimeError, "exact Invalid=1 and NULL"):
                calibration.verify_deleted_fixture_state(entity, status, calibration.ENUMS)

    def test_notch_side_identity_excludes_parallel_back_plane_without_weakening_count(self):
        from copy import deepcopy
        def plane(token, y, area):
            return {"entity_id": token, "surface_kind": "plane", "area_mm2": area,
                    "surface_geometry": {"plane": {"outward_normal": [0, 1, 0],
                                                   "point_mm": [-20, y, 10]}}}
        # Exact native failure evidence: two original-side fragments and a
        # third +Y face at the back of the notch. Enumeration order is irrelevant.
        first, second, back = plane("left", 15, 170), plane("right", 15, 170), plane("back", 9, 60)
        self.assertEqual(calibration.notch_split_faces([back, second, first]), [second, first])
        self.assertEqual(calibration.notch_split_faces([first, back, second]), [first, second])
        for faces in ([first, back], [first, second, deepcopy(first)],
                      [first, plane("wrong-area", 15, 60)]):
            with self.assertRaises(RuntimeError):
                calibration.notch_split_faces(faces)
        tilted = deepcopy(second)
        tilted["surface_geometry"]["plane"]["outward_normal"][0] = 0.01
        with self.assertRaises(RuntimeError):
            calibration.notch_split_faces([first, tilted, back])

    def test_internal_failure_stops_before_starting_public_host_and_preserves_receipt(self):
        import json
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)/"new"
            with mock.patch.object(runner.subprocess, "run", return_value=SimpleNamespace(returncode=9)) as run, \
                 mock.patch.object(runner.subprocess, "Popen") as start:
                result = runner.main(["--output-dir", str(output), "--swconst", "official.tlb"])
            self.assertEqual(result, 1)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.kwargs["timeout"], 1800)
            start.assert_not_called()
            receipt = json.loads((output/"targeted.json").read_text())
            self.assertFalse(receipt["success"] or receipt["full_acceptance_eligible"])
            self.assertEqual(receipt["groups"][0]["exit_code"], 9)
            self.assertEqual(receipt["native_timeout_seconds"], 600)
            self.assertTrue((output/"internal-calibration.stderr.log").is_file())

    def test_public_runner_requires_its_owned_daemon_at_the_same_endpoint(self):
        import json
        from swcli.cli import build_parser

        for reported_port in (45191, 18495):
            with self.subTest(reported_port=reported_port), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary) / "new"
                endpoint = "127.0.0.1:45191"
                daemon = mock.Mock(returncode=0)
                daemon.poll.return_value = None

                def start(command, *, stdout, **_):
                    args = build_parser().parse_args(command[4:])
                    self.assertEqual((args.host, args.port), ("127.0.0.1", 45191))
                    receipt = {"action": "daemon.serve", "ok": True,
                               "endpoint": f"127.0.0.1:{reported_port}"}
                    stdout.write((json.dumps(receipt) + "\n").encode())
                    stdout.flush()
                    return daemon

                with mock.patch.object(runner.subprocess, "Popen", side_effect=start) as launch, \
                     mock.patch.object(runner.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
                    result = runner.main(["--output-dir", str(output), "--swconst", "official.tlb"])

                launch.assert_called_once()
                commands = [call.args[0] for call in run.call_args_list]
                if reported_port == 45191:
                    self.assertEqual(result, 0)
                    self.assertEqual(len(commands), 3)
                    for command in commands[1:]:
                        self.assertEqual(command[command.index("--endpoint") + 1], endpoint)
                    daemon.wait.assert_called_once_with(timeout=30)
                else:
                    self.assertEqual(result, 1)
                    self.assertEqual(len(commands), 1)
                    daemon.wait.assert_not_called()
                    report = json.loads((output / "targeted.json").read_text())
                    self.assertIn("did not confirm " + endpoint, report["failure"]["message"])

    def test_multibody_runner_stops_after_public_failure_and_preserves_the_first_exit_code(self):
        import json

        daemon = mock.Mock(returncode=0)
        daemon.poll.return_value = None

        def start(_command, *, stdout, **_):
            stdout.write(b'{"action":"daemon.serve","ok":true,"endpoint":"127.0.0.1:45191"}\n')
            stdout.flush()
            return daemon

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "new"
            with mock.patch.object(runner.socket, "create_connection", side_effect=ConnectionRefusedError) as probe, \
                 mock.patch.object(runner.subprocess, "Popen", side_effect=start) as launch, \
                 mock.patch.object(runner.subprocess, "run", side_effect=[
                     SimpleNamespace(returncode=9), SimpleNamespace(returncode=0)]) as run:
                self.assertEqual(runner.main(["--multibody", "--output-dir", str(output)]), 1)
            probe.assert_called_once_with(("127.0.0.1", 45191), timeout=6)
            launch.assert_called_once()
            daemon.wait.assert_called_once_with(timeout=30)
            report = json.loads((output / "targeted.json").read_text())
            self.assertEqual(report["scope"], "multibody")
            self.assertEqual(report["port_probe_timeout_seconds"], 6)
            self.assertFalse(report["success"] or report["full_acceptance_eligible"])
            self.assertEqual([group["name"] for group in report["groups"]], ["public-proof", "shutdown"])
            self.assertEqual(report["groups"][0]["exit_code"], 9)
            self.assertIn("public-proof failed", report["failure"]["message"])
            self.assertFalse(report["cleanup_errors"])
            public = run.call_args_list[0]
            self.assertEqual(Path(public.args[0][2]).name, "verify-topology-multibody.py")
            self.assertEqual(public.kwargs["timeout"], 1800)
            self.assertIn("600", public.args[0])

    def test_assembly_context_profile_selects_its_own_bounded_public_gate(self):
        import json

        daemon = mock.Mock(returncode=0)
        daemon.poll.return_value = None

        def start(_command, *, stdout, **_):
            stdout.write(b'{"action":"daemon.serve","ok":true,"endpoint":"127.0.0.1:45191"}\n')
            stdout.flush()
            return daemon

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "proof"
            with mock.patch.object(runner.socket, "create_connection", side_effect=ConnectionRefusedError) as probe, \
                 mock.patch.object(runner.subprocess, "Popen", side_effect=start) as launch, \
                 mock.patch.object(runner.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
                self.assertEqual(runner.main(["--assembly-context", "--output-dir", str(output)]), 0)
            launch.assert_called_once()
            probe.assert_called_once_with(("127.0.0.1", 45191), timeout=6)
            public, shutdown = run.call_args_list
            self.assertEqual(Path(public.args[0][2]).name, "verify-topology-assembly-context.py")
            self.assertEqual(public.kwargs["timeout"], 1800)
            self.assertIn("daemon", shutdown.args[0])
            report = json.loads((output / "targeted.json").read_text())
            self.assertEqual(report["scope"], "assembly-context")
            self.assertFalse(report["full_acceptance_eligible"])

    def test_multibody_listener_or_probe_timeout_prevents_daemon_start(self):
        import json

        for failure, expected in ((None, "already occupied"), (TimeoutError("probe timed out"), "probe timed out")):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary) / "new"
                with mock.patch.object(runner.socket, "create_connection", side_effect=failure,
                                       return_value=mock.MagicMock()) as probe, \
                     mock.patch.object(runner.subprocess, "Popen") as launch:
                    self.assertEqual(runner.main(["--multibody", "--output-dir", str(output)]), 1)
                probe.assert_called_once_with(("127.0.0.1", 45191), timeout=6)
                launch.assert_not_called()
                report = json.loads((output / "targeted.json").read_text())
                self.assertEqual(report["groups"], [])
                self.assertIn(expected, report["failure"]["message"])

    def test_multibody_reopen_demands_native_resolved_read_only_and_a_new_document(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            artifact = directory / "fixture.SLDPRT"
            artifact.write_bytes(b"owned fixture")
            host_path = r"C:\proof\fixture.SLDPRT"
            gate = multibody.MultibodySmoke(directory=directory, host_directory=r"C:\proof",
                                            endpoint="127.0.0.1:45191")
            gate.record["native_read_only_opens"] = []
            gate.record_path.write_text("{}", encoding="utf-8")
            mode = {"actual": "resolved", "view_only": False, "actual_read_only": True}
            receipt = {"document": {"document_id": "d-new", "path": host_path, "modified": False, "type": 1},
                       "read_only": True, "api_errors": 0, "api_warnings": 0, "open_mode": mode}
            empty = {"documents": []}
            with mock.patch.object(gate, "command", side_effect=[empty, receipt]) as command:
                self.assertEqual(gate.reopen_read_only(artifact, previous="d-old"), "d-new")
            self.assertEqual(command.call_args_list, [
                mock.call("document", "list"),
                mock.call("document", "open", host_path, "--read-only", "--mode", "resolved"),
            ])
            evidence, = gate.record["native_read_only_opens"]
            self.assertEqual(evidence["previous_closed_id"], "d-old")
            self.assertEqual(evidence["sha256"], multibody.file_sha256(artifact))
            with mock.patch.object(gate, "command", return_value={"documents": [{"document_id": "d-old"}]}) as command:
                with self.assertRaisesRegex(RuntimeError, "closed fixture"):
                    gate.reopen_read_only(artifact, previous="d-old")
            command.assert_called_once_with("document", "list")
            for unsuitable in (None, dict(mode, actual_read_only=False), dict(mode, actual="unknown")):
                with self.subTest(mode=unsuitable), mock.patch.object(
                        gate, "command", side_effect=[empty, dict(receipt, open_mode=unsuitable)]):
                    with self.assertRaisesRegex(RuntimeError, "actual read-only"):
                        gate.reopen_read_only(artifact, previous="d-old")

    def test_multibody_read_only_rejection_preserves_state_and_artifact_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            artifact = directory / "fixture.SLDPRT"
            artifact.write_bytes(b"owned fixture")
            gate = multibody.MultibodySmoke(directory=directory, host_directory=r"C:\proof",
                                            endpoint="127.0.0.1:45191")
            gate.record["native_read_only_rejections"] = []
            gate.record_path.write_text("{}", encoding="utf-8")
            error = "PersistentReferenceTopologyChanged"
            state = {"update_stamp": 3}
            receipt = {"error": {"type": error}, "document": {"document_id": "d-new", "modified": False},
                       "observation": {"unchanged": True, "before": state, "after": dict(state)}}
            reference = directory / "wrong-face.json"
            with mock.patch.object(gate, "command", return_value=receipt):
                gate.compare(reference, "d-new", error=error, read_only_artifact=artifact)
            observed, = gate.record["native_read_only_rejections"]
            self.assertEqual(observed["sha256_before"], observed["sha256_after"])

            def change_artifact(*args, **kwargs):
                artifact.write_bytes(b"changed")
                return receipt

            with mock.patch.object(gate, "command", side_effect=change_artifact):
                with self.assertRaisesRegex(RuntimeError, "changed the document state or saved bytes"):
                    gate.compare(reference, "d-new", error=error, read_only_artifact=artifact)

    def test_targeted_is_manual_default_off_branch_guarded_and_preserves_default_gates(self):
        text = (ROOT/".github/workflows/ci.yml").read_text()
        inputs = text.split("      native_topology_targeted:", 1)[1].split("      native_full:", 1)[0]
        self.assertIn("default: false", inputs)
        self.assertIn("type: boolean", inputs)
        native = text.split("  solidworks-e2e:", 1)[1].split("  release:", 1)[0]
        guard = native.split("    if:", 1)[1].split("    runs-on:", 1)[0]
        self.assertIn("needs.native-profile.outputs.profile == 'full'", guard)
        self.assertIn("inputs.native_topology_targeted && !inputs.native_full", guard)
        self.assertIn("github.ref == 'refs/heads/codex/swcli-topology-references'", guard)
        self.assertIn("needs.test.result == 'success'", guard)
        self.assertIn("needs.package.result == 'success'", guard)
        self.assertNotIn("pull_request", guard)
        concurrency = native.split("    concurrency:", 1)[1].split("    env:", 1)[0]
        self.assertIn("format('swcli-topology-targeted-{0}', github.ref)", concurrency)
        self.assertIn("|| 'swcli-hosted-windows-solidworks'", concurrency)
        self.assertIn("cancel-in-progress: false", concurrency)
        self.assertIn("windows-targeted-topology-references", native)
        targeted = native.split("      - name: Run targeted topology",1)[1].split("      - name:",1)[0]
        self.assertIn("github.event_name == 'workflow_dispatch'", targeted)
        self.assertIn("!inputs.native_full", targeted)
        self.assertIn("timeout-minutes: 65", targeted)
        self.assertIn("run-topology-targeted.py", targeted)
        release_guard = text.split("  release:", 1)[1].split("    runs-on:", 1)[0]
        self.assertIn("github.event_name == 'push'", release_guard)
        for name in ("Prepare property fixtures", "Prepare annotation fixtures", "Run real SOLIDWORKS modeling"):
            self.assertIn("needs.native-profile.outputs.profile == 'full'", native.split("      - name: "+name,1)[1].split("      - name:",1)[0])
