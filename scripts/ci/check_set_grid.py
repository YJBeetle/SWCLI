"""Replay public grid requests and verify the independently reopened model."""
from swcli.result_schemas import validate_operation_result
import math
from pathlib import Path
import sys

from check_circle_relations import body_geometry
from check_hole_pitch import bindings, inspect_grid
from check_parametric_diagnostics import records, require


def verify(folder):
    writer, w = records(folder, "setgrid01",
        "9ab01d39d6e538da48b68c2cfe35b030a237d22c4b86eca4ce885fb622321288", 0)
    reader, r = records(folder, "setgridread01", "b40e5105d580581705c189f658703a8c9f7a1fea8be259bcd6d4be3de4cf9973", 0)
    source = "0dafad58e8d60ff2cfbf4aa0bb95a0c05043654d9a33d15c806af6c444a40500"
    saved = "651082adff8877540f6927f251d431b651dcc2406fdf6135ceb6f4193365d19d"
    require(writer != reader and dict(closed=saved, source=source) in w
            and dict(closed=saved, source=saved) in r and all({"business": True} in events
            and events[-1] == {"complete": True} for events in (w, r)), "file or process mismatch")
    results = [e["grid"] for e in w if "grid" in e]
    for result in results:
        validate_operation_result("sketch.set-grid", result)
    unsafe, wrong, touch, change, stale, down, up = results
    for refusal, reason, stamp in ((unsafe, "intermediate", 278), (wrong, "initial grid diameter", 278),
                                   (touch, "touch", 278), (stale, "anchor", 293)):
        require(not refusal["ok"] and not refusal["may_have_changed"] and reason in refusal["error"]["message"]
                and refusal["document"]["update_stamp"] == stamp, "invalid refusal")
    require(change["anchor_id"] == stale["anchor_id"] and change["original_center_mm"] == [39.5, 38]
            and change["completed_steps"] == ["width", "center_x", "height", "center_y", "diameter"]
            and down["completed_steps"] == up["completed_steps"] == ["diameter"], "unexpected edit order")
    for edit, diameter in ((change, 4), (down, 3.5), (up, 4)):
        require(edit["ok"] and edit["drivers"] == change["drivers"] and edit["diameter_mm"] == diameter
                and (edit["pitch_x_mm"], edit["pitch_y_mm"]) == (9, 6), "wrong target")
    body_geometry(w, 2, 4000 - 285 * math.pi, xs=(35, 44), ys=(35, 41))
    save, = [e["saved"] for e in w if "saved" in e]
    require(save["api_saved"] and not save["document_after"]["modified"]
            and save["save_errors"] == save["save_warnings"] == 0, "save failed")
    mode, = [e["opened"]["open_mode"] for e in r if "opened" in e]
    require(mode["actual_read_only"] and not mode["view_only"] and mode["actual"] == "resolved"
            and dict(stamp=299, final=299, dirty=False) in r, "reader state changed")
    params = inspect_grid(r, 9, 6, anchor=(35, 35), diameter=4)
    bindings(r, params, 9, 6, anchor=(35, 35))
    require([params[i]["native_name"] for i in (3, 1, 4, 2, 0)] == change["drivers"], "dimension names changed")
    print("Verified re-centering after each axis, diameter change and independent reopen.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
