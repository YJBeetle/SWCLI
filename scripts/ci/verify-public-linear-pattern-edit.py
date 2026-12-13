"""A12 Windows writer. Run only under separately authorized native scheduling.

New RUNNER_TEMP output required; emits immutable checkpoints. Does not modify
workflows, dispatch CI, rebind a stale fixture, retry an edit or delete/recreate.
"""
import argparse
import importlib
import json
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.assembly_target_public_plan import digest, require
from gate_support.linear_pattern_edit_gate import EDIT, ROUTES, trace, write_once
from gate_support.public_linear_pitches import edges, snapshot
from swcli.result_schemas import validate_operation_result

public = importlib.import_module("verify-public-next")


def edit(client, route, feature, document, lease):
    label=route+"-edit"
    context=dict(document_id=document["document_id"],expected_update_stamp=document["update_stamp"],lease_id=lease)
    params=dict(feature_id=feature,pitch_mm=10)
    if route == "cli":
        result=client.cli(label,"feature","linear-pattern-set-pitch",feature,"--pitch-mm","10",
                          "--document",context["document_id"],"--if-update-stamp",str(context["expected_update_stamp"]),"--lease",lease)
        rid=result["request_id"]
    else:
        rid=str(uuid.uuid4())
        args=dict(operation=EDIT,parameters=params,request_id=rid,session_id=client.session,**context)
        write_once(client.root/(label+".intent.json"),args)
        if route == "sdk":
            body=dict(client.client.feature.linear_pattern_set_pitch(**params,**context,request_id=rid).raw)
        else:
            body,presentation=client.stdio.call("execute",args)
            write_once(client.root/(label+".mcp.json"),presentation)
        write_once(client.root/(label+".json"),body)
        require(body["success"] is True and not body.get("replayed") and body["request_id"] == rid, "failed/replayed edit")
        result=body["result"]
    validate_operation_result(EDIT,{k:v for k,v in result.items() if k != "request_id"})
    require(result["ok"] is True and not result.get("warnings") and result["feature_id"] == feature
            and result["document"]["document_id"] == document["document_id"]
            and result["session_id"] == client.session and result["pitch_mm"] == 10,
            "edit result target mismatch")
    return result,rid


def write_case(client, route):
    def cli(label,*args,**kw): return client.cli(route+"-"+label,*args,**kw)
    created=cli("create","document","create","--type","part")["document"]
    target=["--document",created["document_id"]]
    closing=False;pending=target.copy()
    try:
        lease=cli("lease","document","lease","acquire",*target,"--ttl-seconds","600")["lease"]["lease_id"]
        pending += ["--lease",lease]
        def change(label,state,*args):
            r=cli(label,*args,*pending,"--if-update-stamp",str(state["update_stamp"]))
            require(r["geometry_verification"]["passed"] is True, "fixture creation geometry failed")
            return r
        rect=change("rectangle",created,"sketch","rectangle","--plane","front","--width-mm","60","--height-mm","30","--center-x-mm","0","--center-y-mm","0")
        boss=change("boss",rect["document"],"feature","extrude",rect["sketch"]["sketch_id"],"--depth-mm","10")
        circle=change("circle",boss["document"],"sketch","circle","--plane","front","--radius-mm","2","--center-x-mm","0","--center-y-mm","0")
        cut=change("cut",circle["document"],"feature","cut-extrude",circle["sketch"]["sketch_id"],"--depth-mm","4")
        listed=cli("edges","entity","list","--kind","edge",*target)
        old_edge=edges(listed["entities"],15)
        pattern=cli("pattern","feature","linear-pattern",cut["feature"]["feature_id"],old_edge,"--pitch-mm","8","--total-instances","3",
                    *pending,"--if-update-stamp",str(cut["document"]["update_stamp"]))
        fid=pattern["feature"]["feature_id"]
        observed=cli("before-native","feature","linear-pattern-inspect",fid,*target)
        state=observed["document"]; stamp=state["update_stamp"]
        refs=observed["snapshot"]["references"]
        require(stamp == pattern["document"]["update_stamp"],"observation advanced creation stamp")
        # Save the real baseline first. Unknown save/stamp effects stop rather than re-arm authority.
        def save(label,state):
            path=client.root/(route+"-"+label+".SLDPRT")
            r=cli("save-"+label,"document","save-as",str(path),*pending,"--if-update-stamp",str(state["update_stamp"]))
            require(r["api_saved"] is True and r["save_errors"] == r["save_warnings"] == 0
                    and not r.get("warnings") and not r["document"]["modified"] and path.samefile(r["document"]["path"]),"save failed")
            return r["document"],digest(path)
        state,before_sha=save("before",state)
        require(state["update_stamp"] == stamp,"baseline save changed stamp; do not silently refresh binding")
        baseline=snapshot(cli,"baseline",target,state,cut["feature"]["name"],pattern["feature"]["name"],8)
        for name,feature,pitch,cas,token,code in (
            ("stale",fid,10,stamp+1,lease,"DocumentUpdateConflict"),
            ("pitch9",fid,9,stamp,lease,"ValueError"),
            ("seed-not-pattern",cut["feature"]["feature_id"],10,stamp,lease,"DocumentUpdateConflict"),
            ("wrong-lease",fid,10,stamp,"l-000000000000",None),
        ):
            refusal=cli(name,"feature","linear-pattern-set-pitch",feature,"--pitch-mm",str(pitch),*target,
                        "--lease",token,"--if-update-stamp",str(cas),expected=1)
            if code: require(refusal["error"]["type"] == code,"unexpected refusal")
            require(cli(name+"-state","document","inspect",*target)["document"] == state,"refusal changed document")
        require(snapshot(cli,"after-refusals",target,state,cut["feature"]["name"],pattern["feature"]["name"],8) == baseline,
                "refusal changed fixture geometry")
        result,rid=edit(client,route,fid,state,lease)
        current=result["document"]
        require(current["update_stamp"] != stamp,"edit did not advance native stamp")
        after=cli("after-native","feature","linear-pattern-inspect",fid,"--references",json.dumps(refs),*target)
        # Capture bytes may change while still resolving the same native objects.
        # Resolve the ORIGINAL bytes; do not require a new capture to equal them.
        require({k:v for k,v in after["snapshot"].items() if k != "references"}
                == {k:v for k,v in result["after"].items() if k != "references"},"fresh post-edit observation differs")
        repeat=cli("repeat","feature","linear-pattern-set-pitch",fid,"--pitch-mm","10",*pending,
                   "--if-update-stamp",str(current["update_stamp"]),expected=1)
        require(repeat["error"]["type"] == "DocumentUpdateConflict","fresh-stamp second edit accepted")
        cli("stale-edge","entity","inspect",old_edge,"--kind","edge",*target,expected=1)
        require(cli("after-repeat-state","document","inspect",*target)["document"] == current,"repeat changed state")
        observed=snapshot(cli,"after-geometry",target,current,cut["feature"]["name"],pattern["feature"]["name"],10)
        current,after_sha=save("after",current)
        closing=True
        require(cli("close","document","close",*pending)["closed"] and cli("empty","document","list")["count"] == 0,"close failed")
        item=dict(route=route,before_sha256=before_sha,after_sha256=after_sha,edit_request_id=rid,
                  writer_feature_id=fid,references=refs,snapshot=result["after"],independent_geometry=observed)
        write_once(client.root/(route+"-checkpoint.json"),item)
        return item
    finally:
        if not closing:
            try: cli("failure-close","document","close",*pending,"--discard")
            except Exception as exc: print("A12 writer cleanup: "+str(exc),file=sys.stderr)


def scenario(root,endpoint,session,cli):
    require(cli("catalog-before","document","list")["count"] == 0,"initial documents")
    client=public.Clients(root,endpoint,session,cli)
    try:
        cases=[write_case(client,route) for route in ROUTES]
        return dict(cases=cases,native=trace(root,cases),native_acceptance="candidate-evidence-review-required")
    finally:
        first=sys.exc_info()[1]
        try:
            try: client.stdio.close()
            finally: write_once(root/"mcp-info.json",client.stdio.info)
        except Exception as exc:
            if first is None: raise
            print("MCP cleanup: "+str(exc),file=sys.stderr)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    require(sys.platform == "win32","Windows-only native gate; do not run on another host")
    raise SystemExit(importlib.import_module("verify-cli-batch").run_host(args.output,scenario,"a12-writer"))
