"""Windows H8 public-surface probe, only inside a coordinator-owned native window.

Does not start/attach/retry/stop CAD, create a host, schedule a job, grow stock,
change a workflow or discard a failed model. Coordinator prepares the exact
stock and lease, owns the daemon and performs the separately approved 10->25
native stock edit. This probe exercises real CLI / typed SDK / MCP stdio.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from swcli import simple_hole
from swcli.sdk import Client
from swcli.result_schemas import validate_operation_result


def require(value, message):
    if not value:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def durable(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def entry_face(result):
    observation = result.get("observation", {})
    rows = result.get("entities")
    require(result.get("ok") is True and result.get("scope") == "single-solid-part-faces"
            and type(result.get("body_count")) is int and result["body_count"] == 1
            and type(result.get("face_count")) is int and isinstance(rows, list)
            and result["face_count"] == len(rows) == 6
            and observation.get("unchanged") is True and isinstance(observation.get("before"), dict)
            and observation["before"] == observation.get("after"), "incomplete or changed stock faces")
    matches=[]
    for row in result["entities"]:
        plane=row.get("surface_geometry", {}).get("plane", {})
        if (plane.get("outward_normal") == [0.,0.,-1.] and len(plane.get("point_mm",[])) == 3
                and simple_hole.close(plane["point_mm"][2],0)):
            matches.append(row["entity_id"])
    require(len(matches)==1,"entry face is not unique")
    return matches[0]


def cli_envelope(payload, operation, request_id, exit_code):
    # Typed CLI emits the flattened action, unlike the SDK envelope.
    require(payload.get("request_id") == request_id and payload.get("action") == operation,
            "CLI request identity mismatch")
    require("replayed" not in payload and type(payload.get("ok")) is bool, "invalid or replayed CLI reply")
    require(exit_code == (0 if payload["ok"] else 1), "CLI status inconsistent")
    result = dict(payload)
    del result["request_id"]
    return dict(request_id=request_id, success=payload["ok"], result=result)


def typed_arguments(operation, parameters, context):
    args=["feature",operation.split(".",1)[1]]
    if operation == simple_hole.CREATE:
        args += [parameters["entity_id"],"--diameter-mm","6","--center-mm","7","-4","0","--end-condition","through-all"]
    elif "feature_id" in parameters:
        args.append(parameters["feature_id"])
    args += ["--document",context["document_id"],"--if-update-stamp",str(context["expected_update_stamp"])]
    if "lease_id" in context:args += ["--lease",context["lease_id"]]
    return args+["--json"]


def mcp_once(endpoint, session, operation, parameters, context):
    # Actual MCP stdio, not an in-process substitute. One request only; never
    # re-send after timeout. Windows supervisor must retain/stop its own child.
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    async def call():
        env=dict(os.environ,SWCLI_ENDPOINT=endpoint,SWCLI_SESSION_ID=session)
        server=StdioServerParameters(command=sys.executable,args=["-I","-B","-m","swcli.mcp"],env=env)
        async with stdio_client(server) as (reader,writer):
            async with ClientSession(reader,writer) as client:
                await client.initialize()
                result=await client.call_tool("execute",dict(operation=operation,parameters=parameters,**context))
                require(not result.isError,"MCP tool error")
                structured=getattr(result,"structuredContent",None)
                if isinstance(structured,dict):return structured
                text=[item.text for item in result.content if getattr(item,"type",None)=="text"]
                require(len(text)==1,"ambiguous MCP envelope")
                return json.loads(text[0])
    return anyio.run(call)


class Probe:
    def __init__(self,args):
        self.args=args
        self.client=Client(endpoint=args.endpoint,session_id=args.session_id,timeout_seconds=120)
        self.counter=0

    def call(self,label,operation,parameters=None,*,surface=False,expect_ok=True,**context):
        parameters=parameters or {}
        self.counter+=1
        context["request_id"]=str(uuid.uuid4())
        stem=f"{self.counter:02d}-{label}"
        durable(self.args.output/(stem+"-request.json"),dict(operation=operation,parameters=parameters,
            session_id=self.args.session_id,route=self.args.route if surface else "sdk-control",**context))
        # Permit is durable before transmission. Outcome unknown is never retried.
        if surface and self.args.route=="cli":
            command=[sys.executable,"-I","-B","-m","swcli","--endpoint",self.args.endpoint,
                     "--session",self.args.session_id,"--request-id",context["request_id"],
                     *typed_arguments(operation,parameters,context)]
            process=subprocess.run(command,capture_output=True,timeout=150,check=False)
            (self.args.output/(stem+"-stdout.log")).write_bytes(process.stdout)
            (self.args.output/(stem+"-stderr.log")).write_bytes(process.stderr)
            envelope=cli_envelope(json.loads(process.stdout.decode("utf-8")),operation,
                                  context["request_id"],process.returncode)
        elif surface and self.args.route=="mcp":
            envelope=mcp_once(self.args.endpoint,self.args.session_id,operation,parameters,context)
        elif surface:
            method=self.client.feature.simple_hole if operation==simple_hole.CREATE else self.client.feature.simple_hole_inspect
            envelope=method(**parameters,**context).to_dict()
        else:
            envelope=self.client.execute(operation,parameters,**context).to_dict()
        durable(self.args.output/(stem+"-response.json"),envelope)
        require(envelope.get("request_id")==context["request_id"],"request identity mismatch")
        result=envelope.get("result",{})
        ok=envelope.get("success") is True and result.get("ok") is True
        require(ok is expect_ok,"unexpected operation result; preserve model and first error")
        if ok and operation in simple_hole.OPERATIONS:validate_operation_result(operation,result)
        return result if ok else envelope

    def describe(self,doc):
        return self.call("document","document.inspect",document_id=doc)["document"]

    def inspect(self,doc,expected_feature=None):
        before=self.describe(doc)
        value=self.call("inspect",simple_hole.INSPECT,
            {"feature_id":expected_feature} if expected_feature else {},surface=True,
            document_id=doc,expected_update_stamp=before["update_stamp"])
        after=self.describe(doc)
        require(before["modified"] is after["modified"] and before["update_stamp"]==after["update_stamp"],"observation changed document")
        require(value["geometry"]["thickness_mm"]==self.args.thickness_mm,"wrong thickness")
        return value

    def create(self):
        args=self.args
        before=self.describe(args.document_id)
        require(before["active"] and before["path"]=="", "coordinator must prepare an active unsaved stock")
        observed=self.call("faces","entity.list",dict(kind="face"),document_id=args.document_id,expected_update_stamp=before["update_stamp"])
        face=entry_face(observed)
        params=dict(entity_id=face,diameter_mm=6.,center_mm=[7.,-4.,0.],end_condition="through-all")
        context=dict(document_id=args.document_id,expected_update_stamp=before["update_stamp"],lease_id=args.lease_id)
        refused=self.call("stale-negative",simple_hole.CREATE,params,surface=True,expect_ok=False,
                          **dict(context,expected_update_stamp=before["update_stamp"]+1))
        require(refused.get("error",refused.get("result",{}).get("error",{})).get("type")=="DocumentUpdateConflict","not the stale negative")
        after=self.describe(args.document_id)
        require(after["update_stamp"]==before["update_stamp"] and after["modified"] is before["modified"],"stale call changed document")
        made=self.call("create",simple_hole.CREATE,params,surface=True,**context)
        live=self.inspect(args.document_id,made["feature_id"])
        require(made["definition"]==live["definition"] and made["geometry"]==live["geometry"],"live inspection differs")
        return live

    def save(self,value):
        path=self.args.save_as
        require(path.is_absolute() and not path.exists(),"save path must be fresh and absolute")
        saved=self.call("save","document.save-as",dict(output=str(path)),document_id=value["document"]["document_id"],
            expected_update_stamp=value["update_stamp"],lease_id=self.args.lease_id)
        require(saved["api_saved"] is True and saved["save_errors"]==saved["save_warnings"]==0
                and not saved["document"]["modified"] and path.is_file() and path.stat().st_size>=512
                and path.samefile(saved["document"]["path"]),"save did not fully succeed")
        return dict(path=str(path),sha256=digest(path))

    def reopen(self):
        args=self.args
        require(args.input.is_absolute() and digest(args.input)==args.input_sha256,"input digest mismatch")
        require(self.call("empty","document.list")["count"]==0,"reader host must be empty")
        opened=self.call("open","document.open",dict(path=str(args.input),read_only=True,mode="resolved"))
        doc,mode=opened["document"],opened["open_mode"]
        require(opened["api_errors"]==opened["api_warnings"]==0 and mode["actual_read_only"] is True
                and mode["view_only"] is False and mode["actual"]=="resolved" and mode["matches_request"] is True
                and not doc["modified"] and args.input.samefile(doc["path"]),"reader open differs")
        value=self.inspect(doc["document_id"])
        self.call("close","document.close",document_id=doc["document_id"],expected_update_stamp=value["update_stamp"])
        require(self.call("empty-after","document.list")["count"]==0 and digest(args.input)==args.input_sha256,
                "reader changed file or left a document")
        return value


def parser():
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("--execute-approved-native",action="store_true")
    p.add_argument("--expected-head",required=True)
    p.add_argument("--endpoint",required=True)
    p.add_argument("--session-id",required=True)
    p.add_argument("--route",choices=("cli","sdk","mcp"),required=True)
    p.add_argument("--phase",choices=("create","inspect","reopen"),required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--document-id")
    p.add_argument("--lease-id")
    p.add_argument("--feature-id")
    p.add_argument("--thickness-mm",type=int,choices=(10,25),required=True)
    p.add_argument("--save-as",type=Path)
    p.add_argument("--input",type=Path)
    p.add_argument("--input-sha256")
    return p


def main(argv=None):
    args=parser().parse_args(argv)
    require(args.execute_approved_native and sys.platform=="win32","only coordinator-approved native Windows execution")
    root=Path(__file__).resolve().parents[2]
    checkout=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()
    require(checkout==args.expected_head and len(checkout)==40,"checkout SHA mismatch")
    require(not subprocess.check_output(["git","status","--porcelain","--","src/swcli","scripts/ci"],cwd=root),"execution sources dirty")
    import swcli
    require(Path(swcli.__file__).resolve().is_relative_to(root/"src"),"installed code is not this exact editable checkout")
    require(args.output.is_absolute() and not args.output.exists(),"fresh absolute evidence directory required")
    if args.phase=="create":require(args.document_id and args.lease_id and args.thickness_mm==10,"create needs stock/lease/10 mm")
    elif args.phase=="inspect":require(args.document_id and args.feature_id,"same-session inspection requires exact prior feature handle")
    else:require(args.input and args.input_sha256 and not args.save_as,"reader requires saved file and digest")
    if args.save_as:require(args.lease_id,"explicit save requires coordinator lease")
    args.output.mkdir(parents=True)
    report=dict(candidate_sha=checkout,route=args.route,phase=args.phase,acceptance_complete=False,
                ownership_and_exit="external coordinator evidence required",native_acceptance="pending")
    try:
        probe=Probe(args)
        result=probe.create() if args.phase=="create" else probe.reopen() if args.phase=="reopen" else probe.inspect(args.document_id,args.feature_id)
        report["observation"]=result
        if args.save_as:report["saved"]=probe.save(result)
        report["phase_passed"]=True
        return 0
    except BaseException as exc:
        report.update(phase_passed=False,first_error=dict(type=type(exc).__name__,message=str(exc)),
                      recovery="do not retry; coordinator retains native model and owns cleanup")
        return 1
    finally:
        durable(args.output/"summary.json",report)


if __name__=="__main__":
    raise SystemExit(main())
