"""Replay trimmed-face sampling on the saved two-solid grid fixture."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def verify(folder):
    _, events = records(folder, "near01",
        "5eae2afd3b1312164c61173d2097f9f99add7b7281446c66f98fd558c43a813c", 0)
    saved = "651082adff8877540f6927f251d431b651dcc2406fdf6135ceb6f4193365d19d"
    require(dict(closed=saved, source=saved) in events and {"business": True} in events
            and events[-1] == {"complete": True}, "changed file or incomplete run")
    mode, = [e["opened"]["open_mode"] for e in events if "opened" in e]
    require(mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
            and dict(stamp=299, final=299, dirty=False) in events, "unexpected reader state")
    result, = [e["closest"] for e in events if "closest" in e]
    validate_operation_result("entity.closest-points", result)
    require(result["ok"] and result["observation"]["after"]["configuration"] == "P0B"
            and result["document"]["update_stamp"] == 299 and not result["document"]["modified"]
            and result["body_count"] == 2 and result["face_count"] == 18, "wrong scope")
    expected = [
        ([36, 35, 5], [37, 35, 5], 1, 12),
        ([36, 35, 11], [37, 35, 10], 2, 12),
        ([52, 28, 12], [50, 30, 10], 3, 12),
        ([0, 0, 4], [0, 0, 3], 1, 6),
        ([39, 38, 11], [39, 38, 10], 1, 12),
    ]
    rows = result["samples"]
    require(len(rows) == len(expected) + 1 and rows[0] == rows[-1], "repeated sample mismatch")
    for row, (point, target, ties, count) in zip(rows, expected):
        faces = result["bodies"][row["body_index"]]["faces"]
        require(row["input_mm"] == point and math.dist(row["point_mm"], target) < 1e-6
                and row["tied_faces"] == ties and len(faces) == count, "wrong point, ties or body")
        if ties == 1:
            face = faces[row["face_index"]]
            if point[2] == 5:
                cylinder = face["surface_geometry"]["cylinder"]
                require(abs(cylinder["radius_mm"] - 2) < 1e-6 and
                        math.dist(cylinder["axis_point_mm"][:2], [35, 35]) < 1e-6, "wrong hole")
            else:
                require(face["surface_geometry"]["plane"]["outward_normal"] == [0, 0, 1],
                        "wrong upper face")
    print("Verified hole wall, rim, outer corner, both solids and repeated input.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
