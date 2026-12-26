"""Exercise two disjoint material changes using only the public SDK."""
import math
from pathlib import Path

from swcli.sdk import parse_batch_plan
from verify_hub_sdk import require, digest
from verify_profile_diameters import BRACKET, fixture


def run_material(client, path, record, previous=None, *, reader=None, reader_pid=None):
    doc = client.document
    path = Path(path)
    assert path.is_absolute() and path.suffix.lower() == ".sldprt"

    def call(method, **parameters):
        response = method(**parameters)
        record(sdk_input=parameters, sdk=response.raw)
        require(not response.replayed, "unexpected replay")
        return response.require_result()

    require(call(doc.list)["count"] == 0, "empty host required")
    if previous is None:
        require(not path.exists() and not path.is_symlink(), "fresh part required")
        desc = call(doc.create, type="part")["document"]
    else:
        require(digest(path) == previous["sha256"], "input changed")
        opened = call(doc.open, path=str(path), mode="resolved", read_only=True)
        desc = opened["document"]
        require(opened["open_mode"]["actual"] == "resolved" and opened["open_mode"]["actual_read_only"]
                and not desc["modified"], "expected clean resolved reader")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    lease = {}

    def advance(result):
        doc = result["document"]
        require(doc["document_id"] == ctx["document_id"] and doc["active"], "writer target changed")
        ctx["expected_update_stamp"] = doc["update_stamp"]

    def write(method, **parameters):
        result = call(method, **ctx, **lease, **parameters)
        advance(result)
        return result

    volume = 100*60*10
    for sign, net, depth in ((-1, 40*28-6*math.pi*1.5**2, 3.), (1, 24*20/2-math.pi*2.25**2, 4.)):
        volume += sign*net*depth
    if previous is None:
        held = call(doc.lease.acquire, document_id=ctx["document_id"], ttl_seconds=300)
        lease["lease_id"] = held["lease"]["lease_id"]
        if reader is not None:
            baseline = write(doc.save_as, output=str(path))
            require(baseline["api_saved"] and baseline["save_errors"] == baseline["save_warnings"] == 0,
                    "initial save failed")
        rectangle = write(client.sketch.rectangle, plane="front", width_mm=100., height_mm=60.,
                          center_x_mm=25., center_y_mm=0.)
        write(client.feature.extrude, sketch_id=rectangle["sketch"]["sketch_id"], depth_mm=10., merge=True)
        for mode, x, y, depth, reverse in (("cut", 0., 0., 3., False), ("add", 50., 4., 4., True)):
            sketch = write(client.sketch.loops, plane="front", loops=fixture(BRACKET))["sketch"]["sketch_id"]
            inspect = dict(operation="sketch.inspect", parameters=dict(sketch_id=sketch, material_profiles=True))
            bind = {"$ref": dict(step=1, field="material_profiles", point_mm=dict(x=x, y=y))}
            extrude = dict(operation="feature.extrude-profile", parameters=dict(
                sketch_id=sketch, profile_id=bind, depth_mm=depth, reverse=reverse, material=mode))
            plan = [inspect, extrude]
            if reader is not None:
                plan.extend([dict(operation="document.save"), dict(operation="batch.verify-reopen")])
            receipts = client.execute_batch(parse_batch_plan(plan), **ctx, **lease, reader=reader, reader_pid=reader_pid)
            for r in receipts:
                record(batch_operation=r.operation, status=r.status, error=str(r.error),
                       receipt=r.response.raw if r.response is not None else None, verification=r.verification)
            require(all(r.status == "succeeded" for r in receipts), mode + " did not succeed")
            result = receipts[1].response.require_result()
            require(result["material"] == mode and result["selected_contour_count"] == (7 if mode=="cut" else 2),
                    "wrong contour or material")
            advance(result)
            if reader is not None:
                report = receipts[-1].verification
                require(report["sha256"] == digest(path) and report["reader_closed"]
                        and report["geometry"]["material"] == mode, "verification differs")
                saved = receipts[2].response.require_result()
                after = saved["document_after"]
                require(saved["document"]["document_id"] == ctx["document_id"]
                        and after["path"] == str(path) and after["modified"] is False,
                        "wrong document or dirty save")
                ctx["expected_update_stamp"] = after["update_stamp"]
    state = call(doc.diagnose, **ctx)
    require(state["diagnostics"]["healthy"] and not state["diagnostics"]["truncated"], "unhealthy part")
    actual = call(doc.measure, **ctx)["metrics"]
    require(actual["solid_body_count"] == 1 and abs(actual["volume_mm3"]-volume)<1e-5, "wrong net volume")
    faces = call(client.entity.list, kind="face", **ctx)["entities"]
    require(len(faces) == 29, "unexpected face count")
    cylinders = [row["surface_geometry"]["cylinder"] for row in faces if row["surface_kind"] == "cylinder"]
    for x, y, r in [(*p, 1.5) for p in BRACKET.holes]+[(52., 6., 2.25)]:
        require(sum(math.dist(row["axis_point_mm"][:2], (x,y)) < 1e-6 and abs(row["radius_mm"]-r) < 1e-6
                    for row in cylinders) == 1, "island or hole position differs")
    if previous is None and reader is None:
        saved = write(doc.save_as, output=str(path))
        require(saved["api_saved"] and not saved["save_errors"] and not saved["save_warnings"]
                and not saved["document"]["modified"], "save not clean")
    result = dict(sha256=digest(path), volume=actual["volume_mm3"], area=actual["surface_area_mm2"],
                  cylinders=len(cylinders), face_count=len(faces))
    if previous:
        require(all(math.isclose(result[k], previous[k], rel_tol=1e-8) for k in ("volume", "area")),
                "material changed on reopen")
    require(call(doc.close, **ctx, **lease)["closed"] and call(doc.list)["count"] == 0
            and digest(path) == result["sha256"], "close changed document")
    record(material_result=result)
    return result
