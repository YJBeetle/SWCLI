"""Supervised public SDK reader of verify-concentric-alignment.py generated controls.

Use a new exclusive daemon. The supervisor owns process identity, trace, timeout
and shutdown. It must persist each record(**event) immediately. The SDK does not
receive the private reference bytes. Check those with the separate native reader.
"""
import math
from pathlib import Path
from uuid import uuid4

from swcli.sdk import Client

from gate_support.concentric_alignment import LABELS, PART, check_mate, load_controls, match_poses
from verify_mate_solve_sdk import Trial, near, require, vector


def frame(expected, listing, census, doc, part, assembly):
    """Independently recompute signed axes and radial separation from public faces."""
    check_mate(listing["mates"], expected)
    gate = listing["read_gate"]
    state = gate["assembly"]
    require(gate["write_authorized"] is False and gate["component_relationships_verified"] is True
            and state == census["assembly"] and state["update_stamp"] == doc["update_stamp"]
            and state["configuration"] == expected["assembly"]["configuration"]
            and assembly.samefile(state["path"]) and state["readonly"] is True
            and state["modified"] is state["view_only"] is False
            and listing["document"]["document_id"] == doc["document_id"]
            and census["all_faces_observed"] is True and census["face_count"] == 6,
            "wrong assembly context")
    components = census["components"]
    require(len(components) == len(gate["sources"]) == 2, "expected two complete sources")
    axes, origins = [], []
    for i, (component, source, end) in enumerate(zip(components, gate["sources"], expected["endpoints"])):
        origin = source["document"]
        require(component["name"] == source["component_name"] == end["component_name"]
                and component["fixed"] is (i == 0) and component["source_state"] == origin
                and part.samefile(component["path"]) and part.samefile(origin["path"])
                and origin["configuration"] == expected["source_configuration"]
                and origin["readonly"] is True and origin["modified"] is origin["view_only"] is False,
                "unexpected source, configuration or owner")
        faces = component["faces"]
        require(component["source_face_count"] == component["component_face_count"] == len(faces) == 3
                and all(f["index"] == j and f["exact_native_owner"] is True for j, f in enumerate(faces)),
                "incomplete face census")
        cylinder, = [f for f in faces if f["geometry"]["surface_kind"] == "cylinder"]
        local = cylinder["geometry"]["surface_geometry"]["cylinder"]
        require(cylinder["index"] == end["face_index"] and local == expected["source_cylinder"]
                and near(local["radius_mm"], 4), "wrong generated cylinder")
        pose = component["transform"]

        def rotate(v):
            return [sum(v[j] * pose[j*3+k] for j in range(3)) for k in range(3)]

        axis = rotate(local["axis_direction"])
        require(vector(axis, expected["assembly_axes"][i]), "assembly axis differs")
        axes.append(axis)
        origins.append([x + pose[9+k]*1000 for k, x in enumerate(rotate(local["axis_point_mm"]))])
    delta = [b-a for a, b in zip(*origins)]
    # Cross product gives orthogonal distance even when the instances slide axially.
    n = axes[0]
    offset = math.hypot(*(delta[i-2]*n[i-1]-delta[i-1]*n[i-2] for i in range(3)))
    dot = sum(a*b for a, b in zip(*axes))
    require(near(dot, 1 if expected["alignment"] == "aligned" else -1, 1e-8)
            and near(offset, 0), "unexpected signed axis or offset")
    match_poses(expected["transforms"], [c["transform"] for c in components])
    return dict(axes=axes, origins_mm=origins, signed_dot=dot, offset_mm=offset)


def _stale(trial, doc, lease):
    request_id = str(uuid4())
    params = dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"] + 1,
                  lease_id=lease, request_id=request_id)
    trial.record(label="stale", parameters=params)
    response = trial.asm.mates.list(**params)
    trial.record(label="stale", sdk=response.raw)
    require(response.request_id == request_id and not response.replayed and not response.success
            and not response.raw.get("outcome_unknown")
            and response.error is not None and response.error.code == "DocumentUpdateConflict"
            and "mates" not in (response.result or {}), "stale stamp did not refuse cleanly")


def run(endpoint, record, *, cad_pid, writer_root, manifest_sha256):
    require(endpoint.startswith("127.0.0.1:") and type(cad_pid) is int and cad_pid > 0,
            "expected supervised loopback daemon")
    root = Path(writer_root).resolve(strict=True)
    controls = load_controls(root, manifest_sha256, cad_pid=cad_pid)
    client = Client(endpoint=endpoint, session_id="alignment-"+uuid4().hex, timeout_seconds=120)
    trial = Trial(client, record, root)
    trial.part = root/PART
    runtime = trial.call("runtime", client.daemon.runtime_status)
    require(runtime["daemon_sw_owned"] is True and runtime["daemon_sw_pid"] == cad_pid
            and runtime["other_sw_running"] is False and runtime["daemon_state"] == "ready"
            and not trial.call("empty", trial.doc.list)["documents"], "host not exclusive and empty")
    frames = {}
    for label in LABELS:
        expected = controls[label]
        assembly = root/(label+".SLDASM")
        source = trial.opened(trial.part, True)
        doc = trial.opened(assembly, True)
        token = trial.lease(doc)
        _stale(trial, doc, token)
        listing = trial.bound("mates-"+label, trial.asm.mates.list, doc, token)
        names = [end["component_name"] for end in expected["endpoints"]]
        faces = trial.bound("faces-"+label, trial.asm.targets.list, doc, token, components=names)
        require(faces["document"]["document_id"] == doc["document_id"]
                and faces["read_gate"]["write_authorized"] is False, "wrong face census document or gate")
        frames[label] = frame(expected, listing, faces["census"], doc, trial.part, assembly)
        record(case=label, observations=frames[label])
        require(trial.call("inspect", trial.doc.inspect, document_id=doc["document_id"])["document"] == doc,
                "reader document drift")
        trial.close(doc, token, source)
        load_controls(root, manifest_sha256, cad_pid=cad_pid)
    record(cad_pid=cad_pid, manifest_sha256=manifest_sha256, frames=frames)
    return frames
