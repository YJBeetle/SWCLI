"""Exercise live snapshot and explicit replay with separate native-shaped documents."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from swcli import experiments as contract
from swcli.cli import build_parser, _typed_operation
from swcli.daemon.operations import OperationContext
from swcli.hosts import windows_experiments as host
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client
from tests.save_as_fixture import com_arguments

IDS = dict(document_id="d-abcdef", expected_update_stamp=7, lease_id="l-123456789abc")
PLAN = dict(configuration="默认", configurations=["默认", "Control"], source_modified=True,
            scope="active-configuration", feature=dict(name="圆角1", kind="Fillet",
            expected_suppressed=False, suppress=True))
VARIABLES = dict(configuration="默认", configurations=["默认", "Control"], source_modified=True,
                 scope="all-configurations", changes=[dict(name="depth", expected='"depth"=10', value=12)])


def part(path="", dirty=True):
    configs = {name: Obj(Name=name, GetID=i, GetParent=None, IsDerived=False)
               for i, name in enumerate(PLAN["configurations"])}
    obj = Obj(GetType=1, GetPathName=path, GetTitle=Path(path).name or "零件1", GetUpdateStamp=7,
              GetSaveFlag=dirty, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
              SelectionManager=Obj(GetSelectedObjectCount2=lambda _: 0), SketchManager=Obj(ActiveSketch=None),
              GetConfigurationCount=2, GetConfigurationNames=list(configs), GetConfigurationByName=configs.get,
              ConfigurationManager=Obj(ActiveConfiguration=configs["默认"]), Extension=Obj(_FlagAsMethod=Mock()),
              ForceRebuild3=Mock(return_value=True))
    feature = obj.Extension.feature = Obj(Name="圆角1", GetID=13, GetTypeName2="Fillet", IsRolledBack=False,
                                        statuses=dict.fromkeys(configs, False), _FlagAsMethod=Mock())
    feature.IsSuppressed2 = lambda mode, name: [feature.statuses[name]]

    def set_status(action, mode, name):
        assert mode == 3 and name == "默认"
        obj.GetUpdateStamp += 1
        obj.GetSaveFlag = True
        feature.statuses[name] = action == 0
        return True

    feature.SetSuppression2 = Mock(side_effect=set_status)
    return obj


def diagnostic(*, app, document, parametric):
    row = dict(name="圆角1", kind="Fillet", suppressed=document.Extension.feature.statuses["默认"])
    return dict(ok=True, diagnostics=dict(healthy=True, truncated=False), needs_rebuild=0,
                parametric=dict(scope="tree_end", equations=[], features=[row], configuration="默认"))


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.doc = part()
        self.app = Obj(GetDocumentCount=1, ActiveDoc=self.doc, Visible=False, IsSame=lambda a,b: int(a is b))
        self.entry = Obj(document_id=IDS["document_id"], document=self.doc)
        self.docs = Mock(experiment=None)
        self.docs._clock.return_value = 10
        self.docs.resolve.side_effect = lambda key, **kw: self.entry if key == IDS["document_id"] else self.trial
        self.docs.acquire_lease.return_value = {"lease_id":"copy"}
        self.ctx = OperationContext(self.app, contract.PREVIEW, self.docs, "test", entry=self.entry, **IDS)
        self.apply_ctx = replace(self.ctx, operation=contract.APPLY)

        def save(path, version, options, data, advanced, errors, warnings):
            self.assertEqual(options, 3)
            Path(path).write_bytes(b"in memory")
            errors.value = warnings.value = 0
            return True

        def opened(path, **kwargs):
            self.assertEqual(Path(path).read_bytes(), b"in memory")
            self.app.GetDocumentCount = 2
            self.copy = self.app.ActiveDoc = part(path, dirty=False)
            self.trial = Obj(document=self.copy, document_id="d-123456")
            return dict(ok=True, api_errors=0, api_warnings=0, open_mode=dict(actual="resolved",
                        actual_read_only=False, view_only=False, matches_request=True)), self.copy

        def close(title):
            self.assertEqual(title, self.copy.GetTitle)
            self.app.GetDocumentCount = 1
            self.app.ActiveDoc = self.doc

        self.doc.Extension.SaveAs3 = Mock(side_effect=save)
        self.app.CloseDoc = Mock(side_effect=close)
        self.docs.register.side_effect = lambda doc: self.trial
        self.patch("tempfile", mkdtemp=lambda **kw: mkdtemp(dir=self.root, **kw))
        self.owned = self.patch("owned_open_host", return_value=True)
        self.patch("_running_command", return_value={"ui_active":False})
        self.patch("_name_array", side_effect=lambda name:name)
        self.patch("_list_features", side_effect=lambda app, doc:[doc.Extension.feature])
        self.patch("capture_verified_reference", return_value=b"native")
        self.resolve = self.patch("resolve_verified_reference", side_effect=lambda ext, ref:ext.feature)
        self.patch("_standalone", return_value=[])
        self.patch("diagnose_active_windows_document", side_effect=diagnostic)
        self.open = self.patch("open_windows_document_with_handle", side_effect=opened)
        self.patch("_check_volume", side_effect=lambda doc, volume: volume)
        self.compare = self.patch("compare", side_effect=[
            dict(ok=True, added_mm3=0, removed_mm3=0, net_mm3=0, intersection_mm3=10),
            dict(ok=True, added_mm3=2, removed_mm3=0, net_mm3=2, intersection_mm3=10)])

    def patch(self, name, **kwargs):
        p = patch.object(host, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def preview(self, plan=PLAN, prepare=True):
        with com_arguments():
            return host.preview(self.ctx, dict(plan, prepare_apply=prepare))

    def prepare(self, plan=PLAN):
        result = self.preview(plan)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["discarded"] and result["source_unchanged"])
        self.assertEqual(result["net_mm3"], 2)
        self.doc.Extension.feature.SetSuppression2.assert_not_called()
        return dict(plan, preview_id=result["preview_id"])

    def test_unsaved_two_configurations_and_explicit_application(self):
        plan = self.prepare()
        self.assertEqual(list(self.root.iterdir()), [])
        self.copy.Extension.feature.SetSuppression2.assert_called_once_with(0,3,"默认")
        self.assertEqual(self.doc.GetPathName, "")
        result = host.apply(self.apply_ctx, plan)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.doc.Extension.feature.statuses, {"默认":True, "Control":False})
        self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.doc.Extension.feature.SetSuppression2.assert_called_once()
        self.doc.Extension.SaveAs3.assert_called_once()

    def test_no_ticket_by_default(self):
        with com_arguments():
            result = host.preview(self.ctx, PLAN)
        self.assertTrue(result["ok"], result)
        self.assertNotIn("preview_id", result)
        self.assertIsNone(self.docs.experiment)

    def test_expiry_rebinding_wrong_session_document_lease_stamp_or_plan(self):
        plan = self.prepare()
        ticket = self.docs.experiment
        wrong = host.apply(replace(self.apply_ctx, session_id="other"), plan)
        self.assertFalse(wrong["ticket_consumed"])
        for ctx, data in [(replace(self.apply_ctx, document_id="d-111111"),plan),
                          (replace(self.apply_ctx, lease_id="l-aaaaaaaaaaaa"), plan),
                          (replace(self.apply_ctx, expected_update_stamp=8),plan),
                          (self.apply_ctx, dict(plan, source_modified=False))]:
            self.docs.experiment = ticket
            result = host.apply(ctx, data)
            self.assertFalse(result["attempted"])
            self.assertTrue(result["ticket_consumed"])
            self.assertIsNone(self.docs.experiment)
        self.docs.experiment = ticket
        self.docs._clock.return_value = ticket.expires
        self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.doc.Extension.feature.SetSuppression2.assert_not_called()

    def test_registry_entry_replacement_rejected_even_when_strings_match(self):
        plan = self.prepare()
        self.entry = Obj(document=part(), document_id=IDS["document_id"])
        self.app.ActiveDoc = self.entry.document
        result = host.apply(replace(self.apply_ctx, entry=self.entry), plan)
        self.assertFalse(result["attempted"])
        self.assertTrue(result["ticket_consumed"])

    def test_same_entry_rebound_to_lookalike_is_rejected(self):
        plan = self.prepare()
        self.entry.document = self.app.ActiveDoc = part()
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["attempted"])
        self.entry.document.Extension.feature.SetSuppression2.assert_not_called()

    def test_suppressed_feature_can_be_restored_only_if_resolvable(self):
        self.doc.Extension.feature.statuses["默认"] = True
        original = self.open.side_effect

        def opened(*args, **kw):
            receipt, model = original(*args, **kw)
            model.Extension.feature.statuses["默认"] = True
            return receipt, model
        self.open.side_effect = opened
        plan = dict(PLAN, feature=dict(PLAN["feature"], suppress=False, expected_suppressed=True))
        result = host.apply(self.apply_ctx, self.prepare(plan))
        self.assertTrue(result["ok"], result)
        self.doc.Extension.feature.SetSuppression2.assert_called_once_with(1, 3, "默认")

    def test_native_copy_warning_and_unknown_write_result(self):
        def save(*args):
            args[-2].value, args[-1].value = 0, 1
            return True
        self.doc.Extension.SaveAs3.side_effect = save
        result = self.preview()
        self.assertFalse(result["ok"] or result["copy_attempted"])
        self.assertTrue(result["api_saved"] and result["source_unchanged"])
        self.assertEqual(result["save_warnings"], 1)
        self.open.assert_not_called()

    def test_native_write_exception_without_retry(self):
        plan = self.prepare()
        self.doc.Extension.feature.SetSuppression2.side_effect = RuntimeError("native failure")
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["ok"])
        self.assertTrue(result["may_have_changed"] and result["attempted"])
        self.assertEqual(result["error"]["message"], "native failure")
        self.doc.Extension.feature.SetSuppression2.assert_called_once()
        self.doc.ForceRebuild3.assert_not_called()

    def test_saved_dirty_never_uses_disk_and_same_bytes_replacement_refused(self):
        path = self.root / "part.SLDPRT"
        path.write_bytes(b"old disk")
        self.doc.GetPathName = str(path)
        plan = self.prepare()
        replacement = path.with_suffix(".new")
        replacement.write_bytes(path.read_bytes())
        replacement.replace(path)
        self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.assertEqual(path.read_bytes(), b"old disk")

    def test_live_selection_active_document_modification_and_stale_reference(self):
        plan = self.prepare()
        ticket = self.docs.experiment
        for obj, attr, value in [(self.app,"ActiveDoc",part()), (self.doc,"GetSaveFlag",False),
                                 (self.doc,"GetUpdateStamp",8), (self.doc,"GetConfigurationNames",["默认"]),
                                 (self.doc.SelectionManager,"GetSelectedObjectCount2",lambda _:1),
                                 (self.resolve,"side_effect",lambda *args:object())]:
            with self.subTest(attr=attr), patch.object(obj,attr,value):
                self.docs.experiment = ticket
                self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.doc.Extension.feature.SetSuppression2.assert_not_called()

    def test_application_refuses_non_target_configuration_change(self):
        plan = self.prepare()
        self.doc.ForceRebuild3.side_effect = lambda _: self.doc.Extension.feature.statuses.update(Control=True) or True
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["ok"])
        self.assertTrue(result["attempted"] and result["may_have_changed"])
        self.assertIsNone(self.docs.experiment)

    def test_attached_host_refused_even_if_hidden(self):
        self.owned.return_value = False
        self.assertFalse(self.preview()["save_attempted"])
        self.doc.Extension.SaveAs3.assert_not_called()

    def test_derived_context_refused_before_copy(self):
        self.doc.ConfigurationManager.ActiveConfiguration.IsDerived = True
        self.assertFalse(self.preview()["save_attempted"])
        self.doc.Extension.SaveAs3.assert_not_called()

    def test_snapshot_drift_before_write(self):
        self.compare.side_effect = [dict(ok=True, added_mm3=1, removed_mm3=0, net_mm3=1, intersection_mm3=10)]
        result = self.preview()
        self.assertFalse(result["copy_attempted"])
        self.assertTrue(result["discarded"])
        self.copy.Extension.feature.SetSuppression2.assert_not_called()

    def test_snapshot_close_failure_preserves_proof_and_no_token(self):
        self.app.CloseDoc.side_effect = RuntimeError("close failed")
        result = self.preview()
        self.assertFalse(result["ok"] or result["discarded"])
        self.assertIn("close failed", result["cleanup_errors"])
        self.assertNotIn("preview_id", result)
        self.assertTrue(Path(self.copy.GetPathName).exists())

    def test_variable_plan_uses_existing_edit_for_both_phases(self):
        def edit(ctx, data, *, before_first_write):
            before_first_write()
            ctx.entry.document.GetSaveFlag = True
            ctx.entry.document.GetUpdateStamp += 1
            return dict(ok=True, attempted=True, may_have_changed=True, completed=["depth","ForceRebuild3"],
                        cleanup_errors=[])
        invoke = self.patch("edit", side_effect=edit)
        plan = self.prepare(VARIABLES)
        self.assertTrue(host.apply(self.apply_ctx, plan)["ok"])
        self.assertEqual(invoke.call_count, 2)

    def test_contracts_and_transports(self):
        trial = self.preview()
        params = dict(PLAN, prepare_apply=True)
        replay = dict(PLAN, preview_id=trial["preview_id"])
        for name, plan, result in [(contract.PREVIEW, params, trial),
                                   (contract.APPLY, replay, host.apply(self.apply_ctx, replay))]:
            validate_operation_request(name, plan, **IDS)
            result.update(session_id="test",document=dict(title="零件1",path="",type=1,modified=True,
                          update_stamp=7 if name==contract.PREVIEW else 8,document_id=IDS["document_id"],active=True))
            validate_operation_result(name, result)
            action = name.split(".")[1]
            args = ["document", action, "--document", IDS["document_id"], "--if-update-stamp", "7",
                    "--lease", IDS["lease_id"], "--plan", json.dumps(plan), "--json"]
            self.assertEqual(_typed_operation(build_parser().parse_args(args)),(name,plan,True,*IDS.values()))
            reply = dict(api_version="swcli/v1", request_id="trial", duration_ms=1, success=True, result=result)
            with patch("swcli.sdk.client.call_daemon",return_value=reply) as sdk, patch(
                    "swcli.mcp.call_daemon",return_value=reply) as mcp:
                getattr(Client(session_id="test").document,action.replace("-","_"))(**IDS,**plan,request_id="trial")
                DaemonBridge(session_id="test").call("execute",dict(operation=name,parameters=plan,
                                                                   request_id="trial",**IDS))
            for transport in (sdk,mcp):
                self.assertEqual(transport.call_args.args,(name,plan))
            with self.assertRaises(ValueError):
                contract.validate_reply(name,reply,dict(request_id="trial",session_id="test",**IDS,
                                                        parameters=dict(plan,source_modified=False)))
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(name,dict(result,cleanup_errors=["bad"]))

    def test_scope_and_selector_conflicts(self):
        for plan in (dict(PLAN,scope="all-configurations"),dict(PLAN,changes=VARIABLES["changes"]),
                     dict(VARIABLES,scope="active-configuration"),dict(PLAN,configurations=["默认","默认"]),
                     dict(PLAN,feature=dict(PLAN["feature"],suppress=False)),dict(PLAN,preview_id="x")):
            with self.assertRaises(ValueError):
                validate_operation_request(contract.PREVIEW,plan,**IDS)


class ExperimentDriverTests(unittest.TestCase):
    """Run SDK input validation with simulated replies; no connection or native calls."""
    def test_sdk_stages_and_two_configuration_seed(self):
        from scripts.ci import direct_experiment_130 as direct, verify_experiment_130 as driver

        def stage(mode, root):
            suppressed = mode.startswith("read")
            calls = []
            names = ["A", "B"] if mode in ("multi", "readmulti") else ["A"]
            state = dict(document_id="d-abcdef", update_stamp=8, modified=False, active=True, type=1, path="")
            delta = 40*(1-driver.math.pi/4)

            def send(request):
                nonlocal suppressed
                op = request["operation"]
                calls.append(op)
                params = request["parameters"]
                response = {}
                if op == "daemon.runtime-status":
                    response.update(daemon_sw_pid=500, daemon_sw_owned=True, other_sw_running=False)
                elif op == "document.list":
                    response.update(count=0)
                elif op == "document.open":
                    state["path"] = params["path"]
                    response.update(api_errors=0,api_warnings=0,open_mode=dict(actual="resolved",
                                    actual_read_only=params["read_only"],view_only=False,matches_request=True))
                elif op == "document.lease.acquire":
                    response["lease"] = dict(lease_id=IDS["lease_id"],document_id=IDS["document_id"],
                                             session_id=request["session_id"])
                elif op == "sketch.rectangle":
                    response["sketch"] = dict(sketch_id="s-123456")
                elif op == "entity.list":
                    response["entities"] = [dict(curve_kind="line", entity_id="e-123456",
                            parameter_data=dict(start_point_mm=[20,15,0], end_point_mm=[20,15,10]))] + [
                            dict(curve_kind="circle")]*11
                elif op == "feature.fillet":
                    state["modified"] = True
                    response.update(verification={"passed":True}, rebuilt=True, cleanup_errors=[])
                elif op == "document.inspect":
                    response.update(structure=dict(configurations=dict(active="A", names=names, count=len(names))))
                elif op == "document.diagnose":
                    response.update(parametric=dict(configuration="A", features=[dict(name="F",kind="Fillet",
                                    suppressed=suppressed)]), diagnostics=dict(healthy=True,truncated=False), needs_rebuild=0)
                elif op == "document.measure":
                    response.update(metrics=dict(volume_mm3=12000 if suppressed else 12000-delta))
                elif op == contract.PREVIEW:
                    response.update(source_unchanged=True, discarded=True, added_mm3=delta, removed_mm3=0,
                                    preview_id="xp-"+"0"*32)
                elif op == contract.APPLY:
                    state.update(modified=True,update_stamp=9)
                    suppressed = True
                    response.update(ticket_consumed=True,attempted=True,volume_mm3=12000)
                elif op == "document.save-as":
                    state.update(path=params["output"],modified=False)
                    Path(state["path"]).write_bytes(b"saved")
                    response.update(api_saved=True,save_errors=0,save_warnings=0)
                elif op == "document.close":
                    response["closed"] = True
                else:
                    self.assertIn(op, ("document.create","feature.extrude"))
                response["document"] = dict(state)
                return Obj(raw=response,replayed=False,require_result=lambda:response)

            with patch.object(Client, "_dispatch", side_effect=send):
                driver.run(mode, "127.0.0.1:1234", root, Mock())
            self.assertEqual(calls.count(contract.APPLY), int(mode in ("write", "multi")))
            self.assertEqual(calls.count("document.save-as"), int(not mode.startswith("read")))

        with TemporaryDirectory() as td, TemporaryDirectory() as other:
            stage("write", Path(td))
            stage("read", Path(td))
            base = Path(other)
            stage("seed", base)
            doc = part(str(base / "dual.SLDPRT"), dirty=False)
            doc.GetConfigurationNames = ["A"]
            app = Obj(GetDocumentCount=0,Visible=False,IsSame=lambda a,b:int(a is b))
            app.CloseDoc = lambda title:setattr(app, "GetDocumentCount", 0)

            def opened(*args, **kwargs):
                app.ActiveDoc = doc
                app.GetDocumentCount = 1
                return dict(ok=True, api_errors=0,api_warnings=0,
                            open_mode=dict(actual="resolved",matches_request=True)),doc

            def add(name,*args):
                doc.GetConfigurationNames.append(name)
                return Obj(Name=name,GetParent=None)

            def save(doc, path, *, receipt, stage):
                Path(path).write_bytes(b"dual")
                receipt.update(save_errors=0,save_warnings=0)
                return True

            doc.ConfigurationManager.AddConfiguration2 = add
            measure = dict(ok=True, metrics=dict(volume_mm3=12000-40*(1-direct.math.pi/4)))
            with patch.object(direct,"open_windows_document_with_handle",side_effect=opened), patch.object(
                    direct,"measure_part_windows",return_value=measure), patch.object(direct,"save_as3",side_effect=save):
                direct.run("dual", app, base, Mock())
            stage("multi", base)
            stage("readmulti", base)
