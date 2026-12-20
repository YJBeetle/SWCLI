"""Independently check the grid via the current-configuration surface operation."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def verify(folder):
    _, events = records(folder, "surfaces01",
        "32b5beb073069d55c572962c7721f4dc1f97e3ff8ceb16376e2af257ce830558", 0)
    saved = "651082adff8877540f6927f251d431b651dcc2406fdf6135ceb6f4193365d19d"
    require(dict(closed=saved, source=saved) in events and {"business": True} in events
            and events[-1] == {"complete": True}, "model changed or incomplete read")
    mode, = [e["opened"]["open_mode"] for e in events if "opened" in e]
    require(mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
            and dict(stamp=299, final=299, dirty=False) in events, "unexpected reader state")
    result, = [e["surfaces"] for e in events if "surfaces" in e]
    validate_operation_result("entity.surfaces", result)
    require(result["ok"] and result["observation"]["after"]["configuration"] == "P0B"
            and result["document"]["update_stamp"] == 299 and not result["document"]["modified"],
            "unexpected document or configuration")
    block, plate = sorted((b["faces"] for b in result["bodies"]), key=len)
    require(len(block) == 6 and len(plate) == 12 and all(f["surface_kind"] == "plane" for f in block)
            and sum(f["surface_kind"] == "plane" for f in plate) == 7, "unexpected planar surfaces")
    walls = [f for f in plate if f["surface_kind"] == "cylinder"]
    require(len(walls) == 5, "incomplete cylinder census")
    centers = []
    for face in walls:
        cylinder = face["surface_geometry"]["cylinder"]
        radius = cylinder["radius_mm"]
        if abs(radius - 5) < 1e-6:
            require(abs(face["area_mm2"] - 50 * math.pi) < 1e-5, "wrong outer arc")
            continue
        require(abs(radius - 2) < 1e-6 and abs(face["area_mm2"] - 40 * math.pi) < 1e-5
                and math.hypot(*cylinder["axis_direction"][:2]) < 1e-9, "wrong hole wall")
        centers.append(cylinder["axis_point_mm"][:2])
    require(len(centers) == 4 and all(sum(math.dist((x, y), c) < 1e-6 for c in centers) == 1
            for x in (35, 44) for y in (35, 41)), "missing or duplicate hole axis")
    print("Verified 18 faces across two solids, including four hole axes and the outer arc.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
