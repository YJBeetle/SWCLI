"""Offline public generation provenance and rebind controls. No COM launch."""
from copy import deepcopy
from pathlib import Path
from unittest import TestCase

import test_assembly_pose as original
from swcli.daemon.pose_generation import advance, pending


class ReopenTests(TestCase):
    def setUp(self):
        fx = self.fx = original.PoseTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        self.docs = fx.docs
        self.before = deepcopy(self.docs.pose_generation)
        self.old = fx.call()["snapshot_id"]
        self.ready = self.docs.pose_generation
        self.paths = [self.ready[key+"_file"][0] for key in ("source", "assembly")]

    def close(self, state, *, discard=False, dirty=False):
        key = state["assembly"]
        return advance(state, dict(operation="document.close", parameters={}, document_id=key, session_id="mates"),
                       dict(ok=True, closed=True, discard=discard, document=dict(document_id=key, modified=dirty,
                            path=str(self.paths[1]), update_stamp=7)))

    def empty(self):
        return advance(self.close(self.ready),dict(operation="document.list",parameters={},session_id="mates"),
                       dict(ok=True,count=0,documents=[]))

    def opening(self, state, index, key, **changes):
        path = str(self.paths[index])
        req = dict(operation="document.open", session_id="mates",
                   parameters=dict(path=path, mode="resolved", read_only=not index, configuration=""))
        mode = dict(actual="resolved",actual_read_only=not index,view_only=False,
                    resolved_count=2,suppressed_count=0,lightweight_count=0)
        mode.update(changes)
        result = dict(ok=True,api_errors=0,read_only=not index,open_mode=mode,
                      document=dict(active=True,modified=False,path=path,document_id=key,type=index+1,update_stamp=7))
        return advance(pending(state,req), req,result)

    def rebind(self):
        state = self.empty()
        repeated = dict(operation="document.list", session_id="mates", parameters={})
        state = advance(pending(state,repeated),repeated,dict(ok=True,count=0,documents=[]))
        for key in ("assembly","source"):
            self.docs.forget(state[key])
        source = self.docs.register(self.fx.part)
        assembly = self.docs.register(self.fx.asm)
        state = self.opening(state,0,source.document_id)
        self.docs.pose_generation = self.opening(state,1,assembly.document_id)
        lease = self.docs.acquire_lease(assembly,session_id="mates",ttl_seconds=60)
        self.fx.context.update(document_id=assembly.document_id,lease_id=lease["lease_id"])

    def test_new_document_and_fresh_ticket_only(self):
        self.rebind()
        self.assertFalse(self.fx.call(self.old)["mutation"]["attempted"])
        token = self.fx.call()["snapshot_id"]
        self.assertNotEqual(token,self.old)
        self.assertTrue(self.fx.call(token)["ok"])
        self.fx.asm.EditRebuild3.assert_called_once()

    def test_prior_refs_verified_before_only_setter(self):
        from contextlib import redirect_stderr
        from io import StringIO
        import json
        import os
        from unittest.mock import patch
        from swcli.hosts.native_trace import trace_native_request
        self.rebind()
        token = self.fx.call()["snapshot_id"]
        stream = StringIO()
        with patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), redirect_stderr(stream), \
                trace_native_request("new", "assembly.pose.move"):
            self.assertTrue(self.fx.call(token)["ok"])
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        setter, = [i for i,row in enumerate(rows)
                   if row["call"] == "IComponent2.Transform2.set" and row["phase"] == "begin"]
        prior = [i for i,row in enumerate(rows) if row["stage"] == "component-pose-prior"
                 and row["call"] == "IModelDocExtension.GetObjectByPersistReference3" and row["phase"] == "end"]
        self.assertEqual(len(prior), 8)
        self.assertLess(max(prior), setter)

    def test_other_generation_sequences_cannot_seed_rebind(self):
        from swcli.daemon import view_generation
        self.assertIsNone(view_generation.advance(
            dict(step=view_generation.READY, session="mates"),
            dict(operation="document.close", parameters={}, session_id="mates"), dict(ok=True)))
        for op, params in (("document.inspect", {}), ("assembly.targets.list", {}),
                           ("drawing.view.insert", {}), ("document.open", {"path":str(self.paths[0])})):
            with self.subTest(op=op):
                request = dict(operation=op, parameters=params, session_id="mates")
                self.assertIsNone(advance(self.ready, request, dict(ok=True)))
                self.assertIsNone(advance(None, request, dict(ok=True)))

    def test_reject_without_preview_or_after_unclean_close(self):
        self.assertIsNone(self.close(self.before))
        self.assertIsNone(self.close(self.ready,discard=True))
        self.assertIsNone(self.close(self.ready,dirty=True))
        self.assertIsNone(self.opening(self.close(self.ready),0,"d-aaaaaa"))
        self.assertIsNone(self.opening(self.empty(),0,self.ready["source"]))
        self.assertIsNone(self.opening(self.empty(),1,"d-aaaaaa"))

    def test_open_controls(self):
        self.assertIsNone(self.opening(self.empty(),0,"d-aaaaaa",actual_read_only=False))
        source = self.opening(self.empty(),0,"d-aaaaaa")
        for changes in (dict(view_only=True),dict(actual_read_only=True),dict(suppressed_count=1),
                        dict(lightweight_count=1),dict(resolved_count=1),dict(actual="unknown")):
            with self.subTest(changes=changes):
                self.assertIsNone(self.opening(source,1,"d-bbbbbb",**changes))
        self.assertIsNone(self.opening(source,1,self.ready["assembly"]))
        self.assertIsNone(self.opening(source,1,self.ready["source"]))
        self.assertIsNone(self.opening(source,1,"d-aaaaaa"))

    def test_replaced_bytes_and_cross_session(self):
        state = self.empty()
        self.assertIsNone(advance(state,dict(operation="document.list",session_id="other",parameters={}),
                                  dict(ok=True,count=0,documents=[])))
        self.paths[1].write_bytes(b"replacement")
        self.assertIsNone(self.opening(state,0,"d-aaaaaa"))

    def test_wrong_original_references_refuse_before_edit(self):
        self.rebind()
        b = self.docs.pose_generation["baseline"]
        b["references"] = b["references"][::-1]
        with self.assertRaises(original.AssemblyTargetObservationError):
            self.fx.call()
        self.fx.asm.EditRebuild3.assert_not_called()

    def test_no_second_close_cycle_or_arbitrary_assembly(self):
        self.rebind()
        self.fx.call()
        self.assertIsNone(self.close(self.docs.pose_generation))
        self.docs.pose_generation["baseline"]["configuration"] = "Other"
        with self.assertRaises(original.AssemblyTargetObservationError):
            self.fx.call()
        self.fx.asm.EditRebuild3.assert_not_called()

    def test_failed_move_cannot_seed_another_generation(self):
        self.fx.asm.EditRebuild3.side_effect = RuntimeError("bad rebuild")
        self.assertTrue(self.fx.call(self.old)["mutation"]["attempted"])
        self.assertIsNone(self.close(self.docs.pose_generation))

    def test_lease_reuse_and_changed_source_configuration(self):
        self.rebind()
        baseline = self.docs.pose_generation["baseline"]
        baseline["lease"] = self.fx.context["lease_id"]
        with self.assertRaisesRegex(original.AssemblyTargetObservationError,"new assembly lease"):
            self.fx.call()
        baseline["lease"] = "different"
        baseline["sources"] = ["Other"]*2
        with self.assertRaisesRegex(original.AssemblyTargetObservationError,"configuration changed"):
            self.fx.call()
        self.fx.asm.EditRebuild3.assert_not_called()

    def test_late_file_swap_denies_move_without_retry(self):
        self.rebind()
        token = self.fx.call()["snapshot_id"]
        self.paths[1].write_bytes(b"unrelated")
        self.assertFalse(self.fx.call(token)["mutation"]["attempted"])
        self.assertFalse(self.fx.call(token)["mutation"]["attempted"])
        self.fx.asm.EditRebuild3.assert_not_called()

    def test_retained_source_must_close_before_empty_catalog(self):
        state = self.close(self.ready)
        request = dict(operation="document.list",session_id="mates",parameters={})
        docs = [dict(document_id=state["source"])]
        state = advance(state,request,dict(ok=True,documents=docs,count=1))
        close = dict(operation="document.close",session_id="mates",parameters={},document_id=state["source"])
        result = dict(ok=True,closed=True,discard=False,document=dict(**docs[0],modified=False))
        closed = advance(state,close,result)
        self.assertIsNone(advance(closed,close,result))
        self.assertIsNone(self.opening(closed,0,"d-aaaaaa"))
        self.assertEqual(advance(closed,request,dict(ok=True,count=0,documents=[]))["reopening"],"source")

    def test_stale_assembly_before_pending_and_wrong_document_mode(self):
        state = self.empty()
        req = dict(operation="document.open",session_id="mates",parameters=dict(path=str(self.paths[0])))
        self.assertIs(pending(state,req),state)
        for path in (self.paths[1],self.paths[0].with_name("copy.SLDPRT")):
            self.assertIsNone(pending(state,dict(req,parameters=dict(path=str(path)))))
        self.paths[1].write_bytes(b"wrong")
        self.assertIsNone(pending(state,req))


class HostedTests(TestCase):
    def test_exact_ref_and_grant(self):
        import runpy
        hosted = runpy.run_path(str(Path(__file__).resolve().parents[1]/"scripts/ci/verify-pose-reopen-hosted.py"))
        head = "a"*40
        env = dict(hosted["ENV"],GITHUB_SHA=head,GITHUB_WORKFLOW_SHA=head,GITHUB_RUN_ID="12")
        hosted["check_route"](env,head)
        for key in env:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                hosted["check_route"](dict(env,**{key:"wrong"}),head)

    def test_rebind_calls_and_parser(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from tempfile import TemporaryDirectory
        from gate_support import assembly_pose_public as gate
        parser = original.cli.build_parser()
        with TemporaryDirectory() as folder:
            paths = [Path(folder)/p for p in ("cylinder.SLDPRT","before.SLDASM")]
            for file in paths:
                file.write_bytes(file.name.encode())
            old = dict(document_id="d-aaaaaa",active=True,update_stamp=10)
            source = dict(document_id="d-bbbbbb")
            steps = []

            def command(label, argv, *, operation, expected=0, wire=None):
                if wire is not None:
                    parsed = original.cli._typed_operation(parser.parse_args([*argv,"--json"]))
                    self.assertEqual(parsed, (operation,wire["parameters"],True,wire["document_id"],
                                              wire["expected_update_stamp"],wire["lease_id"]))
                steps.append(label)
                if operation == "document.open":
                    ro = wire["parameters"]["read_only"]
                    return dict(api_errors=0, read_only=ro,
                                open_mode=dict(actual="resolved",actual_read_only=ro,view_only=False,
                                               resolved_count=2,suppressed_count=0,lightweight_count=0),
                                document=dict(document_id="d-cccccc" if ro else "d-dddddd",active=True,
                                              modified=False,path=wire["parameters"]["path"],type=1 if ro else 2))
                return dict(lease=dict(lease_id="l-123456789abc"),documents=[old] if label=="old-active" else [],
                            count=0,transform=gate.FINAL,snapshot_id="pm-"+"c"*64)
            runner = SimpleNamespace(cli=command,close=Mock(),catalog=Mock())
            pair = gate._rebind(runner,old,source,*paths,[gate.digest(path) for path in paths])
            self.assertEqual([item["document_id"] for item in pair[:2]],["d-cccccc","d-dddddd"])
            self.assertEqual(steps,["old-lease","old-active","old-preview","old-release","baseline-catalog",
                                    "writer-source","writer-assembly"])
            runner.close.assert_called_once_with("baseline-close",old)
            runner.catalog.assert_called_once_with("baseline-empty",())
