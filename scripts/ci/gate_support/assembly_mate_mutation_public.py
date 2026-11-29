"""Four independent public edit/delete persistence scenarios on synthetic assemblies."""
from collections import Counter
import json
import math
from pathlib import PureWindowsPath
import shutil

from .assembly_mate_creation_public import CREATE, MUTATION, TARGETS, _close_source_after, _command, same_path
from .assembly_target_public_plan import digest, durable, require

CASES = {f"{operation}-{kind}": (operation, kind) for operation in ("edit", "delete")
         for kind in ("coincident", "concentric")}
SOURCE = "mate-mutation-source.SLDPRT"
ASSEMBLY = "mate-result.SLDASM"
RECIPE = dict(outer_radius_mm=8, depth_mm=10, hole_radius_mm=1.25, hole_centers_x_mm=[-3, 3])
BOUNDARY = dict(attempted=True, native_succeeded=True, may_have_changed=True)


def signature(row):
    return {key: row[key] for key in ("name", "kind", "alignment", "endpoints")}


def _by_kind(rows):
    mapped = {row["kind"]: row for row in rows}
    require(len(mapped) == len(rows), "ambiguous fixture mate kind")
    return mapped


def _save_as(run, label, doc, path):
    receipt = _command(run, label, ["document", "save-as", str(path)], "document.save-as",
                       {"output": str(path)}, doc=doc)
    _saved(receipt)
    require(path.is_file() and not path.is_symlink(), "synthetic file did not materialize")


def _saved(receipt):
    require(receipt["api_saved"] is True and receipt["save_errors"] == receipt["save_warnings"] == 0,
            "native save did not return true/0/0")


def _open_source_after_close(run, label, path):
    result = run.open(label, path, 1)
    require(path.stat().st_file_attributes & 1, "synthetic source disk file is writable")
    return result


def _make_source(run, path):
    part = _command(run, "recipe-part", ["document", "create", "--type", "part"],
                    "document.create", {"type":"part"})["document"]

    def circle(label, radius, x):
        return _command(run, label, ["sketch", "circle", "--plane", "front", "--radius-mm", str(radius),
                                    "--center-x-mm", str(x)], "sketch.circle",
                        dict(plane="front",radius_mm=radius,center_x_mm=x,center_y_mm=0), doc=part)["sketch"]["sketch_id"]

    outer = circle("recipe-outer", RECIPE["outer_radius_mm"], 0)
    _command(run, "recipe-boss", ["feature", "extrude", outer, "--depth-mm", str(RECIPE["depth_mm"])], "feature.extrude",
             dict(sketch_id=outer,depth_mm=RECIPE["depth_mm"],reverse=False,merge=True), doc=part)
    for index, x in enumerate(RECIPE["hole_centers_x_mm"], 1):
        hole = circle(f"recipe-hole-{index}", RECIPE["hole_radius_mm"], x)
        _command(run, f"recipe-cut-{index}", ["feature", "cut-extrude", hole, "--through-all"], "feature.cut-extrude",
                 dict(sketch_id=hole,end_condition="through-all",reverse=False), doc=part)
    _save_as(run, "recipe-part-save", part, path)
    run.close("recipe-part-close", part)
    path.chmod(0o444)


def _setup_assembly(run, source_path, assembly_path):
    doc = _command(run,"recipe-assembly",["document","create","--type","assembly"],
                   "document.create",{"type":"assembly"})["document"]
    for index, p in enumerate(((0,0,0),(30,10,20)), 1):
        operations = ["assembly","add-component",str(source_path)]
        for axis, position in zip("xyz", p):
            operations.extend((f"--{axis}-mm",str(position)))
        _command(run,f"recipe-insert-{index}",operations,"assembly.add-component",
                 dict(path=str(source_path),configuration="",x_mm=p[0],y_mm=p[1],z_mm=p[2]),doc=doc)
    _save_as(run, "recipe-assembly-save", doc, assembly_path)
    catalog = run.cli("recipe-catalog", ["document","list"],operation="document.list")
    selected, = [row for row in catalog["documents"] if same_path(row["path"], assembly_path)]
    require(selected["active"] is True and selected["modified"] is False, "saved recipe assembly is not clean and active")
    return selected


def _is_hole(face, x):
    geometry = face["geometry"]["surface_geometry"]["cylinder"]
    point = geometry["axis_point_mm"]
    return (math.isclose(geometry["radius_mm"], RECIPE["hole_radius_mm"], abs_tol=1e-8)
            and math.isclose(point[0], x, abs_tol=1e-8) and math.isclose(point[1], 0, abs_tol=1e-8)
            and math.isclose(abs(geometry["axis_direction"][2]), 1, abs_tol=1e-10))


def _target_faces(census, source, kind, replacement):
    components = census["components"]
    require([c["fixed"] for c in components] == [True,False], "synthetic fixed/floating pair differs")
    indices = []
    for index, c in enumerate(components):
        state = c["source_state"]
        require(same_path(state["path"], source) and state["readonly"] is True
                and state["modified"] is state["view_only"] is False, "actual source is not the synthetic readonly part")
        faces = c["faces"]
        require(len(faces) == 5, "expected two planes and three cylinders in one synthetic solid")
        if kind == "coincident":
            plane = [f for f in faces if f["geometry"]["surface_kind"] == "plane"]
            target = RECIPE["depth_mm"] if replacement else 0
            matches = [f for f in plane if math.isclose(
                abs(f["geometry"]["surface_geometry"]["plane"]["point_mm"][2]),target,abs_tol=1e-8)]
        else:
            cylinders = [f for f in faces if f["geometry"]["surface_kind"] == "cylinder"]
            x = RECIPE["hole_centers_x_mm"][int(replacement and index == 1)]
            matches = [f for f in cylinders if _is_hole(f, x)]
        require(len(matches)==1 and matches[0]["exact_native_owner"] is True, "synthetic analytic face is ambiguous")
        indices.append(matches[0]["index"])
    return indices


def _target_request(run, label, doc, lease):
    return _command(run,label,["assembly","mates","targets"],TARGETS,{},
                    doc=doc,lease=lease,stamp=doc["update_stamp"])


def _apply(run, label, operation, doc, lease, snapshot, *, kind=None, mate_id=None, indices=None, stamp=None, expected=0):
    args = ["assembly","mates",operation,kind if operation=="create" else mate_id,"--snapshot-id",snapshot]
    payload = {"snapshot_id":snapshot, **({"kind":kind} if operation=="create" else {"mate_id":mate_id})}
    if operation != "delete":
        for name,face in zip(("fixed_face_index","floating_face_index"),indices):
            args.extend(("--"+name.replace("_","-"),str(face)))
            payload[name]=face
    return _command(run,label,args,"assembly.mates."+operation,payload,doc=doc,lease=lease,
                    stamp=doc["update_stamp"] if stamp is None else stamp,expected=expected)


def _save(run, label, doc, lease, stamp):
    saved = _command(run,label,["document","save"],"document.save",{},doc=doc,lease=lease,stamp=stamp)
    _saved(saved)
    require(saved["document_after"]["modified"] is False, "explicit Save3 left a dirty assembly")
    return dict(doc, update_stamp=saved["document_after"]["update_stamp"], modified=False)


def run(run, unused_fixture):
    operation, kind = CASES[run.args.case]
    require(run.args.output.resolve()/"parent" == run.output.resolve(), "working files are outside the admitted ticket")
    work = run.output/"work"
    work.mkdir()
    require(work.resolve().parent == run.output.resolve(), "working directory is outside the ticket")
    source_path, assembly_path = work/SOURCE, work/ASSEMBLY
    run.catalog("empty-setup-catalog", ())
    _make_source(run, source_path)
    input_hash = digest(source_path)
    source = _open_source_after_close(run,"recipe-open-source",source_path)
    doc = _setup_assembly(run,source_path,assembly_path)
    lease = _command(run,"lease",["document","lease","acquire","--ttl-seconds","600"],
                     "document.lease.acquire",{"ttl_seconds":600},doc=doc)["lease"]["lease_id"]
    for count, baseline_kind in enumerate(("coincident","concentric")):
        targets = _target_request(run,"baseline-targets-"+baseline_kind,doc,lease)
        require(len(targets["mates"])==count, "baseline mate inventory differs")
        indices = _target_faces(targets["census"],source_path,baseline_kind,False)
        created = _apply(run,"baseline-create-"+baseline_kind,"create",doc,lease,targets["snapshot_id"],
                         kind=baseline_kind,indices=indices)
        require(created["mutation"]==MUTATION, "baseline create boundary differs")
        doc = _save(run,"baseline-save-"+baseline_kind,doc,lease,created["update_stamp"])
    shutil.copyfile(assembly_path, work/"baseline.SLDASM")
    before_hash = digest(assembly_path)
    targets = _target_request(run,"mutation-targets",doc,lease)
    rows = _by_kind(targets["mates"])
    require(set(rows)=={"coincident","concentric"}, "baseline must have both healthy mates")
    old = rows[kind]
    indices = _target_faces(targets["census"],source_path,kind,True) if operation=="edit" else None
    if indices is not None:
        require(indices != [end["face_index"] for end in old["endpoints"]], "fixture did not pick different endpoints")
    pin = targets["snapshot_id"]
    wrong_id = "am-"+("0" if old["mate_id"][3]!="0" else "1")*64
    stale = "mc-"+("0" if pin[3]!="0" else "1")*64
    for label, snapshot, mate_id, stamp, error in (
        ("wrong-mate",pin,wrong_id,doc["update_stamp"],"AssemblyMateNotFound"),
        ("wrong-stamp",pin,old["mate_id"],doc["update_stamp"]+1,"DocumentUpdateConflict"),
        ("stale-snapshot",stale,old["mate_id"],doc["update_stamp"],"AssemblyMateStale"),
    ):
        denied = _apply(run,label,operation,doc,lease,snapshot,mate_id=mate_id,indices=indices,stamp=stamp,expected=1)
        require(denied["error"]["type"]==error and denied["mutation"]==dict.fromkeys(BOUNDARY,False)
                and denied["cleanup_errors"]==[], "wrong write request crossed the mutation boundary")
    result = _apply(run,"mutate",operation,doc,lease,pin,mate_id=old["mate_id"],indices=indices)
    expected = _expected(rows,operation,kind,indices,result)
    require(digest(assembly_path)==before_hash and digest(source_path)==input_hash, "files changed before explicit save")
    durable(run.output/"before-save-files.json",dict(source=input_hash,assembly=before_hash))
    doc = _save(run,"save-mutation",doc,lease,result["update_stamp"])
    after_hash = digest(assembly_path)
    require(after_hash!=before_hash, "assembly bytes did not change after explicit Save3")
    _command(run,"release-lease",["document","lease","release",lease],"document.lease.release",{},lease=lease)
    run.close("close-written",doc)
    _close_source_after(run,"write-remainder",source)
    source = _open_source_after_close(run,"reopen-source",source_path)
    reopened = run.open("reopen-assembly",assembly_path,2)
    require(reopened["document_id"]!=doc["document_id"], "read-only reopen reused the writable ID")
    listing = run.list_mates("list-reopened",reopened)
    _reopened(listing,reopened,source_path,expected)
    run.close("close-reopened",reopened)
    _close_source_after(run,"readonly-remainder",source)
    require(digest(source_path)==input_hash and digest(assembly_path)==after_hash, "reopen modified disk output")
    return dict(operation=operation,kind=kind,previous=signature(old),expected=expected,
                source=input_hash, before=before_hash, after=after_hash, list=listing)


def _expected(rows, operation, kind, indices, result):
    require(result["mutation"]==BOUNDARY and result["cleanup_errors"]==[]
            and result["previous_mate"]==rows[kind] and result["document"]["modified"] is True, "mutation receipt differs")
    expected = {key:signature(row) for key,row in rows.items()}
    if operation == "delete":
        require(result["deleted"] is True,"delete did not verify removal")
        del expected[kind]
    else:
        expected[kind]["endpoints"] = [dict(end,face_index=index) for end,index in zip(
            expected[kind]["endpoints"],indices)]
        require(signature(result["mate"])==expected[kind],"native edit reports different endpoints")
    return expected


def _reopened(listing, doc, source, expected):
    gate = listing["read_gate"]
    require(listing["document"]["document_id"]==doc["document_id"] and listing["update_stamp"]==doc["update_stamp"]
            and gate["assembly"]["update_stamp"]==doc["update_stamp"]
            and gate["component_relationships_verified"] is True and gate["write_authorized"] is False,
            "reopened assembly identity or stamp differs")
    require(len(gate["sources"])==2 and all(same_path(row["document"]["path"],source) for row in gate["sources"]),
            "reopened references differ")
    for state in (gate["assembly"],*(row["document"] for row in gate["sources"])):
        require(state["readonly"] is True and state["modified"] is state["view_only"] is False,
                "reopened ASM or PRT is not native readonly and clean")
    observed = {key:signature(row) for key,row in _by_kind(listing["mates"]).items()}
    require(observed==expected,"reopened mate definitions or spectator differ")


def audit_trace(parent, report):
    action, _ = CASES[report["case"]]
    setup_creates = ("baseline-create-coincident","baseline-create-concentric")
    operations = {
        ("native-save-as","IModelDocExtension.SaveAs3"): ("recipe-part-save","recipe-assembly-save"),
        ("assembly-mates","CreateMateData"): setup_creates,
        ("assembly-mates","CreateMate"): setup_creates,
        ("assembly-mates","EditRebuild3"): (*setup_creates,"mutate"),
        ("document-save","ModelDoc2.Save3"): ("baseline-save-coincident","baseline-save-concentric","save-mutation"),
    }
    if action == "edit":
        operations["assembly-mate-mutation","MateFeatureData.EntitiesToMate.set"] = ("mutate",)
        operations["assembly-mate-mutation","IFeature.ModifyDefinition"] = ("mutate",)
    else:
        operations["assembly-mate-mutation","IFeature.Select2"] = ("mutate",)
        operations["assembly-mate-mutation","IModelDocExtension.DeleteSelection2"] = ("mutate",)
    active_check = "Assembly.ActiveDoc-IsSame(target)"
    clear = "IModelDoc2.ClearSelection2"
    ancillary = Counter()
    counts = Counter()
    tracked = set(report["requests"][label] for label in
                  ("wrong-mate","wrong-stamp","stale-snapshot","mutate","mutation-targets","list-reopened"))
    events = [json.loads(line) for line in (parent/"daemon.stderr").read_bytes().splitlines()
              if line.startswith(b'{"event": "swcli.native-call"')]
    order = []
    for event in events:
        stage, call, request, phase = (event[key] for key in ("stage","call","request_id","phase"))
        key = stage, call
        if key in operations:
            require(request in {report["requests"][label] for label in operations[key]}
                    and phase in ("begin","end"), "unexpected write, save or failed native call: "+call)
            counts[key,request,phase] += 1
            if phase == "begin":
                order.append((key,request))
        elif stage == "assembly-mate-mutation":
            require(action=="delete" and call in (active_check, clear)
                    and request==report["requests"]["mutate"] and phase in ("begin","end"),
                    "unexpected edit/delete side effect: "+call)
            ancillary[call,phase] += 1
        if request in tracked:
            require("ActivateDoc" not in call and not call.startswith(("AddMate","EditMate")),
                    "mate request activated a document or called an unplanned mate API")
    for key, labels in operations.items():
        for label in labels:
            request = report["requests"][label]
            require(counts[key,request,"begin"]==counts[key,request,"end"]==1, "missing or repeated native call: "+key[1])
    if action == "delete":
        cleanup_count = ancillary[clear,"begin"]
        require(cleanup_count == ancillary[clear,"end"] and cleanup_count in (0,1)
                and ancillary[active_check,"begin"] == ancillary[active_check,"end"] == 1 + cleanup_count,
                "delete native active identity or owned selection cleanup trace differs")
    call = "IFeature.ModifyDefinition" if action=="edit" else "IModelDocExtension.DeleteSelection2"
    require(order.index((("assembly-mate-mutation",call),report["requests"]["mutate"])) <
            order.index((("document-save","ModelDoc2.Save3"),report["requests"]["save-mutation"])),
            "explicit save preceded the mate mutation")
    return dict(operation=call, mutation_calls=1, explicit_save_calls=1)


def audit(parent, report, data, result):
    action, kind = CASES[data["case"]]
    win_work = PureWindowsPath(data["run_root"])/"output"/"parent"/"work"
    work = parent/"work"
    source_hash = digest(work/SOURCE)
    before, after = digest(work/"baseline.SLDASM"), digest(work/ASSEMBLY)
    require(before!=after, "mirrored assembly after save equals baseline")
    file_receipt = json.loads((parent/"before-save-files.json").read_bytes())
    require(file_receipt==dict(source=source_hash,assembly=before),"pre-save input and output hashes differ")
    require(report["assembly_write_authorized"] is True,"write grant is absent from original report")
    _saved(result("recipe-part-save"))
    _saved(result("recipe-assembly-save"))
    for case in ("coincident","concentric"):
        require(result("baseline-create-"+case)["mutation"]==MUTATION, "original baseline create differs")
        _saved(result("baseline-save-"+case))
    target = result("mutation-targets")
    census = target["census"]
    rows = _by_kind(target["mates"])
    require(set(rows)=={"coincident","concentric"} and census["assembly"]["readonly"] is False
            and census["assembly"]["modified"] is census["assembly"]["view_only"] is False,
            "original baseline is not a clean writable two-mate assembly")
    indices = _target_faces(census,win_work/SOURCE,kind,True) if action=="edit" else None
    for label, code in (("wrong-mate","AssemblyMateNotFound"),("wrong-stamp","DocumentUpdateConflict"),
                        ("stale-snapshot","AssemblyMateStale")):
        denied = result(label)
        require(denied["error"]["type"]==code and denied["mutation"]==dict.fromkeys(BOUNDARY,False)
                and denied["cleanup_errors"]==[], "original negative mutation receipt differs")
    changed = result("mutate")
    expected = _expected(rows,action,kind,indices,changed)
    lease = result("lease")["lease"]["lease_id"]

    def request(label):
        return json.loads((parent/"wire"/report["requests"][label]/"request.bin").read_bytes())

    change_request = request("mutate")
    values = dict(mate_id=rows[kind]["mate_id"],snapshot_id=target["snapshot_id"])
    if action=="edit":
        values.update(fixed_face_index=indices[0],floating_face_index=indices[1])
    require(change_request["operation"]=="assembly.mates."+action and change_request["parameters"]==values
            and change_request["lease_id"]==lease and change_request["document_id"]==target["document"]["document_id"]
            and change_request["expected_update_stamp"]==census["assembly"]["update_stamp"],
            "actual mutation request does not match its snapshot and lease")
    saved = result("save-mutation")
    _saved(saved)
    save_request = request("save-mutation")
    require(saved["document_after"]["modified"] is False and same_path(saved["document_after"]["path"],win_work/ASSEMBLY)
            and save_request["document_id"]==target["document"]["document_id"] and save_request["lease_id"]==lease
            and save_request["expected_update_stamp"]==changed["update_stamp"], "actual explicit save differs")
    require(result("release-lease")["released"] is True, "owned lease was not released")
    closed = result("close-written")
    require(closed["closed"] is True and closed["discard"] is False
            and closed["document"]["document_id"]==target["document"]["document_id"], "mutated document did not close")
    reopen = result("reopen-assembly")
    src = result("reopen-source")
    require(reopen["read_only"] is src["read_only"] is True and reopen["api_errors"]==src["api_errors"]==0
            and same_path(src["document"]["path"],win_work/SOURCE)
            and same_path(reopen["document"]["path"],win_work/ASSEMBLY)
            and reopen["document"]["document_id"]!=closed["document"]["document_id"],
            "real read-only reopen did not use a new document identity")
    listing = result("list-reopened")
    _reopened(listing, reopen["document"], win_work/SOURCE, expected)
    accepted = dict(operation=action,kind=kind,previous=signature(rows[kind]),expected=expected,
                    source=source_hash,before=before,after=after,list=listing)
    require(accepted==report["mutation_evidence"],"original persistence evidence differs")
    return dict(mutation=accepted)
