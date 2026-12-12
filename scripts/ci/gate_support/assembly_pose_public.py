"""Generated-only installed-wheel pose trial. No user files or motion arguments."""
import json
import uuid

from .assembly_mate_creation_public import _command, _close_source_after
from .assembly_mate_mutation_public import _save_as, _saved
from .assembly_target_public_plan import digest, durable, require

CASE = "pose-cylinder"
PREVIEW = "assembly.pose.preview"
MOVE = "assembly.pose.move"
RECIPE = dict(radius_mm=4, depth_mm=10, centers_z_mm=[0, 30], root_delta_mm=[5, -2, 1], turn_z_deg=90)
TARGET = "cylinder-2"
ANCHOR = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, -.005, 1, 0, 0, 0)
FINAL = (0, 1, 0, -1, 0, 0, 0, 0, 1, .005, -.002, .026, 1, 0, 0, 0)
NEGATIVE = ("wrong-stamp", "stale-snapshot", "pose-fixed", "pose-replay")


def _match(actual, expected):
    require(len(actual) == 16 and all(type(a) in (int, float) and abs(a-b) <= 1e-10
                                     for a, b in zip(actual, expected)), "pose differs")


def _preview(run, transport, doc, lease):
    from swcli.sdk import Client
    from gate_support.unit_public_transports import MCPStdio

    request_id = str(uuid.uuid4())
    context = dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"], lease_id=lease)
    params = dict(target=TARGET)
    directory = run.output/transport
    directory.mkdir()
    durable(directory/"intent.json", dict(transport=transport, operation=PREVIEW, request_id=request_id, **context))
    run.report["requests"][transport] = request_id
    run.planned[request_id] = (PREVIEW, dict(parameters=params, **context))
    if transport == "sdk":
        client = Client(endpoint=run.proxy.endpoint, session_id="assembly-mate-public",
                        timeout_seconds=min(600, run.remaining()))
        raw = dict(client.assembly.pose.preview(request_id=request_id, **params, **context).raw)
    else:
        run.mcp = MCPStdio(run.proxy.endpoint, "assembly-mate-public", run.output)
        raw, presentation = run.mcp.call("execute", dict(operation=PREVIEW, parameters=params,
                                                         request_id=request_id, **context))
        durable(directory/"presentation.json", presentation)
    durable(directory/"response.json", raw)
    require(raw["success"] is True and raw["request_id"] == request_id, "frontend preview failed")
    _match(raw["result"]["transform"], FINAL)
    return raw["result"]["snapshot_id"]


def run(run):
    work = run.output/"work"
    work.mkdir()
    require(work.resolve().parent == run.output.resolve() == run.args.output.resolve()/"parent",
            "unexpected generated directory")
    part, baseline, moved = [work/name for name in ("cylinder.SLDPRT", "before.SLDASM", "moved.SLDASM")]
    run.catalog("empty-catalog", ())
    doc = _command(run, "new-part", ["document","create","--type","part"], "document.create",
                   dict(type="part"))["document"]
    circle = _command(run, "circle", ["sketch","circle","--plane","front","--radius-mm","4"],
                      "sketch.circle", dict(plane="front",radius_mm=4,center_x_mm=0,center_y_mm=0), doc=doc)
    sketch = circle["sketch"]["sketch_id"]
    _command(run, "extrude", ["feature","extrude",sketch,"--depth-mm","10"], "feature.extrude",
             dict(sketch_id=sketch, depth_mm=10, reverse=False, merge=True), doc=doc)
    _save_as(run, "part-save", doc, part)
    run.close("part-close", doc)
    part.chmod(0o444)
    source = _command(run, "source", ["document","open",str(part),"--read-only","--mode","resolved"],
                      "document.open", dict(path=str(part), read_only=True, mode="resolved", configuration=""))["document"]
    doc = _command(run, "new-assembly", ["document","create","--type","assembly"], "document.create",
                   dict(type="assembly"))["document"]
    names = []
    for index, z in enumerate((0,30)):
        added = _command(run, f"insert-{index}", ["assembly","add-component",str(part),"--z-mm",str(z)],
                         "assembly.add-component", dict(path=str(part),configuration="",x_mm=0,y_mm=0,z_mm=z), doc=doc)
        names.append(added["component"]["name"])
    require(names == ["cylinder-1", TARGET], "unexpected instance names")
    _save_as(run, "baseline-save", doc, baseline)
    before = [digest(part), digest(baseline)]
    durable(run.output/"before.json", before)
    lease = _command(run, "lease", ["document","lease","acquire","--ttl-seconds","600"],
                     "document.lease.acquire", dict(ttl_seconds=600), doc=doc)["lease"]["lease_id"]
    doc, = [item for item in run.cli("active", ["document","list"], operation="document.list")["documents"]
            if item["document_id"] == doc["document_id"] and item["active"]]
    stamp = doc["update_stamp"]

    def command(label, target=TARGET, token=None, expected_stamp=stamp):
        argv = ["assembly","pose","move" if token else "preview","--target",target]
        params = dict(target=target)
        if token:
            argv.extend(["--snapshot-id",token])
            params["snapshot_id"] = token
        return _command(run,label,argv,MOVE if token else PREVIEW,params,doc=doc,stamp=expected_stamp,
                        lease=lease,expected=int(label in NEGATIVE))

    command("pose-fixed", names[0])
    old = _preview(run, "sdk", doc, lease)
    _preview(run, "mcp", doc, lease)
    command("stale-snapshot", token=old)
    preview = command("preview")
    _match(preview["transform"], FINAL)
    ticket = preview["snapshot_id"]
    command("wrong-stamp", token=ticket, expected_stamp=stamp+1)
    changed = command("move", token=ticket)
    _match(changed["transform"], FINAL)
    require(changed["update_stamp"] > stamp and changed["document"]["modified"] is True,
            "move did not advance a dirty assembly")
    command("pose-replay", token=ticket, expected_stamp=changed["update_stamp"])
    require(before == [digest(part), digest(baseline)], "move changed original files")
    saved = _command(run,"moved-save",["document","save-as",str(moved)],"document.save-as",
                     dict(output=str(moved)), doc=doc, stamp=changed["update_stamp"],lease=lease)
    _saved(saved)
    after = digest(moved)
    _command(run,"release",["document","lease","release",lease],"document.lease.release",{},lease=lease)
    run.close("close-moved", doc)
    _close_source_after(run,"after-write",source)
    source = run.open("reader-source",part,1)
    reopened = run.open("reader-assembly",moved,2)
    require(reopened["document_id"] != doc["document_id"], "assembly was not reopened")
    census = _command(run,"reader-targets",["assembly","targets","list",*names],"assembly.targets.list",
                      dict(components=names),doc=reopened,stamp=reopened["update_stamp"])["census"]
    check_final(census,run.list_mates("reader-mates",reopened))
    run.close("reader-close",reopened)
    _close_source_after(run,"after-reader",source)
    require(before == [digest(part),digest(baseline)] and after == digest(moved), "files changed after reopen")
    return dict(before=before,after=after)


def check_final(census, listing):
    require(listing["mates"] == [] and census["assembly"]["readonly"] is True
            and census["assembly"]["modified"] is False and census["face_count"] == 6,
            "expected two unmated readonly cylinders")
    anchor, floating = census["components"]
    require(anchor["fixed"] is True and floating["fixed"] is False and floating["name"] == TARGET
            and anchor["name"] == "cylinder-1" and anchor["source_state"] == floating["source_state"]
            and anchor["source_state"]["readonly"] is True, "reopened identities differ")
    _match(anchor["transform"], ANCHOR)
    _match(floating["transform"], FINAL)


def audit_trace(parent, report):
    stages = {"IComponent2.Transform2.set": ["move"], "IModelDocExtension.SaveAs3":
              ["part-save","baseline-save","moved-save"]}
    events = [json.loads(line) for line in (parent/"daemon.stderr").read_bytes().splitlines()
              if line.startswith(b'{"event": "swcli.native-call"')]
    require(events and len({row["worker_pid"] for row in events}) == 1, "expected one STA worker")
    for call, labels in stages.items():
        rows = [row for row in events if row["call"] == call]
        require([(r["request_id"],r["phase"]) for r in rows] ==
                [(report["requests"][label], phase) for label in labels for phase in ("begin","end")],
                "unexpected native attempts: " + call)
    moved = [r for r in events if r["request_id"] == report["requests"]["move"]
             and r["call"] in ("IComponent2.Transform2.set", "EditRebuild3")]
    require([(r["call"],r["phase"]) for r in moved] == [(name, phase) for name in
            ("IComponent2.Transform2.set","EditRebuild3") for phase in ("begin","end")],
            "single setter and rebuild required")
    return dict(setters=1, saves=3)


def audit(parent, report, result):
    work = parent/"work"
    before = [digest(work/name) for name in ("cylinder.SLDPRT","before.SLDASM")]
    after = digest(work/"moved.SLDASM")
    require(before == json.loads((parent/"before.json").read_bytes()) and after != before[1]
            and report["pose"] == dict(before=before,after=after) and report["assembly_write_authorized"] is True,
            "saved artifacts differ")
    for label in ("part-save","baseline-save","moved-save"):
        _saved(result(label))
    require(report["mcp_stdio"]["closed"] is True, "MCP session did not close")
    tokens = []
    for label in ("sdk","mcp"):
        request_id = report["requests"][label]
        wire = parent/"wire"/request_id
        raw, route, request = [json.loads((wire/file).read_bytes()) for file in
                               ("response.bin","receipt.json","request.bin")]
        require(raw["success"] is True and raw["request_id"] == request_id == request["request_id"]
                and raw == json.loads((parent/label/"response.json").read_bytes())
                and route["forward_attempts"] == 1 and route["request_sha256"] == digest(wire/"request.bin")
                and route["response_sha256"] == digest(wire/"response.bin")
                and request["operation"] == PREVIEW and request["parameters"] == dict(target=TARGET),
                "original pose preview wire differs")
        if label == "mcp":
            present = json.loads((parent/label/"presentation.json").read_bytes())
            require(present["structuredContent"] == raw and present["isError"] is False, "MCP reply differs")
        _match(raw["result"]["transform"], FINAL)
        tokens.append(raw["result"]["snapshot_id"])
    for label, code in zip(NEGATIVE, ("DocumentUpdateConflict", "AssemblyTargetStale",
                                      "AssemblyTargetsUnavailable", "AssemblyTargetStale")):
        refused = result(label)
        require(refused["error"]["type"] == code, "unexpected control refusal: " + label)
        if label != "pose-fixed":
            require(refused["mutation"]["attempted"] is False, "invalid move was attempted")
    preview, changed = result("preview"), result("move")
    require(len(set([*tokens, preview["snapshot_id"]])) == 3 and preview["snapshot_id"] == changed["snapshot_id"]
            and changed["update_stamp"] > preview["update_stamp"] and all(changed["mutation"].values())
            and changed["document"]["modified"] is True, "move receipt differs")
    _match(changed["transform"], FINAL)
    _match(preview["transform"], FINAL)
    lease = result("lease")["lease"]["lease_id"]
    doc = result("new-assembly")["document"]["document_id"]
    for label in ("sdk", "mcp", "preview", "move", *NEGATIVE):
        request = json.loads((parent/"wire"/report["requests"][label]/"request.bin").read_bytes())
        expected = dict(target="cylinder-1" if label == "pose-fixed" else TARGET)
        operation = PREVIEW
        if label in ("move", "wrong-stamp", "stale-snapshot", "pose-replay"):
            operation = MOVE
            expected["snapshot_id"] = tokens[0] if label == "stale-snapshot" else preview["snapshot_id"]
        stamp = changed["update_stamp"] if label == "pose-replay" else preview["update_stamp"] + int(label == "wrong-stamp")
        require(request["operation"] == operation and request["parameters"] == expected
                and request["session_id"] == "assembly-mate-public" and request["document_id"] == doc
                and request["lease_id"] == lease and request["expected_update_stamp"] == stamp,
                "public pose request binding differs: " + label)
    check_final(result("reader-targets")["census"], result("reader-mates"))
    return dict(pose=report["pose"], trace=audit_trace(parent, report))
