"""Replay the equal-radius, grid creation and single-axis edit sequence."""
import math
from pathlib import Path
import sys

from check_circle_relations import SOURCE
from check_parametric_diagnostics import records, require
from check_set_pitch import verify_saved_grid
from swcli.result_schemas import validate_operation_result


def verify(folder):
    writer, w = records(folder, "grid01",
        "49d3d91606e5bb4b2a965f8fb8a4ccb6ce2759ec379b9753d2a6c6081484d3a1", 0)
    reader, r = records(folder, "gridread01",
        "37b207b3258612c237650dbd12e13908a5d60e5f0b95ca44ac70b101d4f09971", 0)
    saved = "0dafad58e8d60ff2cfbf4aa0bb95a0c05043654d9a33d15c806af6c444a40500"
    require(writer != reader and dict(closed=saved, source=SOURCE) in w
            and dict(closed=saved, source=saved) in r and all({"business": True} in events
            and events[-1] == {"complete": True} for events in (w, r)), "file or process mismatch")
    calls = [e for e in w if "operation" in e]
    require({"pref": True} in w and all(e["restored"] is True for e in calls), "prompt changed")
    plain, link, wrong, grid, repeat, edit = [e["operation"] for e in calls]
    for result in (plain, wrong, grid, repeat):
        validate_operation_result("sketch.dimension-pitch", result)
    validate_operation_result("sketch.link-diameter", link)
    validate_operation_result("sketch.set-pitch", edit)
    require(link["ok"] and link["mode"] == "create" and link["from_mm"] == 3
            and link["diameter_mm"] == 3.5 and link["added_pairs"] == 3, "wrong initial drive")
    for result, reason, stamp in ((plain, "equal-radius", 267), (wrong, "anchor", link["document"]["update_stamp"]),
                                  (repeat, "external", grid["document"]["update_stamp"])):
        require(not result["ok"] and reason in result["error"]["message"] and not result["may_have_changed"]
                and not result["cleanup_errors"] and result["document"]["update_stamp"] == stamp,
                "invalid pre-write refusal")
    require(grid["ok"] and grid["anchor_id"] != wrong["anchor_id"] and grid["added_alignments"] == 4
            and grid["added_dimensions"] == 4 and grid["centers_mm"] == link["centers_mm"]
            and math.isclose(grid["diameter_mm"], 3.5) and grid["drivers"] == edit["drivers"],
            "wrong pitch creation")
    require(edit["ok"] and edit["completed_axes"] == ["x"] and edit["anchor_id"] == repeat["anchor_id"]
            and [edit[k] for k in ("from_x_mm", "from_y_mm", "pitch_x_mm", "pitch_y_mm")] == [12, 8, 11, 8]
            and math.isclose(edit["diameter_mm"], 3.5), "unexpected pitch change")
    verify_saved_grid(w, r, edit, 278)
    print("Verified linked diameter, grid creation, single-axis pitch edit and independent reopen.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
