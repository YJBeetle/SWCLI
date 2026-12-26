"""Supervised SDK-only reversed concentric write and independent read.

Keep verify_mate_solve_sdk.py on the script path. Run write in an empty base.
Pass its concentric.json to read in a fresh base after verifying its SHA-256
and clean process exits. The saved models remain at their original paths.
"""
import json
import math
from pathlib import Path
from uuid import uuid4

from swcli.sdk import Client
from verify_mate_solve_sdk import PART, Trial, duplicate, near, require, saved, sha, vector


class CylinderTrial(Trial):
    def call(self, label, method, **parameters):
        # Use the installed default template, without sending "None" as a path.
        if label == "new-part":
            parameters.pop("template")
        return super().call(label, method, **parameters)


def _cylinders(census, part):
    components = census["components"]
    require(census["all_faces_observed"] and census["face_count"] == 6
            and [c["fixed"] for c in components] == [True, False], "incomplete pair")
    ends, cylinders = [], []
    for c in components:
        source = c["source_state"]
        require(source["readonly"] and not source["modified"] and not source["view_only"]
                and part.samefile(c["path"]) and part.samefile(source["path"])
                and len(c["faces"]) == c["component_face_count"] == c["source_face_count"] == 3,
                "unexpected cylinder source")
        face, = [f for f in c["faces"] if f["geometry"]["surface_kind"] == "cylinder"]
        cylinder = face["geometry"]["surface_geometry"]["cylinder"]
        require(face["exact_native_owner"] and near(cylinder["radius_mm"], 4), "wrong cylinder")
        ends.append(dict(component_name=c["name"], face_index=face["index"], surface_kind="cylinder"))
        cylinders.append(cylinder)
    require(cylinders[0] == cylinders[1] and ends[0]["face_index"] == ends[1]["face_index"],
            "different cylinder roles")
    return ends, cylinders[0]


def check_pose(reference, cylinder):
    origins, axes = [], []
    for pose in reference["transforms"]:
        def rotate(v):
            return [sum(v[j] * pose[3*j+k] for j in range(3)) for k in range(3)]
        axes.append(rotate(cylinder["axis_direction"]))
        origins.append([x + pose[9+k]*1000 for k, x in enumerate(rotate(cylinder["axis_point_mm"]))])
    axis, other = axes
    delta = [b-a for a, b in zip(*origins)]
    offset = math.hypot(*(delta[i-2]*axis[i-1] - delta[i-1]*axis[i-2] for i in range(3)))
    dot = sum(a*b for a, b in zip(axis, other))
    require(near(dot, -1, 1e-8) and near(offset, 0), "not a solved reversed concentric")
    return dict(axes=axes, origins_mm=origins, signed_dot=dot, offset_mm=offset)


def same_assembly(current, opened):
    return (current["active"] is opened["active"] is True
            and current["modified"] is opened["modified"] is False
            and current["type"] == opened["type"] == 2
            and current["update_stamp"] == opened["update_stamp"]
            and current["document_id"] == opened["document_id"]
            and Path(current["path"]).samefile(opened["path"]))


def _write(trial, path, pid, record):
    require(not any(p.exists() or p.is_symlink() for p in (trial.part, trial.empty, path)), "nonempty fixture")
    trial.fixture(None)
    asm = trial.root/"reverse.SLDASM"
    part_sha, blank = sha(trial.part), sha(trial.empty)
    duplicate(trial.empty, asm, blank)
    source = trial.opened(trial.part, True)
    doc = trial.opened(asm, False)
    token = trial.lease(doc)
    targets = trial.bound("targets", trial.asm.mates.targets, doc, token)
    require(not targets["mates"] and same_assembly(targets["document"], doc), "requires empty MateGroup")
    ends, cylinder = _cylinders(targets["census"], trial.part)
    first, second = targets["census"]["components"]
    require(sha(asm) == blank and sha(trial.part) == part_sha, "pre-write drift")
    result = trial.bound("reverse", trial.asm.mates.create, doc, token, kind="concentric",
                         alignment="anti-aligned", snapshot_id=targets["snapshot_id"],
                         fixed_face_index=ends[0]["face_index"], floating_face_index=ends[1]["face_index"])
    dirty, mate, ref = result["document"], result["mate"], result["concentric_reference"]
    require(all(result["mutation"][k] is True for k in ("attempted", "creation_returned", "may_have_changed"))
            and dirty["document_id"] == doc["document_id"] and dirty["modified"]
            and dirty["update_stamp"] == result["update_stamp"] != doc["update_stamp"]
            and mate["kind"] == "concentric" and mate["alignment"] == "anti-aligned" and mate["endpoints"] == ends
            and vector(first["transform"], ref["transforms"][0])
            and not vector(second["transform"], ref["transforms"][1])
            and sha(asm) == blank and sha(trial.part) == part_sha, "unexpected solve")
    record(solved=check_pose(ref, cylinder))
    save = trial.bound("save", trial.doc.save, dirty, token)
    clean = saved(save, asm, dirty)
    digest = sha(asm)
    require(digest != blank and sha(trial.part) == part_sha, "unexpected save")
    trial.close(clean, token, source)
    require(sha(asm) == digest and sha(trial.part) == part_sha and sha(trial.empty) == blank, "close drift")
    manifest = dict(writer_pid=pid, session=trial.client.session_id, reference=ref, endpoints=ends,
                    cylinder=cylinder, assembly_sha256=digest, source_sha256=part_sha)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, allow_nan=False, sort_keys=True)
    record(manifest_sha256=sha(path), assembly_sha256=digest, source_sha256=part_sha)


def _read(trial, path, pid, record):
    digest = sha(path)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    ref = manifest["reference"]
    asm = Path(ref["assembly_path"])
    part = Path(ref["source_path"])
    require(asm.is_absolute() and part.is_absolute() and asm.name == "reverse.SLDASM"
            and part.name == PART and part.parent == asm.parent
            and manifest["writer_pid"] != pid and manifest["session"] != trial.client.session_id,
            "wrong source or repeated process")
    trial.part = part
    def unchanged():
        require(sha(path) == digest and sha(part) == manifest["source_sha256"]
                and sha(asm) == manifest["assembly_sha256"], "files changed")
    unchanged()
    source = trial.opened(part, True)
    doc = trial.opened(asm, True)
    token = trial.lease(doc)
    listing = trial.bound("verify-original", trial.asm.mates.list, doc, token, concentric_reference=ref)
    mate, = listing["mates"]
    require(listing["concentric_reference"] == ref and same_assembly(listing["document"], doc)
            and listing["read_gate"]["write_authorized"] is False
            and mate["name"] == ref["mate_name"] and mate["alignment"] == "anti-aligned"
            and mate["kind"] == "concentric" and mate["endpoints"] == manifest["endpoints"], "mate changed")
    faces = trial.bound("read-faces", trial.asm.targets.list, doc, token, components=ref["components"])
    census = faces["census"]
    ends, cylinder = _cylinders(census, part)
    poses = [c["transform"] for c in census["components"]]
    require(census["assembly"] == listing["read_gate"]["assembly"] and same_assembly(faces["document"], doc)
            and ends == mate["endpoints"] and cylinder == manifest["cylinder"]
            and all(vector(old, new) for old, new in zip(ref["transforms"], poses)), "identity or pose drift")
    record(reopened=check_pose(dict(transforms=poses), cylinder), original_references=3)
    trial.close(doc, token, source)
    unchanged()
    record(verified=True, manifest_sha256=digest)


def run(mode, endpoint, base, record):
    require(mode in ("write", "read") and endpoint.startswith("127.0.0.1:"), "wrong phase or endpoint")
    client = Client(endpoint=endpoint, session_id="reverse-"+uuid4().hex, timeout_seconds=150)
    trial = CylinderTrial(client, record, base)
    runtime = trial.call("runtime", client.daemon.runtime_status)
    pid = runtime["daemon_sw_pid"]
    require(runtime["daemon_sw_owned"] is True and type(pid) is int and pid > 0
            and runtime["other_sw_running"] is False and runtime["daemon_state"] == "ready"
            and trial.call("empty", trial.doc.list)["count"] == 0, "host not isolated")
    record(phase=mode, cad_pid=pid)
    handler = _write if mode == "write" else _read
    handler(trial, base/"concentric.json", pid, record)
