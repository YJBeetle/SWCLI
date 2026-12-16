"""Replay private native assembly evidence. No CAD inputs or outputs are published."""
from math import isclose, isfinite
from pathlib import Path, PureWindowsPath
from statistics import median
import sys

from check_width_series import digest, read, read_run, require


def projection(before, after):
    require(len(before) == 6 and before.keys() == after.keys(), "view set")
    changed = 0
    for key, first in before.items():
        last = after[key]
        for box in (first, last):
            require(len(box) == 4 and all(isfinite(x) for x in box)
                    and box[0] < box[2] and box[1] < box[3], "invalid drawing outline")
        delta = [(x-y)*1000 for x, y in zip(last, first)]
        if all(isclose(x, y, abs_tol=1e-5) for x, y in zip(delta, (-.25, 0, .25, 0))):
            changed += 1
    require(changed >= 2, "expected two centred 0.5 mm expansions")


def flow(folder):
    events, files = read_run(folder / "linkedguardrealflow01.zip", "linkedguard")
    require(events[5]["documents"] == 28 and events[3]["mode"]["resolved_count"] == 45, "fixture")
    for row, suffix in zip(events[2:5], (".SLDPRT", ".SLDASM", ".SLDDRW")):
        name = row["name"]
        require(row["ok"] and name.endswith(suffix) and not row["dirty"]
                and row["mode"]["actual"] == "resolved" and not row["mode"]["actual_read_only"], "open")
        rebuild, = [r for r in events if r.get("rebuild") == name]
        saved = read(files, name+"-save")
        require(rebuild["ok"] and rebuild["needs"] == 0 and saved["ok"] and saved["api_saved"]
                and saved["save_errors"] == saved["save_warnings"] == 0
                and saved["document_after"]["path"] == saved["document"]["path"]
                and PureWindowsPath(saved["document"]["path"]).name == name
                and not saved["document_after"]["modified"], "save")
    for key, length in (("before", 220), ("updated", 221)):
        box, = [r[key] for r in events if key in r]
        require(isclose((box[4]-box[1])*1000, length, abs_tol=1e-6), "component length")
    projection(read(files, "before"), read(files, "after"))
    for ext, header in (("STEP", b"ISO-10303-21"), ("pdf", b"%PDF-"), ("dwg", b"AC10")):
        result = read(files, "out-"+ext)
        payload = files["result."+ext]
        row, = [e for e in events if e.get("file") == ext]
        require(result["ok"] and result["api_saved"] and result["save_attempted"]
                and result["save_errors"] == result["save_warnings"] == 0
                and result["artifact"]["size_bytes"] == len(payload) == row["size"]
                and payload.startswith(header) and digest(payload) == row["digest"], ext)


def benchmark(folder):
    events, files = read_run(folder / "linkedguardrealbig01.zip", "linkedguard")
    require(dict(total=460, top=10) in events and dict(documents=27, components=45) in events, "scale")
    traces = [e["calls"] for e in events if "full" in e]
    require(traces == [
        ["document.inspect", "GetUpdateStamp", "GetTitle", "GetPathName", "GetType", "GetSaveFlag",
         "ActiveDoc", "GetPathName", "GetType", "GetTitle"],
        ["document.inspect", "GetUpdateStamp"],
    ], "COM trace")
    samples = read(files, "timing")
    require([flag for flag, _ in samples] == [False, True, True, False]*8
            and all(len(pair) == 2 and all(isfinite(t) and t > 0 for t in pair)
                    for _, pair in samples), "alternating measurements")
    times = [[median(pair[i] for old, pair in samples if old is full) for full in (True, False)]
             for i in range(2)]
    require({"medians": times[1]} in events, "wrong medians")
    return times


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    flow(directory)
    print("Verified STEP/PDF/DWG and drawing outlines. Median ms (resolve, stamp):", benchmark(directory))
