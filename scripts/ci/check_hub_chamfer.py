"""Verify the public host operation and independent hub reader archives."""
import math
from pathlib import Path
import sys

from check_hub_cross import check_faces, check_rims, check_samples
from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def verify(folder):
    writer, events = records(folder, "hubpublic0502",
        "78c1aa53f796b7bbc5b0fe3c03d6eccbede10f613a1b7974c4d30f75bc29ec0f", 0)
    reader, reopened = records(folder, "hubpublicread0502",
        "7459f10cbe1d134cf0b8772763be572a43bc626545b1d2a4ae7060adb75e50b9", 0)
    require(writer != reader and events[-1] == reopened[-1] == {"complete": True}, "lifecycle")
    for group in (events, reopened):
        for e in group:
            if "op" in e:
                validate_operation_result(e["op"], e["raw"])
                require(e["raw"]["ok"], e["op"])
    rejected = [e["chamfer_refusal"] for e in events if "chamfer_refusal" in e]
    require(len(rejected) == 2, "missing negative controls")
    for refusal in rejected:
        validate_operation_result("feature.chamfer", refusal)
        require(not refusal["ok"] and not any(refusal["mutation"].values()), "unsafe refusal")
    edit, = [e["raw"] for e in events if e.get("op") == "feature.chamfer"]
    require(edit["verification"]["target"] == "cross-drilled-hub-outer-rim"
            and rejected[0]["entity_id"] != edit["entity_id"] == rejected[1]["entity_id"]
            and [r["distance_mm"] for r in rejected] == [2, 2.54], "target or distance")
    save, = [e["raw"] for e in events if e.get("op") == "document.save-as"]
    opened, faces, measure, cross, samples, edges = [e["raw"] for e in reopened if "op" in e]
    mode = opened["open_mode"]
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document"]["modified"] and save["output"] == opened["path"]
            and mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
            and {"unchanged": True} in reopened, "save and reopen")
    for result in (opened, faces, measure, cross, samples, edges):
        require(not result["document"]["modified"] and result["document"]["update_stamp"]
                == opened["document"]["update_stamp"], "read changed state")
    require(measure["metrics"]["solid_body_count"] == 1 and
            abs(measure["metrics"]["volume_mm3"] - edit["after_volume_mm3"]) < 1e-5, "volume")
    check_samples(cross["samples"])
    check_faces([f for f in faces["entities"] if f["surface_kind"] != "cone"], 2)
    check_rims(edges["entities"], [(6, 10), (8, 8)])
    cone, = [f for f in faces["entities"] if f["surface_kind"] == "cone"]
    g = cone["surface_geometry"]["cone"]
    require(math.dist(g["axis_point_mm"], [2, 1, 10]) < 1e-6 and
            math.dist(g["axis_direction"], [0, 0, 1]) < 1e-9 and abs(g["radius_mm"]-6) < 1e-6
            and abs(g["half_angle_rad"]-math.pi/4) < 1e-9, "cone parameters")
    points = [[2+r*x, 1+r*y, 16-r] for r in (6.25, 7, 7.75)
              for x, y in ((1, 0), (0, 1), (-1, 0), (0, -1))]
    require([item["face_id"] for item in samples["candidates"]] == [cone["entity_id"]]
            and [s["input_mm"] for s in samples["samples"]] == points
            and all(s["distance_mm"] < 1e-6 and math.dist(s["point_mm"], s["input_mm"]) < 1e-6
                    for s in samples["samples"]), "cone sampling")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
