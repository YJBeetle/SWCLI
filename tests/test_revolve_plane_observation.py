"""Offline regressions for the owner-only reference observation."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import importlib.util
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / "scripts" / "ci"
sys.path.insert(0, str(CI))
from gate_support import revolve_plane_observation as observer
from gate_support.revolve_direction import Evidence
from swcli.revolve_geometry import STANDARD_REVOLVE_FRAMES

spec = importlib.util.spec_from_file_location("plane_observation_entry", CI/"verify-revolve-partial-next.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


class PlaneObservationTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name)

    def observer_backend(self,plane="front"):
        backend = mock.Mock()
        backend.start.return_value = {"revision":"33.5.0"}
        backend.prepare_standard.return_value = {"ok":True}
        backend.read_contract.return_value = {"prototype":{"invoke_supported":False}}
        backend.cleanup.return_value = []

        def observe(row):
            same = int(row["name"]==f"built-in-{plane}")
            row.update(sketch_frame=list(STANDARD_REVOLVE_FRAMES[plane]),scratch=dict(path="",bodies=0),
                       selected_vs_standard=dict(forward=dict(ok=True,value=same),reverse=dict(ok=True,value=same)),
                       explicit_byref=dict(initial=-1,observed=-1,type="int"),dynamic_return={"values":[]},
                       typed_return_error={"type":"MarshalFault"},parents=[])
        backend.observe.side_effect = observe

        def check_production(row):
            state=dict(background=True,foreground_same=True,update_stamp=8)
            receipt=None if row["name"]==f"built-in-{plane}" else dict(
                error=dict(type="UnsupportedRevolvePlane"), mutation=dict(attempted=False,creation_returned=False,may_have_changed=False))
            row["production_preflight"]=dict(before=state,after=dict(state),receipt=receipt,
                                             plane=plane if receipt is None else None)

        backend.check_production.side_effect=check_production
        return backend

    def test_run_preserves_both_values_and_owns_no_save_or_revolve(self):
        plane="top"
        backend = self.observer_backend(plane)
        report = observer.run_observation(backend,Evidence(self.output),"a"*40,plane)
        self.assertTrue(report["success"],report)
        self.assertTrue(report["owned_cleanup_completed"])
        self.assertFalse(report["public_acceptance"])
        self.assertEqual([row["name"] for row in report["cases"]],list(observer.case_names(plane)))
        self.assertEqual(report["cases"][0]["explicit_byref"]["observed"],-1)
        self.assertEqual(report["cases"][0]["typed_return_error"],{"type":"MarshalFault"})
        backend.save.assert_not_called()
        backend.create.assert_not_called()
        backend.reopen.assert_not_called()
        backend.close.assert_called_once()
        trace = self.output/"stderr.log"
        methods=(observer.PRECHECK_OPERATION,"ISketch.GetReferenceEntity","IRefPlane.IsSame.forward","IRefPlane.IsSame.reverse")
        rows = [dict(event="swcli.native-call",operation=observer.PRECHECK_OPERATION,request_id=name+"-preflight",
                     call=call,phase=phase)
                for name in observer.case_names(plane) for call,phase in (
                    (methods[0],"begin"),*((call,phase) for call in methods[1:] for phase in ("begin","end")),(methods[0],"end"))]

        def write(rows):
            trace.write_text("".join(json.dumps(row)+"\n" for row in rows),encoding="utf-8")

        write(rows)
        observer.verify_observation_artifacts(self.output,report,plane)
        with self.assertRaises(RuntimeError):
            observer.verify_observation_artifacts(self.output,report,"right")
        for method in ("IModelDocExtension.SaveAs3","SldWorks.ActivateDoc3","Sketch.Select2","Axis.Select4","FeatureRevolve2"):
            write([*rows,dict(rows[-1],call=method,phase="begin")])
            with self.subTest(method=method),self.assertRaises(RuntimeError):
                observer.verify_observation_artifacts(self.output,report,plane)

    def test_first_fixture_failure_keeps_native_observation_and_ownership_cleanup(self):
        backend = self.observer_backend()
        backend.prepare_coincident.side_effect = RuntimeError("coincident fixture could not be constructed")
        report = observer.run_observation(backend,Evidence(self.output),"a"*40,"front")
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["message"],"coincident fixture could not be constructed")
        self.assertEqual(report["cases"][0]["typed_return_error"]["type"],"MarshalFault")
        backend.observe.assert_called_once()
        backend.cleanup.assert_called_once()

    def test_local_probe_uses_default_main_source(self):
        head, digest = "a" * 40, "b" * 64
        wheel = (self.output / "swcli.whl").resolve()
        with mock.patch.object(entry, "exact_source", side_effect=RuntimeError("source rejected")) as exact, \
             mock.patch.object(entry, "require_local_installation") as installation:
            with self.assertRaisesRegex(RuntimeError, "source rejected"):
                entry.main(["--local-windows", "--observe-120-plane-reference", "right",
                            "--expected-head", head, "--wheel", str(wheel), "--wheel-sha256", digest,
                            "--output-dir", str(self.output / "run")])
        exact.assert_called_once_with(head, local_wheel=wheel, wheel_sha256=digest)
        installation.assert_not_called()

    def test_hosted_route_refuses_probe_before_any_source_or_native_access(self):
        with mock.patch.object(entry,"exact_source") as exact,mock.patch.object(sys,"stderr"):
            with self.assertRaises(SystemExit):
                entry.main(["--observe-120-plane-reference","right","--expected-head","a"*40,
                            "--output-dir",str(self.output/"run")])
        exact.assert_not_called()
