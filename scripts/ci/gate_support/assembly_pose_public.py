"""Generated-only installed-wheel pose trial. No user files or motion arguments."""
import json
import uuid

from .assembly_mate_creation_public import _command, _close_source_after
from .assembly_mate_mutation_public import _save_as, _saved
from .assembly_target_public_plan import digest, durable, require

CASE = "pose-cylinder"
REOPEN_CASE = "pose-cylinder-reopen"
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


def _rebind(run, doc, source, part, baseline, before):
    lease = _command(run, "old-lease", ["document","lease","acquire","--ttl-seconds","600"],
                     "document.lease.acquire", dict(ttl_seconds=600), doc=doc)["lease"]["lease_id"]
    active, = [item for item in run.cli("old-active", ["document","list"], operation="document.list")["documents"]
               if item["document_id"] == doc["document_id"] and item["active"]]
    old = _command(run,"old-preview",["assembly","pose","preview","--target",TARGET],PREVIEW,
                   dict(target=TARGET),doc=active,stamp=active["update_stamp"],lease=lease)
    _match(old["transform"], FINAL)
    _command(run,"old-release",["document","lease","release",lease],"document.lease.release",{},lease=lease)
    run.close("baseline-close", active)
    _close_source_after(run,"baseline",source)
    run.catalog("baseline-empty", ())
    require(before == [digest(part), digest(baseline)], "generated files changed while closing")
    pair = []
    for label, file, readonly in (("writer-source",part,True), ("writer-assembly",baseline,False)):
        argv = ["document","open",str(file),"--mode","resolved"] + (["--read-only"] if readonly else [])
        result = _command(run,label,argv,"document.open",
                          dict(path=str(file),read_only=readonly,configuration="",mode="resolved"))
        _opened(result, readonly, str(file))
        pair.append(result["document"])
    require(len({item["document_id"] for item in (source,doc,*pair)}) == 4
            and before == [digest(part),digest(baseline)], "writer identity or files differ")
    return pair[0], pair[1], old["snapshot_id"]


def _opened(value, readonly, path):
    mode, doc = value["open_mode"], value["document"]
    require(value["api_errors"] == 0 and doc["path"].casefold() == path.casefold()
            and mode["actual"] == "resolved" and mode["actual_read_only"] is value["read_only"] is readonly
            and doc["active"] is True and doc["modified"] is mode["view_only"] is False
            and doc["type"] == (1 if readonly else 2), "wrong writer open")
    if not readonly:
        require(mode["resolved_count"] == 2 and mode["suppressed_count"] == mode["lightweight_count"] == 0,
                "writer assembly unresolved")


def run(run, *, reopen=False):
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
    if reopen:
        source, doc, closed_ticket = _rebind(run,doc,source,part,baseline,before)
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
                        lease=lease,expected=int(label in NEGATIVE or label == "closed-ticket"))

    if reopen:
        refusal = command("closed-ticket", token=closed_ticket)
        request_id = run.report["requests"]["closed-ticket"]
        response = json.loads((run.output/"wire"/request_id/"response.bin").read_bytes())
        _check_refusal("closed-ticket", request_id, response, refusal, "AssemblyTargetStale")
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


def _native_events(path):
    for line in path.read_bytes().splitlines():
        if b"swcli.native-call" in line:
            row = json.loads(line)
            require(row.get("event") == "swcli.native-call", "malformed native trace")
            yield row


def _wire_operations(parent, labels):
    operations = {}
    for rid, label in labels.items():
        if label in ("host-identity", "daemon-stop"):
            continue
        wire = parent/"wire"/rid
        route = json.loads((wire/"receipt.json").read_bytes())
        request = json.loads((wire/"request.bin").read_bytes())
        intent = json.loads((parent/label/"intent.json").read_bytes())
        require(request["request_id"] == route["request_id"] == intent["request_id"] == rid
                and request["operation"] == route["operation"] == intent["operation"]
                and request["session_id"] == route["session_id"] == "assembly-mate-public"
                and route["forward_attempts"] == 1 and route["request_sha256"] == digest(wire/"request.bin")
                and route["response_sha256"] == digest(wire/"response.bin"),
                "native operation wire binding differs: " + label)
        operations[rid] = request["operation"]
    return operations


def audit_trace(parent, report):
    # Each request owns a fresh sequence space. The outer operation is 0.
    # Validate complete nesting before projecting the write boundaries.
    labels = {rid: label for label, rid in report["requests"].items()}
    require(len(labels) == len(report["requests"]), "duplicate request ID")
    operations = _wire_operations(parent, labels)
    stack, seen, boundaries = [], set(), []
    pid = None
    reopening = report.get("case") == REOPEN_CASE
    prior_resolutions = {}
    timeline = []
    setter, save, rebuild = "IComponent2.Transform2.set", "IModelDocExtension.SaveAs3", "EditRebuild3"
    for offset, row in enumerate(_native_events(parent/"daemon.stderr")):
        worker, request, operation = row["worker_pid"], row["request_id"], row["operation"]
        seq, stage, name, phase = row["sequence"], row["stage"], row["call"], row["phase"]
        if pid is None:
            pid = worker
        require(type(worker) is int and worker == pid and pid > 0 and request in labels
                and type(seq) is int and seq >= 0, "invalid native worker, request or sequence")
        require(request in operations and operation == operations[request], "native operation differs from wire")
        label = labels[request]
        key = request, operation, seq, stage, name
        if phase == "begin":
            if not stack:
                require(seq == 0 and stage == "operation" and name == operation
                        and request not in seen, "invalid native operation start")
                seen.add(request)
                timeline.append(label)
                next_seq = 0
            else:
                require(stage != "operation" and key[:2] == stack[0][:2], "cross-request native call")
            require(seq == next_seq, "duplicate or missing native sequence")
            next_seq += 1
            if stage == "component-pose-prior" and name == "IModelDocExtension.GetObjectByPersistReference3":
                require(not any(b[3] == setter for b in boundaries), "prior identity checked too late")
                prior_resolutions[label] = prior_resolutions.get(label, 0) + 1
            stack.append(key)
        else:
            require(stack and stack.pop() == key, "unpaired or crossed native trace")
            require(phase == "end" or (phase == "error" and seq == 0 and (label in NEGATIVE or reopening and label == "closed-ticket")),
                    "unexpected native error")
        if name in (setter, save, rebuild):
            boundaries.append((label, operation, stage, name, phase, offset))

    require(not stack and seen == operations.keys(), "incomplete native request trace")
    # The extrude has its own rebuild. During the move, mates.read wraps a
    # single _com_value read. Both spans must be present, nested and distinct.
    expected = []

    def span(label, op, stage, name):
        expected.extend((label, op, stage, name, phase) for phase in ("begin", "end"))

    span("extrude", "feature.extrude", "read", rebuild)
    for label in ("part-save", "baseline-save"):
        span(label, "document.save-as", "native-save-as", save)
    span("move", MOVE, "component-pose", setter)
    expected.extend(("move", MOVE, stage, rebuild, phase) for stage, phase in (
        ("assembly-mates", "begin"), ("read", "begin"), ("read", "end"), ("assembly-mates", "end")))
    span("moved-save", "document.save-as", "native-save-as", save)
    require([entry[:-1] for entry in boundaries] == expected, "unexpected pose write or rebuild trace")
    offsets = [entry[-1] for entry in boundaries if entry[0] == "move" and entry[3] == rebuild]
    require(offsets == list(range(offsets[0], offsets[0] + 4)), "expected direct nested rebuild read")
    if reopening:
        require(prior_resolutions == {key:8 for key in ("sdk","mcp","preview","move")},
                "missing prior reference resolution on reopened assembly")
        order = ["baseline-save","old-lease","old-preview","old-release","baseline-close","baseline-empty",
                 "writer-source","writer-assembly","lease","closed-ticket","sdk","mcp","preview","move",
                 "moved-save","close-moved","reader-source","reader-assembly","reader-targets","reader-mates"]
        require([label for label in timeline if label in order] == order, "unexpected rebind sequence")
    return dict(setters=1, saves=3)


def _same_json(left, right):
    # Plain Python equality would also accept 0/1 for false/true.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


def _check_refusal(label, rid, response, value, code):
    operation = PREVIEW if label == "pose-fixed" else MOVE
    error = response["error"]
    require(response["request_id"] == rid and response["success"] is False
            and error["code"] == code and not response.get("replayed", False),
            "unexpected control refusal: " + label)
    # Reconstruct the exact typed CLI projection independently of the product.
    fault = dict(type=code, message=error["message"])
    expected = dict(ok=False, action=operation, error=fault)
    if operation == MOVE:
        expected.update(mutation=dict(attempted=False, may_have_changed=False, native_succeeded=False),
                        cleanup_errors=[])
        require(_same_json(response.get("result"), expected), "pose refusal mutation or error differs: " + label)
    else:
        require("result" not in response, "unexpected fixed-target mutation result")
    require(_same_json(value, dict(expected, request_id=rid)), "pose CLI refusal differs from wire: " + label)


def _check_mcp(present, raw):
    content = present.get("content")
    require(present["isError"] is False and _same_json(present["structuredContent"], raw)
            and isinstance(content, list) and len(content) == 1 and content[0].get("type") == "text"
            and isinstance(content[0].get("text"), str), "MCP reply differs")
    try:
        text = json.loads(content[0]["text"])
    except ValueError as exc:
        raise RuntimeError("invalid MCP text response") from exc
    require(_same_json(text, raw), "MCP text differs from wire")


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
            _check_mcp(present, raw)
        _match(raw["result"]["transform"], FINAL)
        tokens.append(raw["result"]["snapshot_id"])
    for label, code in zip(NEGATIVE, ("DocumentUpdateConflict", "AssemblyTargetStale",
                                      "AssemblyTargetsUnavailable", "AssemblyTargetStale")):
        refused = result(label)
        rid = report["requests"][label]
        response = json.loads((parent/"wire"/rid/"response.bin").read_bytes())
        _check_refusal(label, rid, response, refused, code)
    preview, changed = result("preview"), result("move")
    require(len(set([*tokens, preview["snapshot_id"]])) == 3 and preview["snapshot_id"] == changed["snapshot_id"]
            and changed["update_stamp"] > preview["update_stamp"] and all(changed["mutation"].values())
            and changed["document"]["modified"] is True, "move receipt differs")
    _match(changed["transform"], FINAL)
    _match(preview["transform"], FINAL)
    lease = result("lease")["lease"]["lease_id"]
    doc = result("new-assembly")["document"]["document_id"]
    if report.get("case") == REOPEN_CASE:
        old = result("old-preview")
        _match(old["transform"], FINAL)
        old_lease = result("old-lease")["lease"]["lease_id"]
        close = result("baseline-close")
        baseline = result("baseline-save")["document"]
        source = result("writer-source")
        opened = result("writer-assembly")
        _opened(source, True, result("part-save")["document"]["path"])
        _opened(opened, False, baseline["path"])
        reopened = opened["document"]["document_id"]
        require(len({doc, reopened, result("source")["document"]["document_id"],
                     source["document"]["document_id"]}) == 4 and old_lease != lease
                and doc == baseline["document_id"] == old["document"]["document_id"] == close["document"]["document_id"]
                and close["closed"] is True and close["discard"] is False and close["document"]["modified"] is False
                and result("baseline-empty")["documents"] == []
                and opened["document"]["update_stamp"] == preview["update_stamp"]
                and old["snapshot_id"] not in [*tokens,preview["snapshot_id"]], "rebind receipt differs")
        def bind(label, operation, params, document=None, stamp=None, lease_id=None):
            wire = parent/"wire"/report["requests"][label]/"request.bin"
            submitted = json.loads(wire.read_bytes())
            require(submitted["operation"] == operation and _same_json(submitted["parameters"], params)
                    and submitted.get("document_id") == document and submitted.get("lease_id") == lease_id
                    and submitted.get("expected_update_stamp") == stamp, "wrong rebind request: " + label)

        bind("old-lease", "document.lease.acquire", dict(ttl_seconds=600), doc)
        bind("old-preview", PREVIEW, dict(target=TARGET), doc, old["update_stamp"], old_lease)
        bind("old-release", "document.lease.release", {}, lease_id=old_lease)
        bind("baseline-close", "document.close", dict(discard=False), doc)
        bind("baseline-empty", "document.list", {})
        for label, item, ro in (("writer-source",source,True),("writer-assembly",opened,False)):
            bind(label, "document.open", dict(path=item["document"]["path"], mode="resolved",
                                               read_only=ro, configuration=""))
        bind("lease", "document.lease.acquire", dict(ttl_seconds=600), reopened)
        bind("moved-save", "document.save-as", dict(output=result("moved-save")["output"]),
             reopened, changed["update_stamp"], lease)
        require(result("moved-save")["document"]["document_id"] == reopened
                and result("reader-assembly")["document"]["document_id"] not in (doc, reopened)
                and result("reader-assembly")["document"]["path"] == result("moved-save")["output"],
                "final reader differs")
        rid = report["requests"]["closed-ticket"]
        wire = parent/"wire"/rid
        request = json.loads((wire/"request.bin").read_bytes())
        require(request["operation"] == MOVE and request["document_id"] == reopened and request["lease_id"] == lease
                and request["expected_update_stamp"] == preview["update_stamp"]
                and request["parameters"] == dict(target=TARGET, snapshot_id=old["snapshot_id"]),
                "old ticket not exercised against the new document")
        _check_refusal("closed-ticket", rid, json.loads((wire/"response.bin").read_bytes()),
                       result("closed-ticket"), "AssemblyTargetStale")
        doc = reopened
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
