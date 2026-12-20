"""Replay the public pitch handler and independent native reader."""
import math
from pathlib import Path
import sys

from check_circle_relations import body_geometry
from check_hole_pitch import bindings, inspect_grid, positions
from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def verify_saved_grid(w, r, edit, stamp):
    body_geometry(w, 1.75, 4000 - 247.5 * math.pi, xs=(34, 45), ys=(34, 42))
    save, = [e["saved"] for e in w if "saved" in e]
    require(save["api_saved"] and not save["document_after"]["modified"]
            and save["save_errors"] == save["save_warnings"] == 0, "save failed")
    mode, = [e["opened"]["open_mode"] for e in r if "opened" in e]
    require(mode["actual_read_only"] and not mode["view_only"] and mode["actual"] == "resolved"
            and dict(stamp=stamp, final=stamp, dirty=False) in r, "reader state changed")
    positions(r, [(11, 8)])
    params = inspect_grid(r, 11, 8)
    bindings(r, params, 11, 8)
    require(edit["drivers"] == [p["native_name"] for p in params[3:]], "wrong drivers")


def verify(folder):
    writer, w = records(folder, "setpitch01",
        "b674bbc9225a94999ee1bdbb0242ae8607b5262214a285e0e3f167ea9a29cb6d", 0)
    reader, r = records(folder, "setread01",
        "00c38db6df99ceab4953da522f7edcb479e3d4e62799cf2aee6621729ca8414d", 0)
    source = "3bb222719890f47925cf300600c92bbb201327fcdab0ca0e990003c80915e4f7"
    saved = "3648d2fd4ae2a5425c0b08f7b3e242ea4557f56dd326afa68ae9956276bf417a"
    require(writer != reader and dict(closed=saved, source=source) in w
            and dict(closed=saved, source=saved) in r and all({"business": True} in events
            and events[-1] == {"complete": True} for events in (w, r)), "file or process mismatch")
    crossing, wrong, edit = [e["pitch"] for e in w if "pitch" in e]
    for result in (crossing, wrong, edit):
        validate_operation_result("sketch.set-pitch", result)
    require(crossing["pitch_x_mm"] == 21 and "path" in crossing["error"]["message"]
            and wrong["anchor_id"] != edit["anchor_id"] == crossing["anchor_id"]
            and "anchor" in wrong["error"]["message"]
            and all(not c["ok"] and not c["may_have_changed"] and not c["document"]["modified"]
                    and c["document"]["update_stamp"] == 279 for c in (crossing, wrong)), "invalid refusals")
    require(edit["ok"] and edit["completed_axes"] == ["x", "y"]
            and [edit[k] for k in ("from_x_mm", "from_y_mm", "pitch_x_mm", "pitch_y_mm")] == [10, 7, 11, 8]
            and math.isclose(edit["diameter_mm"], 3.5), "wrong edit")
    verify_saved_grid(w, r, edit, 285)
    print("Verified public pitch handler, two pre-write refusals and independent reopen.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
