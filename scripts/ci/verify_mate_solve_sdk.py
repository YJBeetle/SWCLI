"""Supervised real distance solves, using only public SDK calls for CAD.

On a fresh exclusive Windows host call run("writer", endpoint, base, record,
cad_pid=owned_pid, template=part_template). Archive the events and wait for
clean host exit. On another fresh host call run("reader", endpoint, new_base,
record, cad_pid=new_pid, writer_root=base/"mate-solve", manifest_sha256=digest).
The supervisor owns process identity, native trace, timeout and failure cleanup.
record(**event) must persist each event, including SDK envelopes, immediately.
Never retry an ambiguous write. These are discrete mate solves, not a motion
scan, DOF measurement or cross-process persistent-reference identity proof.
"""
import hashlib
import json
import math
from pathlib import Path
from uuid import uuid4

from swcli.sdk import Client

CASES = {"five": 5., "seven": 7.5, "edited": 10., "direct": 10.}
PART = "solve.SLDPRT"
EMPTY = "empty.SLDASM"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    require(path.is_file() and not path.is_symlink(), "missing or redirected fixture")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def duplicate(source, dest, digest):
    require(sha(source) == digest, "source changed")
    with dest.open("xb") as stream:
        stream.write(source.read_bytes())
    require(sha(dest) == digest == sha(source), "copy mismatch")


def near(x, y, tolerance=1e-5):
    return type(x) in (int, float) and math.isfinite(x) and abs(x-y) <= tolerance


def vector(values, expected, tolerance=1e-10):
    return len(values) == len(expected) and all(near(x, y, tolerance) for x, y in zip(values, expected))


def frame(census, mates, distance, part, assembly, config, readonly, stamp, *, coaxial=False):
    """Measure the two part-model bottom planes independently of the mate value."""
    state = census["assembly"]
    require(assembly.samefile(state["path"]) and state["update_stamp"] == stamp
            and state["readonly"] is readonly and state["modified"] is state["view_only"] is False,
            "wrong assembly context")
    components = census["components"]
    require(len(components) == 2, "expected two instances")
    endpoints, poses, points, normals = [], [], [], []
    for i, c in enumerate(components):
        source = c["source_state"]
        require(c["fixed"] is (i == 0) and c["name"] == f"{part.stem}-{i+1}"
                and part.samefile(c["path"]) and part.samefile(source["path"])
                and source["configuration"] == config and source["readonly"] is True
                and source["modified"] is source["view_only"] is False, "unexpected instance or source")
        t = c["transform"]
        require(len(t) == 16 and vector(t[:9], [1,0,0,0,1,0,0,0,1]) and vector(t[12:], [1,0,0,0]),
                "rotation or scale drift")
        expected = [0, 0, -.005] if not i else [.03, .01, .015 if distance is None else -.005-distance/1000]
        if coaxial:
            expected[:2] = [0., 0.]
        require(vector(t[9:12], expected), "unexpected solved translation")
        faces = c["faces"]
        require(c["source_face_count"] == c["component_face_count"] == len(faces) == 3
                and all(f["index"] == j and f["exact_native_owner"] is True for j, f in enumerate(faces)),
                "incomplete cylinder census")
        planes = [(f["index"], f["geometry"]["surface_geometry"]["plane"]) for f in faces
                  if f["geometry"]["surface_kind"] == "plane"]
        cylinder, = [f["geometry"]["surface_geometry"]["cylinder"] for f in faces
                     if f["geometry"]["surface_kind"] == "cylinder"]
        require(near(cylinder["radius_mm"], 4) and near(abs(cylinder["axis_direction"][2]), 1)
                and sorted(round(p["point_mm"][2], 6) for _, p in planes) == [0, 10], "wrong cylinder")
        index, plane = next((j, p) for j, p in planes if near(p["point_mm"][2], 0))
        require(vector(plane["outward_normal"], [0, 0, -1]), "unexpected bottom plane")
        endpoints.append(dict(component_name=c["name"], face_index=index, surface_kind="plane"))
        poses.append(t)
        def rotate(v):
            return [sum(t[3*j+k]*v[j] for j in range(3)) for k in range(3)]
        points.append([x+t[9+k]*1000 for k, x in enumerate(rotate(plane["point_mm"]))])
        normals.append(rotate(plane["outward_normal"]))
    gap = sum((b-a)*n for a, b, n in zip(*points, normals[0]))
    require(near(gap, -20 if distance is None else distance) and vector(*normals), "wrong signed gap")
    name = None
    if distance is None:
        require(not mates, "baseline already constrained")
    else:
        mate, = mates
        require(mate["endpoints"] == endpoints and mate["kind"] == "distance" and mate["alignment"] == "aligned"
                and near(mate["distance_mm"], distance) and near(mate["solved_distance_mm"], gap), "mate mismatch")
        name = mate["name"]
    return dict(transforms=poses, points_mm=points, normals=normals, signed_gap_mm=gap,
                endpoints=endpoints, configuration=state["configuration"], mate_name=name)


def compare(a, b, *, same_mate=True):
    require(a["configuration"] == b["configuration"] and a["endpoints"] == b["endpoints"]
            and (not same_mate or a["mate_name"] == b["mate_name"])
            and near(a["signed_gap_mm"], b["signed_gap_mm"]), "mate or side changed")
    for key in ("transforms", "points_mm", "normals"):
        require(len(a[key]) == len(b[key]) == 2 and all(vector(x, y) for x, y in zip(a[key], b[key])),
                "pose or geometry changed")


def saved(result, path, doc):
    require(result["api_saved"] is True and all(type(result[k]) is int and result[k] == 0
            for k in ("save_errors", "save_warnings")), "save refused or warnings")
    require(result["document"]["document_id"] == doc["document_id"], "wrong save target")
    # Save3 returns a post-save summary without the registry ID.
    after = result.get("document_after", result["document"])
    require(after["modified"] is False and path.samefile(after["path"]), "save state mismatch")
    return dict(after, document_id=doc["document_id"])


class Trial:
    def __init__(self, client, record, root):
        self.client, self.record, self.root = client, record, root
        self.doc, self.asm = client.document, client.assembly
        self.part, self.empty = root/PART, root/EMPTY

    def call(self, label, method, **parameters):
        rid = str(uuid4())
        self.record(label=label, request_id=rid, parameters=parameters)
        response = method(request_id=rid, **parameters)
        self.record(label=label, sdk=response.raw)
        require(response.request_id == rid and not response.replayed, "receipt mismatch")
        result = response.require_result()
        require(result.get("ok", True) is True and result.get("session_id", self.client.session_id)
                == self.client.session_id, "wrong operation result")
        return result

    def lease(self, doc):
        lease = self.call("lease", self.doc.lease.acquire, document_id=doc["document_id"], ttl_seconds=600)["lease"]
        require(lease["document_id"] == doc["document_id"] and lease["session_id"] == self.client.session_id,
                "wrong lease")
        return lease["lease_id"]

    def bound(self, label, method, doc, token, **kw):
        return self.call(label, method, document_id=doc["document_id"], lease_id=token,
                         expected_update_stamp=doc["update_stamp"], **kw)

    def opened(self, path, readonly):
        reply = self.call("open", self.doc.open, path=str(path), mode="resolved", read_only=readonly)
        mode, d = reply["open_mode"], reply["document"]
        require(reply["api_errors"] == reply["api_warnings"] == 0 and mode["actual"] == "resolved"
                and mode["actual_read_only"] is readonly and mode["view_only"] is False
                and mode["matches_request"] is True and d["modified"] is False and path.samefile(d["path"])
                and d["type"] == (1 if path == self.part else 2), "open mismatch")
        return d

    def close(self, d, lease, source=None):
        result = self.bound("close", self.doc.close, d, lease, discard=False)
        require(result["closed"] is True and result["discard"] is False, "close failed")
        rows = self.call("remaining", self.doc.list)["documents"]
        if rows:
            other, = rows
            require(source and other["document_id"] == source["document_id"] and not other["modified"]
                    and self.part.samefile(other["path"]), "unknown remaining document")
            self.close(other, self.lease(other))

    def fixture(self, template):
        options = {"template": str(template)} if template is not None else {}
        d = self.call("new-part", self.doc.create, type="part", **options)["document"]
        token = self.lease(d)
        circle = self.bound("circle", self.client.sketch.circle, d, token, plane="front", radius_mm=4)
        boss = self.bound("boss", self.client.feature.extrude, circle["document"], token,
                          sketch_id=circle["sketch"]["sketch_id"], depth_mm=10)
        require(boss["geometry_verification"]["passed"] is True, "cylinder failed")
        save = self.bound("save-part", self.doc.save_as, boss["document"], token, output=str(self.part))
        self.close(saved(save, self.part, d), token)
        digest = sha(self.part)
        source = self.opened(self.part, True)
        d = self.call("new-assembly", self.doc.create, type="assembly")["document"]
        token = self.lease(d)
        config = ""
        for i, (x, y, z) in enumerate(((0, 0, 0), (30, 10, 20)), 1):
            reply = self.bound("insert", self.asm.add_component, d, token, path=str(self.part),
                               configuration=config, x_mm=x, y_mm=y, z_mm=z)
            d, c = reply["document"], reply["component"]
            require(reply["component_count_after"] == i and self.part.samefile(c["path"])
                    and c["configuration"] and (i == 1 or c["configuration"] == config), "insert mismatch")
            config = c["configuration"]
        save = self.bound("save-empty", self.doc.save_as, d, token, output=str(self.empty))
        self.close(saved(save, self.empty, d), token, source)
        require(sha(self.part) == digest, "source changed")
        return config

    def solve(self, manifest, case):
        asm = self.root/(case+".SLDASM")
        hashes = manifest["files"]
        duplicate(self.empty, asm, hashes[EMPTY])
        source = self.opened(self.part, True)
        doc = self.opened(asm, False)
        token = self.lease(doc)
        mates = self.asm.mates
        targets = self.bound("targets", mates.targets, doc, token)
        before = frame(targets["census"], targets["mates"], None, self.part, asm,
                       manifest["config"], False, doc["update_stamp"])
        self.record(case=case, initial=before)
        indices = [e["face_index"] for e in before["endpoints"]]
        prior = hashes[EMPTY]
        for step in (("seven", "edited") if case == "edited" else (case,)):
            editing = step == "edited"
            params = dict(snapshot_id=targets["snapshot_id"], distance_mm=CASES[step])
            if editing:
                params["mate_id"] = targets["mates"][0]["mate_id"]
            else:
                params.update(kind="distance", fixed_face_index=indices[0], floating_face_index=indices[1])
            require(sha(asm) == prior and sha(self.part) == hashes[PART], "pre-write drift")
            result = self.bound(step, mates.edit if editing else mates.create, doc, token, **params)
            flag = "native_succeeded" if editing else "creation_returned"
            dirty = result["document"]
            require(all(result["mutation"][k] is True for k in ("attempted", flag, "may_have_changed"))
                    and not result.get("cleanup_errors") and dirty["modified"] is True
                    and dirty["document_id"] == doc["document_id"] and asm.samefile(dirty["path"])
                    and dirty["update_stamp"] == result["update_stamp"] != doc["update_stamp"]
                    and sha(asm) == prior and sha(self.part) == hashes[PART], "unexpected mutation")
            if editing:
                proof = result["distance_edit"]
                require(result["previous_mate"] == targets["mates"][0]
                        and near(proof["before_signed_gap_mm"], 7.5) and near(proof["after_signed_gap_mm"], 10)
                        and result["mate"]["name"] == result["previous_mate"]["name"]
                        and result["mate"]["endpoints"] == result["previous_mate"]["endpoints"],
                        "edit changed side or endpoints")
            save = self.bound("save-"+step, self.doc.save, dirty, token)
            doc = saved(save, asm, dirty)
            require(sha(asm) != prior and sha(self.part) == hashes[PART], "save byte mismatch")
            prior = sha(asm)
            targets = self.bound("after-"+step, mates.targets, doc, token)
            require(targets["mates"] == [result["mate"]], "mate changed on save")
            observed = frame(targets["census"], targets["mates"], CASES[step], self.part, asm,
                             manifest["config"], False, doc["update_stamp"])
            require(observed["endpoints"] == before["endpoints"]
                    and observed["configuration"] == before["configuration"], "endpoints or configuration changed")
            self.record(case=step, solved=observed)
            manifest["frames"][step] = observed
            if step == "seven":
                duplicate(asm, self.root/"seven.SLDASM", prior)
            hashes[step+".SLDASM"] = prior
        self.close(doc, token, source)
        check_files(self.root, hashes)

    def read(self, manifest, case):
        asm = self.root/(case+".SLDASM")
        source = self.opened(self.part, True)
        doc = self.opened(asm, True)
        token = self.lease(doc)
        listing = self.bound("list-"+case, self.asm.mates.list, doc, token)
        names = [self.part.stem+"-1", self.part.stem+"-2"]
        census = self.bound("faces-"+case, self.asm.targets.list, doc, token, components=names)
        observed = frame(census["census"], listing["mates"], CASES[case], self.part, asm,
                         manifest["config"], True, doc["update_stamp"])
        self.record(case=case, reopened=observed)
        compare(manifest["frames"][case], observed)
        current = self.call("inspect", self.doc.inspect, document_id=doc["document_id"])["document"]
        require(current == doc, "reader document drift")
        self.close(doc, token, source)
        check_files(self.root, manifest["files"])
        return observed


def check_files(root, hashes):
    for name, expected in hashes.items():
        require(sha(root/name) == expected, "fixture changed: "+name)


def run(mode, endpoint, base, record, *, cad_pid, template=None, writer_root=None, manifest_sha256=None):
    require(mode in ("writer", "reader") and endpoint.startswith("127.0.0.1:")
            and type(cad_pid) is int and cad_pid > 0, "expected supervised loopback daemon")
    writing = mode == "writer"
    root = (Path(base).resolve()/"mate-solve") if writing else Path(writer_root).resolve(strict=True)
    client = Client(endpoint=endpoint, session_id="solve-"+uuid4().hex, timeout_seconds=120)
    trial = Trial(client, record, root)
    runtime = trial.call("runtime", client.daemon.runtime_status)
    require(runtime["daemon_sw_owned"] is True and runtime["daemon_sw_pid"] == cad_pid
            and runtime["other_sw_running"] is False and runtime["daemon_state"] == "ready"
            and not trial.call("empty", client.document.list)["documents"], "host not exclusive and empty")
    if writing:
        require(Path(template).is_file() and Path(template).suffix.lower() == ".prtdot", "part template required")
        root.mkdir()
        config = trial.fixture(Path(template).resolve())
        manifest = dict(cad_pid=cad_pid, session=client.session_id, config=config, frames={},
                        files={PART: sha(trial.part), EMPTY: sha(trial.empty)})
        for case in ("five", "edited", "direct"):
            trial.solve(manifest, case)
        frames = manifest["frames"]
        compare(frames["edited"], frames["direct"], same_mate=False)
        with (root/"manifest.json").open("x", encoding="utf-8") as stream:
            json.dump(manifest, stream, allow_nan=False, sort_keys=True)
        manifest_sha256 = sha(root/"manifest.json")
    else:
        receipt = root/"manifest.json"
        require(sha(receipt) == manifest_sha256, "unbound writer manifest")
        manifest = json.loads(receipt.read_text(encoding="utf-8"))
        require(manifest["cad_pid"] != cad_pid and manifest["session"] != client.session_id
                and set(manifest["files"]) == {PART, EMPTY, *(k+".SLDASM" for k in CASES)}
                and set(manifest["frames"]) == set(CASES), "expected fresh reader and exact file set")
        check_files(root, manifest["files"])
        frames = {case: trial.read(manifest, case) for case in CASES}
        compare(frames["edited"], frames["direct"], same_mate=False)
        require(sha(receipt) == manifest_sha256, "writer manifest changed")
    record(manifest_sha256=manifest_sha256, phase=mode, cad_pid=cad_pid, frames=frames)
    return manifest_sha256
