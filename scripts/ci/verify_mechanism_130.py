"""Public SDK only. Run write, then copy solve.SLDPRT, slider.SLDASM and mechanism.json to a fresh read root."""
import json
from uuid import uuid4

from swcli.sdk import Client
from verify_mate_solve_sdk import EMPTY, PART, Trial, compare, duplicate, frame, near, require, saved, sha, vector

ASSEMBLY = "slider.SLDASM"
STOPS = (13.25, 21.625, 16.75, 13.25)


def cylinders(census):
    endpoints = []
    for component in census["components"]:
        face, = [row for row in component["faces"] if row["geometry"]["surface_kind"] == "cylinder"]
        cylinder = face["geometry"]["surface_geometry"]["cylinder"]
        require(vector(cylinder["axis_point_mm"][:2], [0, 0], 1e-6), "eccentric axis")
        endpoints.append(dict(component_name=component["name"], face_index=face["index"], surface_kind="cylinder"))
    return endpoints


def observed(trial, data, gap, config, stamp, *, guided, readonly=False):
    census, rows = data["census"], data["mates"]
    planes = [r for r in rows if r["kind"] == "distance"]
    require(len(rows) == int(guided) + int(gap is not None), "unexpected mate count")
    pose = frame(census, planes, gap, trial.part, trial.root/ASSEMBLY, config, readonly, stamp, coaxial=guided)
    ends = cylinders(census)
    if guided:
        guide, = [r for r in rows if r["kind"] == "concentric"]
        require(guide["alignment"] == "aligned" and guide["endpoints"] == ends, "incorrect guide")
        pose.update(guide_name=guide["name"], guide_endpoints=ends)
    trial.record(solved=pose)
    return pose


def same_pose(left, right):
    compare(left, right)
    require(all(left[k] == right[k] for k in ("guide_name", "guide_endpoints")), "guide changed")


def reject(trial, doc, lease, targets, args, *, reversed_guide=False):
    """Both negative controls must leave the clean assembly and snapshot intact."""
    rid = str(uuid4())
    label = "reverse-with-distance" if reversed_guide else "wrong-distance"
    method = trial.asm.mates.create if reversed_guide else trial.asm.mates.edit
    action = "assembly.mates.create" if reversed_guide else "assembly.mates.edit"
    flag = "creation_returned" if reversed_guide else "native_succeeded"
    fault = dict(alignment="anti-aligned") if reversed_guide else dict(expected_distance_mm=STOPS[0]+1)
    params = dict(args, **fault, request_id=rid, document_id=doc["document_id"],
                  expected_update_stamp=doc["update_stamp"], lease_id=lease)
    trial.record(label=label, parameters=params)
    response = method(**params)
    trial.record(label=label, sdk=response.raw)
    result = response.raw["result"]
    require(response.request_id == rid and not response.replayed and not response.ok and result["ok"] is False
            and result["error"]["type"] == "UnsupportedAssemblyMateScope"
            and result["action"] == action and not result.get("cleanup_errors")
            and all(result["mutation"][k] is False for k in ("attempted", flag, "may_have_changed")),
            "unsafe or unrelated rejection")
    if reversed_guide:
        require("empty MateGroup" in result["error"]["message"], "expected an empty-group refusal")
    current = trial.bound("after-"+label, trial.asm.mates.targets, doc, lease)
    require(current == targets, "refusal changed targets")


def write(trial, pid):
    asm = trial.root/ASSEMBLY
    config = trial.fixture(None)
    part_sha, empty_sha = sha(trial.part), sha(trial.empty)
    duplicate(trial.empty, asm, empty_sha)
    source = trial.opened(trial.part, True)
    doc = trial.opened(asm, False)
    token = trial.lease(doc)
    mates = trial.asm.mates
    targets = trial.bound("empty-targets", mates.targets, doc, token)
    pose = observed(trial, targets, None, config, doc["update_stamp"], guided=False)
    last = empty_sha
    frames = []
    for i, gap in enumerate((STOPS[0], *STOPS)):
        params = dict(snapshot_id=targets["snapshot_id"])
        if i < 2:
            fixed, moving = cylinders(targets["census"]) if i else pose["endpoints"]
            params.update(kind="concentric" if i else "distance", fixed_face_index=fixed["face_index"],
                          floating_face_index=moving["face_index"])
            if not i:
                params["distance_mm"] = gap
            else:
                params["alignment"] = "aligned"
                reject(trial, doc, token, targets, params, reversed_guide=True)
        else:
            old = STOPS[i-2]
            prior = {row["kind"]: row for row in targets["mates"]}
            params.update(mate_id=prior["distance"]["mate_id"], expected_distance_mm=old,
                          distance_mm=gap, guide_mate_id=prior["concentric"]["mate_id"])
            if i == 2:
                reject(trial, doc, token, targets, params)
        require(sha(asm) == last and sha(trial.part) == part_sha, "disk drift before write")
        reply = trial.bound("step-"+str(i), mates.create if i < 2 else mates.edit, doc, token, **params)
        dirty = reply["document"]
        require(dirty["modified"] is True and dirty["active"] and dirty["document_id"] == doc["document_id"]
                and dirty["update_stamp"] == reply["update_stamp"] != doc["update_stamp"]
                and asm.samefile(dirty["path"]) and sha(asm) == last and sha(trial.part) == part_sha
                and not reply.get("cleanup_errors") and all(v is True for v in reply["mutation"].values()),
                "unexpected mutation")
        if i == 1:
            require(reply["mate"]["alignment"] == "aligned" and "concentric_reference" not in reply,
                    "guide unexpectedly used a reversed concentric witness")
        if i >= 2:
            drive = reply["drive"]
            require(reply["previous_mate"] == prior["distance"] and drive["previous_guide"] == prior["concentric"]
                    and near(reply["distance_edit"]["before_signed_gap_mm"], old)
                    and near(reply["distance_edit"]["after_signed_gap_mm"], gap)
                    and vector(drive["root_normal"], [0,0,-1]) and vector(drive["translation_mm"], [0,0,old-gap], 1e-6),
                    "drive proof differs from expected displacement")
        doc = saved(trial.bound("save-"+str(i), trial.doc.save, dirty, token), asm, dirty)
        require(sha(asm) != last and sha(trial.part) == part_sha, "unexpected save")
        last = sha(asm)
        targets = trial.bound("after-"+str(i), mates.targets, doc, token)
        require(reply["mate"] in targets["mates"] and (i < 2 or drive["guide"] in targets["mates"]),
                "save changed mate")
        pose = observed(trial, targets, gap, config, doc["update_stamp"], guided=i > 0)
        if i:
            frames.append(pose)
    same_pose(frames[0], frames[-1])
    trial.close(doc, token, source)
    require(sha(asm) == last and sha(trial.part) == part_sha and sha(trial.empty) == empty_sha, "close drift")
    with (trial.root/"mechanism.json").open("x", encoding="utf-8") as out:
        json.dump(dict(pid=pid, session=trial.client.session_id, config=config, frames=frames,
                       part_sha=part_sha, assembly_sha=last), out, allow_nan=False)


def read(trial, pid):
    asm = trial.root/ASSEMBLY
    manifest = trial.root/"mechanism.json"
    digest = sha(manifest)
    proof = json.loads(manifest.read_text(encoding="utf-8"))
    require(pid != proof["pid"] and trial.client.session_id != proof["session"]
            and sha(asm) == proof["assembly_sha"] and sha(trial.part) == proof["part_sha"],
            "need independent reader and unchanged files")
    source = trial.opened(trial.part, True)
    doc = trial.opened(asm, True)
    token = trial.lease(doc)
    listing = trial.bound("mate-list", trial.asm.mates.list, doc, token)
    names = [trial.part.stem + suffix for suffix in ("-1", "-2")]
    census = trial.bound("faces", trial.asm.targets.list, doc, token, components=names)
    pose = observed(trial, dict(census=census["census"], mates=listing["mates"]), STOPS[-1],
                    proof["config"], doc["update_stamp"], guided=True, readonly=True)
    same_pose(proof["frames"][-1], pose)
    require(trial.call("inspect", trial.doc.inspect, document_id=doc["document_id"])["document"] == doc,
            "read changed document")
    trial.close(doc, token, source)
    require(sha(asm) == proof["assembly_sha"] and sha(trial.part) == proof["part_sha"] and sha(manifest) == digest,
            "reader disk drift")


def run(mode, endpoint, base, record):
    require(mode in ("write", "read"), "expected write/read")
    if mode == "write":
        for name in (PART, EMPTY, ASSEMBLY, "mechanism.json"):
            require(not (base/name).exists() and not (base/name).is_symlink(), "output exists")
    trial = Trial(Client(endpoint=endpoint, session_id="slider-"+uuid4().hex, timeout_seconds=180), record, base)
    runtime = trial.call("runtime", trial.client.daemon.runtime_status)
    pid = runtime["daemon_sw_pid"]
    require(runtime["daemon_sw_owned"] is True and runtime["other_sw_running"] is False
            and runtime["daemon_state"] == "ready" and type(pid) is int and pid > 0
            and not trial.call("empty", trial.doc.list)["documents"], "host must be owned, exclusive and empty")
    (write if mode == "write" else read)(trial, pid)
    record(phase=mode, cad_pid=pid, manifest_sha256=sha(base/"mechanism.json"),
           part_sha256=sha(base/PART), assembly_sha256=sha(base/ASSEMBLY))
