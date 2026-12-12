"""Private post-reopen proof. No COM startup or real files outside a temporary fixture."""
from copy import deepcopy
import importlib.util
import json
import math
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase, mock

import test_component_move as control
from gate_support import reopened_pose as trial

spec = importlib.util.spec_from_file_location("reopened", control.base.CI/"verify-reopened-pose.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class Tests(TestCase):
    def setUp(self):
        self.fx = f = control.MoveTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        del f.case["mated"]
        f.case["free"]["names"] = list(trial.NAMES)
        for name, instance in zip(trial.NAMES, f.fixture.parts):
            instance.Name2 = name
        f.fixture.args["component_names"] = list(trial.NAMES)
        source = f.fixture.f.f
        for body, faces in [(source.source_body, source.source_faces), *zip(source.bodies, source.body_faces)]:
            faces.clear()
            for sign in (-1, 0, 1):
                surface = NS(IsPlane=bool(sign), IsCylinder=not sign,
                             CylinderParams=(0, 0, 0, 0, 0, 1, .004), PlaneParams=(0, 0, sign, 0, 0, .005*(1+sign)))
                faces.append(NS(GetSurface=surface, GetBody=body, Normal=(0, 0, sign),
                                GetArea=math.pi*(16 if sign else 80)*1e-6, FaceInSurfaceSense=False))
            body.GetFaceCount = 3
            body.GetFaces = faces
        _, old = f.fixture.observe()
        f.case["free"]["reopen"]["result"], f.baseline = f.fixture.observe(previous=old)
        self.grant = dict(case=trial.CASE, fixtures=[], public_acceptance=False,
                          write_generated_once=True, nonce="a"*64)
        self.guard = trial.Guard(f.baseline, self.grant)
        f.doc.EditRebuild3.side_effect = self.rebuild
        f.open.side_effect = self.open_doc

    def open_doc(self, path, **kwargs):
        receipt, doc = self.fx.open_doc(path, **kwargs)
        receipt["document"]["update_stamp"] = self.fx.doc.stamp_reader.return_value
        return receipt, doc

    def rebuild(self):
        self.fx.doc.stamp_reader.return_value = 8
        return True

    def run_move(self):
        f = self.fx
        control.move.move_once(f.app, f.root, lambda _, fn: fn(), f.case, f.live, f.baseline, gate=self.guard)

    def test_one_reopened_writer_and_independent_receipt(self):
        f = self.fx
        self.run_move()
        f.put.assert_called_once()
        f.save.assert_called_once()
        self.assertEqual([c.kwargs["read_only"] for c in f.open.call_args_list], [True, False, True, True])
        frame = json.loads((f.root/"move.json").read_bytes())
        models = {n:gate.digest(f.root/n) for n in ("free.SLDASM", "cylinder.SLDPRT")}
        gate.audit_ticket(frame, self.grant, models)
        for key in ("stale", "missing", "consumed", "replay"):
            bad = deepcopy(frame)
            bad["authorization"][key] = "accepted"
            with self.assertRaises(RuntimeError):
                gate.audit_ticket(bad, self.grant, models)
        with self.assertRaises(RuntimeError):
            gate.audit_ticket(frame, dict(self.grant, nonce="b"*64), models)
        with self.assertRaises(RuntimeError):
            gate.audit_ticket(frame, self.grant, dict(models, **{"free.SLDASM":"a"*64}))

    def test_guard_controls(self):
        for wrong in (False, 1, None):
            with self.assertRaises(RuntimeError):
                trial.Tickets(wrong)
        holder = trial.Tickets(True)
        old, current = holder.issue(), holder.issue()
        for wrong in (old, None, trial.Tickets(True).issue()):
            with self.assertRaises(RuntimeError):
                holder.consume(wrong)
        holder.consume(current)
        with self.assertRaises(RuntimeError):
            holder.consume(current)
        with self.assertRaises(RuntimeError):
            holder.issue()

    def test_bad_geometry_fails_before_issuance(self):
        self.fx.fixture.f.f.source_faces[1].GetSurface.CylinderParams = (0,0,0,0,0,1,.005)
        with self.assertRaises(RuntimeError):
            self.run_move()
        self.assertIsNone(self.guard.tickets.current)
        self.fx.put.assert_not_called()

    def test_identity_drift_after_issuance_stops_before_setter(self):
        old = self.guard.issue
        def drift(*args):
            token = old(*args)
            self.fx.fixture.moving.persist = b"\x02changed"
            return token
        self.guard.issue = drift
        with self.assertRaisesRegex(RuntimeError, "identity or stamp"):
            self.run_move()
        self.fx.put.assert_not_called()
        self.fx.save.assert_not_called()

    def test_no_retry_even_when_setter_raises(self):
        self.fx.put.side_effect = RuntimeError("unknown native outcome")
        with self.assertRaisesRegex(RuntimeError, "unknown native outcome"):
            self.run_move()
        self.assertTrue(self.guard.tickets.spent)
        self.fx.put.assert_called_once()
        self.fx.save.assert_not_called()

    def test_no_advanced_stamp_refuses_save(self):
        self.fx.doc.EditRebuild3.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "did not advance"):
            self.run_move()
        self.fx.put.assert_called_once()
        self.fx.save.assert_not_called()

    def test_old_witness_cannot_bind_new_guard(self):
        self.guard = trial.Guard(deepcopy(self.fx.baseline), self.grant)
        with self.assertRaisesRegex(RuntimeError,"authority"):
            self.run_move()
        self.fx.open.assert_not_called()

    def test_unapproved_scope_never_generates(self):
        for wrong in (dict(write_generated_once=False), dict(fixtures=["user.SLDASM"]),
                      dict(public_acceptance=True), dict(case="other")):
            with mock.patch.object(trial,"run_pairs") as pairs, self.assertRaises(RuntimeError):
                trial.study(None,self.fx.root,None,None,None,None,dict(self.grant, **wrong))
            pairs.assert_not_called()

    def test_route(self):
        head = "a"*40
        ref = "refs/heads/trial"
        route = dict(gate.ROUTE, GITHUB_RUN_ID="123", GITHUB_REF=ref, GITHUB_WORKFLOW_SHA=head,
                     GITHUB_WORKFLOW_REF="YJBeetle/SWCLI/.github/workflows/ci.yml@"+ref, GITHUB_SHA=head)
        gate.route(route, head)
        for key in route:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                gate.route(dict(route, **{key:"invalid"}), head)

    def test_trace_requires_consumption_immediately_before_only_setter(self):
        save, opened = "IModelDocExtension.SaveAs3", "SldWorks.OpenDoc7"
        token, put = "consume-reopened-ticket", control.move.SETTER
        calls = [save, opened, save, opened, opened, "detached-preview", opened, opened,
                 "detached-preview", opened, opened] + ["CreateTransform"]*3 + ["MultiplyTransform"]*40
        def check(events):
            lines = [json.dumps(dict(worker_pid=9, event="swcli.native-call", request_id=trial.CASE,
                                     operation="private."+trial.CASE, sequence=i, stage="sample",
                                     call=call, phase=phase))
                     for i, call in enumerate(events) for phase in ("begin","end")]
            return control.audit.check_trace(lines, 9, reopened=True)
        tail = ["EditRebuild3", save, opened, opened]
        self.assertEqual(check(calls + [token, put] + tail), len(calls)+6)
        for wrong in ([put], [token,put,put], [put,token], [token,token,put], ["CreateMate",token,put]):
            with self.subTest(change=wrong), self.assertRaises(ValueError):
                check(calls + wrong + tail)

    def test_requires_matching_native_control_and_retained_exit(self):
        head = "b"*40
        ref = "refs/heads/temporary"
        env = dict(gate.ROUTE, GITHUB_RUN_ID="123", GITHUB_REF=ref, GITHUB_WORKFLOW_SHA=head,
                   GITHUB_WORKFLOW_REF="YJBeetle/SWCLI/.github/workflows/ci.yml@"+ref, GITHUB_SHA=head)
        rt = dict(route=env, head=head, installed_files=1, machine=gate.ABI, image_sha256="a"*64,
                  wheel_sha256="b"*64, constants_sha256="c"*64)
        grant = dict(self.grant, runtime=rt)
        sup = dict(runtime_after=rt, success=True, forced_cad=False, forced_worker=False, native_after=[],
                   cleanup_errors=[], worker_exit=0, cad_exit=0)
        for wrong in (dict(cad_exit=1), dict(worker_exit=False), dict(forced_cad=True), dict(forced_worker=True),
                      dict(native_after=[111]), dict(first_error="stop")):
            with mock.patch.object(gate, "read", side_effect=[grant,dict(sup,**wrong),{}, {}, {}, {}, {}]):
                with self.assertRaisesRegex(RuntimeError, "incomplete natural exits"):
                    gate.audit(Path("."))
