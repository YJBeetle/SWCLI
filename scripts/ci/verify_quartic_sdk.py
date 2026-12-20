"""Native SDK regression on a disposable copy of the synthetic ring02 part."""
import math
from pathlib import Path
import shutil

from verify_hub_sdk import digest, require

SOURCE = "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6"
BEFORE = ['2.7+"bulge"*t*(1-t)', '30*t', '0*t']
AFTER = [BEFORE[0]+'*(1-t*(1-t))', *BEFORE[1:]]


def samples(t, quartic):
    bend = t*(1-t)
    radius = 2.7 + 2*bend*(1-bend if quartic else 1)
    return [[radius*math.cos(i*math.pi/10), 30*t, radius*math.sin(i*math.pi/10)] for i in range(20)]


def verify_faces(closest):
    assignment = None
    for t in (.25, .5, .75):
        for target in (True, False):
            points = samples(t, target)
            rows = closest(points)
            require(len(rows) == 20 and all(p["input_mm"] == q for p, q in zip(rows, points)), "missing sample")
            if target:
                indices = [(p["body_index"], p["face_index"]) for p in rows]
                require(len(set(indices)) == 20 and (assignment is None or assignment == indices),
                        "cut faces missing or inconsistent")
                assignment = indices
                require(all(p["tied_faces"] == 1 and p["distance_mm"] < .01 for p in rows), "off new face")
            else:
                require(all(p["distance_mm"] > .05 for p in rows), "old profile still present")


def run_stage(client, source, path, record, *, expected_digest=None):
    def ok(reply):
        record(sdk=reply.raw)
        return reply.require_result()

    doc = client.document
    reading = expected_digest is not None
    key = expected_digest if reading else SOURCE
    require(ok(doc.list())["count"] == 0 and digest(source) == key, "wrong session or input")
    with source.open("rb") as src, path.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    require(digest(path) == key, "copy mismatch")
    opened = ok(doc.open(path=str(path), mode="resolved", read_only=reading))
    desc, mode = opened["document"], opened["open_mode"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] is reading and not mode["view_only"]
            and not desc["modified"] and Path(desc["path"]) == path and desc["active"], "unexpected open state")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    result = ok(doc.diagnose(parametric=True, **ctx))
    frame = result["parametric"]
    guide = frame["features"][-4]
    curve, = guide["equation_curves"]
    require(curve["xyz"] == (AFTER if reading else BEFORE) and frame["scope"] == "tree_end",
            "unexpected initial guide")
    write = {}
    if not reading:
        lease = ok(doc.lease.acquire(document_id=desc["document_id"], ttl_seconds=240))
        write["lease_id"] = lease["lease"]["lease_id"]
        result = ok(doc.set_curve(configuration=frame["configuration"], sketch=guide["name"],
                                  segment_id=curve["segment_id"], expected_xyz=BEFORE, xyz=AFTER, **ctx, **write))
        ctx["expected_update_stamp"] = result["parametric"]["update_stamp"]
        require(ctx["expected_update_stamp"] != desc["update_stamp"], "missing rebuild stamp")
    observed, = result["parametric"]["features"][-4]["equation_curves"]
    require(observed["xyz"] == AFTER and observed["locked"] == [False, False]
            and observed["parameter_range"] == [0., 1.] and result["diagnostics"]["healthy"]
            and result["needs_rebuild"] == 0, "unhealthy result")
    verify_faces(lambda points: ok(client.entity.closest_points(points_mm=points, **ctx))["samples"])
    if not reading:
        saved = ok(doc.save(**ctx, **write))
        after = saved["document_after"]
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not after["modified"] and Path(after["path"]) == path, "save failed")
        ctx["expected_update_stamp"] = after["update_stamp"]
    saved_key = digest(path)
    require(ok(doc.close(**ctx, **write))["closed"] and ok(doc.list())["count"] == 0, "close failed")
    require(digest(source) == key and digest(path) == saved_key and (saved_key == key) is reading,
            "unexpected disk change")
    return saved_key
