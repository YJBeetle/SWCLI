"""Replay local copies of the Windows persistence and recovery evidence."""
from math import dist
from pathlib import Path
import sys

from check_linked_partial import check_lock
from check_rectangle_solver import verify
from check_width_series import PART, digest, read, read_run, require


def run(folder, label):
    return read_run(folder / f"linkedguard{label}01.zip", "linkedguard")


def persistence(folder):
    readers, reopened = run(folder, "readpersist")
    pids = {readers[1]["owned"]["pid"]}
    for label, w, h in (("dupsave", 11, 8), ("seriespersist", 12, 10)):
        expected_hash = ("4fd5ee59ca8fa527d6115ec386d317c49f841e5e6ef981104c44611a9f4335a0" if label == "dupsave"
                         else "f5a274b53b29e14c981edefb0aab03cf649d5dc3a2e3afc026a8ec167c2bc33d")
        verify(folder, label, 11 if label == "dupsave" else 8, expected_hash=expected_hash)
        rows, files = run(folder, label)
        pids.add(rows[1]["owned"]["pid"])
        saved = read(files, "saved")
        result, = [r for r in readers if r.get("tag") == label + "01"]
        opened = read(reopened, label + "01/open")
        require(saved["ok"] and saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and digest(files[PART]) == result["sha"] == rows[-5]["saved"]
                and opened["ok"] and opened["open_mode"]["actual_read_only"]
                and opened["open_mode"]["actual"] == "resolved" and not opened["document"]["modified"],
                "persistence")
        expected = list(read(files, "closed" if label == "dupsave" else "resultheight")["controls"].values())
        if label == "dupsave":
            expected.append(next(row["closed_dimension"] for row in rows if "closed_dimension" in row))
        else:
            for role, value, height in (("width", 12, 9), ("height", 10, 10)):
                plan = read(files, "plan" + role, "dimension.discover-rectangle")
                edit = read(files, "apply" + role, "dimension.set")
                require(plan["ok"] and edit["ok"] and edit["rebuilt"] and edit["value_mm"] == value
                        and edit["dimension"]["dimension_id"] == plan["dimensions"][role]["dimension_id"]
                        and dist(read(files, "result" + role)["bounds"], [-7,-3,5,height-3]) < 1e-6, role)
        require(result["status"] == 3 and dist(result["bounds"], [5-w,-3,5,h-3]) < 1e-6
                and sorted(result["controls"], key=lambda d: d["native_name"])
                == sorted(expected, key=lambda d: d["native_name"]), "changed after reopening")
    require(len(pids) == 3, "separate processes")


def recovery(folder):
    check_lock(folder, "resume", "width", "height")
    rows, files = run(folder, "resume")
    fresh = read(files, "fresh", "dimension.discover-rectangle")
    edit = read(files, "resumed", "dimension.set")
    require(fresh["ok"] and edit["ok"] and edit["rebuilt"] and edit["before_value_mm"] == 8
            and edit["value_mm"] == 9 and edit["dimension"]["dimension_id"] == fresh["dimensions"]["height"]["dimension_id"]
            and edit["document"]["document_id"] == read(files, "good")["document"]["document_id"]
            and dist(rows[-5]["resumed"][2], [-7,5,-3,6]) < 1e-6, "recovery")


if __name__ == "__main__":
    persistence(Path(sys.argv[1]))
    recovery(Path(sys.argv[1]))
    print("Recovered second edit, persisted driven dimension and multi-edit geometry verified.")
