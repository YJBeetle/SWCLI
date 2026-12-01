"""Installed CLI create/save/reopen checks on independently generated local assemblies."""
from collections import Counter
import json
import math
from pathlib import PureWindowsPath
import shutil

from .assembly_target_public_plan import digest, durable, require

CASES = {"create-coincident": "coincident", "create-concentric": "concentric",
         "create-distance": "distance", "create-angle": "angle", "create-parallel": "parallel"}
DISTANCE_MM = 7.5
DISTANCE_TOLERANCE_MM = 1e-5
SOURCE = "coincident-aligned-component.SLDPRT"
ANGLE_SOURCE = "swcli-box-100x50x20.SLDPRT"
ANGLE_DEG = 35.0
ANGLE_TOLERANCE_DEG = 1e-5
TARGETS = "assembly.mates.targets"
CREATE = "assembly.mates.create"
LIST = "assembly.mates.list"
MUTATION = dict(attempted=True, creation_returned=True, may_have_changed=True)


def same_path(left, right):
    return str(left).casefold() == str(right).casefold()


def source_file(case):
    return ANGLE_SOURCE if CASES[case] == "angle" else SOURCE


def _angle_face(component, axis, sign, coordinate):
    candidates = []
    for face in component["faces"]:
        geometry = face["geometry"]
        if geometry["surface_kind"] == "plane":
            plane = geometry["surface_geometry"]["plane"]
            expected = [0, 0, 0]
            expected[axis] = sign
            if (all(math.isclose(a, b, rel_tol=0, abs_tol=1e-10) for a, b in zip(plane["outward_normal"], expected))
                    and math.isclose(plane["point_mm"][axis], coordinate, rel_tol=0, abs_tol=1e-8)):
                candidates.append(face)
    require(len(candidates) == 1 and candidates[0]["exact_native_owner"] is True,
            "angle fixture plane missing, ambiguous or lacks exact assembly owner")
    return dict(component_name=component["name"], face_index=candidates[0]["index"], surface_kind="plane")


def selection(census, kind, source_path, source_configuration):
    components = census["components"]
    require([item["fixed"] for item in components] == [True, False], "fixed/floating fixture differs")
    stem = PureWindowsPath(source_path).stem
    require([item["name"] for item in components] == [f"{stem}-1", f"{stem}-2"],
            "exact synthetic instance names differ")
    chosen = []
    for role, component in enumerate(components):
        source = component["source_state"]
        require(source["readonly"] is True and source["modified"] is source["view_only"] is False
                and same_path(source["path"], source_path) and source["configuration"] == source_configuration,
                "native reference is outside the pinned clean readonly source")
        if kind == "angle":
            require(len(component["faces"]) == 6, "angle fixture does not have six faces")
            chosen.append(_angle_face(component, role, 1, (50, 25)[role]))
            continue
        surface = "cylinder" if kind == "concentric" else "plane"
        candidates = [row for row in component["faces"] if row["geometry"]["surface_kind"] == surface]
        if surface == "plane":
            candidates = [row for row in candidates if
                math.isclose(abs(row["geometry"]["surface_geometry"]["plane"]["surface_normal"][2]), 1, abs_tol=1e-12)
                and math.isclose(row["geometry"]["surface_geometry"]["plane"]["point_mm"][2], 0, abs_tol=1e-9)]
        require(len(candidates) == 1 and candidates[0]["exact_native_owner"] is True, "synthetic endpoint is ambiguous")
        chosen.append(dict(component_name=component["name"], face_index=candidates[0]["index"], surface_kind=surface))
    return chosen


def _require_identity_rotation(census):
    fixed, floating = (row["transform"] for row in census["components"])
    identity_rotation = (1, 0, 0, 0, 1, 0, 0, 0, 1)
    require(all(math.isclose(value, wanted, rel_tol=0, abs_tol=1e-8)
                for pose in (fixed, floating) for value, wanted in zip(pose[:9], identity_rotation)),
            "baseline planes are outside the pinned unrotated fixture")
    return fixed, floating


def _distance_baseline(census, kind):
    if kind != "distance":
        return {}
    fixed, floating = _require_identity_rotation(census)
    gap = abs(fixed[11] - floating[11]) * 1000
    require(math.isclose(gap, 20, rel_tol=0, abs_tol=DISTANCE_TOLERANCE_MM),
            "distance baseline does not have the pinned 20 mm gap")
    return {"initial_plane_gap_mm": gap}


def _angle_baseline(census, kind):
    if kind != "angle":
        return {}, None, None
    _require_identity_rotation(census)
    fixed = census["components"][0]
    reference = _angle_face(fixed, 2, 1, 20)
    wrong_direction = _angle_face(fixed, 0, -1, -50)
    return {"initial_signed_angle_deg": 90.0}, reference, wrong_direction


def _mate_definition(mate, kind, ends, reference=None):
    require(mate["kind"] == kind and mate["alignment"] == "aligned" and mate["endpoints"] == ends
            and bool(mate["name"]), "mate type, alignment, or exact endpoints differ")
    fields = ("kind", "alignment", "endpoints", "name")
    if kind == "distance":
        measures = ("distance_mm", "solved_distance_mm")
        require(all(type(mate.get(key)) in (int, float) and math.isclose(
            mate[key], DISTANCE_MM, rel_tol=0, abs_tol=DISTANCE_TOLERANCE_MM) for key in measures),
            "native distance or independent solved gap differs")
        fields += measures
    if kind == "angle":
        measures = ("angle_deg", "solved_angle_deg")
        require(mate.get("direction_reference") == reference and reference is not None,
                "native angle direction reference differs")
        require(all(type(mate.get(key)) in (int, float) and math.isclose(
            mate[key], ANGLE_DEG, rel_tol=0, abs_tol=ANGLE_TOLERANCE_DEG) for key in measures),
            "native angle or independent signed solve differs")
        fields += (*measures, "direction_reference")
    return {key: mate[key] for key in fields}


def _parameters(kind, snapshot, ends, reference=None):
    values = dict(kind=kind, snapshot_id=snapshot, fixed_face_index=ends[0]["face_index"],
                  floating_face_index=ends[1]["face_index"])
    if kind == "distance":
        values["distance_mm"] = DISTANCE_MM
    if kind == "angle":
        values.update(angle_deg=ANGLE_DEG, reference_face_index=reference["face_index"])
    return values


def _command(run, label, argv, operation, parameters, *, doc=None, stamp=None, lease=None, expected=0):
    wire = dict(parameters=parameters, document_id=None if doc is None else doc["document_id"],
                expected_update_stamp=stamp, lease_id=lease)
    flags = []
    if doc is not None:
        flags.extend(("--document", doc["document_id"]))
    if stamp is not None:
        flags.extend(("--if-update-stamp", str(stamp)))
    if lease is not None and operation != "document.lease.release":
        flags.extend(("--lease", lease))
    return run.cli(label, [*argv, *flags], expected=expected, operation=operation, wire=wire)


def _close_source_after(run, label, source):
    result = run.cli(label+"-catalog", ["document", "list"], operation="document.list")
    require(result["count"] == len(result["documents"]) <= 1, "unexpected documents remain after closing ASM")
    if result["documents"]:
        current, = result["documents"]
        require(current["document_id"] == source["document_id"] and current["modified"] is False,
                "remaining document differs from pinned source")
        run.close(label+"-source", current)


def setup(run, fixtures, kind):
    require(run.args.output.resolve() / "parent" == run.output.resolve(),
            "work is outside the freshly admitted ticket")
    filename = ANGLE_SOURCE if kind == "angle" else SOURCE
    source_path = fixtures / filename
    source_configuration = run.data["configuration"]
    work = run.output / "work"
    work.mkdir()
    require(work.resolve().parent == run.output.resolve(), "working directory is outside the ticket")
    assembly_path = work / "mate-result.SLDASM"
    baseline = work / "baseline.SLDASM"

    run.catalog("empty-setup-catalog", ())
    source = run.open("setup-source", source_path, 1)
    created = _command(run, "setup-assembly", ["document", "create", "--type", "assembly"],
                       "document.create", {"type": "assembly"})["document"]
    floating = (160.0, 100.0, 40.0) if kind == "angle" else (30.0, 10.0, 20.0)
    for index, xyz in enumerate(((0.0, 0.0, 0.0), floating), 1):
        coordinates = dict(zip(("x_mm", "y_mm", "z_mm"), xyz))
        argv = ["assembly", "add-component", str(source_path), "--configuration", source_configuration]
        for axis, value in coordinates.items():
            argv.extend(("--" + axis.replace("_", "-"), str(value)))
        inserted = _command(run, f"setup-insert-{index}", argv, "assembly.add-component",
                            dict(path=str(source_path), configuration=source_configuration, **coordinates), doc=created)
        require(inserted["component"]["name"] == f"{source_path.stem}-{index}", "synthetic component insertion differs")
    save_as = _command(run, "setup-save-as", ["document", "save-as", str(assembly_path)], "document.save-as",
                       {"output": str(assembly_path)}, doc=created)
    require(save_as["save_errors"] == save_as["save_warnings"] == 0 and assembly_path.is_file()
            and not assembly_path.is_symlink(), "synthetic baseline save-as did not produce clean file")
    initial = run.cli("setup-catalog", ["document", "list"], operation="document.list")
    assembly, = [doc for doc in initial["documents"] if same_path(doc["path"], assembly_path)]
    require(initial["count"] == 2 and assembly["modified"] is False, "synthetic assembly baseline is not clean")
    shutil.copyfile(assembly_path, baseline)
    before = digest(baseline)
    require(before == digest(assembly_path), "baseline copy differs")
    durable(run.output/"baseline-files.json", dict(assembly_sha256=before, source_sha256=digest(source_path)))
    run.close("setup-close", assembly)
    _close_source_after(run, "setup-remainder", source)
    return source_path, assembly_path, baseline, before


def run(run, fixtures):
    kind = CASES[run.args.case]
    source_path, assembly_path, baseline, before = setup(run, fixtures, kind)
    source_configuration = run.data["configuration"]
    filename = source_path.name
    source = run.open("write-source", source_path, 1)
    opened = _command(run, "open-writable", ["document", "open", str(assembly_path)], "document.open",
                      {"path": str(assembly_path), "read_only": False, "configuration": ""})
    doc = opened["document"]
    require(opened["read_only"] is False and opened["api_errors"] == 0 and doc["modified"] is False
            and same_path(doc["path"], assembly_path) and doc["document_id"] != assembly["document_id"],
            "writable open does not identify the clean synthetic assembly")
    lease = _command(run, "lease", ["document", "lease", "acquire", "--ttl-seconds", "600"], "document.lease.acquire",
                     {"ttl_seconds": 600}, doc=doc)["lease"]["lease_id"]
    expected_stamp = doc["update_stamp"]
    targets = _command(run, "targets", ["assembly", "mates", "targets"], TARGETS, {},
                       doc=doc, lease=lease, stamp=expected_stamp)
    census = targets["census"]
    require(targets["mates"] == [] and census["assembly"]["readonly"] is False
            and census["assembly"]["modified"] is census["assembly"]["view_only"] is False,
            "baseline must be clean writable with no existing mates")
    ends = selection(census, kind, source_path, source_configuration)
    baseline_distance = _distance_baseline(census, kind)
    baseline_angle, reference, wrong_direction = _angle_baseline(census, kind)
    params = _parameters(kind, targets["snapshot_id"], ends, reference)

    def submit(label, proposal, stamp, expected=0):
        argv = ["assembly", "mates", "create", kind,
                "--snapshot-id", proposal["snapshot_id"], "--fixed-face-index", str(proposal["fixed_face_index"]),
                "--floating-face-index", str(proposal["floating_face_index"])]
        for field in ("distance_mm", "angle_deg", "reference_face_index"):
            if field in proposal:
                argv.extend(("--" + field.replace("_", "-"), str(proposal[field])))
        return _command(run, label, argv, CREATE, proposal, doc=doc, stamp=stamp, lease=lease, expected=expected)

    wrong = submit("wrong-stamp", params, expected_stamp+1, expected=1)
    stale_id = "mc-" + ("0" if params["snapshot_id"][3] != "0" else "1") * 64
    stale = submit("stale-snapshot", dict(params, snapshot_id=stale_id), expected_stamp, expected=1)
    controls = [(wrong, "DocumentUpdateConflict"), (stale, "AssemblyMateStale")]
    if wrong_direction is not None:
        rejected = submit("wrong-direction-face", dict(params, reference_face_index=wrong_direction["face_index"]),
                          expected_stamp, expected=1)
        controls.append((rejected, "MateTargetMismatch"))
    for control, code in controls:
        require(control["error"]["type"] == code and control["mutation"] == dict.fromkeys(MUTATION, False),
                "pre-create control did not refuse without mutation")
    result = submit("create-mate", params, expected_stamp)
    made = _mate_definition(result["mate"], kind, ends, reference)
    require(result["mutation"] == MUTATION and result["document"]["modified"] is True
            and result["document"]["document_id"] == doc["document_id"] and result["update_stamp"] != expected_stamp,
            "native create receipt differs")
    require(digest(assembly_path) == before and digest(source_path) == run.data["fixtures"][filename],
            "CAD wrote fixture bytes before explicit Save3")
    durable(run.output/"before-save-files.json", dict(assembly_sha256=digest(assembly_path), source_sha256=digest(source_path)))
    saved = _command(run, "save-mate", ["document", "save"], "document.save", {},
                     doc=doc, stamp=result["update_stamp"], lease=lease)
    after = digest(assembly_path)
    require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
            and saved["document_after"]["modified"] is False and same_path(saved["document_after"]["path"], assembly_path)
            and before != after, "explicit Save3 did not persist changed assembly bytes with zero errors/warnings")
    _command(run, "release-lease", ["document", "lease", "release", lease], "document.lease.release", {}, lease=lease)
    run.close("close-written", doc)
    _close_source_after(run, "write-remainder", source)
    source = run.open("reopen-source", source_path, 1)
    reopened = run.open("reopen-assembly", assembly_path, 2)
    require(reopened["document_id"] != doc["document_id"], "reopen did not produce a fresh document identity")
    listed = run.list_mates("list-reopened", reopened)
    _check_reopened(listed, reopened, census, made, source_path)
    run.close("close-reopened", reopened)
    _close_source_after(run, "readonly-remainder", source)
    require(digest(assembly_path) == after and digest(baseline) == before
            and digest(source_path) == run.data["fixtures"][filename], "files changed during readonly reopen or close")
    return dict(before=before, after=after, source=digest(source_path), mate=made, reopened=listed,
                write_stamp=expected_stamp, created_stamp=result["update_stamp"],
                configuration=census["assembly"]["configuration"], **baseline_distance, **baseline_angle)


def _check_reopened(listed, assembly, census, made, source_path):
    gate = listed["read_gate"]
    require(gate["component_relationships_verified"] is True and gate["write_authorized"] is False
            and gate["assembly"]["configuration"] == census["assembly"]["configuration"]
            and gate["assembly"]["update_stamp"] == assembly["update_stamp"] == listed["update_stamp"]
            and listed["document"]["document_id"] == assembly["document_id"]
            and same_path(gate["assembly"]["path"], assembly["path"]), "reopened assembly identity or stamp differs")
    require([row["component_name"] for row in gate["sources"]] == [row["name"] for row in census["components"]],
            "reopened instance catalog differs")
    for source in gate["sources"]:
        state = source["document"]
        require(same_path(state["path"], source_path) and state["configuration"] ==
                census["components"][0]["source_state"]["configuration"], "reopened source differs")
    for state in (gate["assembly"], *(row["document"] for row in gate["sources"])):
        require(state["readonly"] is True and state["view_only"] is state["modified"] is False,
                "read-only reopening was not observed through native document state")
    mate, = listed["mates"]
    observed = _mate_definition(mate, made["kind"], made["endpoints"], made.get("direction_reference"))
    require(all(observed[key] == made[key] for key in ("kind", "alignment", "endpoints", "name")),
            "reopened mate definition differs from the native creation")


def audit_trace(parent, report):
    events = [json.loads(line) for line in (parent/"daemon.stderr").read_bytes().splitlines()
              if line.startswith(b'{"event": "swcli.native-call"')]
    require(events, "native create/save trace is absent")
    operations = {
        ("assembly-mates", "CreateMateData"): "create-mate",
        ("assembly-mates", "CreateMate"): "create-mate",
        ("assembly-mates", "EditRebuild3"): "create-mate",
        ("document-save", "ModelDoc2.Save3"): "save-mate",
        ("native-save-as", "IModelDocExtension.SaveAs3"): "setup-save-as",
        ("assembly-mate-create", "MateFeatureData.EntitiesToMate.set"): "create-mate",
        ("assembly-mate-create", "MateFeatureData.MateAlignment.set"): "create-mate",
    }
    if CASES[report["case"]] == "concentric":
        operations["assembly-mate-create", "ConcentricMateFeatureData.LockRotation.set"] = "create-mate"
    if CASES[report["case"]] == "distance":
        for field in ("IsAdvancedMate", "FlipDimension", "Distance"):
            operations["assembly-mate-create", f"DistanceMateFeatureData.{field}.set"] = "create-mate"
    if CASES[report["case"]] == "angle":
        for field in ("IsAdvancedMate", "FlipDimension", "Angle", "ReferenceEntity"):
            operations["assembly-mate-create", f"AngleMateFeatureData.{field}.set"] = "create-mate"
    counts = Counter()
    write_order = []
    for event in events:
        call = event["stage"], event["call"]
        if call in operations:
            label = operations[call]
            require(event["request_id"] == report["requests"][label]
                    and event["phase"] in ("begin", "end"), "unplanned write or failed native call")
            counts[call, event["phase"]] += 1
            if event["phase"] == "begin" and event["call"] in ("IModelDocExtension.SaveAs3", "CreateMate", "ModelDoc2.Save3"):
                write_order.append(event["call"])
        elif event["stage"] == "assembly-mate-create" and event["call"].endswith(".set"):
            raise RuntimeError("unexpected mate definition setter: " + event["call"])
        if any(token in event["call"] for token in ("AddMate", "ModifyDefinition", "EditMate", "SaveSilent", "SetSaveFlag")):
            raise RuntimeError("unexpected native model write: " + event["call"])
    for call in operations:
        require(counts[call, "begin"] == counts[call, "end"] == 1, "missing or repeated native call: " + call[1])
    require(write_order == ["IModelDocExtension.SaveAs3", "CreateMate", "ModelDoc2.Save3"],
            "baseline, native create and explicit Save3 order differs")
    labels = ["create-mate", "targets", "wrong-stamp", "stale-snapshot", "list-reopened"]
    if CASES[report["case"]] == "angle":
        labels.append("wrong-direction-face")
    for label in labels:
        require(not any(event["request_id"] == report["requests"][label] and "ActivateDoc" in event["call"]
                        for event in events), "mate workflow activated a document internally")
    facts = {name: counts[(stage, name), "begin"] for stage, name in operations}
    if CASES[report["case"]] == "angle":
        roles = {"AngleMateFeatureData.EntityRoles": 1, "Angle.IMate2.EntityRoles": 3}
        observations = ("create-mate", "list-reopened")
        observed = set(report["requests"][label] for label in observations)
        verified = Counter()
        for event in events:
            if event["stage"] == "assembly-mates" and event["call"] in roles:
                require(event["request_id"] in observed and event["phase"] in ("begin", "end"),
                        "angle role observation occurred outside a verified create or readonly list")
                verified[event["request_id"], event["call"], event["phase"]] += 1
        for label in observations:
            request_id = report["requests"][label]
            for call, count in roles.items():
                require(verified[request_id, call, "begin"] == verified[request_id, call, "end"] == count,
                        "typed or per-IMate2 angle role observations are incomplete: " + label)
        facts["angle_role_observations"] = {label: roles for label in observations}
    return facts


def audit(parent, report, data, result):
    kind = CASES[data["case"]]
    filename = source_file(data["case"])
    source_path = PureWindowsPath(data["run_root"]) / "fixtures" / filename
    expected_assembly_path = PureWindowsPath(data["run_root"]) / "output" / "parent" / "work" / "mate-result.SLDASM"
    source = parent.parent.parent / "fixtures" / filename
    before = digest(parent/"work/baseline.SLDASM")
    after = digest(parent/"work/mate-result.SLDASM")
    source_hash = digest(source)
    require(source_hash == data["fixtures"][filename] and after != before, "mirrored model hashes differ")
    for label in ("baseline-files", "before-save-files"):
        evidence = json.loads((parent/(label+".json")).read_bytes())
        require(evidence == dict(assembly_sha256=before, source_sha256=source_hash),
                "models changed before explicit save")
    setup = result("setup-save-as")
    writable = result("open-writable")
    writable_doc = writable["document"]
    targets = result("targets")
    census = targets["census"]
    require(report["assembly_write_authorized"] is True and setup["api_saved"] is True
            and setup["save_errors"] == setup["save_warnings"] == 0
            and same_path(setup["output"], expected_assembly_path)
            and writable["read_only"] is False and writable["api_errors"] == 0
            and same_path(writable_doc["path"], expected_assembly_path)
            and writable_doc["modified"] is False and writable_doc["type"] == 2
            and targets["mates"] == [] and census["assembly"]["readonly"] is False
            and census["assembly"]["modified"] is census["assembly"]["view_only"] is False
            and census["assembly"]["update_stamp"] == writable_doc["update_stamp"],
            "baseline write admission differs")
    ends = selection(census, kind, source_path, data["configuration"])
    baseline_distance = _distance_baseline(census, kind)
    baseline_angle, reference, wrong_direction = _angle_baseline(census, kind)
    controls = [("wrong-stamp", "DocumentUpdateConflict"), ("stale-snapshot", "AssemblyMateStale")]
    if wrong_direction is not None:
        controls.append(("wrong-direction-face", "MateTargetMismatch"))
        wrong_wire = json.loads((parent/"wire"/report["requests"]["wrong-direction-face"]/"request.bin").read_bytes())
        require(wrong_wire["parameters"] == _parameters(kind, targets["snapshot_id"], ends, wrong_direction)
                and wrong_wire["operation"] == CREATE
                and wrong_wire["document_id"] == writable_doc["document_id"]
                and wrong_wire["lease_id"] == result("lease")["lease"]["lease_id"]
                and wrong_wire["expected_update_stamp"] == writable_doc["update_stamp"],
                "wrong-direction control wire differs")
    for label, code in controls:
        control = result(label)
        require(control["error"]["type"] == code and control["mutation"] == dict.fromkeys(MUTATION, False),
                "original negative fixture receipt differs")
    creation = result("create-mate")
    require(creation["mutation"] == MUTATION and creation["document"]["modified"] is True
            and creation["document"]["document_id"] == writable_doc["document_id"], "create mutation receipt differs")
    request_id = report["requests"]["create-mate"]
    wire = json.loads((parent/"wire"/request_id/"request.bin").read_bytes())
    lease = result("lease")["lease"]["lease_id"]
    require(wire["operation"] == CREATE and wire["document_id"] == writable_doc["document_id"]
            and wire["expected_update_stamp"] == writable_doc["update_stamp"] and wire["lease_id"] == lease
            and wire["parameters"] == _parameters(kind, targets["snapshot_id"], ends, reference),
            "actual create wire does not match exact selected fixture and lease")
    made = _mate_definition(creation["mate"], kind, ends, reference)
    save = result("save-mate")
    save_wire = json.loads((parent/"wire"/report["requests"]["save-mate"]/"request.bin").read_bytes())
    require(save["api_saved"] is True and save["save_errors"] == save["save_warnings"] == 0
            and save["document_after"]["modified"] is False
            and same_path(save["document_after"]["path"], expected_assembly_path)
            and save_wire["operation"] == "document.save" and save_wire["parameters"] == {}
            and save_wire["document_id"] == writable_doc["document_id"] and save_wire["lease_id"] == lease
            and save_wire["expected_update_stamp"] == creation["update_stamp"], "explicit save receipt differs")
    release = result("release-lease")
    close = result("close-written")
    require(release["released"] is True and close["closed"] is True and close["discard"] is False
            and close["document"]["document_id"] == writable_doc["document_id"], "written document was not cleanly closed")
    reopen = result("reopen-assembly")
    reopened = reopen["document"]
    readonly_source = result("reopen-source")
    require(reopen["read_only"] is readonly_source["read_only"] is True
            and reopen["api_errors"] == readonly_source["api_errors"] == 0
            and same_path(readonly_source["document"]["path"], source_path)
            and same_path(reopened["path"], expected_assembly_path)
            and reopened["document_id"] != writable_doc["document_id"], "actual readonly reopen differs")
    listed = result("list-reopened")
    _check_reopened(listed, reopened, census, made, source_path)
    facts = dict(before=before, after=after, source=source_hash, mate=made, reopened=listed,
                 write_stamp=writable_doc["update_stamp"], created_stamp=creation["update_stamp"],
                 configuration=census["assembly"]["configuration"], **baseline_distance, **baseline_angle)
    require(facts == report["creation"], "original creation, disk and reopen facts disagree")
    return dict(creation=facts)
