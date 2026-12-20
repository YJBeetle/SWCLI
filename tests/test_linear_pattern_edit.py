"""A12 portable contracts/negative controls. Synthetic COM is NOT native evidence."""
import base64
from copy import deepcopy
from dataclasses import replace
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import linear_pattern_edit as contract
from swcli.cli import _typed_operation, build_parser
from swcli.daemon import linear_pattern_edits as handler
from swcli.daemon.operations import DocumentUpdateConflict
from swcli.hosts import windows_linear_pattern_edits as native
from swcli.hosts import windows_linear_pattern_observation as observation
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk._generated import FeatureOperations

CONTEXT = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")
PARAMS = dict(feature_id="f-ab12cd", pitch_mm=10)
REFS = {role: base64.b64encode(role.encode()).decode() for role in contract.ROLES}


def fixture(pitch=8):
    v = 18000-48*math.pi
    definition = dict(observation._settings(pitch, False), BodyPattern=False, InstancesToVary=False,
                      IsDirection2Specified=False, GetSkippedItemCount=0, GetPatternFeatureCount=1)
    return dict(configuration="Default", update_stamp=12 if pitch == 8 else 13, modified=True,
                pitch_mm=pitch, definition=definition, references=REFS.copy(),
                identity={r:[1,1] for r in contract.ROLES},
                tree=[dict(name=n,native_type=t) for n,t in (("Boss1","Extrusion"),("Cut1","Cut"),("Pattern1","LPattern"))],
                geometry=dict(hole_centers_x_mm=[0,pitch,2*pitch], floor_centers_mm=[[x,0,4] for x in (0,pitch,2*pitch)],
                    volume_mm3=v,surface_area_mm2=5400+48*math.pi,
                    centroid_mm=[-48*math.pi*pitch/v,0,(90000-96*math.pi)/v],body_count=1,face_count=12))


def success():
    return dict(ok=True,action=contract.EDIT,feature_id=PARAMS["feature_id"],pitch_mm=10,
                before=fixture(),after=fixture(10),cleanup_errors=[],rebuilt=True,identity_preserved=True,
                mutation={**dict.fromkeys(contract.MUTATION_KEYS,True),"setter_calls":1,"modify_calls":1})


class ContractTests(unittest.TestCase):
    def test_three_public_routes(self):
        for target in (6, 10, 12):
            with self.subTest(target=target):
                self.check_routes(dict(PARAMS, pitch_mm=target))

    def test_followup_routes_and_results(self):
        self.check_routes(dict(PARAMS, expected_pitch_mm=6))
        result = dict(success(), expected_pitch_mm=6, before=dict(fixture(6), update_stamp=12))
        validate_operation_result(contract.EDIT, result)
        for source in (10, 12):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(contract.EDIT, dict(result, expected_pitch_mm=source))
        del result["expected_pitch_mm"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(contract.EDIT, result)

    def check_routes(self, params):
        args = build_parser().parse_args(["feature","linear-pattern-set-pitch","f-ab12cd","--pitch-mm",str(params["pitch_mm"]),
            *(["--expected-pitch-mm",str(params["expected_pitch_mm"])] if "expected_pitch_mm" in params else []),
            "--document","d-ab12cd","--if-update-stamp","12","--lease","l-ab12cd34ef56","--json"])
        self.assertEqual(_typed_operation(args),(contract.EDIT,params,True,*CONTEXT.values()))
        validate_operation_request(contract.EDIT,params,**CONTEXT)
        client=Mock()
        FeatureOperations(client).linear_pattern_set_pitch(**params,**CONTEXT)
        client._execute.assert_called_once_with(contract.EDIT,params,request_id=None,**CONTEXT)
        with patch("swcli.mcp.call_daemon",return_value={"success":True}) as call:
            DaemonBridge(session_id="a12").call("execute",dict(operation=contract.EDIT,parameters=params,**CONTEXT))
        self.assertEqual(call.call_args.args,(contract.EDIT,params))
        for k,v in CONTEXT.items(): self.assertEqual(call.call_args.kwargs[k],v)

    def test_inspect_routes_and_refs(self):
        import json
        args=build_parser().parse_args(["feature","linear-pattern-inspect","f-ab12cd","--references",json.dumps(REFS),
                                       "--document","d-ab12cd","--json"])
        op,values,*_= _typed_operation(args)
        self.assertEqual((op,values),(contract.INSPECT,dict(feature_id="f-ab12cd",references=REFS)))
        validate_operation_request(op,values,document_id=CONTEXT["document_id"])
        c=Mock()
        FeatureOperations(c).linear_pattern_inspect(**values,document_id=CONTEXT["document_id"])
        self.assertEqual(c._execute.call_args.args,(op,values))

    def test_write_is_explicit_active_only_and_guarded(self):
        spec=OPERATION_CATALOG[contract.EDIT]
        self.assertTrue(spec.lease_guarded and spec.selected_document)
        self.assertFalse(spec.temporary_activation)
        self.assertFalse(OPERATION_CATALOG[contract.INSPECT].temporary_activation)

    def test_input_negatives(self):
        for bad in (True,False,8,9,10.001,-10,0,float("nan"),float("inf"),"10"):
            with self.subTest(pitch=bad), self.assertRaises(ValueError):
                validate_operation_request(contract.EDIT,dict(PARAMS,pitch_mm=bad),**CONTEXT)
        for field in CONTEXT:
            with self.subTest(field=field),self.assertRaises(ValueError):
                validate_operation_request(contract.EDIT,PARAMS,**dict(CONTEXT,**{field:None}))
        for extra in (dict(total_instances=4),dict(entity_id="e-ab12cd"),dict(feature_id="e-ab12cd"),dict(retry=True)):
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                validate_operation_request(contract.EDIT,dict(PARAMS,**extra),**CONTEXT)

    def test_success_and_forged_results(self):
        validate_operation_result(contract.EDIT,success())
        paths=[("after","references","pattern"),("after","identity","pattern"),("after","update_stamp"),
               ("after","geometry","hole_centers_x_mm"),("after","geometry","floor_centers_mm"),
               ("after","geometry","centroid_mm"),("after","definition","D1ReverseDirection"),
               ("after","definition","D1TotalInstances"),("after","definition","D1Spacing"),
               ("mutation","setter_calls"),("mutation","modify_calls"),("identity_preserved",),("cleanup_errors",)]
        values=[REFS["seed"],[True,True],12,[0,8,16],[[0,0,4]]*3,[0,0,5],True,4,.008,2,0,False,[dict(stage="release",error="failed")]]
        for path,value in zip(paths,values):
            row=success();target=row
            for key in path[:-1]: target=target[key]
            target[path[-1]]=value
            with self.subTest(path=path),self.assertRaises(OperationResultInvalid):
                validate_operation_result(contract.EDIT,row)

    def test_refuse_noncanonical_references(self):
        for value in ("", "foo", "%%%%", "Zg===", "Zh==", "YQ==\n"):
            with self.subTest(value=value),self.assertRaises((ValueError,TypeError)):
                contract.decode_references(dict(REFS,pattern=value))

    def test_failure_mutation_consistency(self):
        r=dict(ok=False,action=contract.EDIT,feature_id=PARAMS["feature_id"],pitch_mm=10,cleanup_errors=[],
               error=dict(type="Failed",message="first"),mutation={**dict.fromkeys(contract.MUTATION_KEYS,False),"setter_calls":0,"modify_calls":0})
        validate_operation_result(contract.EDIT,r)
        for values in (dict(committed=True),dict(setter_calls=1),dict(commit_attempted=True,modify_calls=1)):
            with self.subTest(values=values),self.assertRaises(OperationResultInvalid):
                validate_operation_result(contract.EDIT,dict(r,mutation=dict(r["mutation"],**values)))


class AdapterTests(unittest.TestCase):
    def run_edit(self, *, target=10, drift=None, modify=True, setter_error=False, rebuild=True, snapshot_error=False, release_error=False, access_delta=1, preflight_delta=2):
        before=fixture(); after=fixture(target)
        self.events=[]
        class Data:
            D1Spacing=.008
            def AccessSelections(s,*a): self.events.append("access");state["update_stamp"] += access_delta;return True
            def ReleaseSelectionAccess(s):
                self.events.append("release")
                if release_error: raise RuntimeError("release failed")
            def __setattr__(s,k,v):
                self.events.append("set:"+k)
                if setter_error: raise RuntimeError("setter first error")
                object.__setattr__(s,k,v)
        data=Data()
        doc=NS(EditRebuild3=lambda: rebuild)
        pattern=NS(GetDefinition=lambda:data)
        def commit(*a):
            self.assertEqual(data.D1Spacing, target / 1000)
            self.events.append("modify")
            if isinstance(modify,Exception): raise modify
            state["update_stamp"] += 1
            return modify
        pattern.ModifyDefinition=commit
        binding=contract.LinearPatternEditBinding("f-ab12cd",pattern,object(),object(),"session","lease",12,"Default")
        state=dict(configuration="Default",update_stamp=12,modified=True,editing=False,foreground_present=True)
        def snap(*a,**k):
            if snapshot_error: raise ValueError("preflight unknown")
            p=k["pitch"]
            self.assertEqual(p, target if "modify" in self.events else 8)
            state["update_stamp"] += preflight_delta
            (before if p == 8 else after)["update_stamp"] = state["update_stamp"]
            return deepcopy(before if p==8 else after),dict(pattern=pattern,seed=binding.seed,direction=binding.direction),[pattern]
        def definition(*a):
            value=deepcopy(before["definition"] if a[4]==8 else after["definition"])
            if drift and a[4]==target: value.update(drift)
            return value
        self.consume=Mock(side_effect=lambda:self.events.append("consume"))
        self.guard=Mock()
        with patch.multiple(native, ready=lambda *a,**k:dict(state), snapshot=snap, definition=definition,
                            _state=lambda *a:(state,None,doc),same=lambda *a:[1,1],
                            reference_identity=lambda *a:None,feature_error=lambda *a:None,_null_dispatch=lambda:None):
            result=native.edit_linear_pattern(app=object(),document=doc,binding=binding,pitch_mm=target,
                                             check_target=self.guard,consume=self.consume)
        result["feature_id"]="f-ab12cd"
        return result

    def test_exact_single_spacing_write_commit_no_recreate(self):
        r=self.run_edit()
        self.assertTrue(r["ok"],r)
        self.assertEqual(self.events,["access","consume","set:D1Spacing","modify"])
        validate_operation_result(contract.EDIT,r)

    def test_changed_pitch_must_match_geometry_and_original_references(self):
        for pitch in (6, 12):
            with self.subTest(pitch=pitch):
                result = self.run_edit(target=pitch)
                self.assertTrue(result["ok"], result)
                self.assertEqual(self.events, ["access", "consume", "set:D1Spacing", "modify"])
                validate_operation_result(contract.EDIT, result)
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(contract.EDIT, dict(result, pitch_mm=10))
                stale = deepcopy(result)
                stale["after"]["geometry"]["centroid_mm"] = stale["before"]["geometry"]["centroid_mm"]
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(contract.EDIT, stale)

    def test_reject_wrong_access_and_release_stamp_before_setter(self):
        for args in (dict(access_delta=0), dict(access_delta=2), dict(preflight_delta=3)):
            with self.subTest(args=args):
                r=self.run_edit(**args)
                self.assertFalse(r["ok"])
                self.assertNotIn("set:D1Spacing",self.events)
                self.assertNotIn("modify",self.events)
                self.assertTrue(r["mutation"]["may_have_changed"])
                if "access" in self.events:
                    self.assertEqual(self.events.count("release"),1)

    def test_unsupported_target_no_native_or_authority_consumption(self):
        for target in (True,8,9,10.1,float("nan"),float("inf")):
            r=self.run_edit(target=target)
            self.assertFalse(r["ok"])
            self.assertEqual(self.events,[])
            self.consume.assert_not_called()
            self.assertFalse(any(r["mutation"].values()))

    def test_unknown_preflight_zero_writes(self):
        r=self.run_edit(snapshot_error=True)
        self.assertFalse(r["ok"])
        self.assertFalse(any(r["mutation"].values()))
        self.assertEqual(self.events,[])

    def test_setter_first_error_survives_release_error(self):
        r=self.run_edit(setter_error=True,release_error=True)
        self.assertIn("setter first error",r["error"]["message"])
        self.assertTrue(r["cleanup_errors"])
        self.assertTrue(r["mutation"]["may_have_changed"])
        self.assertEqual(self.events,["access","consume","set:D1Spacing","release"])
        validate_operation_result(contract.EDIT,r)

    def test_nonspacing_drift_prevents_commit(self):
        r=self.run_edit(drift=dict(D1TotalInstances=4))
        self.assertFalse(r["ok"])
        self.assertNotIn("modify",self.events)
        self.assertEqual(self.events[-1],"release")
        self.assertTrue(r["mutation"]["may_have_changed"])

    def test_false_unknown_exception_commit_never_retry_or_release(self):
        for value in (False,1,None,RuntimeError("native commit first error")):
            with self.subTest(value=value):
                r=self.run_edit(modify=value)
                self.assertFalse(r["ok"])
                self.assertEqual(self.events.count("modify"),1)
                self.assertNotIn("release",self.events)
                self.assertEqual(r["cleanup_errors"][0]["stage"],"ModifyDefinition-ownership-unknown")
                validate_operation_result(contract.EDIT,r)

    def test_rebuild_false_keeps_committed_and_does_not_retry(self):
        r=self.run_edit(rebuild=False)
        self.assertFalse(r["ok"])
        self.assertTrue(r["mutation"]["committed"])
        self.assertNotIn("release",self.events)
        validate_operation_result(contract.EDIT,r)


class ObservationTests(unittest.TestCase):
    def test_identity_strict_both_directions(self):
        for values in ([1,1],[1,0],[True,True],[1,2],[1,None]):
            app=NS(IsSame=Mock(side_effect=values))
            if values==[1,1] and all(type(x) is int for x in values):
                self.assertEqual(observation.same(app,object(),object()),[1,1])
            else:
                with self.assertRaises(ValueError): observation.same(app,object(),object())

    def test_strict_definition_negative_matrix(self):
        objects=dict(pattern=object(),seed=object(),direction=object())
        objects["seed"]=NS(GetDefinition=NS(GetEndCondition=lambda _:0,BothDirections=False,GetDepth=lambda _: .004))
        settings=fixture()["definition"]
        for field in settings:
            data=NS(**settings,PatternFeatureArray=[objects["seed"]],D1Axis=objects["direction"])
            current=getattr(data,field)
            setattr(data,field,not current if type(current) is bool else current+1)
            with self.subTest(field=field),patch.multiple(observation,same=lambda *a:[1,1],reference_identity=lambda *a:None),self.assertRaises(RuntimeError):
                observation.definition(data,None,None,objects,8,False,REFS)

    def test_definition_wrong_seed_axis_or_count(self):
        seed=NS(GetDefinition=NS(GetEndCondition=lambda _:0,BothDirections=False,GetDepth=lambda _: .004))
        objects=dict(pattern=object(),seed=seed,direction=object())
        app=NS(IsSame=lambda a,b:1 if a is b else 0)
        for update in (dict(PatternFeatureArray=[]),dict(PatternFeatureArray=[object()]),dict(D1Axis=object())):
            values=dict(fixture()["definition"],PatternFeatureArray=[seed],D1Axis=objects["direction"])
            data=NS(**dict(values,**update))
            with self.subTest(update=update),patch.object(observation,"reference_identity"),self.assertRaises(ValueError):
                observation.definition(data,app,None,objects,8,False,REFS)

    def test_unknown_or_wrong_document_controls(self):
        pattern=object();doc=NS(GetType=1,SelectionManager=NS(GetSelectedObjectCount2=lambda _:0))
        state=dict(configuration="Default",editing=False)
        controls=dict(configurations=["Default"],equation_count=0,has_design_table=False,suppressed=False,frozen=False,
                      rolled_back=False,view_only=False,read_only=False,command=dict(ui_active=False))
        mutations=[dict(configurations=["Default","Other"]),dict(equation_count=1),dict(has_design_table=True),
                   dict(suppressed=True),dict(frozen=True),dict(rolled_back=True),dict(view_only=True),
                   dict(read_only=True),dict(command=dict(ui_active=True))]
        for delta in mutations:
            with self.subTest(delta=delta),patch.multiple(observation,_supported_chamfer_host=lambda _:True,
                _state=lambda *a:(state,None,doc),same=lambda *a:[1,1],_controls=lambda *a:dict(controls,**delta),
                _healthy=lambda *a:None),self.assertRaises(ValueError):
                observation.ready(None,doc,pattern,writing=True)

    def test_live_tree_replacement_not_names(self):
        cut=NS(Name="Cut1",GetTypeName2="Cut")
        p=NS(Name="Pattern1",GetTypeName2="LPattern",GetNextFeature=None)
        cut.GetNextFeature=p
        app=NS(IsSame=lambda a,b:1 if a is b else 0)
        doc=NS(FirstFeature=cut)
        observation.census(app,doc,p)
        same_name=NS(Name="Pattern1",GetTypeName2="LPattern")
        with self.assertRaises(ValueError): observation.census(app,doc,same_name)
        with self.assertRaises(ValueError): observation.census(app,doc,p,[cut,same_name])


class HandlerTests(unittest.TestCase):
    def context(self):
        pattern=object();registry=Mock()
        binding=contract.LinearPatternEditBinding("f-ab12cd",pattern,object(),object(),"session",CONTEXT["lease_id"],12,"Default")
        entry=NS(document=object(),linear_pattern_edit_binding=binding,entities=Mock())
        registry.resolve.return_value=entry;registry.resolve_feature.return_value=pattern
        registry.describe.return_value=dict(document_id=CONTEXT["document_id"],active=True,update_stamp=12)
        return NS(operation=contract.EDIT,documents=registry,entry=entry,app=object(),session_id="session",**CONTEXT)

    def creation(self):
        c=self.context();c.entry.linear_pattern_edit_binding=None
        pattern=c.documents.resolve_feature.return_value
        values=dict(feature_id="f-seed12",entity_id="e-ab12cd",pitch_mm=8,total_instances=3)
        result=dict(values,ok=True,action="feature.linear-pattern",cleanup_errors=[],
            mutation=dict(attempted=True,creation_returned=True,may_have_changed=True),
            feature=dict(feature_id="f-ab12cd",name="Pattern1",type="LPattern"),
            verification=dict(passed=True,seed_matches=True,direction_matches=True,pitch_mm=8,total_instances=3,hole_centers_x_mm=[0,8,16]),
            rebuilt=True,diagnostics=dict(healthy=True,truncated=False,issue_count=0,issues=[],scanned_feature_count=5,limit=200),
            before_volume_mm3=18000-16*math.pi,after_volume_mm3=18000-48*math.pi)
        created=dict(pattern=pattern,seed=object(),direction=object())
        return c, values, result, created

    def test_creation_references(self):
        for pitch in (6, 8, 10, 12):
            c, values, result, created = self.creation()
            c.app = NS(IsSame=lambda a,b: int(a is b))
            values.update(pitch_mm=pitch, include_references=True)
            result.update(pitch_mm=pitch)
            result["verification"].update(pitch_mm=pitch, hole_centers_x_mm=[0,pitch,2*pitch])
            state = dict(editing=False,update_stamp=12,configuration="Default")
            with patch.object(handler,"_state",return_value=(state,None,c.entry.document)), patch.object(
                    observation,"reference_identity",return_value=(REFS,{})) as capture:
                out = handler.record_created(c,values,result,created)
            capture.assert_called_once_with(c.app,c.entry.document,created)
            self.assertTrue(out["ok"],out)
            self.assertEqual(out["references"],REFS)
            self.assertEqual(c.entry.linear_pattern_edit_binding is not None,pitch==8)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.linear-pattern",dict(out, references=dict(REFS,pattern="Zh==")))

    def test_capture_failure_preserves_write_and_revokes_binding(self):
        for failure in ("stamp","foreground","invalid","exception"):
            c, values, result, created = self.creation()
            c.app = NS(IsSame=lambda a,b: int(a is b))
            state = dict(editing=False,update_stamp=12,configuration="Default")
            before = (state,None,c.entry.document)
            after = (dict(state,update_stamp=13 if failure=="stamp" else 12),None,
                     object() if failure=="foreground" else c.entry.document)
            with patch.object(handler,"_state",side_effect=[before,after]), patch.object(
                    observation,"reference_identity",return_value=({} if failure=="invalid" else REFS,{}),
                    side_effect=ValueError("identity") if failure=="exception" else None):
                out = handler.record_created(c,dict(values,include_references=True),result,created)
            self.assertFalse(out["ok"])
            self.assertTrue(all(out["mutation"].values()))
            self.assertNotIn("references",out)
            self.assertIsNone(c.entry.linear_pattern_edit_binding)
            validate_operation_result("feature.linear-pattern",out)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.linear-pattern",dict(out,references=REFS))

    def test_creation_binding_only_after_validated_eight_mm_creation(self):
        c, values, result, created = self.creation()
        pattern = created["pattern"]
        with patch.object(handler,"_state",return_value=(dict(editing=False,update_stamp=12,configuration="Default"),None,None)):
            out=handler.record_created(c,values,result,created)
        self.assertTrue(out["ok"],out)
        self.assertIs(c.entry.linear_pattern_edit_binding.pattern,pattern)
        self.assertIs(c.entry.linear_pattern_edit_binding.direction,created["direction"])
        c.entry.linear_pattern_edit_binding=None
        with patch.object(handler,"_state") as state:
            handler.record_created(c,dict(values,pitch_mm=10),result,created)
        state.assert_not_called()
        self.assertIsNone(c.entry.linear_pattern_edit_binding)
        bad=deepcopy(result);bad["verification"]["hole_centers_x_mm"]=[0,8,8]
        out=handler.record_created(c,values,bad,created)
        self.assertFalse(out["ok"])
        self.assertIsNone(c.entry.linear_pattern_edit_binding)

    def test_uncertain_read_revokes_edit_authority(self):
        c=self.context();c.operation=contract.INSPECT
        r=dict(ok=False,action=contract.INSPECT,cleanup_errors=[],modification_may_have_happened=True,
               error=dict(type="AccessFailed",message="unrestored native state"))
        with patch.object(native,"inspect_linear_pattern",return_value=r):
            handler.execute(c,dict(feature_id="f-ab12cd"),lambda *a,**k:a[0])
        self.assertIsNone(c.entry.linear_pattern_edit_binding)
        c.entry.entities.retire_scope.assert_called_once()

    def test_missing_foreign_stale_repeated_bindings_no_host(self):
        changes=(dict(session_id="foreign"),dict(lease_id="foreign"),dict(update_stamp=11),dict(feature_id="f-other1"),dict(pattern=object()))
        for delta in (None,*changes):
            c=self.context()
            c.entry.linear_pattern_edit_binding=None if delta is None else replace(c.entry.linear_pattern_edit_binding,**delta)
            with self.subTest(delta=delta),patch.object(native,"edit_linear_pattern") as edit,self.assertRaises(DocumentUpdateConflict):
                handler.execute(c,PARAMS,lambda *a,**k:a[0])
            edit.assert_not_called()

    def test_consume_before_write_and_repeated_current_stamp_refused(self):
        c=self.context()
        def edit(**kw):
            kw["check_target"](12);kw["consume"]()
            self.assertIsNone(c.entry.linear_pattern_edit_binding)
            kw["check_target"](12)
            return success()
        with patch.object(native,"edit_linear_pattern",side_effect=edit):
            r=handler.execute(c,PARAMS,lambda *a,**k:a[0])
        self.assertTrue(r["ok"])
        c.entry.entities.retire_scope.assert_called_once()
        c.expected_update_stamp=13
        c.documents.describe.return_value["update_stamp"]=13
        with patch.object(native,"edit_linear_pattern") as edit,self.assertRaises(DocumentUpdateConflict):
            handler.execute(c,PARAMS,lambda *a,**k:a[0])
        edit.assert_not_called()

    def test_reopen_preparation_is_bound_to_file_and_single_use(self):
        for case in ("ok", "changed-file", "retire-failed"):
            c = self.context()
            c.operation = contract.VERIFY
            c.entry.linear_pattern_edit_binding = None
            c.entry.linear_pattern_preparation_used = False
            c.entry.document = NS(Extension=object())
            if case == "retire-failed":
                c.entry.entities.retire_scope.side_effect = RuntimeError("retire")
            c.documents.register_feature.return_value = PARAMS["feature_id"]
            digest = "a" * 64
            saved = ("plate.SLDPRT", digest)
            params = dict(references=REFS, prepare_edit_sha256=digest)

            def verify(context, pattern, references, prepared):
                prepared.update(seed=object(), direction=object())
                return dict(ok=True, action=contract.VERIFY, modification_may_have_happened=True,
                            snapshot=dict(fixture(12), update_stamp=14, modified=False), cleanup_errors=[],
                            axis_access=dict(stamp_before=12, stamp_during=13, stamp_after=14, released=True))

            def finish(result, *args, **kwargs):
                return dict(result, document=dict(c.documents.describe.return_value, modified=False,
                            type=1, title="Part", path=saved[0], current=True, update_stamp=14))

            files = [saved, saved if case != "changed-file" else DocumentUpdateConflict("changed")]
            with patch.object(handler, "_saved_file", side_effect=files), patch.object(
                    handler, "_verify_axis", side_effect=verify), patch(
                    "swcli.hosts.windows_entity_references.resolve_verified_reference",
                    return_value=c.documents.resolve_feature.return_value):
                result = handler.execute(c, params, finish)
                self.assertEqual(result["ok"], case == "ok", result)
                self.assertTrue(c.entry.linear_pattern_preparation_used)
                with self.assertRaises(DocumentUpdateConflict):
                    handler.execute(c, params, finish)
            if case != "ok":
                self.assertIsNone(c.entry.linear_pattern_edit_binding)
                self.assertNotIn("prepared_edit_sha256", result)
                continue
            validate_operation_result(contract.VERIFY, result)
            self.assertEqual(result["prepared_edit_sha256"], digest)
            binding = c.entry.linear_pattern_edit_binding
            self.assertEqual((binding.source_pitch_mm, binding.saved_file, binding.update_stamp), (12, saved, 14))
            c.operation = contract.EDIT
            c.expected_update_stamp = 14
            with self.assertRaises(DocumentUpdateConflict):
                handler.execute(c, PARAMS, finish)

    def test_prepared_edit_does_not_issue_successor(self):
        c = self.context()
        saved = ("plate.SLDPRT", "a" * 64)
        c.entry.linear_pattern_edit_binding = replace(c.entry.linear_pattern_edit_binding,
                                                      saved_file=saved, references=REFS)

        def edit(**kwargs):
            kwargs["consume"]()
            c.documents.describe.return_value["update_stamp"] = 20
            result = success()
            result["before"]["modified"] = False
            result["after"]["update_stamp"] = 20
            return result

        def finish(result, *args, **kwargs):
            return dict(result, document=dict(c.documents.describe.return_value, modified=True,
                        type=1, title="Part", path=saved[0], current=True))

        with patch.object(handler, "_saved_file", return_value=saved), patch.object(
                native, "edit_linear_pattern", side_effect=edit) as method:
            with self.assertRaises(DocumentUpdateConflict):
                handler.execute(c, PARAMS, finish)
            result = handler.execute(c, dict(PARAMS, expected_pitch_mm=8), finish)
            self.assertTrue(result["ok"], result)
            self.assertIsNone(c.entry.linear_pattern_edit_binding)
            method.assert_called_once()

    def test_successor_requires_final_stamp_and_original_references(self):
        c = self.context()
        original = c.entry.linear_pattern_edit_binding
        def edit(**kw):
            kw["consume"]()
            c.documents.describe.return_value["update_stamp"] = 20
            result = success()
            result["after"]["update_stamp"] = 20
            return result

        def finish(result, *args, **kwargs):
            return dict(result, document=dict(c.documents.describe.return_value, modified=True,
                        type=1, title="Part", path="", current=True))

        with patch.object(native, "edit_linear_pattern", side_effect=edit):
            result = handler.execute(c, PARAMS, finish)
        self.assertTrue(result["ok"], result)
        successor = c.entry.linear_pattern_edit_binding
        self.assertEqual(successor.source_pitch_mm, 10)
        self.assertEqual(successor.update_stamp, 20)
        self.assertIs(successor.pattern, original.pattern)
        self.assertIs(successor.seed, original.seed)
        self.assertIs(successor.direction, original.direction)
        result["after"]["references"].clear()
        self.assertEqual(successor.references, REFS)
        with patch.object(native, "edit_linear_pattern") as method:
            for stamp, source, target in [(12,10,6), (20,None,6), (20,12,6), (20,10,10)]:
                c.expected_update_stamp = stamp
                params = dict(PARAMS, pitch_mm=target)
                if source is not None:
                    params["expected_pitch_mm"] = source
                with self.assertRaises(DocumentUpdateConflict):
                    handler.execute(c, params, finish)
            method.assert_not_called()
            self.assertIs(c.entry.linear_pattern_edit_binding, successor)

    def test_dirty_or_reference_less_successor_never_enters_selection_access(self):
        for dirty, refs in ((True, REFS), (False, None)):
            c = self.context()
            binding = replace(c.entry.linear_pattern_edit_binding, source_pitch_mm=10, references=refs)
            initial = dict(configuration="Default", update_stamp=12, modified=dirty)
            consume = Mock()
            with patch.object(native, "ready", return_value=initial), patch.object(native, "snapshot") as snap:
                result = native.edit_linear_pattern(app=c.app, document=c.entry.document, binding=binding,
                    pitch_mm=6, check_target=Mock(), consume=consume)
            self.assertFalse(result["ok"])
            self.assertFalse(result["mutation"]["may_have_changed"])
            consume.assert_not_called()
            snap.assert_not_called()

    def test_no_successor_if_final_document_stamp_changed(self):
        c = self.context()
        def edit(**kw):
            kw["consume"]()
            return success()

        def finish(result, *args, **kwargs):
            return dict(result, document=dict(c.documents.describe.return_value, modified=True))

        with patch.object(native, "edit_linear_pattern", side_effect=edit):
            result = handler.execute(c, PARAMS, finish)
        self.assertFalse(result["ok"])
        self.assertIsNone(c.entry.linear_pattern_edit_binding)

    def test_changed_document_or_expired_lease_no_host(self):
        for mutate in (lambda c:setattr(c.documents.resolve,"return_value",object()),
                       lambda c:c.documents.describe.return_value.update(active=False),
                       lambda c:c.documents.describe.return_value.update(update_stamp=13),
                       lambda c:setattr(c.documents.require_lease,"return_value",None)):
            c=self.context();mutate(c)
            with patch.object(native,"edit_linear_pattern") as edit,self.assertRaises(DocumentUpdateConflict):
                handler.execute(c,PARAMS,lambda *a,**k:a[0])
            edit.assert_not_called()

    def test_uncaught_adapter_consumes_and_retires(self):
        c=self.context()
        with patch.object(native,"edit_linear_pattern",side_effect=RuntimeError("unknown")),self.assertRaises(RuntimeError):
            handler.execute(c,PARAMS,lambda *a,**k:a[0])
        self.assertIsNone(c.entry.linear_pattern_edit_binding)
        c.entry.entities.retire_scope.assert_called_once()

    def test_finalization_preserves_primary_error(self):
        c=self.context();r=success();r.update(ok=False,error=dict(type="First",message="first"))
        c.entry.entities.retire_scope.side_effect=RuntimeError("retire failure")
        with patch.object(native,"edit_linear_pattern",return_value=r):
            actual=handler.execute(c,PARAMS,Mock(side_effect=RuntimeError("describe failure")))
        self.assertEqual(actual["error"],dict(type="First",message="first"))
        self.assertEqual([x["stage"] for x in actual["cleanup_errors"]],["retire-topology","describe-document"])
        self.assertIsNone(c.entry.linear_pattern_edit_binding)

    def test_refs_only_reopen_registers_only_after_native_verification(self):
        c=self.context();c.operation=contract.INSPECT;c.entry.linear_pattern_edit_binding=None
        c.entry.document=NS(Extension=object())
        c.documents.register_feature.return_value="f-new123"
        r=dict(ok=True,action=contract.INSPECT,snapshot=fixture(10),cleanup_errors=[],modification_may_have_happened=False)
        validate_operation_request(contract.INSPECT,dict(references=REFS),document_id=CONTEXT["document_id"])
        with self.assertRaises(ValueError):
            validate_operation_request(contract.INSPECT,{},document_id=CONTEXT["document_id"])
        with patch("swcli.hosts.windows_entity_references.resolve_verified_reference",return_value=object()), \
             patch.object(native,"inspect_linear_pattern",return_value=r):
            result=handler.execute(c,dict(references=REFS),lambda *a,**k:a[0])
        self.assertEqual(result["feature_id"],"f-new123")
        self.assertIsNone(c.entry.linear_pattern_edit_binding)
        c.documents.resolve_feature.assert_not_called()
        validate_operation_result(contract.INSPECT,result)

    def test_inspect_does_not_grant_edit_authority(self):
        c=self.context();c.operation=contract.INSPECT;c.entry.linear_pattern_edit_binding=None
        r=dict(ok=True,action=contract.INSPECT,snapshot=fixture(10),cleanup_errors=[],modification_may_have_happened=False)
        with patch.object(native,"inspect_linear_pattern",return_value=r):
            result=handler.execute(c,dict(feature_id=PARAMS["feature_id"],references=REFS),lambda *a,**k:a[0])
        validate_operation_result(contract.INSPECT,result)
        self.assertIsNone(c.entry.linear_pattern_edit_binding)


if __name__ == "__main__":
    unittest.main()
