"""Public SDK test of face and offset-datum supports, without translated sketch names."""
import math
from pathlib import Path

from verify_hub_sdk import digest, require
from verify_loops_transports import outline


def run_support(client, path, record, previous=None, *, use_datum=True):
    path, doc = Path(path), client.document
    require(path.is_absolute() and path.suffix.lower() == ".sldprt", "part path required")

    def call(method, **kwargs):
        reply = method(**kwargs)
        record(sdk_input=kwargs, sdk=reply.raw)
        require(not reply.replayed, "unexpected replay")
        return reply.require_result()

    require(call(doc.list)["count"] == 0, "exclusive host required")
    lease = {}
    if previous is None:
        require(not path.exists() and not path.is_symlink(), "fresh output required")
        desc = call(doc.create, type="part")["document"]
        lease["lease_id"] = call(doc.lease.acquire, document_id=desc["document_id"],
                                 ttl_seconds=300)["lease"]["lease_id"]
    else:
        require(previous["sha256"] == digest(path), "wrong part")
        opened = call(doc.open, path=str(path), mode="resolved", read_only=True)
        desc = opened["document"]
        require(opened["open_mode"]["actual"] == "resolved" and opened["open_mode"]["actual_read_only"]
                and not desc["modified"], "reader is not clean")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])

    def write(method, **parameters):
        result = call(method, **parameters, **ctx, **lease)
        d = result["document"]
        require(d["document_id"] == ctx["document_id"] and d["active"], "unexpected model")
        ctx["expected_update_stamp"] = d["update_stamp"]
        return result

    def change(plane, support, box, mode, gap):
        loops = [outline(*box)]
        made = write(client.sketch.loops, plane=plane, support_id=support, loops=loops)
        require(made["support_verified"] and made["support_id"] == support, "unverified sketch")
        sketch_id = made["sketch"]["sketch_id"]
        frame = made["model_to_sketch_transform"]
        require(abs(abs(frame[5])-1) < 1e-8, "unexpected support normal")
        profile, = call(client.sketch.inspect, sketch_id=sketch_id, material_profiles=True,
                        **ctx)["material_profiles"]
        result = write(client.feature.extrude_profile, sketch_id=sketch_id, profile_id=profile["profile_id"],
                       depth_mm=gap+3, material=mode, support_distance_mm=gap,
                       reverse=(frame[5] > 0) == (mode == "cut"))
        require(result["geometry_verification"]["passed"] and result["plane"] == "sketch",
                "unverified material change")

    if previous is None:
        if use_datum:
            datum = write(client.plane.offset, base_plane="top", distance_mm=30)["plane"]["feature_id"]
        sketch = write(client.sketch.rectangle, plane="top", width_mm=80., height_mm=60.)
        write(client.feature.extrude, sketch_id=sketch["sketch"]["sketch_id"], depth_mm=28., merge=True)
        faces = call(client.entity.list, kind="face", **ctx)["entities"]
        top, = [f for f in faces if math.dist(f["surface_geometry"]["plane"]["outward_normal"], [0, 1, 0]) < 1e-6]
        change("face", top["entity_id"], ((-6,-4), (6,-4), (6,4), (-6,4)), "add", 0.)
        if use_datum:
            change("reference", datum, ((14,-5), (22,-5), (22,5), (14,5)), "cut", 2.)
    measured = call(doc.measure, **ctx)["metrics"]
    expected = 80*60*28 + 12*8*3 - (8*10*3 if use_datum else 0)
    require(measured["solid_body_count"] == 1 and abs(measured["volume_mm3"]-expected) < 1e-5, "wrong volume")
    faces = call(client.entity.list, kind="face", **ctx)["entities"]
    require(len(faces) == (16 if use_datum else 11), "unexpected face count")
    for sign, height, area in [(1,31,96)] + ([(1,25,80)] if use_datum else []):
        hits = []
        for row in faces:
            plane = row["surface_geometry"]["plane"]
            if (abs(plane["point_mm"][1]-height)<1e-6 and abs(plane["outward_normal"][1]-sign)<1e-6
                    and abs(row["area_mm2"]-area)<1e-5):
                hits.append(row)
        require(len(hits) == 1, "missing or duplicate end")
    if previous is None:
        saved = write(doc.save_as, output=str(path))
        require(saved["api_saved"] and not saved["save_errors"] and not saved["save_warnings"]
                and not saved["document"]["modified"], "unclean save")
    receipt = dict(sha256=digest(path), volume=measured["volume_mm3"], face_count=len(faces))
    require(call(doc.close, **ctx, **lease)["closed"] and call(doc.list)["count"] == 0
            and digest(path) == receipt["sha256"], "unexpected close")
    record(support_result=receipt)
    return receipt
