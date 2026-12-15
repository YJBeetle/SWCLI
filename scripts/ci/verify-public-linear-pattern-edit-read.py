"""A12 fresh reader; original role references, actual read-only mode, no writes."""
import argparse
import importlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from gate_support.assembly_target_public_plan import digest, require
from gate_support.linear_pattern_edit_gate import writer_manifest, write_once
from gate_support.public_linear_pitches import snapshot


def read_case(folder,item,command):
    route=item["route"]
    def cli(label,*args,**kw): return command(route+"-"+label,*args,**kw)
    part=folder/(route+"-after.SLDPRT")
    require(digest(part) == item["after_sha256"],"part changed before reopen")
    opened=cli("open","document","open",str(part),"--mode","resolved","--read-only")
    doc,mode=opened["document"],opened["open_mode"]
    target=["--document",doc["document_id"]];closing=False;lease=None
    try:
        require(mode["actual"] == "resolved" and mode["actual_read_only"] is True and mode["view_only"] is False
                and mode["matches_request"] is True and opened["api_errors"] == opened["api_warnings"] == 0
                and not doc["modified"] and part.samefile(doc["path"]),"not a clean real read-only reopen")
        cli("old-handle","feature","linear-pattern-inspect",item["writer_feature_id"],*target,expected=1)
        # No feature-list name lookup: resolve the original reference, then native
        # full-tree membership and all three role identities, then issue new ID.
        lease=cli("lease","document","lease","acquire",*target,"--ttl-seconds","600")["lease"]["lease_id"]
        result=cli("native","feature","linear-pattern-verify-axis","--references",json.dumps(item["references"]),
                   *target,"--lease",lease,"--if-update-stamp",str(doc["update_stamp"]))
        require(result["feature_id"] != item["writer_feature_id"] and result["document"] == dict(doc,update_stamp=doc["update_stamp"]+2)
                and result["modification_may_have_happened"] is True and result["axis_access"]["released"] is True,
                "reader identity or axis access mismatch")
        doc=result["document"]
        current=result["snapshot"];written=item["snapshot"]
        for key in ("configuration","definition","geometry","tree","identity"):
            require(current[key] == written[key],"reader native snapshot differs: "+key)
        require(current["references"] == item["references"],"reader did not resolve original reference bytes")
        names={r["native_type"]:r["name"] for r in current["tree"] if r["native_type"] in ("Cut","LPattern")}
        measured=snapshot(cli,"geometry",target,doc,names["Cut"],names["LPattern"],10)
        health=cli("health","document","diagnose",*target)
        require(health["diagnostics"]["healthy"] is True and not health["diagnostics"]["truncated"]
                and health["needs_rebuild"] == 0 and health["document"] == doc,"reader unhealthy/dirty")
        closing=True
        require(cli("close","document","close",*target,"--lease",lease)["closed"] and cli("empty","document","list")["count"] == 0
                and digest(part) == item["after_sha256"],"reader did not close or changed saved bytes")
        return dict(route=route,sha256=item["after_sha256"],snapshot=current,independent_geometry=measured)
    finally:
        if not closing:
            try: cli("failure-close","document","close",*target,*(["--lease",lease] if lease else []))
            except Exception as exc: print("A12 reader cleanup: "+str(exc),file=sys.stderr)


def scenario(folder,root,endpoint,session,cli):
    writer=writer_manifest(folder,session)
    admitted=json.loads((root/"admitted.json").read_bytes())
    require(admitted["daemon_pid"] != writer["daemon_pid"]
            and admitted["cad_identity"]["pid"] != writer["cad_identity"]["pid"], "writer processes were reused")
    require(cli("catalog-before","document","list")["count"] == 0,"initial documents")
    write_once(root/"writer-source.json",dict(folder=str(folder),report_sha256=digest(folder/"report.json"),
                                             session=writer["session"],cad_identity=writer["cad_identity"],daemon_pid=writer["daemon_pid"]))
    cases=[read_case(folder,item,cli) for item in writer["business"]["cases"]]
    events=[json.loads(line) for line in (root/"daemon.stderr").read_bytes().splitlines() if b"swcli.native-call" in line]
    for event in events:
        require(not any(s in event["call"].lower() for s in (".set", "modifydefinition", "createfeature", "delete", "editrebuild", "saveas")),
                "reader attempted a mutation")
    return dict(cases=cases,native_acceptance="candidate-evidence-review-required")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--writer",required=True,type=Path)
    args=parser.parse_args()
    require(sys.platform == "win32","Windows-only native gate")
    writer_manifest(args.writer.resolve(), "preflight-before-reader-start")
    def run(root,endpoint,session,cli): return scenario(args.writer.resolve(),root,endpoint,session,cli)
    raise SystemExit(importlib.import_module("verify-cli-batch").run_host(args.output,run,"a12-reader"))
