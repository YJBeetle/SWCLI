"""Replay the public operation handler on an independent four-hole fixture."""
from pathlib import Path
import math
import sys

from check_circle_relations import SOURCE, body_geometry
from check_parametric_diagnostics import records, require
from swcli.linked_diameter import verify_graph
from swcli.result_schemas import validate_operation_result

SAVED = "9c26d8a1c9d0f31aa30f692e05a95ff5d7e326e881c425a30d36bb8ab20e9ee2"


def verify(folder):
    writer, w = records(folder, "linkdrive01",
        "57c23775ecd11bc3bd28f1c5d7a27c2a97575c46d63949628547f03cbab1a020", 0)
    reader, r = records(folder, "linkread01",
        "22bda14582fcb1ed45cc644677a35fd63712c1ca0c28bc3f896a73fec8808e5b", 0)
    require(writer != reader and dict(closed=SAVED, source=SOURCE) in w
            and dict(closed=SAVED, source=SAVED) in r, "wrong saved file or process")
    for events in (w, r):
        require({"business": True} in events and events[-1] == {"complete": True}, "incomplete run")
        body_geometry(events, 1.75, 4000 - 247.5 * math.pi)
    mode, = [e["opened"]["open_mode"] for e in r if "opened" in e]
    diag, = [e["diag"] for e in r if "diag" in e]
    require(mode["actual_read_only"] and not mode["view_only"] and mode["actual"] == "resolved"
            and dict(stamp=275, final=275, dirty=False) in r and diag["diagnostics"]["healthy"]
            and not diag["diagnostics"]["truncated"], "unhealthy or modified reader")
    save, = [e["saved"] for e in w if "saved" in e]
    require(save["api_saved"] and not save["document_after"]["modified"]
            and save["save_errors"] == save["save_warnings"] == 0, "save failed")
    calls = [e["link"] for e in w if "link" in e]
    require(dict(pref=True) in w and all(e["restored"] for e in w if "link" in e), "prompt changed")
    for call in calls:
        validate_operation_result("sketch.link-diameter", call)
        require(not call["cleanup_errors"], "cleanup failure")
    overlap, create, stale, edit = calls
    require(overlap["diameter_mm"] == 9 and "overlap" in overlap["error"]["message"]
            and stale["segment_ids"] == create["segment_ids"] != edit["segment_ids"]
            and "stale" in stale["error"]["message"]
            and all(not c["ok"] and not c["attempted"] for c in (overlap, stale)), "invalid refusals")
    require(create["ok"] and edit["ok"] and create["mode"] == "create" and edit["mode"] == "set"
            and create["from_mm"] == 3 and create["diameter_mm"] == edit["from_mm"] == 4
            and edit["diameter_mm"] == 3.5 and create["native_name"] == edit["native_name"]
            and create["centers_mm"] == edit["centers_mm"], "wrong driver or geometry")
    inspections = [e["raw"] for e in w + r if "raw" in e]
    require(len(inspections) == 4, "missing inspection")
    for obs, diameter in zip(inspections, (3, 4, 3.5, 3.5)):
        validate_operation_result("sketch.inspect", obs)
        circles = [row for row in obs["segments"] if row["geometry"].get("complete_circle")]
        require(len(circles) == 4 and all(abs(row["geometry"]["radius_mm"]*2-diameter) < 1e-6
                for row in circles), "wrong hole diameter")
        relations = obs["circle_relations"]
        if diameter == 3:
            require(not relations, "unexpected starting relations")
            continue
        driver, = [row["segment"] for row in relations if row["kind"] == "diameter"]
        ids = [row["references"]["segment"] for row in circles]
        ids.remove(driver)
        require(verify_graph(relations, [driver, *ids], diameter, "P0B") == create["native_name"],
                "lost original driver")
    print("Verified equal-radius creation, driver edit, refusals and independent reopen.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
