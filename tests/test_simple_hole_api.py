"""H8 CLI / generated SDK / MCP contract and exact registry fences."""
import copy
import unittest
from unittest.mock import Mock, patch

from swcli import cli, simple_hole
from swcli.daemon import operations
from swcli.daemon.documents import DocumentRegistry, DocumentEntry
from swcli.daemon.entities import EntityNotFound
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client
from simple_hole_fakes import Fixture, CTX, PARAMS

CREATE, INSPECT = simple_hole.CREATE, simple_hole.INSPECT


def receipt(op):
    f=Fixture(op==INSPECT)
    with f.patches(): result,_=f.create_hole() if op==CREATE else f.inspect()
    assert result["ok"], result
    return f.public(result)


class PublicTests(unittest.TestCase):
    def test_cli_sdk_mcp_same_contract(self):
        for name in (CREATE,INSPECT):
            write=name==CREATE
            params=PARAMS if write else {}
            context=dict(CTX)
            args=["feature",name.split(".")[1]]
            if write:
                args.extend([PARAMS["entity_id"],"--diameter-mm","6","--center-mm","7","-4","0","--end-condition","through-all","--lease",CTX["lease_id"]])
            else: context.pop("lease_id")
            args.extend(["--document",CTX["document_id"],"--if-update-stamp","0","--json"])
            self.assertEqual(cli._typed_operation(cli.build_parser().parse_args(args)),
                (name,params,True,CTX["document_id"],0,context.get("lease_id")))
            answer=dict(api_version="swcli/v1",request_id="r1",success=True,duration_ms=1,result=receipt(name))
            with patch("swcli.sdk.client.call_daemon",return_value=answer) as sdk:
                method=Client(session_id="agent").feature.simple_hole if write else Client(session_id="agent").feature.simple_hole_inspect
                self.assertEqual(method(**params,**context,request_id="r1").result,answer["result"])
            with patch("swcli.mcp.call_daemon",return_value=answer) as mcp:
                self.assertEqual(DaemonBridge(session_id="agent").call("execute",dict(operation=name,parameters=params,**context,request_id="r1")),answer)
            for call in (sdk,mcp):
                call.assert_called_once()
                self.assertEqual(call.call_args.args,(name,params))
                for key,value in dict(session_id="agent",**context).items():self.assertEqual(call.call_args.kwargs[key],value)

    def test_unknown_unsupported_values_and_missing_context(self):
        bad = [{},dict(PARAMS,diameter_mm=True),dict(PARAMS,diameter_mm=float("nan")),dict(PARAMS,diameter_mm=7),
               dict(PARAMS,center_mm=[7,True,0]),dict(PARAMS,center_mm=[7,-4,float("inf")]),dict(PARAMS,center_mm=[7,4,0]),
               dict(PARAMS,depth_mm=100),dict(PARAMS,reverse=True),dict(PARAMS,end_condition="blind"),
               dict(PARAMS,entity_id="e-123abc\n"),dict(PARAMS,sketch_id="s-123abc")]
        for values in bad:
            with self.subTest(values=values), self.assertRaises(ValueError):validate_operation_request(CREATE,values,**CTX)
        for key in CTX:
            with self.assertRaises(ValueError):validate_operation_request(CREATE,PARAMS,**{k:v for k,v in CTX.items() if k!=key})
        for ctx in (dict(CTX,expected_update_stamp=True),dict(CTX,expected_update_stamp=-1),dict(CTX,document_id="active")):
            with self.assertRaises(ValueError):validate_operation_request(CREATE,PARAMS,**ctx)
        self.assertFalse(OPERATION_CATALOG[CREATE].temporary_activation)
        self.assertTrue(OPERATION_CATALOG[CREATE].lease_guarded)
        self.assertIn("native acceptance pending",OPERATION_CATALOG[CREATE].parameters["description"])

    def test_failure_boundary_and_success_required_fields(self):
        for name in (CREATE,INSPECT):
            success=receipt(name)
            validate_operation_result(name,success)
            for key in ("feature_id","feature_type","definition","geometry","mutation","observation_unchanged"):
                bad=copy.deepcopy(success);del bad[key]
                with self.assertRaises(OperationResultInvalid):validate_operation_result(name,bad)
            for mutation in (dict(attempted=False,creation_returned=False,may_have_changed=False),
                             dict(attempted=True,creation_returned=False,may_have_changed=True),
                             dict(attempted=True,creation_returned=True,may_have_changed=True)):
                failure=dict(ok=False,action=name,error=dict(type="NativeFailure",message="no retry"),mutation=mutation,
                             cleanup_errors=[],native_acceptance="pending")
                validate_operation_result(name,failure)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.f=Fixture()
        self.registry=Mock(spec=DocumentRegistry)
        self.entry=DocumentEntry(CTX["document_id"],self.f.document)
        self.entry.entities=Mock()
        self.target=Mock(binding=self.f.binding)
        self.entry.entities.resolve.return_value=self.target
        self.registry.resolve.return_value=self.entry
        self.registry.describe.side_effect=lambda *a,**k: self.f.public({})["document"]
        self.registry.register_feature.return_value="f-123abc"

    def issue(self,op=CREATE,params=PARAMS,**ctx):
        return operations.execute_operation(self.f.app,op,params,documents=self.registry,session_id="agent",**(ctx or CTX))

    def patches(self):
        stack=self.f.patches()
        observation=dict(ok=True,observation=dict(after=dict(configuration="Default",update_stamp=0)))
        stack.enter_context(patch.object(operations,"_observe_entities",return_value=(observation,[self.f.binding])))
        stack.enter_context(patch.object(operations,"_register_entities"))
        return stack

    def test_worker_registers_handle_retires_scope_and_does_not_activate(self):
        with self.patches():result=self.issue()
        self.assertTrue(result["ok"],result)
        validate_operation_result(CREATE,result)
        self.registry.register_feature.assert_called_once_with(self.entry,self.f.feature)
        self.entry.entities.retire_scope.assert_called_once()
        self.registry.temporarily_activate.assert_not_called()
        self.assertGreaterEqual(self.registry.require_lease.call_count,3)

    def test_stale_stamp_or_missing_entity_before_selection(self):
        for kind in ("stamp","entity"):
            self.setUp()
            if kind=="stamp": self.f.document.GetUpdateStamp=1
            else:self.entry.entities.resolve.side_effect=EntityNotFound("foreign face")
            with self.patches():
                if kind=="stamp":
                    with self.assertRaises(operations.DocumentUpdateConflict):self.issue()
                else:self.assertFalse(self.issue()["ok"])
            self.assertEqual(self.f.calls,[])
            self.assertEqual(self.f.select_count,0)

    def test_registration_failure_retains_first_error_and_mutation(self):
        self.registry.register_feature.side_effect=RuntimeError("registration unavailable")
        self.f.definition.Type=0
        with self.patches():result=self.issue()
        self.assertFalse(result["ok"])
        self.assertIn("through-all",result["error"]["message"])
        self.assertTrue(result["mutation"]["creation_returned"])
        self.assertTrue(result["cleanup_errors"])
        self.entry.entities.retire_scope.assert_called_once()

    def test_final_describe_failure_retains_mutation(self):
        count=0
        def describe(*args,**kwargs):
            nonlocal count
            count+=1
            if count==4:raise RuntimeError("final observation missing")
            return self.f.public({})["document"]
        self.registry.describe.side_effect=describe
        with self.patches():result=self.issue()
        self.assertFalse(result["ok"],result)
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertEqual(result["feature_id"],"f-123abc")
